"""Root-owned, single-server site configuration for Ubuntu 24.04."""

import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import subprocess
import tempfile
from datetime import datetime, timezone

ROOT = Path("/var/lib/parallax-cp-host")
REGISTRY = ROOT / "sites"
STATUS = ROOT / "status"
BACKUPS = ROOT / "backups"
HOMES = Path("/srv/parallax-cp")
PHP = "8.3"
APERTURE_PLAN = Path("/etc/pcp-aperture/native.json")
WP_PREFIX = re.compile(r"[A-Za-z0-9_]{1,48}")
WEBROOTS = ("public", "public_html", "httpdocs")
COMMIT = re.compile(r"(?:[a-f0-9]{40}|[a-f0-9]{64})")
DOMAIN = re.compile(
    r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?"
)


def check_domain(value):
    if not isinstance(value, str) or len(value) > 253 or not DOMAIN.fullmatch(value):
        raise ValueError("Use a fully qualified, lowercase site hostname.")
    return value


def account(domain):
    return "pcp" + hashlib.sha256(check_domain(domain).encode()).hexdigest()[:12]


def run(args, *, user=None, **kwargs):
    cmd = [str(x) for x in args]
    if user:
        cmd = ["/usr/sbin/runuser", "-u", user, "--", *cmd]
    return subprocess.run(cmd, check=True, **kwargs)


def atomic(path, text, mode=0o600):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        handle.write(text)
    try:
        temp.chmod(mode)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def read(path):
    return json.loads(path.read_text())


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sql(statement):
    return run(
        [
            "mysql",
            "--protocol=socket",
            "--user=root",
            "--batch",
            "--skip-column-names",
            "-e",
            statement,
        ],
        text=True,
        stdout=subprocess.PIPE,
    ).stdout.strip()


def managed_dir(path, uid, gid, mode):
    path.mkdir(exist_ok=True, mode=mode)
    if path.is_symlink() or not path.is_dir():
        raise ValueError("Unexpected object at a managed directory.")
    os.chown(path, uid, gid)
    path.chmod(mode)


def grant_web(path, perms):
    run(["setfacl", "-m", "u:www-data:" + perms, path])


def spec_for(domain):
    path = REGISTRY / check_domain(domain) / "spec.json"
    if not path.is_file():
        raise ValueError("Prepare this site first.")
    return read(path)


def active_release(domain):
    link = HOMES / domain / "current"
    if not link.is_symlink():
        return None
    ref = Path(os.readlink(link))
    if (
        len(ref.parts) != 2
        or ref.parts[0] != "releases"
        or not COMMIT.fullmatch(ref.name)
    ):
        raise ValueError("Unexpected current release link.")
    return ref.name


def publish(domain):
    from deployments import state as deployment_state

    spec = spec_for(domain)
    registry = REGISTRY / domain
    if not (registry / "ready").is_file():
        raise ValueError("Site preparation is incomplete.")
    releases = []
    for path in (HOMES / domain / "releases").iterdir():
        if COMMIT.fullmatch(path.name) and path.is_dir():
            installed = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
            releases.append(
                {"sha": path.name, "installed": installed.isoformat(timespec="seconds")}
            )
    backups = BACKUPS / domain
    origin = registry / "restored-from"
    migration = registry / "migration.json"
    schedules = registry / "schedules.json"
    imported_jobs = registry / "restored-schedules.json"
    expiry = (
        run(
            ["openssl", "x509", "-noout", "-enddate", "-in", registry / "preview.crt"],
            text=True,
            stdout=subprocess.PIPE,
        )
        .stdout.strip()
        .partition("=")[2]
    )
    status = {
        **spec,
        "php": PHP,
        "active": active_release(domain),
        "deployment": deployment_state(domain),
        "migration": read(migration) if migration.exists() else None,
        "schedules": list(read(schedules).values()) if schedules.exists() else [],
        "restored_schedules": read(imported_jobs) if imported_jobs.exists() else [],
        "releases": sorted(releases, key=lambda r: r["installed"], reverse=True),
        "backups": sorted(
            (
                m.parent.name
                for m in backups.glob("*/manifest.json")
                if not m.parent.name.startswith(".")
            ),
            reverse=True,
        ),
        "certificate_expires": expiry,
        "restored_from": origin.read_text().strip() if origin.exists() else None,
    }
    atomic(STATUS / (domain + ".json"), json.dumps(status, indent=2) + "\n", 0o644)
    return status


