"""Build a restorable site package from a cPanel account backup or a live SSH account."""

import contextlib
import fcntl
import gzip
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import time

from panel import package
from siteconfig import ROOT, REGISTRY, active_release, check_domain, configure_web, publish, spec_for


DATABASE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_$-]{0,63}")
SSH_HOST = re.compile(r"(?:[A-Za-z0-9_][A-Za-z0-9_.-]*@)?[A-Za-z0-9][A-Za-z0-9_.-]*")
MAX_MEMBERS = 1_000_000
MAX_BYTES = 100 * 1024**3


def relative_path(value):
    path = PurePosixPath(value)
    if not path.parts or path.is_absolute() or ".." in path.parts or "\\" in value or any(ord(c) < 32 for c in value):
        raise ValueError("Choose a document root relative to the cPanel account home.")
    return path


def ssh_command(host, config=None, *, password=False):
    if not SSH_HOST.fullmatch(host):
        raise ValueError("Use an SSH host alias or account@hostname.")
    options = ["-F", str(config)] if config else []
    return ["ssh", *options, "-T", "-o", "BatchMode=no" if password else "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "ForwardAgent=no", "-o", "ClearAllForwardings=yes", "--", host]


@contextlib.contextmanager
def ssh_stream(host, arguments, config=None, *, password_file=None, input_file=None):
    command = [*ssh_command(host, config, password=bool(password_file)), arguments]
    env = None
    if password_file:
        env = dict(os.environ, SSH_ASKPASS_REQUIRE="force", DISPLAY="pcp",
                   SSH_ASKPASS=str(Path(__file__).resolve().parents[1] / "ops/transfer-askpass"),
                   PCP_TRANSFER_PASSWORD=str(password_file))
    with subprocess.Popen(command, stdin=input_file if input_file is not None else subprocess.DEVNULL, stdout=subprocess.PIPE, env=env) as child:
        try:
            yield child.stdout
            # tar may finish before its transport has flushed the last padded block.
            while child.stdout.read(65536):
                pass
            if child.wait() != 0:
                raise ValueError("The source transfer failed. Check SSH access and the source command's diagnostics.")
        finally:
            child.stdout.close()
            if child.poll() is None:
                child.terminate()


def source_tar_command(root, account=None, exclude=()):
    root = relative_path(str(root))
    excludes = ["--no-wildcards", *["--exclude=./" + str(relative_path(x)) for x in exclude]] if exclude else []
    if not account:
        return shlex.join(["tar", "-C", str(root), *excludes, "-cf", "-", "."])
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", account):
        raise ValueError("Invalid cPanel account.")
    capture = ('cd -P "$HOME" && base=$PWD && cd -P ' + shlex.quote("./" + str(root)) +
               ' && case "$PWD/" in "$base"/*) exec ' + shlex.join(["tar", *excludes, "-cf", "-", "."]) + ' ;; *) exit 1 ;; esac')
    return "test -f /var/cpanel/users/" + account + " && " + shlex.join(["sudo","-n","-H","-u",account,"--","sh","-c",capture])


def database_command(db, account=None, defaults=None, full_schema=False):
    if not DATABASE.fullmatch(db):
        raise ValueError("Invalid source database name.")
    options = ["--defaults-extra-file=" + defaults] if defaults else []
    if full_schema:
        options += ["--routines", "--events", "--triggers"]
    options += ["--single-transaction","--quick","--skip-lock-tables","--no-tablespaces",
                "--loose-set-gtid-purged=OFF","--hex-blob","--skip-dump-date","--",db]
    command = "if command -v mysqldump >/dev/null; then exec mysqldump " + shlex.join(options) + "; else exec mariadb-dump " + shlex.join(options) + "; fi"
    if account:
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", account):
            raise ValueError("Invalid cPanel account.")
        verify = ("local $/; open(my $f,'<',$ARGV[0]) or exit 1; my $r=decode_json(<$f>); "
                  "exit(exists $r->{MYSQL}{dbs}{$ARGV[1]} ? 0 : 1);")
        gate = shlex.join(["/usr/local/cpanel/3rdparty/bin/perl","-MJSON::PP","-e",verify,
                           "/var/cpanel/databases/" + account + ".json",db])
        command = gate + " && { " + command + "; }"
    return command


def copy_member(archive, entry, root, name):
    # EasyApache creates this per-directory CLI version hint even on sites without any links.
    if entry.issym() and name.name == ".ea-php-cli.cache" and re.fullmatch(r"(?:ea-php\d{2,3}|ea-php-cli)", entry.linkname):
        return
    package.safe_name(entry)
    path = root.joinpath(*name.parts)
    if entry.isdir():
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with archive.extractfile(entry) as src, path.open("xb") as dst:
        shutil.copyfileobj(src, dst)
    path.chmod(0o700 if entry.mode & 0o111 else 0o600)


def unpack(stream, work, document_root, live):
    source_domain = None
    wrapper = None
    members = 0
    size = 0
    with tarfile.open(fileobj=stream, mode="r|*") as archive:
        for entry in archive:
            members += 1
            size += entry.size
            if members > MAX_MEMBERS or size > MAX_BYTES:
                raise ValueError("This transfer exceeds the supported archive size or member count.")
            path = PurePosixPath(entry.name)
            if path.is_absolute() or ".." in path.parts or "\\" in entry.name:
                raise ValueError("The source contains an unsafe archive path.")
            if not path.parts:
                continue
            if live:
                copy_member(archive, entry, work / "public_html", path)
                continue
            parts = path.parts
            sections = ("homedir", "mysql", "cp")
            if parts[0] in sections:
                prefix = ()
            elif len(parts) > 1 and parts[1] in sections:
                prefix, parts = parts[:1], parts[1:]
            else:
                continue
            if wrapper is not None and prefix != wrapper:
                raise ValueError("The backup contains multiple account roots.")
            wrapper = prefix
            name = PurePosixPath(*parts)
            web = PurePosixPath("homedir", document_root)
            if name.is_relative_to(web):
                copy_member(archive, entry, work / "public_html", name.relative_to(web))
            elif len(parts) == 2 and parts[0] == "mysql" and parts[1].endswith(".sql"):
                db = parts[1][:-4]
                if entry.isreg() and DATABASE.fullmatch(db):
                    copy_member(archive, entry, work / "databases", PurePosixPath(parts[1]))
            elif parts[0] == "cp" and len(parts) <= 2 and entry.isreg():
                if entry.size > 1024 * 1024:
                    raise ValueError("Invalid cPanel account metadata.")
                with archive.extractfile(entry) as data:
                    for line in data:
                        if line.startswith(b"DNS="):
                            found = check_domain(line[4:].decode("ascii").strip().lower())
                            if source_domain and source_domain != found:
                                raise ValueError("The backup names multiple primary domains.")
                            source_domain = found
    return source_domain


def archive_tree(origin, path, prefix):
    def normalize(member):
        package.safe_name(member)
        member.uid = member.gid = member.mtime = 0
        member.uname = member.gname = ""
        member.pax_headers = {}
        member.mode = 0o755 if member.isdir() or member.mode & 0o111 else 0o644
        return member

    with tarfile.open(path, "w") as archive:
        archive.add(origin, arcname=prefix, filter=normalize)


def scope_dump(path, database):
    """Discard only the original schema selection in a standard dump preamble."""
    with path.open("rb") as src:
        prefix = bytearray()
        changed = False
        while len(prefix) < 1024 * 1024:
            line = src.readline(65536)
            if not line:
                break
            command = line.strip()
            if command in (b"/*M!999999\\- enable the sandbox mode */", b"/*!999999\\- enable the sandbox mode */"):
                changed = True
                continue
            schema = re.fullmatch(rb"(?:USE|CREATE DATABASE\s+(?:(?:/\*!\d+ IF NOT EXISTS\*/|IF NOT EXISTS)\s*)?)\s*`([^`]+)`(?:\s+/\*![^;]*\*/)*\s*;", command, re.I)
            if schema:
                if schema[1] != database.encode():
                    raise ValueError("The dump selects a different schema from the requested site database.")
                changed = True
                continue
            prefix.extend(line)
            if not line.endswith(b"\n") or not (
                not command or command.startswith((b"--", b"#")) or
                re.fullmatch(rb"/\*!\d+ SET [^;]*\*/;", command, re.I) or
                re.fullmatch(rb"SET [^;]*;", command, re.I)
            ):
                break
        if changed:
            revised = path.with_suffix(".scoped")
            with revised.open("xb") as out:
                out.write(prefix)
                shutil.copyfileobj(src, out)
            revised.replace(path)


def wordpress_settings(web, account_connection=False):
    if not (web / "wp-includes/version.php").is_file() and not (web / "wp-settings.php").is_file():
        return None
    config = web / "wp-config.php"
    if not all(p.is_file() for p in (config, web / "wp-settings.php", web / "wp-includes/version.php")):
        raise ValueError("A root WordPress installation with its wp-config.php in the document root is required.")
    if config.stat().st_size > 1024 * 1024:
        raise ValueError("The WordPress configuration is too large.")
    command = ["php", str(Path(__file__).with_name("wordpress-config.php")), str(config)]
    if account_connection:
        command.append("--account-connection")
    result = subprocess.run(command,
                            stdout=subprocess.PIPE, check=True)
    return json.loads(result.stdout)


def mysql_client_options(connection):
    host = connection["DB_HOST"]
    fields = {"user": connection["DB_USER"], "password": connection["DB_PASSWORD"]}
    if ":/" in host:
        host, socket_path = host.split(":/", 1)
        fields["socket"] = "/" + socket_path
    elif host.count(":") == 1 or host.startswith("["):
        parsed = re.fullmatch(r"(\[[^\]]+\]|[^:]+)(?::(\d+))?", host)
        if not parsed:
            raise ValueError("The WordPress database host needs source-side MySQL client settings.")
        host = parsed[1].strip("[]")
        if parsed[2]:
            fields["port"] = parsed[2]
    fields["host"] = host
    result = "[client]\n"
    for key, value in fields.items():
        if any(ord(c) < 32 for c in value):
            raise ValueError("The WordPress connection contains an unsupported control character.")
        escaped = value.replace(chr(92), chr(92) * 2).replace('"', chr(92) + '"')
        result += key + '="' + escaped + '"\n'
    return result.encode()


def make_package(args, folder):
    docroot = relative_path(args.document_root)
    if args.source_domain:
        check_domain(args.source_domain)
    if args.database and not DATABASE.fullmatch(args.database):
        raise ValueError("Supply a single MySQL schema name.")
    if args.files_only and args.database:
        raise ValueError("Choose either --database or --files-only.")
    if args.mysql_defaults and (not args.ssh or not args.mysql_defaults.startswith("/") or "\n" in args.mysql_defaults):
        raise ValueError("--mysql-defaults takes an absolute client-options path on the SSH source.")
    if args.source_account and (not args.ssh or not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", args.source_account)):
        raise ValueError("--source-account selects a cPanel account on an administrative SSH connection.")
    with tempfile.TemporaryDirectory(dir=folder.parent) as staging:
        work = Path(staging)
        web, uploads = work / "public_html", work / "uploads"
        web.mkdir(mode=0o700)
        if args.ssh:
            command = source_tar_command(docroot, args.source_account, getattr(args, "exclude_root", []))
            if getattr(args, "paired", False):
                command = shlex.join(["pcp-files", "migrate", args.source_domain])
            auth = {"password_file": args.ssh_password_file} if getattr(args, "ssh_password_file", None) else {}
            with ssh_stream(args.ssh, command, args.ssh_config, **auth) as stream:
                unpack(stream, work, docroot, live=True)
            source = args.source_domain or args.domain
        else:
            with args.backup.open("rb") as raw:
                reader = gzip.GzipFile(fileobj=raw) if raw.peek(2)[:2] == b"\x1f\x8b" else raw
                with reader as stream:
                    primary = unpack(stream, work, docroot, live=False)
                    # Finish the gzip trailer even when tar stopped at its end marker.
                    if any(stream.read(1024 * 1024)) or stream.read(1):
                        raise ValueError("Unexpected data after the cPanel archive.")
            if docroot == PurePosixPath("public_html") and primary and args.source_domain and primary != args.source_domain:
                raise ValueError("The specified source domain differs from the primary domain in the backup.")
            source = args.source_domain or (primary if docroot == PurePosixPath("public_html") else None)
            if not source:
                raise ValueError("Supply --source-domain for a backup without a primary domain or a custom document root.")
        if not any((web / index).is_file() for index in ("index.php", "index.html")):
            raise ValueError("The selected document root has no index.php or index.html.")
        if any(file.parent != web for file in web.rglob("wp-config.php")):
            raise ValueError("This tree contains another WordPress installation. Select a single site's document root.")
        account_login = bool(args.ssh and not args.source_account and not args.mysql_defaults and not getattr(args, "paired", False))
        settings = wordpress_settings(web, account_login)
        db = args.database
        if settings:
            if args.files_only:
                raise ValueError("--files-only cannot be used for a database-backed site.")
            if db and db != settings["database"]:
                raise ValueError("The selected database differs from DB_NAME in wp-config.php.")
            db = settings["database"]
            if not DATABASE.fullmatch(db):
                raise ValueError("The WordPress database name is unsupported.")
            media = web / "wp-content/uploads"
            if media.exists():
                media.rename(uploads)
        uploads.mkdir(mode=0o700, exist_ok=True)
        database = folder / "database.sql"
        if db and args.ssh:
            command = database_command(db, args.source_account, args.mysql_defaults)
            if getattr(args, "paired", False):
                command = shlex.join(["pcp-sql", "migrate", args.source_domain, db])
            with contextlib.ExitStack() as sources:
                if account_login and settings and settings.get("connection"):
                    options = sources.enter_context(tempfile.TemporaryFile(dir=work))
                    options.write(mysql_client_options(settings.pop("connection")))
                    options.seek(0)
                    auth["input_file"] = options
                    command = ('umask 077; f=$(mktemp) || exit 1; trap \'rm -f -- "$f"\' EXIT; '
                               'cat > "$f" && exec 3<"$f" && rm -f -- "$f" && { ' +
                               database_command(db, defaults="/dev/fd/3") + '; }')
                with ssh_stream(args.ssh, command, args.ssh_config, **auth) as stream, database.open("xb") as dst:
                    shutil.copyfileobj(stream, dst)
        elif db:
            dump = work / "databases" / (db + ".sql")
            if not dump.is_file():
                raise ValueError("The selected database is missing from the cPanel backup.")
            dump.rename(database)
        else:
            if not args.files_only and any(web.rglob("*.php")):
                raise ValueError("Choose --database for this PHP application, or --files-only if it uses no database.")
            database.touch(mode=0o600)
        if db and not database.stat().st_size:
            raise ValueError("The database dump is empty.")
        if db:
            scope_dump(database, db)
        archive_tree(web, folder / "code.tar", "public_html")
        archive_tree(uploads, folder / "uploads.tar", ".")
        files = {name: package.digest(folder / name) for name in package.FILES}
        manifest = {"format": package.FORMAT, "source": source, "sourcePlatform": "cPanel / WHM",
                    "phpVersion": None, "webroot": "public_html", "release": files["code.tar"], "files": files}
        if args.public_https:
            manifest["publicHttps"] = True
        if settings:
            manifest["wordpressPrefix"] = settings["prefix"]
        (folder / "manifest.json").write_text(json.dumps(manifest, sort_keys=True) + "\n")


def transfer_site(args, captured_package=None):
    from releases import restore_into

    if args.files_only and args.database:
        raise ValueError("Choose either --database or --files-only.")
    transfers = ROOT / "transfers"
    transfers.mkdir(mode=0o700, exist_ok=True)
    pending = transfers / args.domain
    with tempfile.TemporaryDirectory(dir=transfers, prefix=".incoming-") as directory:
        if not args.resume:
            folder = Path(directory) / "package"
            if captured_package is not None:
                shutil.copytree(captured_package, folder, copy_function=os.link)
            elif args.stdin_package:
                folder.mkdir(mode=0o700)
                import sys
                receive_package(sys.stdin.buffer, folder)
            else:
                folder.mkdir(mode=0o700)
                make_package(args, folder)
        with (ROOT / "operations.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if args.resume and not pending.is_dir():
                if (REGISTRY / args.domain / "migration.json").exists() and active_release(args.domain):
                    spec = spec_for(args.domain)
                    if "wordpressPrefix" in spec:
                        configure_web(args.domain, spec)
                    return verify_site(args.domain, publish(args.domain))
                raise ValueError("There is no captured cPanel transfer to resume for this hostname.")
            if not args.resume:
                manifest_hash = package.digest(folder / "manifest.json")
                if pending.exists():
                    if package.digest(pending / "manifest.json") != manifest_hash:
                        raise ValueError("This hostname has a pending capture. Use --resume or choose a fresh hostname.")
                else:
                    if (REGISTRY / args.domain).exists():
                        manifest = json.loads((folder / "manifest.json").read_text())
                        expected = "parachute/" + manifest["source"] + "/" + manifest_hash
                        intent = REGISTRY / args.domain / "restore-intent"
                        if not intent.is_file() or intent.read_text() != expected:
                            raise ValueError("The destination hostname already belongs to another site or capture.")
                    folder.rename(pending)
            manifest = json.loads((pending / "manifest.json").read_text())
            token = "parachute/" + manifest["source"] + "/" + package.digest(pending / "manifest.json")
            result = restore_into(args.domain, pending, {**manifest, "schedules": []}, token)
            result = verify_site(args.domain, result)
            shutil.rmtree(pending)
            return result


def receive_package(stream, folder):
    names = {"manifest.json", *package.FILES}
    size = 0
    with tarfile.open(fileobj=stream, mode="r|") as tar:
        for entry in tar:
            size += entry.size
            if entry.name not in names or not entry.isreg() or size > MAX_BYTES or (entry.name == "manifest.json" and entry.size > 16384):
                raise ValueError("Invalid cPanel transfer package.")
            names.remove(entry.name)
            with tar.extractfile(entry) as src, (folder / entry.name).open("xb") as dst:
                shutil.copyfileobj(src, dst)
    if names:
        raise ValueError("Incomplete cPanel transfer package.")
    manifest = json.loads((folder / "manifest.json").read_text())
    if not isinstance(manifest, dict) or manifest.get("format") != package.FORMAT or manifest.get("sourcePlatform") != "cPanel / WHM":
        raise ValueError("Expected a cPanel site transfer.")
    check_domain(manifest.get("source"))


def source_options(parser, host_command=False):
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--backup", type=Path, help="cPanel full-account .tar.gz file")
    sources.add_argument("--ssh", help="Source SSH account@host or existing SSH alias")
    if host_command:
        sources.add_argument("--resume", action="store_true", help="Finish the captured transfer after an interruption")
        sources.add_argument("--stdin-package", action="store_true", help="Receive a package from the workstation relay")
    parser.add_argument("--source-domain", help="Original website hostname")
    parser.add_argument("--document-root", default="public_html", help="Directory relative to the source account home")
    parser.add_argument("--exclude-root", action="append", default=[], help="Separately inventoried nested site directory to omit from a live transfer")
    parser.add_argument("--database", help="Source MySQL schema, detected for standard WordPress")
    parser.add_argument("--mysql-defaults", help="Absolute path to an existing MySQL client options file on the SSH source")
    parser.add_argument("--source-account", help="Read this cPanel account as its Unix user through an administrator SSH login")
    parser.add_argument("--ssh-config", type=Path, help="OpenSSH client configuration file")
    parser.add_argument("--files-only", action="store_true", help="This application uses no database")
    parser.add_argument("--public-https", action="store_true", help="Use https://DESTINATION for existing public ingress")


def verify_site(domain, state):
    origin = "https://" + domain + ("" if state.get("publicHttps") else ":8443")
    port = "443" if state.get("publicHttps") else "8443"
    deadline = time.monotonic() + 25
    url = origin + "/"
    seen = {url}
    while time.monotonic() < deadline:
        result = subprocess.run([
            "curl", "--silent", "--noproxy", "*", "--max-time", "8",
            "--connect-to", domain + ":" + port + ":127.0.0.1:8443", "--cacert", ROOT / "preview-ca.crt",
            "--output", "/dev/null", "--write-out", "%{http_code}\n%{redirect_url}", url,
        ], text=True, stdout=subprocess.PIPE)
        status, _, redirect = result.stdout.partition("\n")
        if result.returncode == 0 and status.startswith("2"):
            return {**state, "preview": {"url": origin + "/", "httpStatus": int(status), "verifiedVia": "loopback:8443"}}
        if result.returncode == 0 and status.startswith("3") and redirect.startswith(origin + "/") and redirect not in seen and len(seen) < 5:
            seen.add(redirect)
            url = redirect
            continue
        # Both Nginx and FPM reload asynchronously. Old workers can still answer during the handover.
        if result.returncode not in (7, 28, 35, 52, 56) and status not in ("502", "503", "504"):
            break
        time.sleep(0.5)
    raise ValueError("The destination did not serve its own preview successfully. Inspect the site and retry --resume.")
