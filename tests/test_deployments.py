"""Release journal, trusted preview checks and recovery on a disposable host."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))
import deployments
import releases
import schedules
import siteconfig as host

SITE = "orchard.example"
FIRST, NEXT = "a" * 40, "b" * 64


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for module in (host, releases, schedules):
            for key, folder in (("ROOT", "."), ("REGISTRY", "sites"), ("HOMES", "homes"),
                                ("STATUS", "status"), ("BACKUPS", "backups")):
                if hasattr(module, key):
                    change = patch.object(module, key, root / folder)
                    change.start()
                    self.addCleanup(change.stop)
        self.home = host.HOMES / SITE
        self.registry = host.REGISTRY / SITE
        self.registry.mkdir(parents=True)
        for sha in (FIRST, NEXT):
            (self.home / "releases" / sha).mkdir(parents=True)
        host.STATUS.mkdir()
        (self.registry / "spec.json").write_text(json.dumps({"domain": SITE, "webroot": "public"}))
        (self.registry / "ready").touch()
        self.path = self.registry / "deployment.json"
        self.receipt = host.STATUS / (SITE + ".json")
        change = patch.object(releases, "sync_origin")
        self.sync = change.start()
        self.addCleanup(change.stop)
        # No production preview or web service. Only the TLS test generates a private CA.
        expiry = patch.object(host, "run", return_value=subprocess.CompletedProcess(
            args=[], returncode=0, stdout="notAfter=Jan 1 2030 GMT"))
        expiry.start()
        self.addCleanup(expiry.stop)
        self.expiry = expiry

    def assert_current(self, sha, status):
        self.assertEqual(host.active_release(SITE), sha)
        receipt = host.read(self.receipt)
        self.assertEqual(receipt["active"], sha)
        self.assertEqual(receipt["deployment"], deployments.state(SITE))
        event = receipt["deployment"]["events"][0]
        self.assertEqual(event["status"], status)
        return event

    def test_history_is_bounded_and_persists_across_receipt_refreshes(self):
        self.assertEqual(host.publish(SITE)["deployment"], {"path": "", "last_check": None, "events": []})
        with patch.object(deployments, "probe", side_effect=AssertionError("No checks configured")):
            for index in range(33):
                releases.activate(SITE, FIRST if index % 2 == 0 else NEXT, source="files")
        data = host.publish(SITE)["deployment"]
        self.assertEqual(len(data["events"]), 30)
        self.assertEqual(data["events"][0]["release"], FIRST)
        self.assertEqual(data["events"][0]["previous"], NEXT)
        self.assertEqual(data["events"][0]["source"], "files")
        self.assertEqual(data["events"][-1]["release"], NEXT)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_path_and_policy_validation(self):
        for bad in (None, 1, [], "/.env", "//a", "/b//c", "/a/../b", "/./b", "/a\\b", "/b%2F",
                    "/q?", "/q#title", "https://other.test", " /a", "/a\n", "/" + "a" * 256,
                    "/_pcp_aperture_ready"):
            with self.subTest(path=bad), self.assertRaises(ValueError):
                deployments.configure(SITE, bad)
        with self.assertRaisesRegex(ValueError, "Activate a release"):
            deployments.check(SITE)
        deployments.configure(SITE, "/health/v2/ready.json")
        self.path.chmod(0o666)
        with self.assertRaisesRegex(ValueError, "protected"):
            releases.activate(SITE, FIRST)
        self.path.unlink()
        self.path.symlink_to(self.registry / "spec.json")
        with self.assertRaisesRegex(ValueError, "protected"):
            releases.activate(SITE, FIRST)
        self.assertIsNone(host.active_release(SITE))

    def test_failed_manual_check_updates_current_health_without_switching(self):
        deployments.configure(SITE, "/health")
        with patch.object(deployments.subprocess, "run", side_effect=[
            subprocess.CompletedProcess([], 0, "200"), subprocess.CompletedProcess([], 0, "503"),
        ]):
            releases.activate(SITE, FIRST)
            with self.assertRaisesRegex(ValueError, "HTTP 503"):
                deployments.check(SITE)
        self.assert_current(FIRST, "activated")
        deployment = host.read(self.receipt)["deployment"]
        self.assertEqual(len(deployment["events"]), 1)
        self.assertFalse(deployment["last_check"]["ok"])
        self.assertEqual(deployment["last_check"]["release"], FIRST)
        self.assertEqual(deployment["last_check"]["http"], 503)

    def test_first_release_withdrawn_on_timeout(self):
        deployments.configure(SITE, "/up")
        with patch.object(deployments.subprocess, "run", side_effect=subprocess.TimeoutExpired("secret", 6)):
            with self.assertRaisesRegex(ValueError, "First release withdrawn"):
                releases.activate(SITE, FIRST, source="github")
        event = self.assert_current(None, "failed")
        self.assertIsNone(event["http"])
        self.assertEqual(event["source"], "github")
        self.assertNotIn("secret", self.receipt.read_text())
        self.assertFalse(os.path.lexists(self.home / "current"))

    def test_sync_failure_reverts_link_before_resynchronizing(self):
        releases.activate(SITE, FIRST)
        seen = []

        def sync(domain):
            seen.append(host.active_release(domain))
            if seen[-1] == NEXT:
                raise OSError("private worker output")
        self.sync.side_effect = sync
        with self.assertRaisesRegex(ValueError, "Previous release restored"):
            releases.activate(SITE, NEXT)
        event = self.assert_current(FIRST, "rolled_back")
        self.assertEqual((event["release"], event["previous"]), (NEXT, FIRST))
        self.assertEqual(seen, [NEXT, FIRST])
        self.assertNotIn("private worker output", self.path.read_text())

    def test_publish_failure_does_not_leave_success_in_journal(self):
        releases.activate(SITE, FIRST)
        def fail_candidate(domain):
            if host.active_release(domain) == NEXT:
                raise OSError("disk")
            return host.publish(domain)

        with patch.object(releases, "publish", side_effect=fail_candidate) as publish:
            with self.assertRaisesRegex(ValueError, "Previous release restored"):
                releases.activate(SITE, NEXT)
        self.assertEqual(publish.call_count, 2)
        events = deployments.state(SITE)["events"]
        self.assertEqual([e["status"] for e in events], ["rolled_back", "activated"])
        self.assert_current(FIRST, "rolled_back")

    def test_failed_restore_reports_the_actual_active_link(self):
        releases.activate(SITE, FIRST)
        self.sync.side_effect = RuntimeError("configuration failure")
        point = releases.switch_release

        def fail_previous(home, release):
            if release == FIRST:
                raise OSError("storage error")
            point(home, release)
        with patch.object(releases, "switch_release", side_effect=fail_previous):
            with self.assertRaisesRegex(ValueError, "Could not restore"):
                releases.activate(SITE, NEXT)
        self.assert_current(NEXT, "rollback_failed")

    def test_failed_rollback_health_is_not_reported_as_success(self):
        deployments.configure(SITE, "/up")

        def answer(code):
            return subprocess.CompletedProcess([], 0, str(code))
        with patch.object(deployments.subprocess, "run", side_effect=[answer(200), answer(502), answer(503)]):
            releases.activate(SITE, FIRST)
            with self.assertRaisesRegex(ValueError, "Health verification failed"):
                releases.activate(SITE, NEXT)
        event = self.assert_current(FIRST, "rollback_failed")
        self.assertEqual(event["http"], 502)
        self.assertEqual(deployments.state(SITE)["last_check"]["http"], 503)

    def test_real_https_check_pins_loopback_and_refuses_redirects(self):
        self.expiry.stop()
        host.issue_cert(SITE)
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                requests.append((self.headers["Host"], self.path))
                code = 204 if host.active_release(SITE) == FIRST else 503
                if self.path == "/redirect":
                    code = 302
                self.send_response(code)
                self.send_header("Content-Length", "0")
                if code == 302:
                    self.send_header("Location", "/up")
                self.end_headers()

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(self.registry / "preview.crt", self.registry / "preview.key")
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        with patch.object(deployments, "PREVIEW_PORT", server.server_port):
            releases.activate(SITE, FIRST)
            deployments.configure(SITE, "/up")
            self.assertEqual(requests, [(SITE + ":8443", "/up")])
            with self.assertRaisesRegex(ValueError, "HTTP 302"):
                deployments.configure(SITE, "/redirect")
            self.assertEqual(len(requests), 2)
            self.assertEqual(deployments.state(SITE)["path"], "/up")
            with self.assertRaisesRegex(ValueError, "HTTP 503"):
                releases.activate(SITE, NEXT, source="github")
            event = self.assert_current(FIRST, "rolled_back")
            self.assertEqual(event["http"], 503)
            self.assertEqual(event["source"], "github")
            self.assertEqual(deployments.state(SITE)["last_check"]["http"], 204)
            self.assertEqual(len(requests), 4)
            spec = host.spec_for(SITE)
            (self.registry / "spec.json").write_text(json.dumps({**spec, "publicHttps": True}))
            deployments.check(SITE)
            self.assertEqual(requests[-1], (SITE, "/up"))
            deployments.configure(SITE, "")
            with self.assertRaisesRegex(ValueError, "Configure"):
                deployments.check(SITE)
            releases.activate(SITE, NEXT)
            self.assert_current(NEXT, "activated")
            self.assertIsNone(deployments.state(SITE)["last_check"])
            self.assertEqual(len(requests), 5)
