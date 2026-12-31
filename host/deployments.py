"""Per-site deployment history and local HTTPS checks. Callers hold operations.lock."""

import json
import os
import re
import stat
import subprocess

import siteconfig as host


LIMIT = 30
PREVIEW_PORT = 8443
SEGMENT = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*")


def validate_path(path):
    if path == "":
        return
    if (not isinstance(path, str) or len(path) > 256 or not path.startswith("/")
            or "//" in path or path.rstrip("/") == "/_pcp_aperture_ready"
            or (path != "/" and not all(SEGMENT.fullmatch(part) for part in path.strip("/").split("/")))):
        raise ValueError("Choose a local application path such as /health or /up.")


def journal(domain):
    folder = host.REGISTRY / host.check_domain(domain)
    path = folder / "deployment.json"
    for item, expected in ((folder, stat.S_ISDIR), (path, stat.S_ISREG)):
        try:
            info = item.lstat()
        except FileNotFoundError:
            if item == path:
                break
            raise ValueError("Prepare the site before configuring deployments.") from None
        if not expected(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022:
            raise ValueError("The deployment settings are not protected.")
    return path


def state(domain):
    path = journal(domain)
    if not path.exists():
        return {"path": "", "events": [], "last_check": None}
    data = host.read(path)
    if (not isinstance(data, dict) or set(data) != {"path", "events", "last_check"}
            or not isinstance(data["events"], list) or len(data["events"]) > LIMIT):
        raise ValueError("Invalid deployment history. Inspect the site registry.")
    validate_path(data["path"])
    return data


def save(domain, data):
    host.atomic(journal(domain), json.dumps(data) + "\n")


def probe(domain, path, release):
    """Hit only the site's TLS preview. Never fetch a public URL or follow a redirect."""
    validate_path(path)
    if not path:
        raise ValueError("Configure a health check path first.")
    spec = host.spec_for(domain)
    port = 443 if spec.get("publicHttps") else 8443
    code = None
    try:
        result = subprocess.run(
            ["/usr/bin/curl", "--disable", "--silent", "--noproxy", "*", "--max-time", "4",
             "--max-filesize", "1048576", "--connect-to", f"{domain}:{port}:127.0.0.1:{PREVIEW_PORT}",
             "--cacert", host.ROOT / "preview-ca.crt", "--output", "/dev/null", "--write-out",
             "%{http_code}", f"https://{domain}:{port}{path}"],
            env={"PATH": "/usr/bin:/bin"}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, timeout=6,
        )
        if result.returncode == 0 and re.fullmatch(r"[1-5][0-9]{2}", result.stdout):
            code = int(result.stdout)
    except (OSError, subprocess.TimeoutExpired):
        pass
    return {
        "at": host.stamp(), "release": release, "http": code,
        "ok": code is not None and 200 <= code < 300,
        "message": f"Health check returned HTTP {code}." if code else "The HTTPS health check could not complete.",
    }


def ready(domain):
    host.spec_for(domain)
    if not (host.REGISTRY / domain / "ready").is_file():
        raise ValueError("Finish preparing the site first.")
    return host.active_release(domain)


def configure(domain, path):
    validate_path(path)
    current = ready(domain)
    data = state(domain)
    result = probe(domain, path, current) if path and current else None
    if result and not result["ok"]:
        raise ValueError(result["message"] + " Settings unchanged.")
    save(domain, {**data, "path": path, "last_check": result})
    try:
        host.publish(domain)
    except Exception:
        save(domain, data)
        raise


def check(domain):
    current = ready(domain)
    if not current:
        raise ValueError("Activate a release before checking site health.")
    data = state(domain)
    result = probe(domain, data["path"], current)
    save(domain, {**data, "last_check": result})
    host.publish(domain)
    if not result["ok"]:
        raise ValueError(result["message"])