def authority():
    ca = ROOT / "authority"
    if not ca.exists():
        with tempfile.TemporaryDirectory(dir=ROOT) as work:
            issued = Path(work) / "authority"
            issued.mkdir(mode=0o700)
            run(
                [
                    "openssl",
                    "req",
                    "-x509",
                    "-newkey",
                    "rsa:3072",
                    "-nodes",
                    "-sha256",
                    "-days",
                    "730",
                    "-subj",
                    "/CN=Parallax CP private preview CA",
                    "-addext",
                    "basicConstraints=critical,CA:TRUE,pathlen:0",
                    "-addext",
                    "keyUsage=critical,keyCertSign,cRLSign",
                    "-keyout",
                    issued / "ca.key",
                    "-out",
                    issued / "ca.crt",
                ],
                stderr=subprocess.DEVNULL,
            )
            issued.rename(ca)
    atomic(ROOT / "preview-ca.crt", (ca / "ca.crt").read_text(), 0o644)
    return ca


def issue_cert(domain):
    ca = authority()
    folder = REGISTRY / domain
    key = folder / "preview.key"
    if not key.exists():
        run(
            [
                "openssl",
                "genpkey",
                "-algorithm",
                "EC",
                "-pkeyopt",
                "ec_paramgen_curve:P-256",
                "-out",
                key,
            ]
        )
        key.chmod(0o600)
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        t = Path(temp)
        run(
            [
                "openssl",
                "req",
                "-new",
                "-key",
                key,
                "-subj",
                "/CN=" + domain,
                "-out",
                t / "request",
            ]
        )
        (t / "extensions").write_text(
            "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\nsubjectAltName=DNS:"
            + domain
            + "\n"
        )
        run(
            [
                "openssl",
                "x509",
                "-req",
                "-sha256",
                "-days",
                "30",
                "-set_serial",
                "0x" + secrets.token_hex(16),
                "-in",
                t / "request",
                "-CA",
                ca / "ca.crt",
                "-CAkey",
                ca / "ca.key",
                "-extfile",
                t / "extensions",
                "-out",
                t / "issued",
            ],
            stderr=subprocess.DEVNULL,
        )
        os.replace(t / "issued", folder / "preview.crt")


