"""Capture a site's original files and SQL without provisioning hosting resources."""
import gzip
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import shlex
import subprocess
import tarfile
import tempfile
from xml.etree import ElementTree

from cpanel import MAX_BYTES, MAX_MEMBERS, database_command, relative_path, source_tar_command, ssh_stream
from panel.package import digest
from siteconfig import ROOT, check_domain


def add_bytes(tar, name, data):
    entry = tarfile.TarInfo(name)
    entry.mode, entry.size = 0o600, len(data)
    tar.addfile(entry, io.BytesIO(data))


def copy_files(tar, stream, root, web, work):
    prefix = PurePosixPath("homedir") / root
    web_relative = web.relative_to(root)
    config_path = web_relative / "wp-config.php"
    magento_config = web_relative / "app/etc/local.xml"
    configs = {config_path: "wp-config.php", PurePosixPath(".env"): "dotenv", magento_config: "magento.xml"}
    seen, total = set(), 0
    with tarfile.open(fileobj=stream, mode="r|*") as tree:
        for item in tree:
            rel = PurePosixPath(item.name)
            if rel.is_absolute() or ".." in rel.parts or "\\" in item.name or rel in seen:
                raise ValueError("Unsafe or duplicate source archive entry.")
            seen.add(rel)
            total += item.size
            if total > MAX_BYTES or len(seen) > MAX_MEMBERS:
                raise ValueError("Site archive exceeds the supported size.")
            if item.issym():
                target = posixpath.normpath(str(rel.parent / item.linkname))
                if target == ".." or target.startswith(("../", "/")):
                    raise ValueError("A site symlink points outside the selected application directory.")
            elif item.islnk():
                target = relative_path(item.linkname)
                if target not in seen or target == rel:
                    raise ValueError("Unresolved hard link in the site archive.")
                item.linkname = str(prefix / target)
            elif not (item.isdir() or item.isreg()):
                raise ValueError("The site contains an unsupported special file.")

            item.name, item.pax_headers = str(prefix / rel), {}
            if item.isreg():
                with tree.extractfile(item) as content:
                    if rel in configs and item.size <= 1048576:
                        data = content.read()
                        (work / configs[rel]).write_bytes(data)
                        tar.addfile(item, io.BytesIO(data))
                    else:
                        tar.addfile(item, content)
            else:
                tar.addfile(item)
    if not seen:
        raise ValueError("The site file stream was empty.")
    if not {PurePosixPath("artisan"), PurePosixPath("bootstrap/app.php")} <= seen:
        (work / "dotenv").unlink(missing_ok=True)
    if web_relative / "app/Mage.php" not in seen:
        (work / "magento.xml").unlink(missing_ok=True)
    return total, config_path in seen or web_relative / "wp-settings.php" in seen


def configured_archive_databases(work):
    """Read literal local database settings without executing application code."""
    local = {"localhost", "127.0.0.1", "::1"}
    env = work / "dotenv"
    if env.is_file():
        fields = {}
        for line in env.read_bytes().decode("utf-8", errors="replace").splitlines():
            match = re.fullmatch(r"\s*(?:export\s+)?(DB_CONNECTION|DB_HOST|DB_DATABASE|DB_URL|DATABASE_URL)\s*=\s*(.*?)\s*", line)
            if match:
                key, value = match.groups()
                if key in fields:
                    return []
                fields[key] = value[1:-1] if value[:1] in ("'", '"') and value[-1:] == value[:1] else value
        if fields.get("DB_CONNECTION") in ("mysql", "mariadb"):
            if fields.get("DB_URL") or fields.get("DATABASE_URL") or (fields.get("DB_DATABASE") and fields.get("DB_HOST") not in local):
                raise ValueError("Verify the configured MySQL connection before archiving this site's database.")
            if fields.get("DB_DATABASE"):
                return [fields["DB_DATABASE"]]
    xml = work / "magento.xml"
    if xml.is_file():
        data = xml.read_bytes()
        if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
            return []
        try:
            connections = ElementTree.fromstring(data).findall("./global/resources/*/connection")
        except ElementTree.ParseError:
            return []
        names = set()
        for connection in connections:
            if connection.findtext("use") and connection.find("dbname") is None:
                continue
            name = (connection.findtext("dbname") or "").strip()
            if not name or (connection.findtext("host") or "").strip() not in local:
                raise ValueError("Verify the Magento database connection before archiving this site.")
            names.add(name)
        return sorted(names)
    return []


