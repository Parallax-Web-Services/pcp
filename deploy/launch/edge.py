"""Serve HTTP-01 and publish one authorized site on the public Apache proxy."""

import fcntl
import fnmatch
from contextlib import closing
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import ssl
import stat
import subprocess
import tempfile
import time
import uuid

import dns_verify


BASE = Path("/var/lib/parallax-cp-edge")
APACHE = Path("/etc/apache2")
LE = Path("/etc/letsencrypt")
CTL = "/usr/sbin/apache2ctl"
SYSTEMCTL = "/usr/bin/systemctl"
CERTBOT = "/usr/bin/certbot"
RELOAD = f"{CTL} configtest && {SYSTEMCTL} reload apache2"


class FinishUnconfirmed(Exception):
    """An acknowledgement may have been lost after the guest committed."""


class RecoveryPending(FinishUnconfirmed):
    """Keep the worker lease until an interrupted public route can be rechecked."""


def run(*args, timeout=30):
    try:
        result = subprocess.run(
            args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            check=True, timeout=timeout, encoding="utf8",
            env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C", "HOME": "/root"},
        )
        return result.stdout
    except (OSError, UnicodeError, subprocess.SubprocessError):
        raise ValueError(f"{Path(args[0]).name} failed. Check the public proxy logs.") from None


def trusted(path, directory=False):
    for item in (path, *path.parents):
        expected = stat.S_ISDIR if directory or item != path else stat.S_ISREG
        info = item.lstat()
        if info.st_uid or info.st_mode & 0o022 or not expected(info.st_mode):
            raise ValueError("Use protected, root-owned files and real directories on the proxy.")


def mkdir(path, mode=0o755):
    if not os.path.lexists(path):
        path.mkdir(mode=mode)
        path.chmod(mode)
    trusted(path, True)
    if mode == 0o700 and path.stat().st_mode & 0o077:
        raise ValueError("Keep the proxy launch records private.")


def atomic(path, data, mode=0o600):
    file = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(file.name)
    try:
        with file:
            file.write(data.encode())
            file.flush()
            os.fchmod(file.fileno(), mode)
            os.fsync(file.fileno())
        os.replace(temp, path)
        directory = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        temp.unlink(missing_ok=True)


