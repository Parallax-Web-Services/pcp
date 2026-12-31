"""Immutable Git releases and local backup/restore operations."""

import json
import os
from pathlib import Path
import pwd
import re
import secrets
import shutil
import stat
import subprocess
import tarfile
import tempfile
from urllib.parse import urlsplit

import deployments
from panel import package, parachute
from panel.package import digest, safe_name
from siteconfig import (
    BACKUPS,
    COMMIT,
    HOMES,
    REGISTRY,
    WEBROOTS,
    WP_PREFIX,
    active_release,
    atomic,
    check_domain,
    configure_web,
    grant_web,
    prepare,
    publish,
    read,
    run,
    spec_for,
    sql,
    stamp,
    sync_origin,
)
from schedules import definitions, require_scripts

WP_CLI = Path("/opt/parallax-cp/wp-cli-3.0.1.phar")


def valid_commit(sha):
    if not isinstance(sha, str) or not COMMIT.fullmatch(sha):
        raise ValueError("Supply a full lowercase Git commit ID.")
    return sha


def install_release(domain, sha, archive):
    spec = spec_for(domain)
    valid_commit(sha)
    parent = HOMES / domain / "releases"
    target = parent / sha
    if target.is_dir():
        return
    gid = pwd.getpwnam(spec["user"]).pw_gid
    with tempfile.TemporaryDirectory(dir=parent) as staging:
        tree = Path(staging) / "release"
        tree.mkdir()
        with tarfile.open(archive, "r:") as stream:
            for member in stream:
                name = safe_name(member)
                if not name.parts:
                    continue
                path = tree / name
                if member.isdir():
                    path.mkdir(parents=True, exist_ok=True)
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with (
                        stream.extractfile(member) as content,
                        path.open("xb") as output,
                    ):
                        shutil.copyfileobj(content, output)
                    path.chmod(0o750 if member.mode & 0o111 else 0o640)
                    os.chown(path, 0, gid)
        public = tree / spec["webroot"]
        if (
            not (public / "index.php").is_file()
            and not (public / "index.html").is_file()
        ):
            raise ValueError(
                f"The release needs index.php or index.html in {spec['webroot']}/."
            )
        for base, _, _ in os.walk(tree):
            os.chown(base, 0, gid)
            os.chmod(base, 0o750)
        grant_web(tree, "--x")
        run(["setfacl", "-R", "-m", "u:www-data:rX", public])
        if "wordpressPrefix" in spec:
            if not (public / "wp-settings.php").is_file() or not (public / "wp-content").is_dir():
                raise ValueError("This WordPress release is missing its core or wp-content directory.")
            media = public / "wp-content/uploads"
            if media.exists():
                media.rmdir()  # Release archives keep mutable media in uploads.tar.
            media.symlink_to(HOMES / domain / "shared/uploads", target_is_directory=True)
        tree.rename(target)


def switch_release(home, sha):
    if sha is None:
        (home / "current").unlink()
        return
    target = home / "releases" / sha
    if target.is_symlink() or not target.is_dir():
        raise ValueError("Expected an installed release directory.")
    temp = home / (".activate-" + secrets.token_hex(8))
    temp.symlink_to(Path("releases") / sha)
    try:
        os.replace(temp, home / "current")
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def activate(domain, sha, *, source="manual"):
    valid_commit(sha)
    spec_for(domain)
    if source not in ("manual", "bundle", "github", "files", "import", "restore"):
        raise ValueError("Unknown deployment source.")
    home = HOMES / domain
    if (
        not (REGISTRY / domain / "ready").exists()
        or not (home / "releases" / sha).is_dir()
    ):
        raise ValueError("That release is not installed on this prepared site.")
    if (REGISTRY / domain / "restore-intent").exists() and not (
        REGISTRY / domain / "restored-from"
    ).exists():
        raise ValueError("Finish the pending restore before activating this site.")
    previous = active_release(domain)
    if not previous and os.path.lexists(home / "current"):
        raise ValueError("Inspect the site's current release link before deploying.")
    data = deployments.state(domain)
    candidate = None
    latest = data["last_check"]

    def record(status, message):
        # Build from the original journal so a failed receipt write can replace
        # the candidate's success entry with the actual rollback outcome.
        event = {
            "at": stamp(), "release": sha, "previous": previous, "source": source,
            "status": status, "message": message, "http": candidate["http"] if candidate else None,
        }
        deployments.save(domain, {
            "path": data["path"], "last_check": latest,
            "events": [event, *data["events"][:deployments.LIMIT - 1]],
        })
        return publish(domain)

    switched = False
    reason = "The release is missing a required scheduled script."
    try:
        require_scripts(domain, home / "releases" / sha)
        reason = "Could not switch releases."
        if previous != sha:
            switch_release(home, sha)
            switched = True
        reason = "The site worker could not be synchronized."
        sync_origin(domain)
        if data["path"]:
            reason = "The health check could not complete."
            candidate = latest = deployments.probe(domain, data["path"], sha)
            if not candidate["ok"]:
                reason = candidate["message"]
                raise ValueError(reason)
        reason = "Could not publish the new release status."
        return record("activated", candidate["message"] if candidate else "Release activated.")
    except Exception as failure:
        status = "failed"
        if switched:
            recovery = "Could not restore the release link. Inspect the host."
            try:
                switch_release(home, previous)
                if previous:
                    recovery = "Previous files restored. Site worker recovery failed."
                    latest = None
                    sync_origin(domain)
                    if data["path"]:
                        recovery = "Previous files restored. Health verification failed."
                        latest = deployments.probe(domain, data["path"], previous)
                        if not latest["ok"]:
                            raise ValueError(recovery)
                    status = "rolled_back"
                    reason += " Previous release restored."
                else:
                    reason += " First release withdrawn."
            except Exception:
                status = "rollback_failed"
                reason += " " + recovery
        try:
            record(status, reason)
        except Exception as error:
            raise ValueError(reason + " Status unavailable. Inspect the host.") from error
        raise ValueError(reason) from failure