def prepare(domain, webroot="public", wordpress_prefix=None, public_https=False):
    domain = check_domain(domain)
    if webroot not in WEBROOTS:
        raise ValueError("Choose public, public_html or httpdocs as the document root.")
    user = account(domain)
    home, store = HOMES / domain, REGISTRY / domain
    pool = Path(f"/etc/php/{PHP}/fpm/pool.d/{user}.conf")
    vhost = Path(f"/etc/nginx/conf.d/parallax-{user}.conf")
    spec = {"domain": domain, "user": user, "webroot": webroot}
    if public_https:
        spec["publicHttps"] = True
    if wordpress_prefix is not None:
        if not isinstance(wordpress_prefix, str) or not WP_PREFIX.fullmatch(wordpress_prefix):
            raise ValueError("Invalid WordPress table prefix.")
        spec["wordpressPrefix"] = wordpress_prefix
    if not (store / "spec.json").exists():
        users = run(["getent", "passwd"], text=True, stdout=subprocess.PIPE).stdout
        groups = run(["getent", "group"], text=True, stdout=subprocess.PIPE).stdout
        if (
            any(line.startswith(user + ":") for line in (users + groups).splitlines())
            or any(p.exists() for p in (home, pool, vhost))
            or sql(
                f"SELECT User FROM mysql.user WHERE User='{user}' UNION SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME='{user}'"
            )
        ):
            raise ValueError("An existing host resource uses this site's identity.")
        store.mkdir(mode=0o700, exist_ok=True)
        atomic(store / "spec.json", json.dumps(spec))
    if spec_for(domain) != spec:
        raise ValueError("This site's recorded identity or document root differs.")
    if (store / "ready").exists():
        if wordpress_prefix is not None:
            configure_web(domain, spec)
        return publish(domain)
    try:
        identity = pwd.getpwnam(user)
    except KeyError:
        run(
            [
                "useradd",
                "--system",
                "--user-group",
                "--no-create-home",
                "--home-dir",
                home,
                "--shell",
                "/usr/sbin/nologin",
                user,
            ]
        )
        identity = pwd.getpwnam(user)
    if identity.pw_dir != str(home) or identity.pw_shell != "/usr/sbin/nologin":
        raise ValueError("The existing Unix account has unexpected settings.")
    managed_dir(home, 0, identity.pw_gid, 0o750)
    grant_web(home, "--x")
    managed_dir(home / "releases", 0, identity.pw_gid, 0o750)
    grant_web(home / "releases", "--x")
    managed_dir(home / "shared", 0, identity.pw_gid, 0o750)
    for subdir in ("uploads", "sessions", "tmp"):
        managed_dir(home / "shared" / subdir, identity.pw_uid, identity.pw_gid, 0o700)
    if wordpress_prefix is not None:
        grant_web(home / "shared", "--x")
        grant_web(home / "shared/uploads", "r-x")
        run(["setfacl", "-d", "-m", "u:www-data:r-x", home / "shared/uploads"])
    sql(
        f"CREATE DATABASE IF NOT EXISTS `{user}` CHARACTER SET utf8mb4; "
        f"CREATE USER IF NOT EXISTS '{user}'@'localhost' IDENTIFIED WITH auth_socket; "
        f"GRANT ALL PRIVILEGES ON `{user}`.* TO '{user}'@'localhost'"
    )
    if not (store / "preview.crt").exists():
        issue_cert(domain)
    configure_web(domain, spec)
    atomic(store / "ready", stamp())
    return publish(domain)


def sync_origin(domain):
    """An empty prepared site has no document root until its first activation."""
    if APERTURE_PLAN.is_file() and active_release(check_domain(domain)):
        run(["/usr/bin/python3", "-IB", "/opt/pcp-aperture/native.py", "sync", domain],
            stdout=subprocess.DEVNULL)


def web_config_target(vhost, config, origins=Path("/etc/pcp-aperture/origins")):
    """Keep an activated preview on its account gateway during PCP changes."""
    if not vhost.exists() or not vhost.read_text().startswith("# Managed PCP Aperture preview\n"):
        return vhost, config
    origin = origins / vhost.name
    prefix = "server {\n    listen 127.0.0.1:8443 ssl;\n"
    if not origin.is_file() or not config.startswith(prefix) or not config.endswith("}\n"):
        raise ValueError("Cannot safely update the Aperture preview origin.")
    return origin, config[len(prefix):-2]


def php_pool(domain, spec):
    user = spec["user"]
    home = HOMES / domain
    public_https = spec.get("publicHttps", False)
    sock = f"/run/php/{user}.sock"
    private_php = ""
    upload_tmp = home / "shared/tmp"
    if "wordpressPrefix" in spec:
        upload_tmp = home / "shared/php-uploads"
        if not public_https:
            private_php = "php_admin_value[auto_prepend_file] = /opt/parallax-cp/current/host/wordpress-preview.php\n"
    return f"""[{user}]
user = {user}
group = {user}
listen = {sock}
listen.owner = www-data
listen.group = www-data
listen.mode = 0660
pm = ondemand
pm.max_children = 4
pm.process_idle_timeout = 15s
clear_env = yes
security.limit_extensions = .php
env[PCP_DB_NAME] = {user}
env[PCP_DB_USER] = {user}
env[PCP_DB_SOCKET] = /run/mysqld/mysqld.sock
env[PCP_UPLOADS] = {home}/shared/uploads
env[PCP_SITE_URL] = https://{domain}{'' if public_https else ':8443'}
env[PCP_PRIVATE_PREVIEW] = {'0' if public_https else '1'}
php_admin_value[session.save_path] = {home}/shared/sessions
php_admin_value[upload_tmp_dir] = {upload_tmp}
{private_php}php_admin_flag[display_errors] = off
"""


