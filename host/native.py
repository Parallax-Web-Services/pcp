#!/usr/bin/python3
"""Local operator RPC for a preconfigured, loopback Aperture gateway."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import pwd
import re
import socket
import sqlite3
import struct
import subprocess
import sys
import uuid


CONFIG = Path("/etc/pcp-native")
STATE = Path("/var/lib/pcp-native")
APERTURE = Path("/opt/pcp-native/bin/aperture")
SOCKET = Path("/run/pcp-native-ops.sock")
PANEL_SOCKET = Path("/run/pcp-native-panel.sock")
MAX_REQUEST = 4096
SITE = re.compile(r"[a-z][a-z0-9-]{0,47}")
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
KEY = re.compile(r"[A-Za-z0-9_-]{16,96}")
OPERATION = re.compile(r"[a-f0-9]{32}")
HEALTH_PATH = re.compile(r"/[A-Za-z0-9_./-]{0,255}")


class RequestError(Exception):
    pass


class ActivationError(Exception):
    pass


def matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def is_hostname(host):
    return (
        isinstance(host, str) and len(host) <= 253 and "." in host
        and all(LABEL.fullmatch(label) for label in host.split("."))
        and not re.search(r"\.(?:[0-9]+|0x[0-9a-f]*)$", host)
    )


def routes_from(path):
    document = json.loads(path.read_text())
    if not isinstance(document, dict) or set(document) != {"routes"}:
        raise ValueError("Expected a JSON object with a routes map.")
    routes = document["routes"]
    if not isinstance(routes, dict) or len(routes) > 32:
        raise ValueError("Expected up to 32 routes.")
    for host, target in routes.items():
        if (not is_hostname(host) or not isinstance(target, dict)
                or set(target) != {"site", "health_path"}
                or not matches(SITE, target["site"])
                or not matches(HEALTH_PATH, target["health_path"])
                or target["health_path"].startswith("//")):
            raise ValueError(f"Invalid route declaration for {host!r}.")
    return routes


def validate_config(routes_path, pool_path):
    routes = routes_from(routes_path)
    pool = json.loads(pool_path.read_text())
    backends = pool.get("backends") if isinstance(pool, dict) else None
    if not isinstance(backends, list) or not 1 <= len(backends) <= 32:
        raise ValueError("Expected an Aperture pool with 1 to 32 backends.")
    for host, target in routes.items():
        if not any(isinstance(backend, dict) and backend.get("site") == target["site"]
                   for backend in backends):
            raise ValueError(f"The site declared for {host!r} has no backend in the pool.")


class ApertureGateway:
    def __init__(self, binary, registry, pool, admin_port, stream_port):
        self.binary = binary
        self.registry = registry
        self.admin_port = admin_port
        self.stream_port = stream_port
        self.env = {
            "PATH": "/usr/bin:/bin",
            "APERTURE_VHOST_DIR": str(registry),
            "APERTURE_BALANCER_CONFIG": str(pool),
            "APERTURE_ADMIN_PORT": str(admin_port),
        }

    def invoke(self, command, *arguments):
        try:
            return subprocess.run(
                [self.binary, command, *arguments],
                cwd=self.binary.parent, env=self.env, capture_output=True, timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ActivationError("Aperture command could not complete.") from error

    def activate(self, hostname, target):
        site = target["site"]
        # add rejects an existing binding. bind distinguishes the same site from a conflict.
        self.invoke("vhost:add", hostname)
        result = self.invoke("vhost:bind", hostname, "--site", site)
        if result.returncode:
            diagnostic = result.stderr or result.stdout
            print(diagnostic[:1024].decode(errors="replace").strip(), file=sys.stderr)
            raise ActivationError("Aperture could not bind the hostname. Check site readiness and ownership.")
        self.verify(hostname, target)

    def verify(self, hostname, target):
        registry = self.registry.stat()
        request = f"/_aperture/sites/{target['site']}/ready"
        identity = f"{registry.st_dev:x}-{registry.st_ino:x}"
        admin = HTTPConnection("127.0.0.1", self.admin_port, timeout=2)
        stream = HTTPConnection("127.0.0.1", self.stream_port, timeout=3)
        try:
            admin.request("HEAD", request)
            response = admin.getresponse()
            if response.status != 204 or response.getheader("aperture-vhost-registry") != identity:
                raise ActivationError("The configured gateway reports no ready backend for this site.")
            stream.request("GET", target["health_path"], headers={"Host": hostname})
            response = stream.getresponse()
            if not 200 <= response.status < 300:
                raise ActivationError(f"The bound hostname returned HTTP {response.status}.")
        except (HTTPException, OSError) as error:
            raise ActivationError("The configured loopback gateway could not be verified.") from error
        finally:
            stream.close()
            admin.close()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class Operations:
    def __init__(self, state, routes, gateway):
        self.state = state
        self.routes = routes
        self.gateway = gateway

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.state / "operations.sqlite3", timeout=3)
        db.row_factory = sqlite3.Row
        try:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                self.migrate(db)
            elif version != 1:
                raise sqlite3.DatabaseError("Unsupported host operation journal version.")
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def migrate(db):
        with db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("PRAGMA user_version").fetchone()[0] != 0:
                return
            legacy = bool(db.execute("PRAGMA table_info(operations)").fetchall())
            if legacy:
                db.execute("ALTER TABLE operations RENAME TO local_operations")
            db.execute("""
                CREATE TABLE operations (
                    id TEXT PRIMARY KEY, principal TEXT NOT NULL, request_key TEXT NOT NULL,
                    hostname TEXT NOT NULL, site TEXT NOT NULL, health_path TEXT NOT NULL,
                    status TEXT NOT NULL, attempts INTEGER NOT NULL, updated_at TEXT NOT NULL,
                    error TEXT, UNIQUE(principal, request_key)
                )
            """)
            if legacy:
                db.execute("""INSERT INTO operations SELECT id, 'local:' || uid, request_key,
                              hostname, site, health_path, status, attempts, updated_at, error
                              FROM local_operations""")
                db.execute("DROP TABLE local_operations")
            db.execute("CREATE INDEX operations_by_site ON operations(principal, hostname, updated_at)")
            db.execute("PRAGMA user_version = 1")

    @staticmethod
    def receipt(row):
        return {key: row[key] for key in ("id", "hostname", "site", "status", "attempts", "updated_at", "error")}

    def status(self, principal, operation):
        with self.connect() as db:
            row = db.execute(
                "SELECT * FROM operations WHERE id = ? AND principal = ?", (operation, principal),
            ).fetchone()
            if row is None:
                raise RequestError("Unknown operation.")
            return self.receipt(row)

    def inspect(self, principal, hostname):
        target = self.routes.get(hostname)
        with self.connect() as db:
            row = db.execute("""SELECT * FROM operations WHERE principal = ? AND hostname = ?
                                ORDER BY updated_at DESC, rowid DESC LIMIT 1""",
                             (principal, hostname)).fetchone()
        return {
            "site": target["site"] if target else None,
            "operation": self.receipt(row) if row is not None else None,
            "retry_key": row["request_key"] if row is not None and row["status"] != "verified"
            and target and (row["site"], row["health_path"]) == (target["site"], target["health_path"]) else None,
        }

    def activate(self, principal, hostname, request_key):
        target = self.routes.get(hostname)
        if target is None:
            raise RequestError("The hostname is outside the configured routes.")
        with (self.state / "activation.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise RequestError("A host operation is running. Retry with the same key.") from error
            return self.run_activation(principal, hostname, request_key, target)

    def run_activation(self, principal, hostname, request_key, target):
        with self.connect() as db:
            row = db.execute("SELECT * FROM operations WHERE principal = ? AND request_key = ?",
                             (principal, request_key)).fetchone()
            if row is None:
                operation = uuid.uuid4().hex
                db.execute("""INSERT INTO operations
                    (id, principal, request_key, hostname, site, health_path, status, attempts, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'running', 1, ?)""",
                    (operation, principal, request_key, hostname, target["site"], target["health_path"], now()))
            else:
                if (row["hostname"], row["site"], row["health_path"]) != (
                        hostname, target["site"], target["health_path"]):
                    raise RequestError("This key belongs to a different route declaration.")
                if row["status"] == "verified":
                    return self.receipt(row)
                operation = row["id"]
                db.execute("""UPDATE operations SET status = 'running', attempts = attempts + 1,
                              updated_at = ?, error = NULL WHERE id = ?""", (now(), operation))

        # The running receipt is committed before any gateway command. The native
        # binding survives an interrupted reply and the same key resumes verification.
        error = None
        try:
            self.gateway.activate(hostname, target)
        except ActivationError as failure:
            error = str(failure)
        with self.connect() as db:
            db.execute("UPDATE operations SET status = ?, error = ?, updated_at = ? WHERE id = ?",
                       ("retryable" if error else "verified", error, now(), operation))
            row = db.execute("SELECT * FROM operations WHERE id = ?", (operation,)).fetchone()
            return self.receipt(row)


def dispatch(request, uid, operations, panel=False):
    if not isinstance(request, dict):
        raise RequestError("Invalid host request.")
    principal = f"local:{uid}"
    if panel:
        operator = request.pop("operator", None)
        if type(operator) is not int or not 0 < operator <= 2**63 - 1:
            raise RequestError("A dashboard operator ID is required.")
        principal = f"panel:{operator}"
        if request == {"action": "inventory"}:
            return {"hosts": sorted(operations.routes)}
        if (set(request) == {"action", "hostname"} and request["action"] == "inspect"
                and isinstance(request["hostname"], str) and 0 < len(request["hostname"]) <= 253):
            return {"route": operations.inspect(principal, request["hostname"])}
    if (set(request) == {"action", "hostname", "key"} and request["action"] == "activate"
            and is_hostname(request["hostname"]) and matches(KEY, request["key"])):
        return {"operation": operations.activate(principal, request["hostname"], request["key"])}
    if (set(request) == {"action", "id"} and request["action"] == "status"
            and matches(OPERATION, request["id"])):
        return {"operation": operations.status(principal, request["id"])}
    raise RequestError("Invalid host request.")


def rpc(connection, operator_uid, operations, panel=False):
    connection.settimeout(5)
    credentials = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    _, uid, _ = struct.unpack("3i", credentials)
    try:
        if uid != operator_uid:
            raise RequestError("This local identity cannot operate the gateway.")
        with connection.makefile("rb") as request:
            line = request.readline(MAX_REQUEST + 1)
        if len(line) > MAX_REQUEST or not line.endswith(b"\n"):
            raise RequestError("Invalid host request size.")
        result = dispatch(json.loads(line), uid, operations, panel=panel)
        reply = {"ok": True, **result}
    except (RequestError, json.JSONDecodeError, UnicodeError, RecursionError) as error:
        reply = {"ok": False, "error": str(error) if isinstance(error, RequestError) else "Invalid JSON request."}
    except (OSError, sqlite3.Error) as error:
        print(f"Host operation failed: {error}", file=sys.stderr)
        reply = {"ok": False, "error": "The host operation could not complete."}
    connection.sendall(json.dumps(reply).encode() + b"\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, default=SOCKET)
    commands = parser.add_subparsers(dest="action", required=True)
    activate = commands.add_parser("activate")
    activate.add_argument("hostname")
    activate.add_argument("--key", required=True)
    commands.add_parser("status").add_argument("id")
    check = commands.add_parser("validate")
    check.add_argument("sites", type=Path)
    check.add_argument("pool", type=Path)
    commands.add_parser("rpc")
    args = parser.parse_args()
    if args.action == "validate":
        validate_config(args.sites, args.pool)
        return 0
    if args.action == "rpc":
        routes = routes_from(CONFIG / "sites.json")
        gateway = ApertureGateway(APERTURE, STATE / "vhosts", CONFIG / "pool.json", 18081, 18080)
        os.umask(0o077)
        with socket.fromfd(0, socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            panel = connection.getsockname() == str(PANEL_SOCKET)
            uid = pwd.getpwnam("pcp-panel").pw_uid if panel else 0
            rpc(connection, uid, Operations(STATE / "operations", routes, gateway), panel=panel)
        return 0

    payload = {"action": args.action}
    if args.action == "activate":
        payload.update(hostname=args.hostname, key=args.key)
    else:
        payload["id"] = args.id
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(25)
        connection.connect(str(args.socket))
        connection.sendall(json.dumps(payload).encode() + b"\n")
        with connection.makefile("rb") as reply:
            response = json.loads(reply.readline(MAX_REQUEST))
    print(json.dumps(response, indent=2))
    if not response["ok"]:
        return 1
    return 2 if args.action == "activate" and response["operation"]["status"] == "retryable" else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as failure:
        sys.exit(str(failure))