def deploy(domain, bundle, sha, *, source="bundle"):
    site = spec_for(domain)
    user = "parallax-build"
    valid_commit(sha)
    if not Path(bundle).is_file():
        raise ValueError("Supply a local Git bundle file.")
    with tempfile.TemporaryDirectory(
        dir="/var/tmp", prefix="parallax-release-"
    ) as temp:
        work = Path(temp)
        work.chmod(0o711)
        incoming, clone, archive = (
            work / "source.bundle",
            work / "checkout",
            work / "release.tar",
        )
        shutil.copyfile(bundle, incoming)
        incoming.chmod(0o444)
        clone.mkdir()
        build = pwd.getpwnam(user)
        os.chown(clone, build.pw_uid, build.pw_gid)
        env = {
            "PATH": "/usr/bin:/bin",
            "HOME": "/nonexistent",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_ALLOW_PROTOCOL": "file",
            "LANG": "C",
        }
        run(
            ["git", "clone", "--quiet", "--bare", "--", incoming, clone / "repo"],
            user=user,
            env=env,
        )
        git = ["git", "--git-dir", clone / "repo"]
        typ = run(
            [*git, "cat-file", "-t", sha],
            user=user,
            env=env,
            text=True,
            stdout=subprocess.PIPE,
        ).stdout.strip()
        if typ != "commit":
            raise ValueError("The requested Git object must be a commit.")
        with archive.open("xb") as output:
            run(
                [*git, "archive", "--format=tar", sha],
                user=user,
                env=env,
                stdout=output,
            )
        install_release(site["domain"], sha, archive)
    return activate(domain, sha, source=source)


def backup(domain):
    spec = spec_for(domain)
    sha = active_release(domain)
    if not sha:
        raise ValueError("Deploy a release before backing up a site.")
    identifier = (
        stamp().replace(":", "").replace("+0000", "Z") + "-" + secrets.token_hex(4)
    )
    dest = BACKUPS / domain
    dest.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest) as staging:
        out = Path(staging) / "snapshot"
        out.mkdir(mode=0o700)
        with (out / "database.sql").open("xb") as dump:
            run(
                [
                    "mysqldump",
                    "--protocol=socket",
                    "--user=" + spec["user"],
                    "--single-transaction",
                    "--routines",
                    "--events",
                    "--triggers",
                    "--no-tablespaces",
                    "--set-gtid-purged=OFF",
                    spec["user"],
                ],
                user=spec["user"],
                stdout=dump,
            )
        for archive, origin in (
            ("code.tar", HOMES / domain / "releases" / sha),
            ("uploads.tar", HOMES / domain / "shared/uploads"),
        ):
            with (out / archive).open("xb") as f:
                exclude = ["--exclude=./" + spec["webroot"] + "/wp-content/uploads"] if (
                    archive == "code.tar" and "wordpressPrefix" in spec
                ) else []
                run(["tar", *exclude, "-cf", "-", "-C", origin, "."], user=spec["user"], stdout=f)
            with tarfile.open(out / archive, "r:") as stream:
                for member in stream:
                    safe_name(member)
        files = {
            name: digest(out / name)
            for name in ("database.sql", "code.tar", "uploads.tar")
        }
        atomic(
            out / "manifest.json",
            json.dumps(
                {
                    "source": domain,
                    "release": sha,
                    "webroot": spec["webroot"],
                    **({"wordpressPrefix": spec["wordpressPrefix"]} if "wordpressPrefix" in spec else {}),
                    "schedules": list(definitions(domain).values()),
                    "files": files,
                }
            ),
        )
        out.rename(dest / identifier)
    publish(domain)
    return identifier


