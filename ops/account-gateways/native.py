"""Stage isolated, loopback Aperture workers on a PCP account gateway host."""

import argparse
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
import install as gateway  # noqa: E402

BASE, BIN, UNIT = gateway.BASE, gateway.BIN, gateway.UNIT
atomic, run = gateway.atomic, gateway.run
WORKERS = BASE / "workers"
REGISTRY = Path("/var/lib/parallax-cp-host/sites")
SAVED = BASE / "before-native"
PREVIEW = "preview"


def checked(plan):
    groups = gateway.checked(plan)
    if PREVIEW in groups:
        raise ValueError("Reserved preview identity")
    for s in plan["sites"]:
        w = s["worker"]
        if set(w) - {
            "mode",
            "owner_only",
            "destination",
            "rules",
            "redirects",
            "review",
            "deny_prefixes",
        }:
            raise ValueError("Worker identity and port are assigned by PCP")
        if (w["mode"] == "panel") != (s["host"] == plan["panel"]):
            raise ValueError("The dashboard needs the registered panel hostname")
        if "owner_only" in w and (w["mode"] != "wordpress" or type(w["owner_only"]) is not bool):
            raise ValueError("Invalid owner-only profile")
        if w["mode"] in ("php", "wordpress", "front_controller") and not s.get("preview"):
            raise ValueError("Missing PHP pool")
        if (
            "preview" in s
            and s["preview"] != json.loads((REGISTRY / s["host"] / "spec.json").read_text())["user"]
        ):
            raise ValueError("PHP identity mismatch")
        if w["mode"] == "redirect" and not w["destination"].startswith("https://"):
            raise ValueError("Expected a fixed HTTPS destination")
    return groups


def service(s, local=False):
    """Bind only the selected release tree and socket inside an empty root."""
    cfg = dict(s["worker"])
    slot = str(s["slot"]) if not local else "local"
    host = s["host"]
    cfg["port"] = 8740 if local else 19600 + s["slot"]
    cfg["hosts"] = ["localhost", "127.0.0.1"] if local else [host, *s.get("aliases", [])]
    cfg["local"] = local
    mounts = []
    mode = cfg["mode"]
    limit = 1024 * 1024
    pool = None
    if mode == "panel":
        cfg["root"] = "/opt/parallax-cp/current/public"
        mounts.append("/opt/parallax-cp")
        if local:
            cfg.pop("review", None)
        if cfg.get("review"):
            review = cfg["review"]
            if not re.fullmatch("/srv/pcp-infinity-reviews/[a-zA-Z0-9_-]+", review["root"]):
                raise ValueError("Unexpected review directory")
            mounts.append(review["root"])
        pool = "parallax-dashboard"
        limit = 5 * 1024 * 1024
    elif mode == "infinity":
        home = "/srv/pcp-infinity-sites/" + host
        mounts.append(home)
        cfg["root"] = home + "/current"
        if Path(home + "/legacy-uploads").is_dir():
            cfg["uploads"] = home + "/legacy-uploads"
    elif mode in ("wordpress", "front_controller", "php"):
        home = "/srv/parallax-cp/" + host
        spec = json.loads((REGISTRY / host / "spec.json").read_text())
        pool = spec["user"]
        if spec["webroot"] not in ("public", "public_html", "httpdocs"):
            raise ValueError("Invalid document root")
        mounts.append(home)
        cfg["root"] = home + "/current/" + spec["webroot"]
        if mode == "wordpress":
            cfg["uploads"] = home + "/shared/uploads"
            cfg["preview"] = not spec.get("publicHttps", False)
            if cfg.pop("owner_only", False):
                cfg["session_script"] = home + "/current/private/check-session.php"
            if s.get("public"):
                limit = 32 * 1024 * 1024
    elif mode != "redirect":
        raise ValueError("Unknown origin type")
    unit = []
    if pool:
        socket = "/run/php/" + pool + ".sock"
        if not Path(socket).is_socket():
            raise RuntimeError("Missing PHP-FPM socket " + socket)
        cfg["socket"] = "/fpm.sock"
        mounts.append(socket + ":/fpm.sock")
        unit.extend(["[Unit]", "Wants=php8.3-fpm.service", "PartOf=php8.3-fpm.service"])
    unit.extend(["[Service]", "Environment=APERTURE_MAX_BODY_BYTES=" + str(limit)])
    unit.extend("BindReadOnlyPaths=" + m for m in mounts)
    return slot, cfg, "\n".join(unit) + "\n"


