"""Publish a prepared PHP preview on the pilot's guest edge. Caller holds operations.lock."""

from contextlib import contextmanager
import fcntl
import hashlib
from http.client import HTTPConnection, HTTPException
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

from approved_actions import trusted
import deployments
import siteconfig as host


BIN = Path("/opt/pcp-aperture")
POOLS = Path(f"/etc/php/{host.PHP}/fpm/pool.d")


def _native():
    """Use the guest's matching gateway helpers without importing host/native.py."""
    for name in ("native.py", "install.py", "aperture"):
        trusted(BIN / name)
    source = importlib.util.spec_from_file_location("pcp_native_gateway", BIN / "native.py")
    module = importlib.util.module_from_spec(source)
    paths = sys.path.copy()
    try:
        source.loader.exec_module(module)
    finally:
        sys.path[:] = paths
    if (Path(module.gateway.__file__) != BIN / "install.py" or module.BIN != BIN
            or module.BASE / "native.json" != host.APERTURE_PLAN or module.REGISTRY != host.REGISTRY):
        raise ValueError("Unexpected account gateway installation.")
    return module


def _request(domain, release, launch_id):
    host.check_domain(domain)
    if not isinstance(release, str) or not host.COMMIT.fullmatch(release):
        raise ValueError("An exact release is required.")
    if not isinstance(launch_id, str) or len(launch_id) != 36 or str(uuid.UUID(launch_id)) != launch_id:
        raise ValueError("An exact launch ID is required.")
    return {"domain": domain, "release": release, "launch_id": launch_id}


def _path(job):
    return host.REGISTRY / job["domain"] / "launch-route.json"


def _record(job, *, optional=False):
    path = _path(job)
    if not os.path.lexists(path):
        return None
    trusted(path)
    if path.stat().st_mode & 0o077:
        raise ValueError("The launch record must be private.")
    record = host.read(path)
    if (not isinstance(record, dict) or record.get("domain") != job["domain"]
            or record.get("status") not in ("preparing", "routing", "staged", "finished", "reverted")):
        raise ValueError("Invalid launch record.")
    if record["status"] == "reverted" or (optional and record.get("launch_id") != job["launch_id"]):
        return None
    if any(record.get(k) != v for k, v in job.items()):
        raise ValueError("Another launch owns this route.")
    return record


def _save(record, status):
    record["status"] = status
    host.atomic(_path(record), json.dumps(record) + "\n")


def _spec(domain):
    store = host.REGISTRY / domain
    trusted(store / "ready")
    trusted(store / "spec.json")
    spec = host.spec_for(domain)
    if (set(spec) - {"domain", "user", "webroot", "publicHttps"}
            or spec.get("domain") != domain or spec.get("user") != host.account(domain)
            or spec.get("webroot") not in host.WEBROOTS
            or type(spec.get("publicHttps", False)) is not bool):
        raise ValueError("Only prepared PHP previews can be launched.")
    return spec


def _check_pool(domain, *specs):
    path = POOLS / (host.account(domain) + ".conf")
    trusted(path)
    if path.read_text() not in [host.php_pool(domain, spec) for spec in specs]:
        raise ValueError("The PHP pool has custom settings or changed during launch.")


def _check_release(job):
    domain, release = job["domain"], job["release"]
    if host.active_release(domain) != release:
        raise ValueError("The selected release is no longer active.")
    if (host.REGISTRY / domain / "migration.json").exists():
        raise ValueError("Migrated sites require a separate cutover.")
    root = host.HOMES / domain / "releases" / release / _spec(domain)["webroot"]
    trusted(root, directory=True)
    if (root / "wp-settings.php").exists() or (root / "wp-config.php").exists():
        raise ValueError("WordPress requires a separate cutover.")


def _healthy(job):
    _check_release(job)
    if not deployments.probe(job["domain"], "/", job["release"])["ok"]:
        raise ValueError("The HTTPS preview must return 2xx at / before launch.")
    _check_release(job)


@contextmanager
def _locked(native, domain):
    lock = native.BASE / "lock"
    trusted(lock)
    with lock.open("rb") as fp:
        fcntl.flock(fp, fcntl.LOCK_EX)
        trusted(host.APERTURE_PLAN)
        plan = host.read(host.APERTURE_PLAN)
        try:
            groups = native.checked(plan)
        except (KeyError, TypeError, AttributeError) as error:
            raise ValueError("Invalid native account registry.") from error
        site = next((s for s in plan["sites"] if s["host"] == domain), None)
        if (not site or site.get("worker") != {"mode": "php"}
                or set(site) - {"host", "slot", "account", "preview", "worker", "aliases", "public"}
                or site.get("aliases", []) != [] or type(site.get("public", False)) is not bool
                or site.get("preview") != host.account(domain)
                or site["account"] != "s" + str(site["slot"]) or len(groups[site["account"]]) != 1):
            raise ValueError("A dedicated, unmodified PHP preview slot is required.")
        yield plan, site


def _identity(plan):
    return {key: plan[key] for key in ("guest", "proxy", "panel")}


