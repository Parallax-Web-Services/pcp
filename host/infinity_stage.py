"""Turn a site-approved Slipstream artifact into a PCP Git bundle. Never touch current."""

import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

import approved_actions as adapter
import siteconfig as host
from panel.package import digest


INSTALLER = Path("/opt/infinity-release/install.py")


def approval(domain):
    adapter.trusted(adapter.POLICY)
    policy = host.read(adapter.POLICY)
    rules = policy.get(domain) if isinstance(policy, dict) else None
    if not isinstance(rules, dict):
        raise ValueError("This host has no approval for the requested site.")
    build = rules.get("infinity-static")
    if (rules.get("deploy") is not True or not isinstance(build, dict)
            or set(build) != {"origin", "build", "revision", "sha256"}
            or not all(isinstance(value, str) for value in build.values())
            or not re.fullmatch(r"https://[a-z0-9.-]+(?::[0-9]+)?|http://127\.0\.0\.1:[0-9]+", build["origin"])
            or not re.fullmatch(r"[1-9][0-9]{0,19}", build["build"])
            or not re.fullmatch(r"[0-9a-f]{40}", build["revision"])
            or not re.fullmatch(r"[0-9a-f]{64}", build["sha256"])):
        raise ValueError("Expected a site-specific Infinity approval with deployment enabled.")

    registry = host.REGISTRY / domain
    adapter.trusted(registry / "spec.json")
    adapter.trusted(registry / "ready")
    spec = host.spec_for(domain)
    if (not isinstance(spec, dict) or spec.get("domain") != domain or spec.get("webroot") not in host.WEBROOTS
            or "wordpressPrefix" in spec):
        raise ValueError("Choose a prepared site with a supported static document root.")
    return {**build, "domain": domain, "webroot": spec["webroot"]}


def download(build, target):
    adapter.trusted(INSTALLER)
    token = os.environ.pop("SLIPSTREAM_RELEASE_TOKEN", "")
    if not token:
        raise ValueError("Supply SLIPSTREAM_RELEASE_TOKEN for this approved build.")
    # The reviewed Slipstream installer checks both headers, hashes the exact bytes
    # and extracts only bounded static ZIP contents. It receives no activation options.
    try:
        subprocess.run(
            ["/usr/bin/python3", "-I", INSTALLER, "--id", build["build"], "--commit", build["revision"],
             "--sha256", build["sha256"], "--target", target],
            cwd="/", env={"PATH": "/usr/bin:/bin", "SLIPSTREAM_URL": build["origin"],
                          "SLIPSTREAM_RELEASE_TOKEN": token},
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            check=True, timeout=60,
        )
    except subprocess.SubprocessError:
        raise ValueError("Slipstream download or static artifact verification failed.") from None
    index = target / "index.html"
    if not index.is_file() or not index.stat().st_size:
        raise ValueError("Static hosting requires a nonempty index.html at the artifact root.")


def bundle(work, build):
    # Fixed identity and time make the full host commit reproducible for one approval.
    # Keep metadata in the commit message, never in the public files.
    def git(*args):
        try:
            return subprocess.run(
                ["/usr/bin/git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=PCP",
                 "-c", "user.email=pcp@localhost", *args],
                cwd=work, env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent",
                               "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
                               "GIT_AUTHOR_DATE": "2000-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2000-01-01T00:00:00Z"},
                check=True, timeout=30, stdin=subprocess.DEVNULL, capture_output=True, text=True,
            ).stdout.strip()
        except subprocess.SubprocessError:
            raise ValueError("Could not prepare the static Git bundle.") from None

    git("init", "--quiet", "--initial-branch=main", "--template=")
    git("add", "--force", "--", build["webroot"])
    git("commit", "--quiet", "-m", "Infinity static release", "-m", json.dumps(build, sort_keys=True))
    git("bundle", "create", "site.bundle", "HEAD", "refs/heads/main")
    git("bundle", "verify", "site.bundle")
    return git("rev-parse", "HEAD")


def stage(domain):
    host.check_domain(domain)
    build = approval(domain)
    folder = adapter.BUNDLES / domain
    adapter.trusted(folder, directory=True)
    with tempfile.TemporaryDirectory(dir=folder) as scratch:
        work = Path(scratch)
        download(build, work / build["webroot"])
        release = bundle(work, build)
        source = work / "site.bundle"
        source.chmod(0o600)
        destination = folder / (release + ".bundle")

        # Keep the network and Git work outside the shared host lock. A changed
        # approval or site configuration invalidates the downloaded candidate.
        with (host.ROOT / "operations.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if approval(domain) != build:
                raise ValueError("The site or its approval changed during staging.")
            adapter.trusted(folder, directory=True)
            previous = host.active_release(domain)
            try:
                os.link(source, destination)
            except FileExistsError:
                adapter.trusted(destination)
                if digest(source) != digest(destination):
                    raise ValueError("A different bundle already exists at the staged release path.")
    return {**build, "release": release, "active": previous, "status": "staged"}