def restore(source, identifier, target):
    check_domain(source)
    check_domain(target)
    if (
        source == target
        or not re.fullmatch(r"[\w.-]{1,80}", identifier)
        or identifier.startswith(".")
    ):
        raise ValueError(
            "Choose a valid snapshot and a separate, fresh destination site."
        )
    saved = BACKUPS / source / identifier
    if not (saved / "manifest.json").is_file():
        raise ValueError("Unknown backup.")
    manifest = read(saved / "manifest.json")
    if manifest.get("source") != source:
        raise ValueError("The backup belongs to another site.")
    return restore_into(target, saved, manifest, f"{source}/{identifier}")


def import_site(folder, target):
    check_domain(target)
    # Work from a private copy so verification and restoration use the same bytes.
    with tempfile.TemporaryDirectory(
        dir="/var/tmp", prefix="parachute-import-"
    ) as staging:
        saved = Path(staging)
        for filename in ("manifest.json", *package.FILES):
            with os.fdopen(
                os.open(folder / filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK),
                "rb",
            ) as src:
                props = os.fstat(src.fileno())
                if not stat.S_ISREG(props.st_mode) or (
                    filename == "manifest.json" and props.st_size > 16384
                ):
                    raise ValueError("The package contains an invalid input file.")
                with (saved / filename).open("xb") as dest:
                    shutil.copyfileobj(src, dest)
        manifest = read(saved / "manifest.json")
        if (
            not isinstance(manifest, dict)
            or manifest.get("format") != package.FORMAT
            or manifest.get("sourcePlatform") not in parachute.SOURCES.values()
        ):
            raise ValueError(
                "Choose a Parachute site package from Forge, cPanel or Plesk."
            )
        source = parachute.hostname(manifest.get("source"))
        if not parachute.supports_php83(manifest.get("phpVersion")):
            raise ValueError(
                "The source requests a different PHP version. Review compatibility before importing."
            )
        token = "parachute/" + source + "/" + digest(saved / "manifest.json")
        return restore_into(target, saved, {**manifest, "schedules": []}, token)


def restore_into(target, saved, manifest, token):
    source = "import" if manifest.get("format") == package.FORMAT else "restore"
    sha = valid_commit(manifest.get("release"))
    if manifest.get("webroot") not in WEBROOTS:
        raise ValueError("Unknown document root in the package.")
    expected = manifest.get("files")
    if (
        not isinstance(expected, dict)
        or set(expected) != set(package.FILES)
        or any(digest(saved / name) != expected[name] for name in package.FILES)
    ):
        raise ValueError("The site files failed their integrity check.")
    package.check_archives(saved, manifest["webroot"])
    prefix = manifest.get("wordpressPrefix")
    if prefix is not None and (not isinstance(prefix, str) or not WP_PREFIX.fullmatch(prefix)):
        raise ValueError("Invalid WordPress table prefix.")
    if prefix is not None and not WP_CLI.is_file():
        raise ValueError("Install WordPress migration support on the destination with sudo bash ops/install.sh --wordpress.")
    reg = REGISTRY / target
    intent = reg / "restore-intent"
    if reg.exists():
        if not intent.is_file() or intent.read_text() != token:
            raise ValueError("Restore requires a fresh destination site.")
    else:
        with tempfile.TemporaryDirectory(dir=REGISTRY) as stage:
            claimed = Path(stage) / "claim"
            claimed.mkdir(mode=0o700)
            atomic(claimed / intent.name, token)
            claimed.rename(reg)
    complete = reg / "restored-from"
    if complete.exists() and complete.read_text() == token:
        if prefix is not None:
            configure_web(target, spec_for(target))
        return publish(target) if active_release(target) else activate(target, sha, source=source)
    if active_release(target):
        raise ValueError("The destination already has an active release.")
    prepare(target, manifest["webroot"], prefix, manifest.get("publicHttps") is True)
    spec = spec_for(target)
    install_release(target, sha, saved / "code.tar")
    pending, loaded = reg / "restore-db-pending", reg / "restore-db-loaded"
    if not loaded.exists():
        user = spec["user"]
        if pending.exists():
            # Only this unfinished restore owns the fresh schema. Restart its interrupted SQL stream.
            sql(
                f"DROP DATABASE IF EXISTS `{user}`; CREATE DATABASE `{user}` CHARACTER SET utf8mb4"
            )
        atomic(pending, token)
        with (saved / "database.sql").open("rb") as dump:
            run(
                [
                    "mysql",
                    "--protocol=socket",
                    "--user=" + user,
                    "--binary-mode",
                    "--local-infile=0",
                    user,
                ],
                user=user,
                stdin=dump,
            )
        if prefix is not None:
            relocate_wordpress(target, spec, sha)
        atomic(loaded, token)
    with (saved / "uploads.tar").open("rb") as files_in:
        run(
            [
                "tar",
                "-xf",
                "-",
                "--no-same-owner",
                "--no-same-permissions",
                "-C",
                HOMES / target / "shared/uploads",
            ],
            user=spec["user"],
            stdin=files_in,
        )
    if prefix is not None:
        media = HOMES / target / "shared/uploads"
        run(["setfacl", "-R", "-P", "-m", "u:www-data:rX", media])
        run(["find", media, "-type", "d", "-exec", "setfacl", "-d", "-m", "u:www-data:r-x", "{}", "+"])
    atomic(reg / "restored-schedules.json", json.dumps(manifest.get("schedules", [])))
    if manifest.get("format") == package.FORMAT:
        atomic(
            reg / "migration.json",
            json.dumps(
                {"source": manifest["source"], "platform": manifest["sourcePlatform"]}
            ),
        )
    atomic(complete, token)
    return activate(target, sha, source=source)


