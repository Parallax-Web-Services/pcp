"""Exercise operator and client deployment workflows against a private host socket."""

import json
import socket
import sqlite3
import subprocess
from threading import Event, Thread
import unittest

if __package__:
    from . import test_dashboard as panel
else:
    import test_dashboard as panel

DOMAIN = "orchard.example"
SITE = "/sites/" + DOMAIN
TAB = SITE + "?tab=deployments"
ACTION = SITE + "/deployments"
FIRST, NEXT, BROKEN = "a" * 40, "b" * 40, "c" * 40
REPO = "acme/private-website"
BRANCH = "release/production"


class DeploymentDashboard(unittest.TestCase):
    setUp = panel.DashboardTest.setUp
    start_dashboard = panel.DashboardTest.start_dashboard
    sign_in = panel.DashboardTest.sign_in
    enroll_client = panel.DashboardTest.enroll_client

    def start(self):
        self.head = FIRST
        self.packets = []
        self.state = dict(domain=DOMAIN, active=None, releases=[], php="8.3", webroot="public",
                          certificate_expires="Jan 1 2030", user="fixture")
        (self.work / "receipts").mkdir()
        self.publish()
        server = socket.socket(socket.AF_UNIX)
        server.bind(str(self.work / "ops.sock"))
        server.listen()
        server.settimeout(.1)
        done = Event()

        def serve():
            with server:
                while not done.is_set():
                    try:
                        conn, _ = server.accept()
                    except socket.timeout:
                        continue
                    with conn, conn.makefile("rb") as stream:
                        data = json.loads(stream.readline())
                        self.packets.append(data)
                        result = self.reply(data)
                        self.publish()
                        conn.sendall((json.dumps(result) + "\n").encode())

        thread = Thread(target=serve, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(done.set)
        self.op = self.sign_in()
        self.assertIn(b"Connect repository", self.op.request(TAB)[2])

    def publish(self):
        (self.work / "receipts" / (DOMAIN + ".json")).write_text(json.dumps(self.state))

    def reply(self, data):
        config = self.state.setdefault("deployment", {"path": "", "events": [], "last_check": None})
        if data["action"] == "github-head":
            return {"ok": True, "head": self.head}
        if data["action"] == "health-path":
            config["path"] = data["path"]
        elif data["action"] == "github-deploy":
            if data["release"] == BROKEN:
                config["events"].insert(0, dict(at="2026-12-31T00:00:00Z", source="github",
                    status="rolled_back", previous=NEXT, release=BROKEN, message="HTTP 503. Previous release restored."))
                return {"ok": False, "error": "Previous release restored."}
            self.state["active"] = data["release"]
            self.state["releases"].append({"sha": data["release"], "installed": "today"})
        if self.state["active"] and config["path"]:
            config["last_check"] = dict(at="2026-12-31T00:00:00Z", ok=True, http=204,
                                        message="HTTP 204.", release=self.state["active"])
        return {"ok": True}

    def post(self, operation, **values):
        if hasattr(self, "id"):
            values.setdefault("connection", self.id)
        reply = self.op.post(ACTION, operation=operation, **values)
        self.assertEqual(reply[0], 200, reply[2][:300])
        return reply[2]

    def record(self):
        with sqlite3.connect(self.db) as db:
            db.row_factory = sqlite3.Row
            return db.execute("select * from github_deployments where domain=?", (DOMAIN,)).fetchone()

    def connect(self):
        self.assertIn(REPO.encode(), self.post("connect", repository=REPO, branch=BRANCH))
        self.id = self.record()["id"]
        self.assertEqual(self.packets, [dict(action="github-head", domain=DOMAIN, repository=REPO, branch=BRANCH)])
        self.assertIsNone(self.state["active"])

    def poll(self, expected=0):
        proc = subprocess.run(["php", "artisan", "pcp:github-poll"], cwd=panel.ROOT,
                              env=self.env, capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)

    def enable(self):
        self.post("deploy", previous="empty", release=FIRST)
        self.assertFalse(self.record()["automatic"])
        self.assertIn(b"verify its health", self.post("automatic", enabled=1))
        self.post("health", path="/up")
        self.assertIn(b"passed its health check", self.post("check"))
        self.post("automatic", enabled=1)
        self.assertTrue(self.record()["automatic"])

    def test_manual_review_then_automatic_deploy_and_failed_release_not_replayed(self):
        self.start()
        self.connect()
        self.assertIn(b"changed", self.post("deploy", previous="empty", release=NEXT))
        self.assertIn(b"changed", self.post("deploy", previous=FIRST, release=FIRST))
        self.assertIn(b"changed", self.post("disconnect", connection="stale"))
        self.assertEqual(len(self.packets), 1)
        self.enable()
        self.head = NEXT
        self.poll()
        self.assertEqual(self.packets[-1], dict(action="github-deploy", domain=DOMAIN, repository=REPO,
            branch=BRANCH, release=NEXT, previous=FIRST, health_path="/up"))
        self.assertEqual(self.record()["last_deployed"], NEXT)
        self.poll()
        self.assertEqual(self.packets[-1]["action"], "github-head")
        self.head = BROKEN
        self.poll(1)
        self.assertFalse(self.record()["automatic"])
        self.assertEqual(self.record()["attempted"], BROKEN)
        self.assertEqual(self.record()["last_deployed"], NEXT)
        self.assertIn(b"Rolled back", self.op.request(TAB)[2])
        count = len(self.packets)
        self.poll()
        self.assertEqual(len(self.packets), count)
        self.assertIn(b"GitHub disconnected", self.post("disconnect"))
        self.assertIsNone(self.record())

    def test_permissions_archive_and_deletion(self):
        self.start()
        self.connect()
        self.enable()
        client, _, _ = self.enroll_client(self.op, "customer", [DOMAIN])
        body = client.request(TAB)[2]
        self.assertIn(b"Deployment history", body)
        self.assertNotIn(REPO.encode(), body)
        self.assertNotIn(b"Save path", body)
        count = len(self.packets)
        for operation in ("connect", "refresh", "health", "check", "deploy", "automatic", "disconnect"):
            self.assertEqual(client.post(ACTION, operation=operation, connection=self.id)[0], 403)
        self.assertEqual(self.op.request(ACTION, fields={"operation": "check"})[0], 419)
        self.assertEqual(self.op.post(SITE + "/archive")[1], "/")
        self.assertFalse(self.record()["automatic"])
        self.assertEqual(self.op.post(ACTION, operation="check")[0], 404)
        self.poll()
        self.assertEqual(len(self.packets), count)
        self.op.post(SITE + "/archive/1", _method="DELETE", confirmation=DOMAIN)
        self.assertIsNone(self.record())

    def test_health_disable_and_operator_rollback_pause_polling(self):
        self.start()
        self.connect()
        self.enable()
        self.post("health", path="")
        self.assertFalse(self.record()["automatic"])
        self.post("health", path="/")
        self.post("automatic", enabled=1)
        self.assertTrue(self.record()["automatic"])
        self.state["active"] = "d" * 64
        self.publish()
        self.head = NEXT
        count = len(self.packets)
        self.poll()
        self.assertEqual(len(self.packets), count)
        self.assertFalse(self.record()["automatic"])
        self.assertIn(b"Automatic deployments paused", self.op.request(TAB)[2])
        self.assertIn(NEXT.encode(), self.post("refresh"))
        self.assertNotEqual(self.state["active"], NEXT)
