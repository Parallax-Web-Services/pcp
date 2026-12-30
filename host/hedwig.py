"""Read a dedicated Postfix host for pcp:hedwig-sync. Output is a private pipe."""

import argparse
import base64
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
import tempfile


def read(*args):
    try:
        result = subprocess.run(
            args, capture_output=True, timeout=15, check=True, env={**os.environ, "LC_ALL": "C"}
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.splitlines()


def queue_status(lines, now):
    if lines is None:
        return None
    oldest = now
    deferred = 0
    for line in lines:
        item = json.loads(line)
        oldest = min(oldest, int(item["arrival_time"]))
        deferred += item["queue_name"] == "deferred"
    return {"messages": len(lines), "deferred": deferred, "oldest_seconds": now - oldest}


def field(pattern, text):
    match = re.search(pattern, text)
    return match[1] if match else None


def event(record):
    # Do not pass raw journal text, SMTP replies, content or arbitrary headers to PCP.
    text = record["MESSAGE"]
    if not isinstance(text, str):
        return None
    key = field(r"^([A-Za-z0-9]{5,32}): ", text)
    if not key:
        return None
    service = record["SYSLOG_IDENTIFIER"]
    result = {"at": int(record["__REALTIME_TIMESTAMP"]), "queue": key}
    if service.endswith("/smtpd") and ": client=" in text:
        result.update(kind="submitted")
    elif service == "postfix/cleanup" and ": message-id=" in text:
        result.update(kind="received", message=field(r"message-id=<([^<>\s]{1,254})>", text))
    elif service == "postfix/qmgr" and ": from=<" in text:
        result.update(kind="queued", sender=field(r": from=<([^<>\s]{1,254})>", text),
                      size=int(field(r", size=(\d+)", text) or 0))
    elif service == "postfix/qmgr" and "status=expired" in text:
        result.update(kind="expired")
    elif service == "postfix/qmgr" and text.endswith(": removed"):
        result.update(kind="removed")
    elif service.endswith("/smtpd") and ": reject:" in text:
        result.update(kind="rejected", code=field(r": ([45]\d\d) ", text),
                      dsn=field(r": [45]\d\d ([45]\.\d{1,3}\.\d{1,3})\b", text),
                      sender=field(r" from=<([^<>\s]{1,254})>", text),
                      recipient=field(r" to=<([^<>\s]{1,254})>", text))
    elif service == "postfix/smtp" and ": to=<" in text:
        kind = field(r", status=(sent|deferred|bounced|expired)\b", text)
        if not kind:
            return None
        delay = field(r", delay=([\d.]+),", text)
        result.update(kind=kind, recipient=field(r": to=<([^<>\s]{1,254})>", text),
                      relay=field(r", relay=([\w.-]+)\[", text),
                      dsn=field(r", dsn=([245]\.\d{1,3}\.\d{1,3}),", text),
                      code=field(r"(?:said: |status=\w+ \()([245]\d\d)\b", text),
                      delay_ms=round(float(delay) * 1000) if delay else None)
        for phrase, category in (("timed out", "timeout"), ("refused", "refused"),
                                 ("not found", "unresolved"), ("tls", "tls"),
                                 ("quota", "quota"), ("blocked", "blocked")):
            if phrase in text.lower():
                result["reason"] = category
                break
    else:
        return None
    return result


def journal(since, until):
    # Work forward in bounded windows. Never advance past a truncated result.
    services = ("cleanup", "qmgr", "smtp", "smtpd", "submission/smtpd", "smtps/smtpd")
    while True:
        lines = read("journalctl", "--quiet", "--no-pager", "-o", "json",
                     "--output-fields=MESSAGE,SYSLOG_IDENTIFIER", "--since=@" + str(since),
                     "--until=@" + str(until), "-n", "4001",
                     *["--identifier=postfix/" + name for name in services])
        if lines is None or len(lines) <= 4000:
            return lines, until
        if until - since <= 2:
            raise ValueError("Journal window too large.")
        until = since + (until - since) // 2


def relay_state(queue, unit, spool):
    if queue is not None:
        return "running"
    if unit and b"LoadState=loaded" in unit and b"ActiveState=inactive" in unit:
        return "stopped"
    # A sandboxed service may have no system bus. Never treat a failed queue
    # command alone as proof that Postfix is absent.
    if not shutil.which("postqueue") and not shutil.which("postfix"):
        if unit and b"LoadState=not-found" in unit:
            return "absent"
        if unit is None and not spool.is_dir() and not Path("/etc/postfix").is_dir():
            return "absent"
    return "unknown"


def collect(since):
    now = int(time.time())
    spool = Path("/var/spool/postfix")
    disk = shutil.disk_usage(spool if spool.is_dir() else "/")
    unit = read("systemctl", "show", "postfix", "--property=LoadState,ActiveState")
    queue = queue_status(read("postqueue", "-j"), now)
    state = relay_state(queue, unit, spool)
    entries, through = (None, now) if state == "absent" else journal(since, now)
    return {
        "version": 1, "host": socket.gethostname(), "checked": now, "relay": state,
        "disk": {"free": disk.free, "total": disk.total, "spool": spool.is_dir()},
        "queue": queue, "journal": entries is not None, "through": through,
        "events": [item for line in entries or [] if (item := event(json.loads(line)))],
    }


def public_keys(state):
    pending = state / "requested"
    if not pending.exists() or not pending.read_text().strip():
        return {}
    ids = pending.read_text().strip().split(",")
    if len(ids) > 6 or not all(re.fullmatch(r"[0-9a-f]{32}", value) for value in ids):
        raise ValueError("Invalid DKIM request.")
    directory = state / "keys"
    directory.mkdir(mode=0o700, exist_ok=True)
    result = {}
    for key_id in ids:
        path = directory / (key_id + ".pem")
        if not path.exists():
            # Link a complete key into place without ever overwriting a signing key.
            with tempfile.NamedTemporaryFile(dir=directory) as private:
                subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048"],
                               stdout=private, stderr=subprocess.PIPE, check=True, timeout=8)
                os.link(private.name, path)
        der = subprocess.run(["openssl", "pkey", "-in", str(path), "-pubout", "-outform", "DER"],
                             capture_output=True, check=True, timeout=5).stdout
        result[key_id] = base64.b64encode(der).decode("ascii")
    return result