def archive_databases(row, work, wordpress):
    choice, available = row["decision"], row["accountDatabases"]
    mode = choice["databaseMode"]
    if mode == "none":
        if wordpress:
            raise ValueError("A WordPress archive requires its database.")
        return []
    names = choice["databases"] if mode == "selected" else []
    config = work / "wp-config.php"
    if wordpress:
        # Inspect a private copy. The original config is already in the archive byte for byte.
        detected = None
        if config.is_file():
            probe = subprocess.run(["php", Path(__file__).with_name("wordpress-config.php"), config],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if probe.returncode == 0:
                detected = json.loads(probe.stdout)["database"]
        if detected:
            if mode == "selected" and detected not in names:
                raise ValueError("Include the database named by this site's WordPress configuration.")
            if mode == "auto":
                names = [detected]
        elif mode == "auto":
            raise ValueError("Select the WordPress database explicitly for this configuration.")
    elif mode == "auto":
        names = configured_archive_databases(work)
        if not names and available != []:
            raise ValueError("Select this site's databases or explicitly choose a site without a database.")
    if not set(names).issubset(available or []):
        raise ValueError("The selected database is not mapped to this source account.")
    return names


def archive_site(row, source, config, exclusions, output, *, paired=False):
    account, domain = row["sourceAccount"], row["domain"]
    root, web = relative_path(row["filesRoot"]), relative_path(row["documentRoot"])
    with tempfile.TemporaryDirectory(dir=output.parent) as stage:
        work = Path(stage)
        archive = work / "site.tar.gz"
        with archive.open("xb") as fd:
            os.fchmod(fd.fileno(), 0o600)
            with gzip.GzipFile(filename="", fileobj=fd, mode="wb", mtime=0, compresslevel=3) as compressed, \
                    tarfile.open(fileobj=compressed, mode="w|") as tar:
                add_bytes(tar, "cp/" + account, ("DNS=" + domain + "\n").encode())
                command = source_tar_command(root, account, exclusions)
                if paired:
                    command = shlex.join(["pcp-files", "archive", domain])
                with ssh_stream(source, command, config) as stream:
                    total, wordpress = copy_files(tar, stream, root, web, work)
                databases = archive_databases(row, work, wordpress)
                for name in databases:
                    sql = work / (name + ".sql")
                    command = database_command(name, account, full_schema=True)
                    if paired:
                        command = shlex.join(["pcp-sql", "archive", domain, name])
                    with ssh_stream(source, command, config) as stream, sql.open("xb") as dest:
                        while block := stream.read(1048576):
                            total += len(block)
                            if total > MAX_BYTES:
                                raise ValueError("Site files and databases exceed the size limit.")
                            dest.write(block)
                    size = sql.stat().st_size
                    if not size:
                        raise ValueError("The selected database dump was empty.")
                    info = tarfile.TarInfo("mysql/" + sql.name)
                    info.mode, info.size = 0o600, size
                    with sql.open("rb") as data:
                        tar.addfile(info, data)
                    sql.unlink()
                metadata = {"format": "parachute.cpanel-site-archive.v1", "domain": domain,
                            "sourceAccount": account, "filesRoot": str(root), "documentRoot": str(web),
                            "excludedDirectories": exclusions, "databases": databases}
                add_bytes(tar, "parachute-site.json", json.dumps(metadata, sort_keys=True).encode())
            fd.flush()
            os.fsync(fd.fileno())
        with gzip.open(archive, "rb") as compressed, tarfile.open(fileobj=compressed, mode="r|") as tar:
            last = None
            for entry in tar:
                last = entry.name
            while compressed.read(1048576):
                pass
            if last != "parachute-site.json":
                raise ValueError("Incomplete site archive.")
        checksum = digest(archive)
        os.link(archive, output)
    return checksum


def store_archive(domain, checksum, stream):
    check_domain(domain)
    if not re.fullmatch("[0-9a-f]{64}", checksum):
        raise ValueError("Supply the SHA-256 of the complete site archive.")
    vault = ROOT / "archives"
    vault.mkdir(mode=0o700, exist_ok=True)
    folder = vault / domain
    folder.mkdir(mode=0o700, exist_ok=True)
    final = folder / (checksum + ".tar.gz")
    with tempfile.TemporaryDirectory(dir=folder) as stage:
        pending = Path(stage) / "incoming"
        total, sha = 0, hashlib.sha256()
        with pending.open("xb") as out:
            os.fchmod(out.fileno(), 0o600)
            while block := stream.read(1048576):
                total += len(block)
                if total > MAX_BYTES:
                    raise ValueError("Site archive exceeds the size limit.")
                sha.update(block)
                out.write(block)
            out.flush()
            os.fsync(out.fileno())
        if not total or sha.hexdigest() != checksum:
            raise ValueError("The archive failed its destination integrity check.")
        try:
            os.link(pending, final)
        except FileExistsError:
            if digest(final) != checksum:
                raise ValueError("An existing archive needs an integrity review.")
        directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    return {"domain": domain, "action": "archived", "bytes": total, "sha256": checksum, "path": str(final)}