def _owned(record, plan, site):
    if (_identity(plan) != record["gateway"]
            or (record["status"] == "preparing" and site.get("public"))
            or site not in (record["site"], dict(record["site"], public=True))):
        raise ValueError("The guest route changed during launch.")


def _backend(site):
    slot = str(site["slot"])
    return {"name": "route-" + slot, "site": "site-" + slot, "application_host": site["host"],
            "address": "127.0.0.1:" + str(19200 + site["slot"]), "health_path": "/_pcp_aperture_ready"}


def _edge(gateway, site, *, empty=False):
    """Check for pre-existing, conflicting, or unrelated entries before touching the edge."""
    edge = gateway.BASE / gateway.EDGE
    trusted(edge / "pool.json")
    pool = host.read(edge / "pool.json")
    wanted = _backend(site)
    matches = [b for b in pool["backends"]
               if any(b.get(k) == wanted[k] for k in ("name", "site", "application_host", "address"))]
    if matches and (empty or matches != [wanted]):
        raise ValueError("An existing edge backend conflicts with this launch.")
    binding = edge / "vhosts" / site["host"]
    leaf = edge / "live" / site["host"]
    for folder, names in ((binding, {"site"}), (leaf, {"privkey.pem", "fullchain.pem"})):
        trusted(folder.parent, directory=True)
        if os.path.lexists(folder):
            trusted(folder, directory=True)
            if empty or any(p.name not in names for p in folder.iterdir()):
                raise ValueError("An existing edge registration conflicts with this launch.")
            for path in folder.iterdir():
                trusted(path)
    if (binding / "site").exists() and (binding / "site").read_text() != wanted["site"]:
        raise ValueError("The edge binding changed during launch.")
    for other in binding.parent.iterdir():
        if other != binding and (other / "site").is_file():
            trusted(other / "site")
            if (other / "site").read_text() == wanted["site"]:
                raise ValueError("Another hostname already uses this edge slot.")
    return pool, binding, leaf


def _artifacts(binding, leaf):
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in (binding / "site", leaf / "fullchain.pem", leaf / "privkey.pem") if path.exists()}


def _admin(path):
    connection = HTTPConnection("127.0.0.1", 19300, timeout=2)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError("Aperture status unavailable.")
        return json.load(response)
    finally:
        connection.close()


def _verify(gateway, site, public, *, initial=False):
    """Wait for both asynchronous reloads, including removal of a reverted binding."""
    pool, binding, leaf = _edge(gateway, site, empty=initial)
    wanted = _backend(site)
    if ((wanted in pool["backends"]) != public
            or (binding / "site").exists() != public
            or (leaf / "fullchain.pem").exists() != public or (leaf / "privkey.pem").exists() != public):
        raise ValueError("Incomplete edge registration.")
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        try:
            status = _admin("/server-status?format=json")
            certs = _admin("/certificates")
            current = [b for b in status["backends"] if b["name"] == wanted["name"]]
            routed = (len(current) == 1 and current[0]["address"] == wanted["address"]
                      and current[0]["routing"] == "available") if public else not current
            names = certs["loaded_hostnames"]
            if (routed and not status.get("routing_reload_error") and certs["last_reload_ok"]
                    and names.get(site["host"]) == (site["host"] if public else None)):
                return _artifacts(binding, leaf)
        except (KeyError, TypeError, AttributeError) as error:
            raise ValueError("The guest edge cannot confirm route and certificate status.") from error
        except (OSError, HTTPException):
            pass
        if initial:
            raise ValueError("Check the existing guest routes and certificates before launching.")
        time.sleep(0.25)
    raise ValueError("Aperture did not confirm the route and certificate.")


def _pool(gateway, pool):
    gateway.atomic(gateway.BASE / gateway.EDGE / "pool.json", json.dumps(pool, indent=2) + "\n",
                   0o640, gateway.gid(gateway.EDGE))


def _promote(native, record):
    domain = record["domain"]
    gateway = native.gateway
    with _locked(native, domain) as (plan, site):
        _owned(record, plan, site)
        _check_release(record)
        if _spec(domain) != dict(record["spec"], publicHttps=True):
            raise ValueError("The site settings changed during launch.")
        _check_pool(domain, _spec(domain))
        pool, binding, _ = _edge(gateway, site, empty=not site.get("public"))
        if not site.get("public"):
            _save(record, "routing")
            site["public"] = True
            native.checked(plan)
            native.atomic(host.APERTURE_PLAN, json.dumps(plan, indent=2) + "\n")
        target = _backend(site)
        if target not in pool["backends"]:
            pool["backends"].append(target)
            _pool(gateway, pool)
        if not binding.exists():
            gateway.run(BIN / "aperture", "vhost:add", domain, "--site", target["site"],
                        env={"APERTURE_VHOST_DIR": str(binding.parent),
                             "APERTURE_BALANCER_CONFIG": str(binding.parent.parent / "pool.json")},
                        stdout=subprocess.DEVNULL)
        group = gateway.gid(gateway.EDGE)
        gateway.directory(binding, group)
        os.chown(binding / "site", 0, group)
        os.chmod(binding / "site", 0o640)
        gateway.renew(dict(plan, sites=[site]))
        record["files"] = _verify(gateway, site, True)
        _check_release(record)
        host.publish(domain)
        _save(record, "staged")