def publish(host):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", host):
        raise ValueError("Invalid destination.")
    key = (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "hedwig.key").read_bytes().strip()
    if not re.fullmatch(rb"[a-f0-9]{64}", key):
        raise ValueError("Invalid signing key.")
    checkpoint = Path(os.environ["STATE_DIRECTORY"]) / "through"
    now = int(time.time())
    last = int(checkpoint.read_text()) if checkpoint.exists() else now - 86400
    sample = collect(max(now - 30 * 86400, last - 1))
    state = checkpoint.parent
    try:
        sample["dkim"] = public_keys(state)
    except (OSError, ValueError, subprocess.SubprocessError):
        print("DKIM provisioning failed. Retrying on the next check.", file=sys.stderr)
    body = json.dumps(sample, separators=(",", ":")).encode()
    signature = hmac.digest(key, body, "sha256").hex()
    conn = http.client.HTTPSConnection(host, timeout=30)
    try:
        conn.request("POST", "/hedwig/collect", body=body, headers={
            "Content-Type": "application/octet-stream", "X-Hedwig-Signature": signature,
        })
        response = conn.getresponse()
        if response.status != 204:
            raise ValueError("PCP rejected the sample.")
    finally:
        conn.close()
    requests = response.getheader("X-Hedwig-Keys", "")
    pending_keys = state / "requested.new"
    pending_keys.write_text(requests)
    pending_keys.replace(state / "requested")
    if sample["journal"]:
        pending = checkpoint.with_suffix(".new")
        pending.write_text(str(sample["through"]))
        pending.replace(checkpoint)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ssh", help="SSH host alias for a remote collector")
    parser.add_argument("--since", type=int)
    parser.add_argument("--publish", help="Publish a signed sample to this PCP hostname")
    args = parser.parse_args()
    if args.publish:
        publish(args.publish)
        return
    if args.since is None:
        parser.error("Supply --since for the private import pipe.")
    if sys.stdout.isatty():
        sys.exit("Use the PCP sync command. Output can contain envelope addresses.")
    if args.ssh:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,252}", args.ssh):
            parser.error("Supply a configured SSH alias.")
        result = subprocess.run(
            ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
             "-o", "ConnectTimeout=5", args.ssh, "python3", "-", "--since", str(args.since)],
            input=Path(__file__).read_bytes(), capture_output=True, timeout=55, check=True,
        )
        sys.stdout.buffer.write(result.stdout)
    else:
        print(json.dumps(collect(args.since), separators=(",", ":")))


if __name__ == "__main__":
    try:
        main()
    except (OSError, http.client.HTTPException, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        sys.exit("HEDWIG check failed.")
