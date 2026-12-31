"""Exercise PCP launch authorization and worker handoffs with a private host socket."""

import json
import secrets
import socketserver
import sqlite3
from threading import Thread
import unittest
from uuid import uuid4

if __package__:
    from . import test_dashboard as panel
else:
    import test_dashboard as panel


NODE = "node.example.org"
ADDRESSES = ["8.8.8.8", "2001:4860:4860::8888"]
DOMAIN = "orchard.example.org"
ALIAS = "www." + DOMAIN
SITE = "/sites/" + DOMAIN
LAUNCH = SITE + "/launch"
FIRST, NEXT = "a" * 40, "b" * 64


class SiteLaunchTest(unittest.TestCase):
    sign_in = panel.DashboardTest.sign_in
    enroll_client = panel.DashboardTest.enroll_client

    def start_dashboard(self, env):
        self.key = secrets.token_hex(32)
        self.key_file = self.work / "worker.key"
        self.key_file.write_text(self.key + "\n")
        env.update(PCP_PUBLIC_HOST=NODE, PCP_LAUNCH_KEY_FILE=str(self.key_file),
                   PCP_DIRECTORY_FILE=str(self.work / "directory.json"))
        panel.DashboardTest.start_dashboard(self, env)

    def setUp(self):
        panel.DashboardTest.setUp(self)
        self.op = self.sign_in()
        self.assertEqual(self.op.post("/servers", hostname=NODE, addresses=", ".join(ADDRESSES))[:2],
                         (200, "/servers"))
        self.receipt = self.work / "receipts" / (DOMAIN + ".json")
        self.receipt.parent.mkdir()
        self.packets = []
        self.fail_action = None
        self.drop_action = None
        self.state = dict(domain=DOMAIN, webroot="public_html", active=None, releases=[],
                          user="fixture", php="8.3", certificate_expires="2030")
        test = self

        class Host(socketserver.StreamRequestHandler):
            def handle(self):
                packet = json.loads(self.rfile.readline())
                test.packets.append(packet)
                if packet["action"] == test.drop_action:
                    return
                if packet["action"] == test.fail_action:
                    self.wfile.write(b'{"ok":false,"error":"Host refused the operation."}\n')
                    return
                if packet["action"] in ("launch-stage", "launch-revert"):
                    test.state["publicHttps"] = packet["action"] == "launch-stage"
                test.receipt.write_text(json.dumps(test.state))
                self.wfile.write(b'{"ok":true}\n')

        server = socketserver.UnixStreamServer(str(self.work / "ops.sock"), Host)
        thread = Thread(target=server.serve_forever, args=(.05,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)

    def record(self):
        with sqlite3.connect(self.db) as db:
            db.row_factory = sqlite3.Row
            return db.execute("SELECT * FROM site_launches WHERE domain=?", (DOMAIN,)).fetchone()

    def create(self, setup="public"):
        status, path, body = self.op.post("/sites", domain=DOMAIN, aliases=ALIAS,
                                          setup=setup, webroot="public_html")
        self.assertEqual((status, path), (200, SITE), body[:300])
        self.assertEqual(self.packets, [dict(action="prepare", domain=DOMAIN, webroot="public_html")])
        return body

    def deploy(self, release=FIRST):
        self.state["active"] = release
        self.state["releases"].append(dict(sha=release, installed="today"))
        self.receipt.write_text(json.dumps(self.state))

    def worker(self, action, job=None, *, expected=200, key=None, **fields):
        data = {"action": action}
        if job:
            data.update(id=job["id"], lease=job["lease"])
        status, _, body = panel.Browser(self.base).request(
            "/internal/site-launch", data=json.dumps({**data, **fields}).encode(),
            headers={"Authorization": "Bearer " + (self.key if key is None else key),
                     "Content-Type": "application/json", "Accept": "application/json"})
        self.assertEqual(status, expected, body[:300])
        if expected == 200:
            return json.loads(body)["job" if action == "claim" else "status"]

    def due(self):
        # Advance the scheduler without sleeping or changing the lease.
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE site_launches SET next_at='2000-01-01 00:00:00' WHERE domain=?", (DOMAIN,))

    def test_private_provisioning_requires_operator_confirmation_for_public_setup(self):
        self.create("private")
        self.assertTrue(self.receipt.exists())
        self.assertIsNone(self.record())
        self.assertIsNone(self.worker("claim"))
        self.deploy()
        client, _, _ = self.enroll_client(self.op, "owner", [DOMAIN])
        start = dict(operation="start", release=FIRST, confirmation=DOMAIN)
        self.assertEqual(client.post(LAUNCH, **start)[0], 403)
        self.assertEqual(self.op.request(LAUNCH, fields=start)[0], 419)
        for invalid in (dict(confirmation=ALIAS), dict(release=NEXT), dict(release="")):
            self.op.post(LAUNCH, **{**start, **invalid})
            self.assertIsNone(self.record())
        self.assertEqual(self.op.post(LAUNCH, **start)[:2], (200, SITE))
        job = self.record()
        self.assertEqual(job["status"], "queued")
        status, _, page = client.request(SITE)
        self.assertEqual(status, 200)
        self.assertNotIn(job["token"].encode(), page)
        self.assertNotIn(b'id="site-launch"', page)
        for operation in ("retry", "cancel"):
            self.assertEqual(client.post(LAUNCH, operation=operation, id=job["id"], release=FIRST)[0], 403)
        self.worker("claim", expected=404, key=secrets.token_hex(32))
        self.assertEqual(self.record()["status"], "queued")
        self.op.post(LAUNCH, operation="cancel", id=job["id"])
        self.assertIsNone(self.record())
        self.assertIsNone(self.worker("claim"))
        self.assertEqual(len(self.packets), 1)

    def test_public_setup_waits_for_release_and_dns_then_stages_and_finishes_once(self):
        page = self.create()
        record = self.record()
        self.assertEqual(record["status"], "waiting_release")
        self.assertRegex(record["token"], r"^[0-9a-f]{48}$")
        self.assertIn(("pcp-verification=" + record["token"]).encode(), page)
        for hostname in (DOMAIN, ALIAS):
            self.assertIn(("_pcp-verify." + hostname).encode(), page)
        self.assertEqual(self.worker("claim"), {"deferred": True})
        self.assertIsNone(self.worker("claim"))
        self.deploy()
        self.due()
        job = self.worker("claim")
        self.assertEqual(job["domain"], DOMAIN)
        self.assertEqual(job["aliases"], [ALIAS])
        self.assertEqual(job["addresses"], sorted(ADDRESSES))
        self.assertEqual(job["token"], record["token"])
        self.assertEqual(job["release"], FIRST)
        self.assertIsNone(self.worker("claim"))
        self.worker("issuing", job, lease=str(uuid4()), expected=409)
        self.worker("stage", job, expected=409)
        self.assertEqual(self.worker("status", job), "checking")
        message = "Publish the TXT record for " + ALIAS
        self.assertEqual(self.worker("waiting_dns", job, message=message), "waiting_dns")
        self.assertIn(message.encode(), self.op.request(SITE)[2])
        self.assertIsNone(self.worker("claim"))
        self.assertEqual(len(self.packets), 1)
        self.due()
        retry = self.worker("claim")
        self.assertNotEqual(job["lease"], retry["lease"])
        self.worker("issuing", job, expected=409)
        for action, status in (("issuing", "issuing"), ("stage", "staged"), ("finish", "live")):
            for _ in range(2):
                self.assertEqual(self.worker(action, retry), status)
            self.assertEqual(self.record()["status"], status)
            self.assertIsNone(self.worker("claim"))
        self.assertEqual(self.packets[1:], [
            dict(action=action, id=job["id"], domain=DOMAIN, release=FIRST)
            for action in ("launch-preflight", "launch-stage", "launch-finish")])
        self.worker("failed", retry, expected=409, message="Late failure")
        self.assertEqual(self.record()["status"], "live")
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("select redirect from site_destinations where domain=?", (ALIAS,)).fetchone(),
                             ("https://" + DOMAIN + "/",))
        page = self.op.request(SITE)[2]
        self.assertIn(b"Setup complete", page)
        self.assertNotIn(record["token"].encode(), page)

    def test_unconfirmed_guest_finish_requires_reconciliation(self):
        self.create()
        self.deploy()
        job = self.worker("claim")
        self.worker("issuing", job)
        self.worker("stage", job)
        self.drop_action = "launch-finish"
        self.worker("finish", job, expected=503)
        self.assertEqual(self.worker("status", job), "staged")
        self.drop_action = None
        self.assertEqual(self.worker("finish", job), "live")
        self.assertNotIn("launch-revert", [p["action"] for p in self.packets])

    def test_only_expired_dns_checks_can_be_reclaimed(self):
        self.create()
        self.deploy()
        old = self.worker("claim")
        self.due()
        current = self.worker("claim")
        self.assertEqual(current["id"], old["id"])
        self.assertNotEqual(current["lease"], old["lease"])
        self.assertEqual(self.worker("status", old), "expired")
        self.worker("issuing", old, expected=409)
        self.assertEqual(self.worker("issuing", current), "issuing")
        self.due()
        self.assertIsNone(self.worker("claim"))
        self.fail_action = "launch-stage"
        self.worker("stage", current, expected=409)
        self.assertEqual(self.worker("status", current), "issuing")
        self.assertEqual(self.worker("failed", current, message="Host unavailable."), "failed")
        self.assertEqual([p["action"] for p in self.packets], ["prepare", "launch-preflight", "launch-stage", "launch-revert"])

    def test_changed_release_blocks_promotion_then_retry_and_failed_stage_revert(self):
        self.create()
        self.deploy()
        job = self.worker("claim")
        self.deploy(NEXT)
        self.worker("issuing", job, expected=409)
        self.assertEqual(self.worker("failed", job, message="Release changed."), "failed")
        self.assertEqual(len(self.packets), 1)
        self.op.post(LAUNCH, operation="retry", id=job["id"], release=FIRST)
        self.assertEqual(self.record()["status"], "failed")
        self.op.post(LAUNCH, operation="retry", id=job["id"], release=NEXT)
        retry = self.worker("claim")
        self.assertEqual(retry["release"], NEXT)
        self.assertEqual(self.worker("issuing", retry), "issuing")
        self.assertEqual(self.worker("stage", retry), "staged")
        self.op.post(LAUNCH, operation="cancel", id=job["id"])
        self.assertEqual(self.worker("status", retry), "staged")
        self.assertEqual(self.worker("failed", retry, message="HTTPS probe failed."), "failed")
        self.assertEqual(self.packets[-1], dict(action="launch-revert", domain=DOMAIN, id=job["id"], release=NEXT))
        self.assertFalse(self.state["publicHttps"])
        self.assertIsNone(self.worker("claim"))
        self.assertEqual(self.op.post(SITE + "/archive")[1], "/")
        self.assertIsNone(self.record())

    def test_pending_setup_pins_aliases_destination_and_node_addresses(self):
        self.create()
        self.deploy()
        for path, fields in (("/domains", dict(operation="remove", hostname=ALIAS)),
                             ("/destination", dict(hostname=ALIAS, redirect="https://outside.example.org"))):
            reply = self.op.request(SITE + path, fields={"_token": self.op.token, **fields},
                                    headers={"Accept": "application/json"})
            self.assertEqual(reply[0], 422)
        self.op.post("/servers", hostname=NODE, addresses="1.1.1.1")
        self.assertEqual(self.worker("claim"), {"deferred": True})
        self.assertEqual(self.record()["status"], "failed")
        self.assertIn("addresses changed", self.record()["message"])
        self.assertEqual(len(self.packets), 1)

    def test_disabling_authorizing_operator_stops_pending_job(self):
        self.create()
        self.deploy()
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE pcp_operators SET is_active=0 WHERE id=?", (self.record()["operator"],))
        self.assertEqual(self.worker("claim"), {"deferred": True})
        self.assertEqual(self.record()["status"], "failed")
        self.assertEqual(len(self.packets), 1)

    def test_unpaired_worker_and_failed_prepare_do_not_queue_public_setup(self):
        self.key_file.write_text("invalid")
        self.worker("claim", expected=404)
        self.op.post("/sites", domain=DOMAIN, setup="public")
        self.assertEqual(self.packets, [])
        self.assertIsNone(self.record())
        self.key_file.write_text(self.key)
        self.fail_action = "prepare"
        self.assertIn(b"Host refused the operation.", self.create())
        self.assertFalse(self.receipt.exists())
        self.assertIsNone(self.record())
        self.assertIsNone(self.worker("claim"))