def configure_web(domain, spec):
    user, webroot = spec["user"], spec["webroot"]
    home, store = HOMES / domain, REGISTRY / domain
    public_https = spec.get("publicHttps", False)
    pool = Path(f"/etc/php/{PHP}/fpm/pool.d/{user}.conf")
    vhost = Path(f"/etc/nginx/conf.d/parallax-{user}.conf")
    media_locations = ""
    if "wordpressPrefix" in spec:
        # PHP can rename an upload into the media directory without inheriting its ACL.
        # Keep the temporary directory private, and let WordPress's final chmod enable reader access.
        upload_tmp = home / "shared/php-uploads"
        identity = pwd.getpwnam(user)
        managed_dir(upload_tmp, identity.pw_uid, identity.pw_gid, 0o700)
        run(["setfacl", "-d", "-m", "u:www-data:r--", upload_tmp])
        if not public_https:
            media_locations = """
    add_header Content-Security-Policy "default-src 'self' data: blob:; script-src 'self' 'unsafe-inline' 'unsafe-eval' blob:; style-src 'self' 'unsafe-inline'; connect-src 'self'; form-action 'self'; base-uri 'self'" always;
    add_header X-DNS-Prefetch-Control off always;
    add_header Referrer-Policy no-referrer always;
"""
        media_locations += f"""
    if ($uri ~* "(^|/)(error_log([.][0-9]+([.]gz)?)?|wp-config[.]php([.~][^/]*)?)(/|$)|[.](log|sql)([.]gz)?$") {{ return 404; }}
    location ^~ /wp-content/uploads/ {{
        alias {home}/shared/uploads/;
        disable_symlinks on;
        autoindex off;
        if ($uri ~* "(^|/)[.]|[.](php[0-9]*|phtml|phar)([./]|$)") {{ return 404; }}
        add_header X-Content-Type-Options nosniff always;
    }}
"""
    sock = f"/run/php/{user}.sock"
    php_config = php_pool(domain, spec)
    nginx_config = f"""server {{
    listen 127.0.0.1:8443 ssl;
    server_name {domain};
    ssl_certificate {store}/preview.crt;
    ssl_certificate_key {store}/preview.key;
    root {home}/current/{webroot};
    index index.php index.html;
    include /etc/parallax-cp/sites/{domain}/nginx.d/*.conf;
{media_locations}
    location ~ /\\. {{ deny all; }}
    location / {{ try_files $uri $uri/ /index.php?$query_string; }}
    location ~ \\.php$ {{
        try_files $uri =404;
        include fastcgi_params;
        fastcgi_param SCRIPT_FILENAME $realpath_root$fastcgi_script_name;
        fastcgi_param HTTPS on;
        fastcgi_pass unix:{sock};
    }}
}}
"""
    native = APERTURE_PLAN.is_file()
    configs = [(pool, php_config)]
    services = [f"php{PHP}-fpm"]
    if not native:
        configs.append(web_config_target(vhost, nginx_config))
        services.append("nginx")
    changes = []
    for path, desired in configs:
        previous = path.read_text() if path.exists() else None
        if previous != desired:
            changes.append((path, desired, previous))
    if not changes:
        return
    try:
        for path, desired, _ in changes:
            atomic(path, desired, 0o644)
        run([f"php-fpm{PHP}", "-t"])
        if not native:
            run(["nginx", "-t"])
        run(["systemctl", "reload", *services])
        if native:
            sync_origin(domain)
    except Exception:
        for path, _, previous in changes:
            if previous is None:
                path.unlink(missing_ok=True)
            else:
                atomic(path, previous, 0o644)
        subprocess.run(["systemctl", "reload", *services], check=False)
        raise
