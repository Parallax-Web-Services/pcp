"""File operations on the pilot's immutable, operator-owned web releases."""

import base64
import hashlib
import json
import os
from pathlib import Path
import pwd
import shutil
import stat
import tempfile

import releases
import siteconfig as host
from schedules import require_scripts

MAX_UPLOAD = 4 * 1024 * 1024
MAX_READ = 8 * 1024 * 1024
MAX_EDIT = 256 * 1024
PAGE = 80


def parts(value, *, empty=False):
    if empty and value == "":
        return ()
    if not isinstance(value, str) or len(value.encode()) > 1024:
        raise ValueError("Invalid file path.")
    names = value.split("/")
    if len(names) > 40 or any(
        not name or name != name.strip() or name.startswith(".")
        or name.lower() == "wp-config.php" or "\\" in name
        or len(name.encode()) > 255 or not name.isprintable()
        for name in names
    ):
        raise ValueError("Choose a relative path without hidden, protected or invalid names.")
    return tuple(names)


def check(path, *, directory=False):
    try:
        info = path.lstat()
    except FileNotFoundError as error:
        raise ValueError("That file or folder does not exist in the release.") from error
    if (info.st_uid != os.geteuid() or info.st_mode & 0o022
            or not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))):
        raise ValueError("Only protected release files and folders can be managed.")
    return info


def locate(root, names, *, new=False):
    check(root, directory=True)
    path = root
    for name in names[:-1]:
        path /= name
        check(path, directory=True)
    if not names:
        return root
    path /= names[-1]
    if new:
        if os.path.lexists(path):
            raise ValueError("That name is already in use.")
    else:
        if not os.path.lexists(path):
            raise ValueError("That file or folder does not exist in the release.")
        check(path, directory=stat.S_ISDIR(path.lstat().st_mode))
    return path


def listing(root, names, query, page):
    if not isinstance(query, str) or len(query) > 128 or type(page) is not int or not 1 <= page <= 100000:
        raise ValueError("Invalid search or page.")
    entries = []
    if root is not None:
        folder = locate(root, names)
        check(folder, directory=True)
        for path in folder.iterdir():
            try:
                parts("/".join((*names, path.name)))
                directory = stat.S_ISDIR(path.lstat().st_mode)
                info = check(path, directory=directory)
            except ValueError:
                continue  # Includes the WordPress link into the writable uploads tree.
            if query.casefold() in path.name.casefold():
                entries.append({"name": path.name, "folder": directory,
                                "bytes": info.st_size, "modified": int(info.st_mtime)})
    entries.sort(key=lambda item: (not item["folder"], item["name"].casefold(), item["name"]))
    start = (page - 1) * PAGE
    return {"items": entries[start:start + PAGE], "total": len(entries), "pageSize": PAGE}


def read_file(path, limit):
    if check(path).st_size > limit:
        raise ValueError(f"This file exceeds the {limit // 1024:,} KiB limit for this action.")
    return path.read_bytes()


def clone(source, target, media):
    """Link unchanged immutable files. Never open a shared inode for writing."""
    info = check(source, directory=True)
    target.mkdir()
    os.chown(target, -1, info.st_gid)
    shutil.copystat(source, target)
    for item in source.iterdir():
        dest = target / item.name
        if item.is_symlink() and item == media:
            dest.symlink_to(os.readlink(item), target_is_directory=True)
        elif stat.S_ISDIR(item.lstat().st_mode):
            clone(item, dest, media)
        else:
            check(item)
            os.link(item, dest, follow_symlinks=False)


def create(path, data, gid):
    if data is None:
        path.mkdir(mode=0o750)
        path.chmod(0o750)
    else:
        with path.open("xb") as output:
            output.write(data)
        path.chmod(0o640)
    os.chown(path, -1, gid)
    host.grant_web(path, "r-x" if data is None else "r--")


