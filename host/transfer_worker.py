"""Run dashboard transfer requests on the hosting server, independently of HTTP."""
from argparse import Namespace
import base64
from datetime import datetime, timezone
import fcntl
import hashlib
import ipaddress
import json
import logging
import os
from pathlib import Path
import pwd
import re
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from cpanel import MAX_BYTES, make_package, relative_path, ssh_command, transfer_site
from panel.cpanel_review import decision
from panel.parachute import normalize
from sitearchive import archive_site, store_archive
from siteconfig import REGISTRY, ROOT, check_domain

SPOOL = Path("/var/spool/parallax-cp-transfers")
CONNECTIONS = Path("/etc/parallax-cp/transfer-connections")
WORK = ROOT / "dashboard-transfers"
TOKEN = re.compile(r"[a-f0-9]{64}")
IDENTITY = ("domain", "sourceAccount", "documentRoot", "filesRoot", "sourceAddresses", "accountDatabases", "aliases")


def atomic_json(path, data, group=None):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as target:
        tmp = Path(target.name)
        try:
            target.write(json.dumps(data, ensure_ascii=True).encode())
            target.flush()
            os.fsync(target.fileno())
            if group is not None:
                os.fchown(target.fileno(), -1, group)
                os.fchmod(target.fileno(), 0o640)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def read_input(path, uid):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    stream = os.fdopen(fd, "rb")
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != uid or info.st_nlink != 1:
        stream.close()
        raise ValueError("Invalid transfer input.")
    return stream


def claim_file(incoming, dest, uid, maximum, expected=None):
    if not dest.exists():
        # The source is in the fixed panel spool. Take a private snapshot, even across filesystems.
        with read_input(incoming, uid) as source, tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as output:
            tmp = Path(output.name)
            try:
                size = os.fstat(source.fileno()).st_size
                if not 0 < size <= maximum or (expected is not None and size != expected):
                    raise ValueError("The uploaded file size does not match this transfer.")
                remaining = size
                while remaining:
                    buf = source.read(min(remaining, 1024 * 1024))
                    if not buf:
                        raise ValueError("Incomplete uploaded file.")
                    output.write(buf)
                    remaining -= len(buf)
                output.flush()
                os.fsync(output.fileno())
                os.replace(tmp, dest)
            finally:
                tmp.unlink(missing_ok=True)
    incoming.unlink(missing_ok=True)
    return dest


def paired_site(spec):
    server, domain = check_domain(spec["server"]), check_domain(spec["source"])
    config = CONNECTIONS / server / "ssh.conf"
    if not config.is_file():
        raise ValueError("Connect this cPanel server before starting a transfer.")
    reply = subprocess.run([*ssh_command("source", config), "pcp-inventory"], capture_output=True, timeout=90)
    if reply.returncode:
        raise ValueError("The source connection could not read the cPanel inventory. Check the pairing and SSH availability.")
    inventory, _ = normalize(reply.stdout, "parachute")
    row = next((row for row in inventory["sites"] if row["domain"] == domain), None)
    if inventory.get("sourceServer") != server or not row or any(row[key] != spec["identity"].get(key) for key in IDENTITY):
        raise ValueError("The live inventory differs from the reviewed site. Refresh the inventory before trying again.")
    row["decision"] = decision(spec["decision"], row["accountDatabases"])
    if row["decision"]["action"] != spec["mode"] or not row["documentRoot"] or not row["filesRoot"]:
        raise ValueError("This site has no executable decision or verified directory.")
    if spec["mode"] == "migrate" and row["filesRoot"] != row["documentRoot"]:
        raise ValueError("This application layout needs custom runtime configuration for migration.")
    omitted = set()
    root = relative_path(row["filesRoot"])
    for other in inventory["sites"]:
        if other["domain"] == domain or other["sourceAccount"] != row["sourceAccount"]:
            continue
        for name in ("filesRoot", "documentRoot"):
            if not other[name] or relative_path(other[name]) == root:
                raise ValueError("A sibling site has an unverified or shared directory.")
            sibling = relative_path(other[name])
            if sibling.is_relative_to(root):
                omitted.add(str(sibling.relative_to(root)))
    if spec["mode"] == "archive" and json.loads((config.parent / "public.json").read_bytes())["sites"]:
        remote = subprocess.check_output([*ssh_command("source",config), shlex.join(["pcp-omissions","archive",domain])], timeout=90)
        omitted.update(str(relative_path(path)) for path in json.loads(remote))
    return row, config, sorted(omitted)