def validate(config, job):
    try:
        domain, aliases = job["domain"], job["aliases"]
        if not isinstance(aliases, list) or len(aliases) > 9:
            raise ValueError
        names = [domain, *aliases]
        if (not all(dns_verify._name(n) for n in [config["panel"], *names])
                or len(set(names)) != len(names) or config["panel"] in names
                or not isinstance(job["id"], str) or str(uuid.UUID(job["id"])) != job["id"]
                or not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", job["release"])):
            raise ValueError
        guest = ipaddress.IPv4Address(config["guest"])
        if str(guest) != config["guest"] or not any(guest in ipaddress.ip_network(net)
                for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
            raise ValueError
        ca = config["ca"]
        if not re.fullmatch(r"/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", ca) or ".." in Path(ca).parts:
            raise ValueError
        if not isinstance(config["addresses"], list) or not isinstance(job["resolved"], dict):
            raise ValueError
        addresses = {str(dns_verify._ip(a)) for a in config["addresses"]}
        if set(job["resolved"]) != set(names):
            raise ValueError
        for values in job["resolved"].values():
            if not isinstance(values, list) or not values or not set(values) <= addresses:
                raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError("Invalid public site, release, route or verified addresses.") from None
    return names


def overlap(pattern, names):
    pattern = pattern.lower().rstrip(".")
    return any(fnmatch.fnmatchcase(n, pattern) for n in names)


def check_vhosts(path, names):
    # The active Apache map also contains aliases declared through includes and macros.
    own = False
    for line in run(CTL, "-S").splitlines():
        match = re.search(r"\s(\S+) \((/[^()]+):\d+\)\s*$", line)
        if match:
            own = match[2] == str(path)
            name = match[1]
        else:
            match = re.match(r"\s*(?:wild )?alias\s+(\S+)", line)
            if not match:
                continue
            name = match[1]
        if not own and overlap(name, names):
            raise ValueError("A public hostname already belongs to another Apache virtual host.")
    for folder in ("sites-available", "sites-enabled"):
        for conf in (APACHE / folder).glob("*.conf"):
            if conf == path:
                continue
            for line in conf.read_text().splitlines():
                if re.match(r"\s*Server(?:Name|Alias)\s+", line, re.I):
                    for value in shlex.split(line, comments=True)[1:]:
                        if overlap(value.split("://")[-1].split(":")[0], names):
                            raise ValueError("A public hostname is reserved by another Apache configuration.")


def sans(cert):
    text = run("/usr/bin/openssl", "x509", "-in", str(cert), "-noout", "-ext", "subjectAltName")
    return set(re.findall(r"DNS:([^,\s]+)", text.lower(), re.I))


def has_certificate(names, webroot, phase):
    """Never expand, replace or borrow a certificate shared with another site."""
    primary = names[0]
    live = LE / "live" / primary
    renewal = LE / "renewal" / (primary + ".conf")
    found = False
    for lineage in (LE / "live").glob("*"):
        if not lineage.is_dir():
            continue
        dns = sans(lineage / "cert.pem")
        if lineage == live and phase != "reserved":
            if dns != set(names) or not renewal.is_file():
                raise ValueError("The managed certificate does not match this launch.")
            settings = renewal.read_text()
            if not re.search(r"(?m)^\s*webroot_path\s*=\s*" + re.escape(str(webroot)) + r"\s*,?\s*$", settings):
                raise ValueError("The renewal webroot does not belong to this launch.")
            found = True
        elif lineage.name in names or any(overlap(n, names) for n in dns):
            raise ValueError("An existing certificate covers one of the requested names.")
    for path in (LE / "renewal").glob("*.conf"):
        if found and path == renewal:
            continue
        if path.stem in names or any(overlap(n, names) for n in re.findall(
                r"(?m)^\s*([*.a-z0-9-]+)\s*=\s*/", path.read_text(), re.I)):
            raise ValueError("An existing certificate renewal covers a requested name.")
    for name in names:
        if not (found and name == primary) and any(
                os.path.lexists(LE / folder / name) for folder in ("live", "archive")):
            raise ValueError("An existing certificate lineage uses a requested name.")
    if not found and phase not in ("reserved", "issuing"):
        raise ValueError("Inspect the missing or incomplete certificate lineage before retrying.")
    return found


def renewal_due(primary):
    """A failed launch has no HTTP vhost for the regular renewal timer to use."""
    cert = LE / "live" / primary / "cert.pem"
    date = run("/usr/bin/openssl", "x509", "-in", str(cert), "-noout", "-enddate").strip()
    if not date.startswith("notAfter="):
        raise ValueError("Could not read the managed certificate expiry.")
    return ssl.cert_time_to_seconds(date.removeprefix("notAfter=")) <= time.time() + 300


def http_conf(names, webroot, published):
    fallback = f"https://{names[0]}%{{REQUEST_URI}} [R=308,L,NE]" if published else "- [R=404,L]"
    return f"""# PCP managed launch
<VirtualHost *:80>
    ServerName {names[0]}
    {"ServerAlias " + " ".join(names[1:]) if len(names) > 1 else ""}
    DocumentRoot {webroot}
    <Directory {webroot}>
        Options None
        AllowOverride None
        Require all granted
    </Directory>
    RewriteEngine On
    RewriteCond %{{REQUEST_URI}} !^/\\.well-known/acme-challenge/[A-Za-z0-9_-]+$
    RewriteRule ^ {fallback}
</VirtualHost>
"""


def public_conf(config, names, webroot):
    primary = names[0]
    cert = LE / "live" / primary
    tls = f"""SSLEngine on
    SSLCertificateFile {cert}/fullchain.pem
    SSLCertificateKeyFile {cert}/privkey.pem
    SSLProtocol all -SSLv3 -TLSv1 -TLSv1.1"""
    backend = f"https://{config['guest']}:8746/"
    rendered = http_conf(names, webroot, True) + f"""<VirtualHost *:443>
    ServerName {primary}
    {tls}
    SSLProxyEngine on
    SSLProxyVerify require
    SSLProxyCheckPeerName on
    SSLProxyCheckPeerExpire on
    SSLProxyCACertificateFile {config['ca']}
    ProxyRequests Off
    ProxyPreserveHost On
    ProxyAddHeaders Off
    RequestHeader unset Forwarded
    RequestHeader unset X-Forwarded-Host
    RequestHeader unset X-Forwarded-Port
    RequestHeader set X-Forwarded-For "expr=%{{REMOTE_ADDR}}"
    RequestHeader set X-Forwarded-Proto "https"
    ProxyPass / {backend} connectiontimeout=5 timeout=105 disablereuse=On
    ProxyPassReverse / {backend}
</VirtualHost>
"""
    if len(names) > 1:
        rendered += f"""<VirtualHost *:443>
    ServerName {names[1]}
    {"ServerAlias " + " ".join(names[2:]) if len(names) > 2 else ""}
    {tls}
    RewriteEngine On
    RewriteRule ^ https://{primary}%{{REQUEST_URI}} [R=308,L,NE]
</VirtualHost>
"""
    return rendered


def probe(host, ip, port, path="/", *, expected=None, redirect=None, ca=None, client=None, certificate=None):
    """Connect only to a pinned address with the exact Host and TLS server name."""
    for attempt in range(3):
        try:
            with closing(http.client.HTTPConnection(ip, port, timeout=5)) as conn:
                conn.connect()
                if port != 80:
                    context = ssl.create_default_context(cafile=ca)
                    conn.sock = context.wrap_socket(conn.sock, server_hostname=host)
                    if certificate and conn.sock.getpeercert(binary_form=True) != certificate:
                        raise ValueError("Unexpected certificate.")
                headers = {"Host": host}
                if client:
                    headers["X-Forwarded-For"] = client
                conn.request("GET", path, headers=headers)
                with conn.getresponse() as response:
                    if expected is not None:
                        if response.status == 200 and response.read(len(expected) + 1) == expected:
                            return
                    elif redirect is not None:
                        if response.status == 308 and response.getheader("Location") == redirect:
                            return
                    elif 200 <= response.status < 300:
                        return
        except (ValueError, OSError, http.client.HTTPException):
            pass
        if attempt != 2:
            time.sleep(0.5)
    raise ValueError(f"Could not verify {host} on port {port}. Check routing and the certificate.")


def challenge(webroot, resolved):
    folder = webroot / ".well-known" / "acme-challenge"
    mkdir(folder.parent)
    mkdir(folder)
    nonce = secrets.token_hex(24)
    token = folder / secrets.token_hex(16)
    atomic(token, nonce, 0o644)
    try:
        for name, addresses in resolved.items():
            for ip in addresses:
                probe(name, ip, 80, "/" + str(token.relative_to(webroot)), expected=nonce.encode())
    finally:
        token.unlink(missing_ok=True)


def reload_apache():
    run(CTL, "configtest")
    run(SYSTEMCTL, "reload", "apache2")


def publish(config, job, stage, finish, verify_dns):
    names = validate(config, job)
    mkdir(BASE)
    state = BASE / ".launch"
    mkdir(state, 0o700)
    with (state / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        _publish(config, job, names, state, stage, finish, verify_dns)


def _publish(config, job, names, state, stage, finish, verify_dns):
    primary, key = names[0], job["id"]
    journal = state / (key + ".json")
    target = APACHE / "sites-enabled" / f"zzz-pcp-launch-{key}.conf"
    webroot = BASE / ("launch-" + key) / "acme"
    initial = http_conf(names, webroot, False)
    final = public_conf(config, names, webroot)
    identity = {k: config[k] for k in ("panel", "guest", "ca")} | {"names": names}
    phase = "reserved"
    if os.path.lexists(journal):
        trusted(journal)
        record = json.loads(journal.read_text())
        if (record["identity"] != identity or record["phase"] not in ("issuing", "issued", "finishing", "complete")
                or record["release"] != job["release"] and (
                    record["phase"] in ("finishing", "complete") or os.path.lexists(target))):
            raise ValueError("This launch identifier belongs to a different site or active release.")
        phase = record["phase"]

    def save(value):
        atomic(journal, json.dumps({"identity": identity, "release": job["release"], "phase": value}) + "\n")

    def current():
        if os.path.lexists(target):
            trusted(target)
            return target.read_text()
        return None

    recovering = phase in ("issuing", "issued") and os.path.lexists(target)
    try:
        trusted(APACHE / "sites-enabled", True)
        trusted(Path(config["ca"]))
        original = current()
        if original is not None and (not journal.is_file() or original not in (initial, final)):
            raise ValueError("Public configuration drift detected. Inspect the proxy.")
        if phase in ("finishing", "complete") and original != final:
            raise ValueError("Verified site configuration is missing. Inspect the proxy.")
        check_vhosts(target, names)
        issued = has_certificate(names, webroot, phase)
        if phase == "complete":
            return
        run(SYSTEMCTL, "is-active", "--quiet", "certbot.timer")
        run(SYSTEMCTL, "is-enabled", "--quiet", "certbot.timer")
        if phase == "reserved" and os.path.lexists(webroot.parent):
            raise ValueError("The proxy challenge directory already exists for this launch.")
        obtain = phase != "finishing" and (not issued or renewal_due(primary))
        if obtain:
            run(CERTBOT, "show_account", "--non-interactive")
        if recovering:
            trusted(webroot, True)
            verify_dns()
            validate(config, job)
    except Exception as error:
        if recovering:
            raise RecoveryPending("Retry the proxy checks before changing this route.") from error
        if phase in ("finishing", "complete"):
            raise FinishUnconfirmed("Could not recheck the verified public site.") from error
        raise
    active = original

    def install(content):
        nonlocal active
        if current() != active:
            raise ValueError("Managed configuration changed during launch.")
        atomic(target, content, 0o644)
        active = content
        reload_apache()

    confirming = False
    try:
        if obtain:
            save("issued" if issued else "issuing")
        mkdir(webroot.parent)
        mkdir(webroot)
        if obtain:
            install(initial)
            challenge(webroot, job["resolved"])
            verify_dns()
            validate(config, job)
            if has_certificate(names, webroot, phase) != issued:
                raise ValueError("The certificate lineage changed during setup.")
            args = [item for name in names for item in ("-d", name)]
            run(CERTBOT, "certonly", "--non-interactive", "--webroot", "--webroot-path", str(webroot),
                "--cert-name", primary, "--keep-until-expiring", "--deploy-hook", RELOAD, *args, timeout=180)
            issued = has_certificate(names, webroot, "issuing")
            if not issued or renewal_due(primary):
                raise ValueError("Could not verify the newly issued certificate.")
        if phase != "finishing":
            # A retry may have selected another approved release after an earlier rollback.
            save("issued")
        if obtain or not recovering:
            verify_dns()
            validate(config, job)
        if phase != "finishing":
            stage()
        probe(primary, config["guest"], 8746, ca=config["ca"], client=job["resolved"][primary][0])
        if active != final:
            check_vhosts(target, names)
            install(final)
        leaf = ssl.PEM_cert_to_DER_cert((LE / "live" / primary / "cert.pem").read_text())
        for name, addresses in job["resolved"].items():
            for ip in addresses:
                probe(name, ip, 80, redirect=f"https://{primary}/")
                probe(name, ip, 443, certificate=leaf,
                      redirect=None if name == primary else f"https://{primary}/")
        if current() != final:
            raise ValueError("Managed configuration changed during launch.")
        if phase != "finishing":
            save("finishing")
        confirming = True
        finish()
    except FinishUnconfirmed:
        raise
    except Exception:
        if phase == "finishing" and not confirming:
            raise FinishUnconfirmed("Recheck the public site before confirming the launch.")
        if current() != active:
            raise ValueError("Managed configuration changed during launch. Inspect the proxy.")
        if active is not None:
            target.unlink()
            reload_apache()
        if issued or phase == "finishing" or active == final:
            save("issued")
        raise
    try:
        save("complete")
    except OSError as error:
        raise FinishUnconfirmed("Retry recording the launch confirmation.") from error