def prepare_worker(s, local=False):
    slot, cfg, text = service(s, local)
    name = f"pcp-origin@{slot}.service"
    drop = UNIT / (name + ".d")
    drop.mkdir(mode=0o755, exist_ok=True)
    root = Path("/var/lib/pcp-origins") / slot
    root.mkdir(mode=0o755, parents=True, exist_ok=True)
    root.chmod(0o755)
    path, conf = WORKERS / (slot + ".json"), drop / "origin.conf"
    content = json.dumps(cfg, sort_keys=True, indent=2) + "\n"
    changed = any(not p.exists() or p.read_text() != v for p, v in [(path, content), (conf, text)])
    if changed:
        atomic(path, content, 0o640, gateway.grp.getgrnam("www-data").gr_gid)
        atomic(conf, text, 0o644)
    return name, changed


def start(units):
    run(
        "systemctl",
        "enable",
        "--no-reload",
        *[name for name, _ in units],
        stdout=subprocess.DEVNULL,
    )
    run("systemctl", "daemon-reload")
    for name, changed in units:
        running = subprocess.call(["systemctl", "is-active", "--quiet", name]) == 0
        if changed or not running:
            run("systemctl", "restart" if running else "start", name)


def ready(s):
    for _ in range(20):
        conn = http.client.HTTPConnection("127.0.0.1", 19600 + s["slot"], timeout=2)
        try:
            conn.request("GET", gateway.PROBE, headers={"Host": s["host"]})
            if conn.getresponse().status == 204:
                print("ready", s["host"], flush=True)
                return
        except OSError:
            pass
        finally:
            conn.close()
        time.sleep(0.5)
    raise RuntimeError("Worker unavailable: " + s["host"])


def restrict(plan, groups, staging):
    rules = gateway.firewall(plan, groups, native=True, staging=staging)
    atomic(BASE / "filter.next", rules)
    run("nft", "-c", "-f", BASE / "filter.next")
    os.replace(BASE / "filter.next", BASE / "filter.nft")
    run("systemctl", "reload", "pcp-aperture-filter")


def preview_certs(sites, renew=False):
    live = BASE / PREVIEW / "live"
    group = gateway.gid(PREVIEW)
    gateway.directory(live, group)
    for s in sites:
        host = s["host"]
        source = REGISTRY / host
        if renew and subprocess.call(
            ["openssl", "x509", "-in", source / "preview.crt", "-noout", "-checkend", "604800"],
            stdout=subprocess.DEVNULL,
        ):
            sys.path.insert(0, "/opt/parallax-cp/current/host")
            import siteconfig

            siteconfig.issue_cert(host)
        run(
            "openssl",
            "verify",
            "-CAfile",
            REGISTRY.parent / "preview-ca.crt",
            "-verify_hostname",
            host,
            source / "preview.crt",
            stdout=subprocess.DEVNULL,
        )
        gateway.directory(live / host, group)
        for target, filename in [("fullchain.pem", "preview.crt"), ("privkey.pem", "preview.key")]:
            atomic(live / host / target, (source / filename).read_bytes(), 0o640, group)
    if gateway.active(PREVIEW):
        run("systemctl", "kill", "-s", "HUP", "pcp-aperture@preview.service")