def direct_account(spec, work, metadata, uid):
    try:
        host = str(ipaddress.ip_address(spec["host"]))
    except ValueError:
        host = check_domain(spec["host"])
    user, port = spec["user"], spec["port"]
    if not isinstance(user, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", user) or type(port) != int or not 1 <= port <= 65535:
        raise ValueError("Invalid SSH account or port.")
    fingerprint = spec["fingerprint"]
    if not re.fullmatch(r"SHA256:[A-Za-z0-9+/]{43}", fingerprint):
        raise ValueError("Enter the server's SHA-256 SSH host fingerprint.")
    trusted = CONNECTIONS / host / "ssh.conf"
    paired_endpoint = False
    if trusted.is_file() and (trusted.parent / "public.json").is_file():
        lines = subprocess.check_output(["ssh","-G","-F",str(trusted),"source"], stderr=subprocess.DEVNULL, text=True).splitlines()
        endpoint = dict(line.split(" ",1) for line in lines if " " in line)
        if port in (22, int(endpoint["port"])):
            host, port, paired_endpoint = endpoint["hostname"], int(endpoint["port"]), True
    addresses = {item[4][0] for item in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    if not addresses or (not paired_endpoint and any(
            ip.is_loopback or ip.is_multicast or ip.is_link_local or ip.is_unspecified or ip.is_reserved
            for ip in map(ipaddress.ip_address, addresses))):
        raise ValueError("Use a routable source address or a configured connection for this SSH endpoint.")
    address = sorted(addresses, key=lambda ip: (":" in ip, ip))[0]
    scanned = subprocess.run(["ssh-keyscan", "-T", "6", "-p", str(port), address], capture_output=True, timeout=25)
    match = None
    for line in scanned.stdout.decode("ascii", "replace").splitlines():
        fields = line.split()
        if len(fields) == 3 and fields[1] in ("ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521"):
            check = base64.b64encode(hashlib.sha256(base64.b64decode(fields[2], validate=True)).digest()).decode().rstrip("=")
            if "SHA256:" + check == fingerprint:
                match = fields[1] + " " + fields[2]
                break
    if not match:
        raise ValueError("The SSH server did not present the supplied fingerprint. Check its hostname, port and fingerprint.")
    (work / "known_hosts").write_text("pcp-source " + match + "\n")
    secret = claim_file(metadata.with_suffix(".secret"), work / "credential", uid, 65536)
    key = spec.get("authentication") == "key"
    identity = str(secret) if key else "none"
    config = work / "ssh.conf"
    config.write_text(f"Host source\n HostName {address}\n Port {port}\n User {user}\n HostKeyAlias pcp-source\n"
                      f" UserKnownHostsFile {work}/known_hosts\n GlobalKnownHostsFile /dev/null\n IdentityAgent none\n"
                      f" IdentitiesOnly yes\n IdentityFile {identity}\n NumberOfPasswordPrompts 1\n ConnectTimeout 10\n"
                      " ServerAliveInterval 30\n ServerAliveCountMax 3\n")
    return config, None if key else secret


def execute(spec, work, metadata, uid, report):
    mode, target = spec["mode"], check_domain(spec["destination"])
    if mode not in ("backup", "account", "migrate", "archive"):
        raise ValueError("Invalid transfer mode.")
    args = Namespace(domain=target, resume=False, stdin_package=False, public_https=False, document_root="public_html",
                     ssh=None, ssh_config=None, source_domain=None, source_account=None, database=None,
                     mysql_defaults=None, files_only=False, backup=None, paired=False)
    package = work / "package"
    if mode != "archive" and not package.exists() and ((REGISTRY / target).exists() or (ROOT / "transfers" / target).exists()):
        raise ValueError("This destination is already in use. Choose a fresh private hostname.")
    if not package.exists():
        if mode in ("migrate", "archive"):
            report("Checking the live cPanel inventory")
            row, config, omit = paired_site(spec)
            if mode == "archive":
                if target != row["domain"]:
                    raise ValueError("Archive domain does not match the source.")
                report("Archiving site files and databases")
                bundle = work / "archive.tar.gz"
                if not bundle.exists():
                    archive_site(row, "source", config, omit, bundle, paired=True)
                from panel.package import digest
                with bundle.open("rb") as src:
                    return store_archive(target, digest(bundle), src)
            args.ssh, args.ssh_config, args.paired = "source", config, True
            args.source_domain, args.document_root = row["domain"], row["documentRoot"]
            choice = row["decision"]
            args.database = choice["databases"][0] if choice["databaseMode"] == "selected" else None
            args.files_only = choice["databaseMode"] == "none" or (choice["databaseMode"] == "auto" and row["accountDatabases"] == [])
        else:
            args.source_domain = check_domain(spec["source"]) if spec.get("source") else None
            args.document_root = str(relative_path(spec.get("documentRoot") or "public_html"))
            args.database, args.files_only = spec.get("database"), spec.get("filesOnly") is True
            if mode == "account":
                report("Verifying the source SSH connection")
                args.ssh_config, args.ssh_password_file = direct_account(spec, work, metadata, uid)
                args.ssh = "source"
            else:
                report("Verifying the uploaded backup")
                args.backup = claim_file(metadata.with_suffix(".upload"), work / "backup", uid, MAX_BYTES, spec["size"])
        report("Capturing website files and database" if args.ssh else "Reading website files and database")
        with tempfile.TemporaryDirectory(dir=work) as scratch:
            staged = Path(scratch) / "package"
            staged.mkdir()
            make_package(args, staged)
            os.rename(staged, package)
    report("Restoring and verifying private HTTPS")
    state = transfer_site(args, captured_package=package)
    return {"domain": target, "httpStatus": state["preview"]["httpStatus"]}


def process(ready, uid, gid):
    job_id = ready.stem
    if not TOKEN.fullmatch(job_id):
        return
    metadata = ready.with_suffix(".meta")
    status = SPOOL / "status" / (job_id + ".json")
    work = WORK / job_id
    terminal = False
    keep_capture = False

    def report(message, phase="running", receipt=None, retryable=False):
        atomic_json(status, {"phase": phase, "message": message, "receipt": receipt,
                             "retryable": retryable,
                             "updatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds")}, gid)

    try:
        if status.exists():
            previous = json.loads(status.read_bytes())
            if previous["phase"] == "succeeded":
                terminal = True
                return
            if previous["phase"] == "failed" and not (previous.get("retryable") and ready.with_suffix(".retry").is_file()):
                terminal, keep_capture = True, previous.get("retryable", False)
                return
        work.mkdir(mode=0o700, exist_ok=True)
        saved = work / "request.json"
        if not saved.exists():
            with read_input(metadata, uid) as stream:
                raw = stream.read(65537)
                if len(raw) > 65536:
                    raise ValueError("Transfer request is too large.")
                atomic_json(saved, json.loads(raw))
        receipt = execute(json.loads(saved.read_bytes()), work, metadata, uid, report)
        report("Archive verified" if receipt.get("action") == "archived" else "Private website ready", "succeeded", receipt)
        terminal = True
    except Exception as error:
        logging.exception("Transfer job %s failed", job_id)
        message = str(error) if isinstance(error, ValueError) else "The transfer could not finish. Check source access, the backup format and free disk space."
        keep_capture = (work / "package").is_dir()
        report(message[:500], "failed", retryable=keep_capture)
        terminal = True
    finally:
        if terminal:
            for suffix in (".upload", ".secret", ".ready", ".retry"):
                ready.with_suffix(suffix).unlink(missing_ok=True)
            if keep_capture:
                for name in ("credential","backup","ssh.conf","known_hosts"):
                    (work / name).unlink(missing_ok=True)
            else:
                shutil.rmtree(work, ignore_errors=True)


def main():
    os.umask(0o077)
    WORK.mkdir(mode=0o700, exist_ok=True)
    panel = pwd.getpwnam("parallax-panel")
    with (WORK / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        incoming = SPOOL / "incoming"
        requests = {p.stem:p for pattern in ("*.ready","*.retry") for p in incoming.glob(pattern)}
        for ready in sorted(requests.values(), key=lambda item: item.lstat().st_mtime):
            process(ready, panel.pw_uid, panel.pw_gid)
        # Abandoned uploads must release their space even if the browser never returns.
        cutoff = time.time() - 48 * 3600
        for meta in incoming.glob("*.meta"):
            if not TOKEN.fullmatch(meta.stem) or meta.with_suffix(".ready").exists() or (SPOOL / "status" / (meta.stem + ".json")).exists():
                continue
            paths = [meta, meta.with_suffix(".upload"), meta.with_suffix(".secret")]
            if max((p.lstat().st_mtime for p in paths if p.exists()), default=0) < cutoff:
                atomic_json(SPOOL / "status" / (meta.stem + ".json"), {"phase": "failed", "message": "The incomplete upload expired."}, panel.pw_gid)
                for path in paths[1:]:
                    path.unlink(missing_ok=True)
        for suffix in ("*.secret", "*.upload"):
            for orphan in incoming.glob(suffix):
                if TOKEN.fullmatch(orphan.stem) and not orphan.with_suffix(".meta").exists() and orphan.lstat().st_mtime < cutoff:
                    orphan.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
