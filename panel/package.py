"""Portable, offline PHP/MySQL site package shared by the packer and host."""

import hashlib
from pathlib import PurePosixPath
import tarfile

FORMAT = "parachute.site-package.v1"
FILES = ("code.tar", "database.sql", "uploads.tar")


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as data:
        for block in iter(lambda: data.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def safe_name(member):
    name = PurePosixPath(member.name)
    if (
        name.is_absolute()
        or ".." in name.parts
        or ".git" in name.parts
        or "\\" in member.name
        or not (member.isdir() or member.isreg())
    ):
        raise ValueError("The archive contains a link, special file, or unsafe path.")
    return name


def check_archives(folder, webroot):
    has_index = False
    for filename in ("code.tar", "uploads.tar"):
        seen = set()
        with tarfile.open(folder / filename, "r:") as archive:
            for member in archive:
                name = safe_name(member)
                if name in seen:
                    raise ValueError(f"Duplicate file or directory in {filename}.")
                seen.add(name)
                if (
                    filename == "code.tar"
                    and member.isreg()
                    and str(name) in {webroot + "/index.php", webroot + "/index.html"}
                ):
                    has_index = True
    if not has_index:
        raise ValueError(
            f"The Git project needs index.php or index.html in {webroot}/."
        )
