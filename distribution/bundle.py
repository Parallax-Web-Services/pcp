#!/usr/bin/env python3
"""Embed one committed PCP distribution in each product's standalone Go binary."""
import argparse
import gzip
import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
# Only application, installer, documentation and synthetic rehearsal inputs ship.
# Dependencies are resolved from composer.lock by the installer on the hosting guest.
INPUTS = (
    "README.md", "docs", "bin", "deploy", "upstreams.lock.json",
    "artisan", "composer.json", "composer.lock", "app", "bootstrap/app.php",
    "bootstrap/providers.php", "config", "database/migrations", "host", "ops",
    "panel/__init__.py", "panel/migration-checks.json", "panel/package.py", "panel/parachute.py",
    "panel/cpanel_review.py", "panel/dns_review.py",
    "public", "resources/views", "routes", "tools", "examples",
)


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def archive(revision):
    source = io.BytesIO(git("archive", "--format=tar", revision, *INPUTS))
    output = io.BytesIO()
    with tarfile.open(fileobj=source) as files, gzip.GzipFile(fileobj=output, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.USTAR_FORMAT) as dest:
            for item in sorted(files, key=lambda entry: entry.name):
                if item.isdir() or item.name == "bin/pcp-build-release":
                    continue
                path = PurePosixPath(item.name)
                if not item.isfile() or any(part.startswith(".") for part in path.parts) or path.is_absolute():
                    raise ValueError(f"Unexpected distribution input: {path}")
                meta = tarfile.TarInfo("pcp/" + item.name)
                meta.mode = 0o755 if item.mode & 0o111 else 0o644
                meta.size = item.size
                dest.addfile(meta, files.extractfile(item))
            meta = tarfile.TarInfo("pcp/REVISION")
            contents = (revision + "\n").encode()
            meta.size = len(contents)
            dest.addfile(meta, io.BytesIO(contents))
    return output.getvalue()


def publish(path, data):
    if path.exists() and path.read_bytes() == data:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(data)
            f.flush()
            os.chmod(f.name, 0o644)
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="HEAD")
    parser.add_argument("destination", type=Path, nargs="+", help="product's internal/pcpbundle directory")
    args = parser.parse_args()
    revision = git("rev-parse", "--verify", "--end-of-options", args.revision + "^{commit}").decode().strip()
    payload = archive(revision)
    template = git("show", revision + ":distribution/command.go.in")
    command = template.replace(b"@PCP_REVISION@", revision.encode())
    for directory in args.destination:
        directory.mkdir(parents=True, exist_ok=True)
        publish(directory / "pcp.tar.gz", payload)
        publish(directory / "command.go", command)
    print(f"PCP {revision}  sha256:{hashlib.sha256(payload).hexdigest()}")


if __name__ == "__main__":
    main()