def _verify_staged(native, record, *, complete=False):
    _healthy(record)
    with _locked(native, record["domain"]) as (plan, site):
        _owned(record, plan, site)
        if not site.get("public") or _spec(record["domain"]) != dict(record["spec"], publicHttps=True):
            raise ValueError("The staged route changed.")
        _check_pool(record["domain"], _spec(record["domain"]))
        if _verify(native.gateway, site, True) != record["files"]:
            raise ValueError("The staged edge files changed.")
        _check_release(record)
        if complete:
            _save(record, "finished")


def _prepare(native, job, record, *, reserve):
    domain = job["domain"]
    _check_release(job)
    with _locked(native, domain) as (plan, site):
        spec = _spec(domain)
        if not record:
            if site.get("public") or spec.get("publicHttps"):
                raise ValueError("This site is already public.")
            _check_pool(domain, spec)
            _verify(native.gateway, site, False, initial=True)
        else:
            _owned(record, plan, site)
            if spec not in (record["spec"], dict(record["spec"], publicHttps=True)):
                raise ValueError("The site settings changed during launch.")
            _check_pool(domain, record["spec"], dict(record["spec"], publicHttps=True))
        _healthy(job)
        if reserve and not record:
            record = dict(job, spec=spec, site=site.copy(), gateway=_identity(plan))
            _save(record, "preparing")
        return record


def preflight(domain, release, launch_id):
    """Check the private candidate before issuance. Recheck from scratch at stage time."""
    job = _request(domain, release, launch_id)
    if _record(job):
        raise ValueError("This site already has a launch in progress or a public route.")
    _prepare(_native(), job, None, reserve=False)
    return dict(job, status="ready")


def stage(domain, release, launch_id):
    job = _request(domain, release, launch_id)
    record = _record(job)
    native = _native()
    if record and record["status"] in ("staged", "finished"):
        _verify_staged(native, record)
        return dict(job, status=record["status"])
    record = _prepare(native, job, record, reserve=True)
    try:
        public = dict(record["spec"], publicHttps=True)
        # configure_web may invoke native.py sync, which takes the same gateway lock.
        host.atomic(host.REGISTRY / domain / "spec.json", json.dumps(public))
        host.configure_web(domain, public)
        _healthy(job)
        _promote(native, record)
    except Exception:
        revert(domain, release, launch_id)
        raise
    return dict(job, status="staged")


def finish(domain, release, launch_id):
    job = _request(domain, release, launch_id)
    record = _record(job)
    if not record or record["status"] not in ("staged", "finished"):
        raise ValueError("This launch has no staged route.")
    if record["status"] == "staged":
        _verify_staged(_native(), record, complete=True)
    return dict(job, status="finished")


def revert(domain, release, launch_id):
    job = _request(domain, release, launch_id)
    record = _record(job, optional=True)
    if not record:
        return dict(job, status="reverted")
    if record["status"] == "finished":
        raise ValueError("A completed launch cannot be reverted.")
    native = _native()
    gateway = native.gateway
    reload_error = None
    with _locked(native, domain) as (plan, site):
        _owned(record, plan, site)
        if record["status"] != "preparing":
            if site.get("public"):
                pool, binding, leaf = _edge(gateway, site)
                if record["status"] == "staged":
                    remaining = _artifacts(binding, leaf)
                    if any(record["files"].get(k) != value for k, value in remaining.items()):
                        raise ValueError("The staged edge files changed.")
                for path in (binding / "site", leaf / "privkey.pem", leaf / "fullchain.pem"):
                    path.unlink(missing_ok=True)
                for folder in (binding, leaf):
                    if folder.exists():
                        folder.rmdir()
                if _backend(site) in pool["backends"]:
                    pool["backends"].remove(_backend(site))
                    _pool(gateway, pool)
                site.clear()
                site.update(record["site"])
                native.checked(plan)
                native.atomic(host.APERTURE_PLAN, json.dumps(plan, indent=2) + "\n")
            try:
                gateway.run("systemctl", "kill", "-s", "HUP", "pcp-aperture@edge.service")
                _verify(gateway, site, False)
            except (OSError, subprocess.CalledProcessError, ValueError) as exc:
                # Restore the private PHP settings even when the gateway is down.
                reload_error = exc
    original = record["spec"]
    if _spec(domain) not in (original, dict(original, publicHttps=True)):
        raise ValueError("The site settings changed during launch.")
    _check_pool(domain, original, dict(original, publicHttps=True))
    host.atomic(host.REGISTRY / domain / "spec.json", json.dumps(original))
    host.configure_web(domain, original)
    host.publish(domain)
    if reload_error:
        raise ValueError("Could not confirm edge rollback. Retry this launch rollback.") from reload_error
    _save(record, "reverted")
    return dict(job, status="reverted")