def preview(plan, groups, port):
    sites = [s for s in plan["sites"] if s.get("preview")]
    folder = BASE / PREVIEW
    group = gateway.gid(PREVIEW)
    conf = {"mode": "round_robin", "max_in_flight_per_backend": 32, "backends": []}
    # One preview endpoint per account. An account may also have public names.
    for s in sites:
        target = 19200 + gateway.first(groups[s["account"]])
        conf["backends"].append(
            dict(
                name="preview-" + str(s["slot"]),
                site="site-" + str(s["slot"]),
                address="127.0.0.1:" + str(target),
                health_path=gateway.PROBE,
                application_host=s["host"],
            )
        )
    env = dict(
        APERTURE_STREAM_BIND="127.0.0.1",
        APERTURE_STREAM_PORT=str(port),
        APERTURE_ADMIN_PORT="19340",
        APERTURE_ACME_PORT="18444",
        APERTURE_HTTPS_REDIRECTS="off",
        APERTURE_CERTBOT_LIVE_DIR=str(folder / "live"),
        APERTURE_VHOST_DIR=str(folder / "vhosts"),
        APERTURE_BALANCER_CONFIG=str(folder / "pool.json"),
        APERTURE_MAX_BODY_BYTES="33554432",
        APERTURE_CONNECTION_TIMEOUT_SECS="3600",
        APERTURE_UPSTREAM_RESPONSE_TIMEOUT_SECS="110",
        APERTURE_REQUEST_IDLE_TIMEOUT_SECS="120",
        TOKIO_WORKER_THREADS="2",
    )
    content = "".join(f"{k}={v}\n" for k, v in env.items())
    changed = (
        not (folder / "gateway.env").exists() or (folder / "gateway.env").read_text() != content
    )
    atomic(folder / "gateway.env", content, 0o640, group)
    atomic(folder / "pool.json", json.dumps(conf, indent=2) + "\n", 0o640, group)
    for s in sites:
        name = s["host"]
        path = folder / "vhosts" / name
        if not path.exists():
            run(
                BIN / "aperture",
                "vhost:add",
                name,
                "--site",
                "site-" + str(s["slot"]),
                env=env,
                stdout=subprocess.DEVNULL,
            )
            gateway.directory(path, group)
            os.chown(path / "site", 0, group)
            os.chmod(path / "site", 0o640)
    preview_certs(sites)
    start([("pcp-aperture@preview.service", changed)])
    for _ in range(25):
        try:
            with urllib.request.urlopen(
                "http://127.0.0.1:19340/server-status?format=json", timeout=2
            ) as fp:
                items = json.load(fp)["backends"]
            if len(items) == len(sites) and all(r["routing"] == "available" for r in items):
                print("private HTTPS previews ready", port)
                return
        except OSError:
            pass
        time.sleep(0.5)
    raise RuntimeError("Private preview gateway unavailable")


def route(plan, groups, account):
    sites = groups[account]
    for s in sites:
        ready(s)
    path = BASE / account / "pool.json"
    previous = path.read_bytes() if path.exists() else None
    try:
        gateway.configure(plan, account, sites, groups, native=True)
        if not gateway.active(account):
            run("systemctl", "enable", "--now", f"pcp-aperture@{account}.service")
        wanted = {"127.0.0.1:" + str(19600 + s["slot"]) for s in sites}
        for _ in range(30):
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{19300 + gateway.first(sites)}/server-status?format=json",
                    timeout=2,
                ) as fp:
                    data = json.load(fp)
                if {
                    r["address"] for r in data["backends"] if r["routing"] == "available"
                } == wanted:
                    print("native", account, sorted(wanted), flush=True)
                    return
            except OSError:
                pass
            time.sleep(0.5)
        raise RuntimeError("Pool update failed: " + account)
    except BaseException:
        if previous:
            atomic(path, previous, 0o640, gateway.gid(account))
        raise


def validate_migration(plan):
    old = json.loads((BASE / "plan.json").read_text())
    stripped = dict(
        plan, sites=[{k: v for k, v in s.items() if k != "worker"} for s in plan["sites"]]
    )
    if old != stripped:
        raise ValueError("Migration must preserve the existing account and host registry")


