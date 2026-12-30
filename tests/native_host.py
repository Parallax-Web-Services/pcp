#!/usr/bin/env python3
"""Exercise a staged PCP installation and its RPC against the pinned gateway."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from multiprocessing import Process
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile

from aperture_preview import expect, free_ports, get, plan, running, wait_for


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from host.native import ActivationError, ApertureGateway, Operations, routes_from, rpc

HOST = "native.pcp.test"
ALIAS = "resume.pcp.test"
PREVIOUS_OPERATION = "a" * 32


def exchange(operations, payload, uid, panel=False):
    first, second = socket.socketpair()
    with first, second, ThreadPoolExecutor(max_workers=1) as worker:
        job = worker.submit(rpc, first, uid, operations, panel)
        second.sendall(json.dumps(payload).encode() + b"\n")
        with second.makefile("rb") as reply:
            result = json.loads(reply.readline())
        job.result()
        return result


class InterruptedGateway(ApertureGateway):
    def activate(self, hostname, target):
        super().activate(hostname, target)
        os._exit(77)


def seed_previous_journal(state, uid):
    with sqlite3.connect(state / "operations.sqlite3") as db:
        db.execute("""CREATE TABLE operations (
            id TEXT PRIMARY KEY, uid INTEGER NOT NULL, request_key TEXT NOT NULL,
            hostname TEXT NOT NULL, site TEXT NOT NULL, health_path TEXT NOT NULL,
            status TEXT NOT NULL, attempts INTEGER NOT NULL, updated_at TEXT NOT NULL,
            error TEXT, UNIQUE(uid, request_key)
        )""")
        db.execute("""INSERT INTO operations VALUES
            (?, ?, 'earlier-activation', 'earlier.pcp.test', 'earlier', '/index.html',
             'verified', 1, '2026-12-08T00:00:00+00:00', NULL)""", (PREVIOUS_OPERATION, uid))


def verify(binaries, work):
    stream_port, admin_port, origin_port = free_ports(3)
    public = work / "public"
    public.mkdir()
    (public / "index.html").write_text("PCP native test\n")
    pool, sites = work / "pool.json", work / "sites.json"
    plan_output = plan("static", "landing", HOST, f"127.0.0.1:{origin_port}")
    pool.write_text(json.dumps({"mode": "round_robin", "backends": [plan_output["backend_fragment"]]}))
    sites.write_text(json.dumps({"routes": {
        host: {"site": "landing", "health_path": "/index.html"} for host in (HOST, ALIAS)
    }}))
    stage = work / "stage"
    stage.mkdir()
    installer = ["bash", ROOT / "ops/native/install.sh", binaries / "aperture",
                 pool, sites, "--stage", stage]
    subprocess.run(installer, check=True, timeout=10)
    state = stage / "var/lib/pcp-native"
    registry = state / "vhosts"
    journal = state / "operations"
    installed = stage / "opt/pcp-native/bin/aperture"
    routes = routes_from(stage / "etc/pcp-native/sites.json")
    parameters = (installed, registry, stage / "etc/pcp-native/pool.json", admin_port, stream_port)
    gateway = ApertureGateway(*parameters)
    operations = Operations(journal, routes, gateway)
    uid = os.getuid()
    seed_previous_journal(journal, uid)
    previous = {"action": "status", "id": PREVIOUS_OPERATION}
    expect(exchange(operations, previous, uid)["operation"]["status"], "verified")
    expect(exchange(operations, {**previous, "operator": 1}, uid, panel=True)["ok"], False)
    activate = {"action": "activate", "hostname": HOST, "key": "native-test-key-01"}
    expect(exchange(operations, activate, uid + 1)["ok"], False)
    expect(exchange(operations, {**activate, "hostname": "other.pcp.test"}, uid)["ok"], False)
    expect(exchange(operations, {**activate, "command": "/bin/sh"}, uid)["ok"], False)
    inventory = {"action": "inventory", "operator": 1}
    expect(exchange(operations, inventory, uid)["ok"], False)
    expect(exchange(operations, inventory, uid + 1, panel=True)["ok"], False)
    expect(exchange(operations, inventory, uid, panel=True)["hosts"], [HOST, ALIAS])
    expect(list(registry.iterdir()), [])

    env = {
        **gateway.env,
        "APERTURE_STREAM_PORT": str(stream_port),
        "APERTURE_STREAM_BIND": "127.0.0.1",
    }
    with running([installed], work, env) as server:
        wait_for(lambda: get(admin_port, "127.0.0.1", "/healthz")[0] == 200,
                 "gateway administration", server)
        pending = exchange(operations, activate, uid)["operation"]
        expect(pending["status"], "retryable")
        expect(b"is parked" in get(stream_port, HOST)[1], True)

        with running([binaries / "aperture-static", public, "--port", str(origin_port)], work, env) as origin:
            def ready():
                try:
                    gateway.verify(HOST, {"site": "landing", "health_path": "/"})
                    return True
                except ActivationError:
                    return False

            wait_for(ready, "ready origin", origin)
            result = exchange(operations, activate, uid)["operation"]
            expect((result["id"], result["status"], result["attempts"]), (pending["id"], "verified", 2))
            expect(get(stream_port, HOST), (200, b"PCP native test\n"))
            expect(exchange(operations, activate, uid)["operation"], result)
            expect(exchange(operations, {**activate, "hostname": ALIAS}, uid)["ok"], False)

            recover = {**activate, "hostname": ALIAS, "key": "native-test-key-02"}
            interrupted = Operations(journal, routes, InterruptedGateway(*parameters))
            child = Process(target=interrupted.activate, args=(f"local:{uid}", ALIAS, recover["key"]))
            child.start()
            child.join(20)
            if child.is_alive():
                child.kill()
                child.join()
            expect(child.exitcode, 77)
            expect(get(stream_port, ALIAS), (200, b"PCP native test\n"))
            with operations.connect() as db:
                row = db.execute("SELECT id, status FROM operations WHERE hostname = ?", (ALIAS,)).fetchone()
                operation_id = row["id"]
                expect(row["status"], "running")
            resumed = exchange(Operations(journal, routes, gateway), recover, uid)["operation"]
            expect((resumed["id"], resumed["status"], resumed["attempts"]), (operation_id, "verified", 2))

            panel_activate = {**activate, "operator": 1}
            panel = exchange(operations, panel_activate, uid, panel=True)["operation"]
            expect(panel["status"], "verified")
            expect(panel["id"] == result["id"], False)
            expect(exchange(operations, panel_activate, uid, panel=True)["operation"], panel)
            status = {"action": "status", "id": panel["id"], "operator": 1}
            expect(exchange(operations, status, uid, panel=True)["operation"], panel)
            expect(exchange(operations, {**status, "operator": 2}, uid, panel=True)["ok"], False)
            expect(exchange(operations, {**status, "id": result["id"]}, uid, panel=True)["ok"], False)

    subprocess.run(installer, check=True, timeout=10)
    expect(exchange(operations, {"action": "status", "id": result["id"]}, uid)["operation"], result)
    expect((registry / HOST / "site").read_text(), "landing")
    sites.write_text('{"routes":{}}')
    conflict = subprocess.run(installer, capture_output=True, timeout=10)
    expect(conflict.returncode, 1)
    expect(routes_from(stage / "etc/pcp-native/sites.json"), routes)
    print("Native host proof passed: journal upgrade, principal isolation, readiness, retries and repeat install.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin-dir", type=Path, default=ROOT / "upstream/aperture/target/debug")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="pcp-native-", dir="/tmp") as directory:
        verify(args.bin_dir.resolve(), Path(directory))