def change(root, req, names, gid):
    op = req["op"]
    path = locate(root, names, new=op in ("create", "upload", "mkdir"))
    if op == "mkdir":
        create(path, None, gid)
    elif op in ("move", "copy"):
        target = locate(root, parts(req["destination"]), new=True)
        if op == "copy":
            create(target, read_file(path, MAX_READ), gid)
        else:
            if path in target.parents:
                raise ValueError("A folder cannot be moved inside itself.")
            path.rename(target)
    elif op == "delete":
        if path.is_dir():
            if any(path.iterdir()):
                raise ValueError("Only empty folders can be deleted.")
            path.rmdir()
        else:
            path.unlink()
    else:
        if not isinstance(req["data"], str):
            raise ValueError("Invalid file data.")
        data = base64.b64decode(req["data"], validate=True)
        if len(data) > (MAX_UPLOAD if op == "upload" else MAX_EDIT):
            raise ValueError("This file is too large.")
        if op != "upload":
            data.decode("utf-8")
            if b"\0" in data:
                raise ValueError("Only UTF-8 text can be edited.")
        if op == "save":
            original = read_file(path, MAX_EDIT)
            original.decode("utf-8")
            if b"\0" in original:
                raise ValueError("Binary files cannot be edited.")
            # Browser forms submit CRLF even for a Unix file.
            data = data.replace(b"\r\n", b"\n")
            if b"\r\n" in original and b"\n" not in original.replace(b"\r\n", b""):
                data = data.replace(b"\n", b"\r\n")
            path.unlink()
        create(path, data, gid)


def handle(domain, req):
    fields = {"list": {"page", "query"}, "read": set(), "upload": {"data"},
              "create": {"data"}, "save": {"data"}, "mkdir": set(),
              "move": {"destination"}, "copy": {"destination"}, "delete": set()}
    if not isinstance(req, dict) or not isinstance(req.get("op"), str) or req["op"] not in fields:
        raise ValueError("Invalid file action.")
    op = req["op"]
    if set(req) != ({"op", "path", "release"} | fields[op]):
        raise ValueError("Invalid file request.")
    spec = host.spec_for(domain)
    if spec["webroot"] not in host.WEBROOTS or not (host.REGISTRY / domain / "ready").is_file():
        raise ValueError("Prepare the private site first.")
    home = host.HOMES / domain
    parent = home / "releases"
    check(home, directory=True)
    check(parent, directory=True)
    registry = host.REGISTRY / domain
    if (registry / "restore-intent").exists() and not (registry / "restored-from").exists():
        raise ValueError("Finish restoring this site before using the file manager.")
    active = host.active_release(domain)
    if (active or "empty") != req["release"]:
        raise ValueError("The active release changed. Reload the file manager before continuing.")
    names = parts(req["path"], empty=op == "list")
    source = parent / active if active else None
    if source is not None:
        check(source, directory=True)
    root = source / spec["webroot"] if source else None
    if not active and names not in ((), ("index.php",), ("index.html",)):
        raise ValueError("Start this site with index.html or index.php.")
    if op == "list":
        return listing(root, names, req["query"], req["page"])
    if op == "read":
        if not active:
            raise ValueError("The site does not have an active release.")
        data = read_file(locate(root, names), MAX_READ)
        return {"data": base64.b64encode(data).decode("ascii")}
    if not active and (op not in ("upload", "create") or "wordpressPrefix" in spec):
        raise ValueError("Finish deploying this site first.")

    # The caller holds the same host lock as deploy, restore and activate.
    gid = pwd.getpwnam(spec["user"]).pw_gid
    release = hashlib.sha256(b"pcp-files-v1\0" + json.dumps(req, sort_keys=True).encode()).hexdigest()
    with tempfile.TemporaryDirectory(dir=parent) as work:
        tree = Path(work) / "release"
        public = tree / spec["webroot"]
        if source:
            media = root / "wp-content/uploads" if "wordpressPrefix" in spec else None
            clone(source, tree, media)
        else:
            for directory in (tree, public):
                create(directory, None, gid)
            host.grant_web(tree, "--x")
        change(public, req, names, gid)
        if not any((public / name).is_file() for name in ("index.html", "index.php")):
            raise ValueError("Keep an index.html or index.php in the website root.")
        if "wordpressPrefix" in spec and (not (public / "wp-settings.php").is_file()
                                         or not (public / "wp-content/uploads").is_symlink()):
            raise ValueError("Keep the WordPress core and uploads path in place.")
        require_scripts(domain, tree)
        if not (parent / release).exists():
            os.utime(tree)
            tree.rename(parent / release)
    releases.activate(domain, release, source="files")
    return {"release": release}