def wordpress_origin_pattern(origins, private):
    slash = r"\\?/"
    alternatives = [
        re.escape(original).replace("/", slash) + r"(?![\w.:-])"
        for original in sorted(origins, key=len, reverse=True)
    ]
    if private:
        # Some Jetpack galleries store CDN addresses in the posts themselves, including block JSON.
        hosts = "|".join(sorted({re.escape(urlsplit(original).netloc) for original in origins}))
        alternatives.append(r"(?:https?:)?" + slash * 2 + r"i[0-3]\.wp\.com" + slash + "(?:" + hosts +
                            ")(?=" + slash + "wp-content" + slash + "uploads" + slash + ")")
    return "(?:" + "|".join(alternatives) + ")"


def relocate_wordpress(domain, spec, sha):
    user, prefix = spec["user"], spec["wordpressPrefix"]
    query = f"SELECT option_name, HEX(option_value) FROM `{prefix}options` WHERE option_name IN ('home','siteurl')"
    rows = run(["mysql", "--protocol=socket", "--user=" + user, "--batch", "--skip-column-names",
                user, "-e", query], user=user, text=True, stdout=subprocess.PIPE).stdout.splitlines()
    options = dict(row.split("\t", 1) for row in rows)
    if set(options) != {"home", "siteurl"}:
        raise ValueError("The restored WordPress database is missing its site settings.")
    destination = "https://" + domain + ("" if spec.get("publicHttps") else ":8443")
    origins = set()
    for value in options.values():
        original = bytes.fromhex(value).decode().rstrip("/")
        url = urlsplit(original)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password or url.path or url.query or url.fragment:
            raise ValueError("Only single-site WordPress installations at the domain root are supported.")
        if original != destination:
            origins.add(original)
    if not origins:
        return
    # One pass also handles two stored origins without replacing the new hostname a second time.
    pattern = wordpress_origin_pattern(origins, not spec.get("publicHttps"))
    home = HOMES / domain
    env = {"PATH": "/usr/bin:/bin", "PCP_DB_USER": user, "PCP_DB_NAME": user,
           "PCP_DB_SOCKET": "/run/mysqld/mysqld.sock", "PCP_UPLOADS": str(home / "shared/uploads"),
           "PCP_SITE_URL": destination, "PCP_PRIVATE_PREVIEW": "0" if spec.get("publicHttps") else "1",
           "WP_CLI_CONFIG_PATH": "/dev/null", "LANG": "C.UTF-8"}
    run(["/usr/bin/php", WP_CLI, "--path=" + str(home / "releases" / sha / spec["webroot"]),
         "--skip-plugins", "--skip-themes", "--skip-packages", "--no-color",
         "search-replace", pattern, destination, "--regex", "--precise", "--all-tables-with-prefix",
         "--skip-columns=guid", "--format=count"], user=user, cwd="/", env=env, stdout=subprocess.DEVNULL)
