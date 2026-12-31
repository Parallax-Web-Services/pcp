"""Fetch only the reviewed GitHub branch tip as the unprivileged build account."""

import base64
from contextlib import contextmanager, suppress
import fcntl
import json
import os
from pathlib import Path
import pwd
import re
import signal
import stat
import subprocess
import tarfile
import tempfile
import time

import approved_actions
import deployments
from panel.package import digest, safe_name
import releases
import siteconfig as host


MAX_BYTES = 64 * 1024 * 1024
MAX_MEMBERS = 10_000
MAX_SECONDS = 45
LOCK_SECONDS = 5
SHA = re.compile(r"[0-9a-f]{40}")


def _valid_repo(name):
    return (isinstance(name, str) and re.fullmatch(
        r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?/[A-Za-z0-9_.-]{1,100}", name)
        and "--" not in name.split("/")[0] and name.split("/")[1] not in (".", "..")
        and not name.lower().endswith(".git"))


def _prepared(domain):
    registry = host.REGISTRY / host.check_domain(domain)
    for path in (registry / "ready", registry / "spec.json"):
        if not path.is_file():
            raise ValueError("Prepare the site before connecting GitHub.")
        approved_actions.trusted(path)
    spec = host.spec_for(domain)
    if (not isinstance(spec, dict) or spec.get("domain") != domain
            or spec.get("webroot") not in host.WEBROOTS):
        raise ValueError("Check the hosting record before deploying.")
    return spec


def _credential(domain, repository):
    path = host.REGISTRY / domain / "github-credential.json"
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {}
    approved_actions.trusted(path)
    if stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > 4096:
        raise ValueError("Use a protected mode 0600 GitHub credential file.")
    data = host.read(path)
    if (not isinstance(data, dict) or set(data) != {"repository", "token"}
            or not _valid_repo(data["repository"]) or not isinstance(data["token"], str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,512}", data["token"])):
        raise ValueError("Check the site's GitHub credential file.")
    if data["repository"] != repository:
        return {}
    # Git reads configuration from the environment. Never save a credential in
    # a remote URL, process arguments, Git config on disk, or diagnostics.
    secret = base64.b64encode(("x-access-token:" + data["token"]).encode()).decode()
    return {"GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"http.https://github.com/{repository}.git.extraHeader",
            "GIT_CONFIG_VALUE_0": "Authorization: Basic " + secret}


def _worker(directory):
    user = pwd.getpwnam("parallax-build")
    if not user.pw_uid or not user.pw_gid:
        raise ValueError("Configure an unprivileged build account.")
    os.chown(directory, user.pw_uid, user.pw_gid)
    return {"user": user.pw_uid, "group": user.pw_gid, "extra_groups": []}


def _remaining(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise ValueError("GitHub deployment timed out. Review the active release before retrying.")
    return left


@contextmanager
def _session(domain, repository, branch):
    if not _valid_repo(repository):
        raise ValueError("Use a GitHub repository in owner/name format.")
    if (not isinstance(branch, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._/-]{0,199}", branch)
            or ".." in branch or branch.endswith(".")
            or any(not part or part.startswith(".") or part.endswith(".lock") for part in branch.split("/"))):
        raise ValueError("Choose a valid GitHub branch.")
    deadline = time.monotonic() + MAX_SECONDS
    try:
        spec = _prepared(domain)
        auth = _credential(domain, repository)
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="pcp-github-") as tmp:
            root = Path(tmp)
            root.chmod(0o711)
            repo = root / "git"
            repo.mkdir(mode=0o700)
            worker = _worker(repo)

            def git(*args, remote=False, output=None, limit=1024):
                env = {
                    "PATH": "/usr/bin:/bin", "LANG": "C", "HOME": "/nonexistent",
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
                    "GIT_CEILING_DIRECTORIES": str(root), "GIT_TERMINAL_PROMPT": "0",
                    "GIT_ALLOW_PROTOCOL": "https", "GIT_LFS_SKIP_SMUDGE": "1",
                }
                if remote:
                    env.update(auth)
                cmd = [
                    "/usr/bin/prlimit", f"--fsize={MAX_BYTES}", "--as=1073741824", "--cpu=30",
                    "--", "/usr/bin/git", "-c", "http.followRedirects=false",
                    "-c", "credential.helper=", "-c", "core.hooksPath=/dev/null",
                    "-c", "fetch.fsckObjects=true", "-c", "fetch.unpackLimit=1",
                    "-c", "gc.auto=0", *args,
                ]
                # Bound both pack files and stdout. Kill helpers as well as the
                # Git parent on timeout and never forward Git's stderr.
                with tempfile.TemporaryFile(dir=root) if output is None else output.open("xb") as stream:
                    timeout = _remaining(deadline)
                    with subprocess.Popen(cmd, cwd=repo, env=env, stdin=subprocess.DEVNULL, stdout=stream,
                                          stderr=subprocess.DEVNULL, start_new_session=True, **worker) as child:
                        try:
                            if child.wait(timeout=timeout):
                                raise ValueError("GitHub deployment failed. Check repository access, branch and size.")
                        except subprocess.TimeoutExpired:
                            with suppress(ProcessLookupError):
                                os.killpg(child.pid, signal.SIGKILL)
                            raise ValueError("GitHub request timed out.") from None
                    if stream.tell() > limit:
                        raise ValueError("GitHub response exceeded the size limit.")
                    if output is None:
                        stream.seek(0)
                        return stream.read(limit + 1)

            yield git, f"https://github.com/{repository}.git", "refs/heads/" + branch, root, spec, deadline, auth
    except (OSError, KeyError, UnicodeError, json.JSONDecodeError, RecursionError, tarfile.TarError,
            subprocess.SubprocessError):
        raise ValueError("Could not process this GitHub deployment. Check the host configuration.") from None


def head(domain, repository, branch):
    with _session(domain, repository, branch) as (git, url, ref, *_):
        result = git("ls-remote", "--exit-code", "--refs", "--", url, ref, remote=True)
        sha, _, target = result.decode("ascii").partition("\t")
        if target != ref + "\n" or not SHA.fullmatch(sha):
            raise ValueError("Could not confirm the GitHub branch.")
        return sha


def _check_archive(archive, webroot):
    seen = set()
    total = 0
    with tarfile.open(archive, "r:") as stream:
        for member in stream:
            path = safe_name(member)
            total += member.size
            if len(seen) >= MAX_MEMBERS or total > MAX_BYTES:
                raise ValueError("GitHub release exceeds the file count or size limit.")
            if (not path.parts or path in seen or str(path) != member.name or not member.name.isprintable()
                    or len(member.name.encode()) > 1024 or len(path.parts) > 64
                    or any(len(p.encode()) > 255 or p.lower() in (".git", ".gitmodules") for p in path.parts)):
                raise ValueError("GitHub release contains an unsupported path.")
            seen.add(path)
            if member.isfile() and member.size <= 1024:
                with stream.extractfile(member) as file:
                    if file.read(128).startswith(b"version https://git-lfs.github.com/spec/"):
                        raise ValueError("Deploy a built release without Git LFS pointers.")
    if not any(Path(webroot, index) in seen for index in ("index.php", "index.html")):
        raise ValueError("The repository needs index.php or index.html in the site's document root.")


def _check_current(domain, previous):
    if (host.active_release(domain) or "empty") != previous:
        raise ValueError("The active release changed. Review the new release before deploying.")


def _install(domain, repository, release, archive):
    # Other import paths can install a directory under the same hash. Only
    # reuse an immutable installation we recorded after a verified fetch.
    parent = host.HOMES / domain / "releases"
    approved_actions.trusted(parent, directory=True)
    target = parent / release
    records = host.REGISTRY / domain / "github-releases"
    records.mkdir(mode=0o700, exist_ok=True)
    approved_actions.trusted(records, directory=True)
    path = records / (release + ".json")
    receipt = {"repository": repository, "sha": release, "archive_sha256": digest(archive)}
    recorded = os.path.lexists(path)
    if recorded:
        approved_actions.trusted(path)
        if stat.S_IMODE(path.lstat().st_mode) != 0o600 or host.read(path) != receipt:
            raise ValueError("The recorded GitHub release does not match this repository and archive.")
    if os.path.lexists(target):
        approved_actions.trusted(target, directory=True)
        if not recorded:
            raise ValueError("An existing release has no verified GitHub record. Inspect it before deploying.")
        return
    releases.install_release(domain, release, archive)
    if not recorded:
        host.atomic(path, json.dumps(receipt) + "\n")


def deploy(domain, repository, branch, release, previous, *, health_path=None):
    if not isinstance(release, str) or not SHA.fullmatch(release):
        raise ValueError("Choose a full GitHub commit hash.")
    if not isinstance(previous, str) or previous != "empty" and not host.COMMIT.fullmatch(previous):
        raise ValueError("Supply the expected active release.")
    if health_path is not None:
        if not isinstance(health_path, str) or not health_path:
            raise ValueError("Automatic deployments require a health check.")
        deployments.validate_path(health_path)
    with _session(domain, repository, branch) as (git, url, ref, root, spec, deadline, auth):
        _check_current(domain, previous)
        git("init", "--quiet", "--bare", "--template=")
        git("fetch", "--quiet", "--depth=1", "--no-tags", "--no-recurse-submodules",
            "--", url, ref, remote=True)
        if git("rev-parse", "--verify", "FETCH_HEAD^{commit}") != (release + "\n").encode():
            raise ValueError("The GitHub branch changed. Review its new commit before deploying.")
        # A Git archive silently collapses submodules into empty directories.
        tree = git("ls-tree", "-rz", release, limit=MAX_MEMBERS * 256)
        if any(not entry.startswith((b"100644 blob ", b"100755 blob ")) for entry in tree.split(b"\0") if entry):
            raise ValueError("Deploy a repository without links or submodules.")
        archive = root / "release.tar"
        git("archive", "--format=tar", release, output=archive, limit=MAX_BYTES)
        _check_archive(archive, spec["webroot"])
        with (host.ROOT / "operations.lock").open("a") as lock:
            until = min(deadline, time.monotonic() + LOCK_SECONDS)
            while True:
                _remaining(until)
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    time.sleep(0.1)
            if _prepared(domain) != spec or _credential(domain, repository) != auth:
                raise ValueError("The site configuration changed. Review it before deploying.")
            if health_path is not None and deployments.state(domain)["path"] != health_path:
                raise ValueError("The health check changed. Review it before deploying.")
            _check_current(domain, previous)
            _install(domain, repository, release, archive)
            _remaining(deadline)
            releases.activate(domain, release, source="github")
