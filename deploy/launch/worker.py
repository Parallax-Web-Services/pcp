"""Pull one operator-approved site from the paired PCP guest. No inbound listener."""

from contextlib import closing
import fcntl
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import ssl
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dns_verify
import edge


CONFIG = Path("/etc/parallax-cp-edge/launch.json")


class Rejected(Exception):
    """The panel declined a transition before committing it."""


class Unavailable(Exception):
    """The panel may have committed a change without returning the reply."""


def settings(path):
    edge.trusted(path)
    if path.stat().st_mode & 0o077:
        raise ValueError("Protect the pairing file.")
    config = json.loads(path.read_text())
    if (set(config) != {"key", "panel", "guest", "ca", "addresses"}
            or not re.fullmatch("[0-9a-f]{64}", config["key"])
            or not dns_verify._name(config["panel"])
            or not isinstance(config["addresses"], list) or not config["addresses"]
            or not Path(config["ca"]).is_absolute()
            or not any(ipaddress.IPv4Address(config["guest"]) in ipaddress.ip_network(net)
                       for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))):
        raise ValueError("Check the proxy pairing.")
    config["addresses"] = sorted(str(dns_verify._ip(a)) for a in config["addresses"])
    edge.trusted(Path(config["ca"]))
    return config


def request(config, action, **fields):
    # Pin both the guest's private address and its TLS name. Never follow redirects.
    try:
        panel = config["panel"]
        context = ssl.create_default_context(cafile=config["ca"])
        with closing(http.client.HTTPConnection(config["guest"], 8746, timeout=105)) as conn:
            conn.connect()
            conn.sock = context.wrap_socket(conn.sock, server_hostname=panel)
            headers = {"Host": panel, "Content-Type": "application/json", "Accept": "application/json",
                       "Authorization": "Bearer " + config["key"], "X-Forwarded-Proto": "https",
                       "X-Forwarded-For": conn.sock.getsockname()[0]}
            conn.request("POST", "/internal/site-launch", json.dumps(dict(action=action, **fields)), headers)
            with conn.getresponse() as response:
                if response.status == 409:
                    raise Rejected
                if response.status != 200 or response.headers.get_content_type() != "application/json":
                    raise Unavailable
                body = response.read(32769)
                if len(body) > 32768:
                    raise Unavailable
                return json.loads(body)["job" if action == "claim" else "status"]
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        raise Unavailable from None


def process(config, pending):
    def save():
        edge.atomic(pending, json.dumps(job) + "\n")

    def report(action, **fields):
        return request(config, action, id=job["id"], lease=job["lease"], **fields)

    def verify_dns():
        if dns_verify.verify(job, config["addresses"]) != job["resolved"]:
            raise ValueError("DNS changed during setup. Verify all names before retrying.")

    def stage():
        if report("stage") != "staged":
            raise Unavailable

    def finish():
        try:
            if report("finish") != "live":
                raise Unavailable
        except Unavailable:
            # The guest may already be committed. Keep the verified route until reconciled.
            raise edge.FinishUnconfirmed from None

    if pending.exists():
        edge.trusted(pending)
        job = json.loads(pending.read_text())
        phase = report("status")
        if phase in ("live", "expired"):
            pending.unlink()
            return
        if phase not in ("checking", "issuing", "staged"):
            raise Unavailable
    else:
        for _ in range(10):
            job = request(config, "claim")
            if job is None:
                return
            if not job.get("deferred"):
                break
        else:
            return
        if sorted(str(dns_verify._ip(a)) for a in job["addresses"]) != config["addresses"]:
            report("failed", message="The proxy and server directory disagree about the public addresses.")
            return
        try:
            job["resolved"] = dns_verify.verify(job, config["addresses"])
        except ValueError as error:
            report("waiting_dns", message=str(error)[:512])
            return
        phase = "checking"
        # Record the claim before the first operation that cannot simply expire.
        save()

    if "failure" not in job:
        try:
            if phase == "checking" and report("issuing") != "issuing":
                raise Unavailable
            edge.publish(config, job, stage, finish, verify_dns)
        except edge.FinishUnconfirmed:
            raise
        except Rejected:
            job["failure"] = "The host declined setup. Check the active release, site settings and host logs."
        except ValueError as error:
            job["failure"] = str(error)[:512]
        except (OSError, Unavailable):
            if phase == "checking" and report("status") == "checking":
                raise
            job["failure"] = "Setup was interrupted. Check the host and proxy logs before retrying."
    if "failure" in job:
        save()
        if report("failed", message=job["failure"]) != "failed":
            raise Unavailable
    pending.unlink()


def main():
    os.umask(0o077)
    config = settings(CONFIG)
    edge.mkdir(edge.BASE)
    directory = edge.BASE / ".launch"
    edge.mkdir(directory, 0o700)
    with (directory / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        process(config, directory / "pending.json")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        sys.exit("Launch worker stopped (" + type(error).__name__ + "). Inspect the pairing and pending launch.")