def stage(plan, groups):
    validate_migration(plan)
    gateway.directory(SAVED)
    gateway.directory(WORKERS)
    for account in groups:
        source = BASE / account / "pool.json"
        if not (SAVED / account).exists():
            atomic(SAVED / account, source.read_bytes())
    for name in [
        "pcp-aperture@.service",
        "pcp-aperture-filter.service",
        "pcp-aperture-certificates.service",
    ]:
        if not (SAVED / name).exists():
            atomic(SAVED / name, (UNIT / name).read_bytes())
    if not (SAVED / "filter.nft").exists():
        atomic(SAVED / "filter.nft", (BASE / "filter.nft").read_bytes())
    gateway.identity(PREVIEW)
    restrict(plan, groups, True)
    atomic(UNIT / "pcp-origin@.service", (BIN / "pcp-origin@.service").read_bytes(), 0o644)
    start([prepare_worker(s) for s in plan["sites"]])
    for s in plan["sites"]:
        ready(s)
    preview(plan, groups, 18443)


def verify(plan, groups):
    for account, sites in groups.items():
        gateway.wait_for(account, sites)
        with urllib.request.urlopen(
            f"http://127.0.0.1:{19300 + gateway.first(sites)}/server-status?format=json", timeout=2
        ) as fp:
            live = json.load(fp)["backends"]
        if {r["address"] for r in live} != {"127.0.0.1:" + str(19600 + s["slot"]) for s in sites}:
            raise RuntimeError("Unmigrated account " + account)
    gateway.wait_for("edge", [s for s in plan["sites"] if s.get("public")])
    for s in plan["sites"]:
        if s.get("preview"):
            host = s["host"]
            run(
                "curl",
                "-sSf",
                "--max-time",
                "15",
                "-o",
                "/dev/null",
                "--cacert",
                REGISTRY.parent / "preview-ca.crt",
                "--resolve",
                host + ":8443:127.0.0.1",
                "https://" + host + ":8443/",
            )
    run("curl", "-sSf", "--max-time", "10", "-o", "/dev/null", "http://127.0.0.1:8740/login")


def rollback(plan, groups):
    validate_migration(plan)
    # Reinstate origin port restrictions before the old server can bind.
    for account in groups:
        if not (SAVED / account).is_file():
            raise ValueError("Missing original account pool")
    restrict(plan, groups, True)
    subprocess.run(
        [
            "systemctl",
            "disable",
            "--now",
            "pcp-origin@local.service",
            "pcp-aperture@preview.service",
        ],
        check=False,
    )
    for name in [
        "pcp-aperture@.service",
        "pcp-aperture-filter.service",
        "pcp-aperture-certificates.service",
    ]:
        atomic(UNIT / name, (SAVED / name).read_bytes(), 0o644)
    run("systemctl", "daemon-reload")
    run("systemctl", "enable", "--now", "nginx", "parallax-cp-backend-cert.timer")
    for name in groups:
        atomic(BASE / name / "pool.json", (SAVED / name).read_bytes(), 0o640, gateway.gid(name))
    for account, sites in groups.items():
        expected = {r["address"] for r in json.loads((SAVED / account).read_text())["backends"]}
        for _ in range(30):
            with urllib.request.urlopen(
                f"http://127.0.0.1:{19300 + gateway.first(sites)}/server-status?format=json",
                timeout=2,
            ) as fp:
                live = json.load(fp)["backends"]
            if {r["address"] for r in live if r["routing"] == "available"} == expected:
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("Rollback pool not ready: " + account)
    run(
        "systemctl", "disable", "--now", *[f"pcp-origin@{s['slot']}.service" for s in plan["sites"]]
    )
    atomic(BASE / "filter.nft", (SAVED / "filter.nft").read_bytes())
    run("systemctl", "reload", "pcp-aperture-filter")
    (BASE / "native.json").unlink(missing_ok=True)


