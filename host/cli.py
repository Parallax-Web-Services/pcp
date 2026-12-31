#!/usr/bin/python3
"""Local operator CLI and limited systemd socket service for the control panel."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from siteconfig import (
    APERTURE_PLAN,
    sync_origin,
    ROOT,
    WEBROOTS,
    check_domain,
    issue_cert,
    prepare,
    publish,
    run,
    spec_for,
)
from releases import activate, backup, deploy, import_site, restore
from cpanel import source_options, transfer_site
from schedules import FREQUENCIES, disable, save


def parser():
    result = argparse.ArgumentParser(prog="parallax-cp")
    subs = result.add_subparsers(dest="action", required=True)
    p = subs.add_parser(
        "prepare", help="Create an isolated private PHP site and MySQL database"
    )
    p.add_argument("domain")
    p.add_argument("--webroot", choices=WEBROOTS, default="public")
    p = subs.add_parser(
        "deploy", help="Install a commit from a local Git bundle and activate it"
    )
    p.add_argument("domain")
    p.add_argument("bundle")
    p.add_argument("release")
    p = subs.add_parser("stage-infinity", help="Stage the approved static Infinity build without activating it")
    p.add_argument("domain")
    p = subs.add_parser("activate", help="Activate an already installed release")
    p.add_argument("domain")
    p.add_argument("release")
    p = subs.add_parser(
        "schedule", help="Run a PHP entry point as its site user on a UTC schedule"
    )
    p.add_argument("domain")
    p.add_argument("name")
    p.add_argument("script")
    p.add_argument("--frequency", choices=FREQUENCIES, required=True)
    p.add_argument("--arg", action="append", default=[])
    p = subs.add_parser("disable-job", help="Stop the site's named schedule")
    p.add_argument("domain")
    p.add_argument("name")
    for name in ("backup", "renew-preview", "status"):
        subs.add_parser(name).add_argument("domain")
    p = subs.add_parser(
        "restore-copy", help="Restore code, uploads and database into a fresh site"
    )
    p.add_argument("domain")
    p.add_argument("backup")
    p.add_argument("target")
    p = subs.add_parser(
        "import-site",
        help="Restore a private Parachute site package to a fresh hostname",
    )
    p.add_argument("package", type=Path)
    p.add_argument("domain", help="Fresh destination hostname")
    p = subs.add_parser("import-cpanel", help="Transfer a website and its data to a fresh private site")
    p.add_argument("domain", help="Fresh destination hostname")
    source_options(p, host_command=True)
    p = subs.add_parser("store-site-archive", help="Receive a checksummed site archive in the host's private vault")
    p.add_argument("domain")
    p.add_argument("sha256")
    subs.add_parser("rpc", help=argparse.SUPPRESS)
    return result


def dispatch(a):
    name = check_domain(a.domain)
    if a.action == "prepare":
        return prepare(name, a.webroot)
    if a.action == "activate":
        return activate(name, a.release)
    if a.action == "deploy":
        return deploy(name, a.bundle, a.release)
    if a.action == "backup":
        return {"backup": backup(name)}
    if a.action == "schedule":
        return save(name, a.name, a.script, a.frequency, a.arg)
    if a.action == "disable-job":
        return disable(name, a.name)
    if a.action == "restore-copy":
        return restore(name, a.backup, a.target)
    if a.action == "import-site":
        return import_site(a.package, name)
    if a.action == "renew-preview":
        spec_for(name)
        issue_cert(name)
        if APERTURE_PLAN.is_file():
            sync_origin(name)
        else:
            run(["nginx", "-t"])
            run(["systemctl", "reload", "nginx"])
    return publish(name)


def rpc(stream):
    limit = 6 * 1024 * 1024
    line = stream.readline(limit + 1)
    if len(line) > limit or not line.endswith(b"\n"):
        raise ValueError("Invalid host request.")
    payload = json.loads(line)
    if not isinstance(payload, dict):
        raise ValueError("Invalid host request.")
    if payload.get("action") == "files" and set(payload) == {"action", "domain", "file"}:
        from sitefiles import handle
        return handle(check_domain(payload["domain"]), payload["file"])
    if len(line) > 4096:
        raise ValueError("Invalid host request.")
    if payload.get("action") == "prepare" and set(payload) == {
        "action",
        "domain",
        "webroot",
    }:
        prepare(check_domain(payload["domain"]), payload["webroot"])
    elif payload.get("action") == "activate" and set(payload) == {
        "action",
        "domain",
        "release",
    }:
        activate(check_domain(payload["domain"]), payload["release"])
    elif payload.get("action") == "schedule" and set(payload) == {
        "action",
        "domain",
        "job",
    }:
        job = payload["job"]
        if not isinstance(job, dict) or set(job) != {
            "name",
            "script",
            "frequency",
            "arguments",
        }:
            raise ValueError("Invalid job settings.")
        save(check_domain(payload["domain"]), **job)
    elif payload.get("action") == "disable-job" and set(payload) == {
        "action",
        "domain",
        "name",
    }:
        disable(check_domain(payload["domain"]), payload["name"])
    else:
        raise ValueError("Unknown host operation.")


def main():
    a = parser().parse_args()
    if os.geteuid() != 0:
        raise SystemExit("Run parallax-cp as a local host administrator.")
    os.umask(0o077)
    reply = sys.stdout
    if a.action == "rpc":
        reply = os.fdopen(os.dup(sys.stdout.fileno()), "w", buffering=1)
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    try:
        if a.action == "store-site-archive":
            from sitearchive import store_archive
            print(json.dumps(store_archive(a.domain,a.sha256,sys.stdin.buffer), indent=2))
            return 0
        if a.action == "import-cpanel":
            check_domain(a.domain)
            print(json.dumps(transfer_site(a), indent=2))
            return 0
        if a.action == "stage-infinity":
            from infinity_stage import stage
            print(json.dumps(stage(a.domain), indent=2))
            return 0
        with (ROOT / "operations.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if a.action == "rpc":
                result = rpc(sys.stdin.buffer)
                print(json.dumps({"ok": True, **(result or {})}), file=reply)
            else:
                print(json.dumps(dispatch(a), indent=2))
    except (
        ValueError,
        EOFError,
        OSError,
        tarfile.TarError,
        subprocess.CalledProcessError,
    ) as error:
        if a.action == "rpc":
            message = (
                str(error)
                if isinstance(error, ValueError) and not isinstance(error, (UnicodeError, json.JSONDecodeError))
                else "The host operation failed. Inspect the host service journal."
            )
            print(json.dumps({"ok": False, "error": message}), file=reply)
            print(str(error), file=sys.stderr)
        else:
            print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
