#!/usr/bin/env python3
"""Package one selected site's committed code, single-schema MySQL dump and uploads."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from panel import package, parachute


def pack(args):
    with args.plan.open("rb") as plan:
        inventory, _ = parachute.normalize(
            plan.read(parachute.MAX_BYTES + 1), "parachute"
        )
    site = next(
        (
            row
            for row in inventory["sites"]
            if row["domain"] == parachute.hostname(args.site)
        ),
        None,
    )
    if site is None:
        raise ValueError("The selected site is missing from this Parachute plan.")
    parent = args.output.absolute().parent
    uploads = args.uploads.resolve(strict=True)
    if args.output.exists() or args.output.is_symlink():
        raise ValueError("Choose a new output directory.")
    if not uploads.is_dir() or parent.resolve().is_relative_to(uploads):
        raise ValueError("Choose an uploads directory and a separate output location.")
    if not args.database.is_file():
        raise ValueError("Supply the site's single-schema SQL dump.")
    git = ["git", "-C", str(args.repository)]
    sha = subprocess.check_output(
        [*git, "rev-parse", "--verify", "--end-of-options", args.ref + "^{commit}"],
        text=True,
    ).strip()
    with tempfile.TemporaryDirectory(dir=parent) as staging:
        folder = Path(staging) / "site"
        folder.mkdir(mode=0o700)
        with (folder / "code.tar").open("xb") as out:
            subprocess.run(
                [*git, "archive", "--format=tar", sha], stdout=out, check=True
            )
        shutil.copyfile(args.database, folder / "database.sql")
        with tarfile.open(folder / "uploads.tar", "w:") as out:

            def regular(member):
                package.safe_name(member)
                return member

            out.add(uploads, arcname=".", filter=regular)
        package.check_archives(folder, args.webroot)
        manifest = {
            "format": package.FORMAT,
            "source": site["domain"],
            "sourcePlatform": inventory["source"],
            "phpVersion": site["phpVersion"],
            "webroot": args.webroot,
            "release": sha,
            "files": {name: package.digest(folder / name) for name in package.FILES},
        }
        (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        folder.rename(args.output)
    return sha


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--site", required=True)
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--uploads", type=Path, required=True)
    parser.add_argument(
        "--webroot", choices=("public", "public_html", "httpdocs"), default="public"
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    sha = pack(args)
    print(f"Packaged {args.site} at {sha} in {args.output}.")


if __name__ == "__main__":
    try:
        main()
    except (
        ValueError,
        OSError,
        tarfile.TarError,
        subprocess.CalledProcessError,
    ) as exc:
        sys.exit(str(exc))