def finish(plan, groups):
    validate_migration(plan)
    if (BASE / "native.json").exists():
        raise ValueError("Already activated")
    for name in groups:
        route(plan, groups, name)
    for name in [
        "pcp-aperture@.service",
        "pcp-aperture-filter.service",
        "pcp-aperture-certificates.service",
    ]:
        atomic(UNIT / name, (BIN / name).read_bytes(), 0o644)
    run("systemctl", "daemon-reload")
    deps = run(
        "systemctl",
        "list-dependencies",
        "--reverse",
        "--plain",
        "nginx.service",
        capture_output=True,
        text=True,
    ).stdout
    if "pcp-aperture@" in deps:
        raise RuntimeError("Gateway still depends on nginx")
    try:
        run("systemctl", "disable", "--now", "parallax-cp-backend-cert.timer", "nginx")
        preview(plan, groups, 8443)
        panel = next(s for s in plan["sites"] if s["host"] == plan["panel"])
        start([prepare_worker(panel, True)])
        restrict(plan, groups, False)
        time.sleep(1)
        verify(plan, groups)
        atomic(BASE / "native.json", json.dumps(plan, indent=2) + "\n")
    except BaseException:
        rollback(plan, groups)
        raise


def register(plan, name):
    """Only enroll a new private preview. Never infer public exposure."""
    if not name or not re.fullmatch(r"(?:[a-z0-9][a-z0-9-]*[.])+[a-z]{2,}", name):
        raise ValueError("Invalid preview hostname")
    user = "pcp" + hashlib.sha256(name.encode()).hexdigest()[:12]
    spec = json.loads((REGISTRY / name / "spec.json").read_text())
    if spec["user"] != user or spec["domain"] != name or not (REGISTRY / name / "ready").is_file():
        raise ValueError("Invalid preview registry")
    for s in plan["sites"]:
        if s["host"] == name:
            if s.get("preview") != user:
                raise ValueError("Cannot replace an existing host")
            return s, False
    if spec.get("publicHttps"):
        raise ValueError("A public site requires an explicit profile")
    accounts = {s["account"] for s in plan["sites"]}
    slots = {s["slot"] for s in plan["sites"]}
    for slot in range(1, 33):
        account = "s" + str(slot)
        if slot not in slots and account not in accounts:
            site = dict(
                slot=slot,
                account=account,
                host=name,
                preview=user,
                worker=dict(mode="wordpress" if "wordpressPrefix" in spec else "php"),
            )
            plan["sites"].append(site)
            return site, True
    raise ValueError("No free account slot")


def sync(plan, name):
    if not (BASE / "native.json").is_file():
        raise ValueError("Missing active native plan")
    s, new = register(plan, name)
    groups = checked(plan)
    if new:
        gateway.identity(s["account"])
        restrict(plan, groups, False)
        # Reserve the private slot before starting any processes so a failed
        # activation cannot be reassigned to a different tenant on retry.
        atomic(BASE / "native.json", json.dumps(plan, indent=2) + "\n")
    worker, changed = prepare_worker(s)
    if changed or subprocess.call(["systemctl", "is-active", "--quiet", worker]):
        start([(worker, changed)])
    ready(s)
    route(plan, groups, s["account"])
    preview(plan, groups, 8443)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action", choices=["stage", "route", "finish", "check", "rollback", "renew", "sync"]
    )
    parser.add_argument("name", nargs="?")
    args = parser.parse_args()
    path = BASE / "native.json"
    os.umask(0o077)
    with (BASE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        plan = json.loads((path if path.exists() else BASE / "candidate.json").read_text())
        groups = checked(plan)
        if args.action == "stage":
            if path.exists():
                raise ValueError("Already activated")
            stage(plan, groups)
        elif args.action == "route":
            route(plan, groups, args.name)
        elif args.action == "finish":
            finish(plan, groups)
        elif args.action == "check":
            verify(plan, groups)
        elif args.action == "renew":
            gateway.renew(plan)
            preview_certs([s for s in plan["sites"] if s.get("preview")], renew=True)
        elif args.action == "rollback":
            rollback(plan, groups)
        else:
            sync(plan, args.name)


if __name__ == "__main__":
    main()
