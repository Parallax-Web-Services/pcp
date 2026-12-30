#!/usr/bin/env python3
"""Compare the source lock, Git submodule declarations and local checkouts."""

import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True)


def main():
    lock = json.loads((ROOT / "upstreams.lock.json").read_text())
    components = {item["path"]: item for item in lock["components"]}
    if lock["schema"] != 1 or len(components) != len(lock["components"]):
        raise ValueError("Invalid upstream lock schema or duplicate paths.")

    declarations = git("config", "-f", ".gitmodules", "--get-regexp", r"^submodule\..*\.path$")
    urls = {}
    for line in declarations.splitlines():
        key, path = line.split(maxsplit=1)
        if path in urls:
            raise ValueError(f"Duplicate submodule declaration for {path}.")
        urls[path] = git("config", "-f", ".gitmodules", "--get", key.removesuffix(".path") + ".url").strip()

    gitlinks = {}
    for record in git("ls-files", "--stage", "-z").split("\0"):
        if record.startswith("160000 "):
            metadata, path = record.split("\t", 1)
            _, ref, stage = metadata.split()
            if stage != "0":
                raise ValueError(f"Unresolved submodule conflict for {path}.")
            gitlinks[path] = ref

    if components.keys() != urls.keys() or components.keys() != gitlinks.keys():
        raise ValueError("Submodule paths differ between the lock, .gitmodules and Git index.")

    for path, component in sorted(components.items()):
        if component["ref"] != gitlinks[path] or component["url"] != urls[path]:
            raise ValueError(f"{path} differs from its locked revision or URL.")

    for line in git("submodule", "status").splitlines():
        if line.startswith("-"):
            raise ValueError(f"{line.split()[1]} is uninitialized. Run git submodule update --init --recursive.")
        if not line.startswith(" "):
            raise ValueError(f"{line.split()[1]} is checked out at a different revision.")

    print(f"Verified {len(components)} pinned submodules.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
