"""Exercise the Laravel files UI, Unix socket protocol and real disposable release trees."""

import base64
import json
import os
from pathlib import Path
import pwd
import socket
import sqlite3
import subprocess
import sys
import tempfile
from threading import Thread, Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))
sys.path.insert(0, str(ROOT / "tests"))
import cli
import releases
import schedules
import siteconfig as host
import sitefiles
import test_dashboard

DOMAIN = "orchard.example"
FILES = "/sites/" + DOMAIN + "/files"


def encode(data):
    return base64.b64encode(data).decode()


class FileTests(unittest.TestCase):
    def fixture(self, base):
        for module in [host, releases, schedules]:
            for attr, folder in (("HOMES", "homes"), ("REGISTRY", "sites"), ("STATUS", "receipts"), ("BACKUPS", "backups")):
                if hasattr(module, attr):
                    change = patch.object(module, attr, base / folder)
                    change.start()
                    self.addCleanup(change.stop)
        self.home = host.HOMES / DOMAIN
        self.registry = host.REGISTRY / DOMAIN
        self.registry.mkdir(parents=True)
        for folder in (self.home, self.home / "releases"):
            folder.mkdir(parents=True)
            folder.chmod(0o750)
        host.STATUS.mkdir()
        (self.registry / "ready").touch()
        (self.registry / "spec.json").write_text(json.dumps({
            "domain": DOMAIN, "webroot": "public", "user": pwd.getpwuid(os.getuid()).pw_name,
        }))
        # The fixture has no preview certificate, web server or elevated privileges.
        for method, value in [("grant_web", None), ("run", SimpleNamespace(stdout="notAfter=Jan 1 2028 GMT"))]:
            change = patch.object(host, method, return_value=value)
            change.start()
            self.addCleanup(change.stop)
        host.publish(DOMAIN)

    def call(self, op, path, **extra):
        return sitefiles.handle(DOMAIN, {"op": op, "path": path, "release": host.active_release(DOMAIN) or "empty", **extra})

    def start(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.fixture(Path(temp.name))
        self.initial = self.call("create", "index.html", data=encode(b"first\r\n"))["release"]
        self.root = self.home / "current/public"

    def test_publish_edit_switch_and_stale_requests(self):
        self.start()
        self.call("mkdir", "assets")
        self.call("upload", "assets/logo.png", data=encode(bytes(range(256))))
        self.call("copy", "assets/logo.png", destination="assets/copy.png")
        self.call("move", "assets/copy.png", destination="logo-backup.png")
        self.assertEqual(self.call("read", "logo-backup.png")["data"], encode(bytes(range(256))))
        self.assertEqual(self.call("list", "", page=1, query="LOGO")["total"], 1)
        self.call("delete", "logo-backup.png")
        self.call("delete", "assets/logo.png")
        self.call("delete", "assets")
        self.assertFalse((self.root / "assets").exists())
        after = self.call("save", "index.html", data=encode(b"  new\n\n"))["release"]
        self.assertEqual((self.root / "index.html").read_bytes(), b"  new\r\n\r\n")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.call("delete", "index.html", release=self.initial)
        releases.activate(DOMAIN, self.initial)
        self.assertEqual((self.root / "index.html").read_bytes(), b"first\r\n")
        self.assertEqual((self.home / "releases" / after / "public/index.html").read_bytes(), b"  new\r\n\r\n")

    def test_containment_and_conflicts(self):
        self.start()
        (self.root / ".env").write_text("private")
        (self.root / "wp-config.php").write_text("private")
        (self.root / "link").symlink_to(self.registry, target_is_directory=True)
        self.assertEqual([i["name"] for i in self.call("list", "", page=1, query="")["items"]], ["index.html"])
        for p in ["/etc/passwd", ".", "../.env", "dir/../a", "a//b", "x\\y", "link/spec.json", ".env", "wp-config.php", "bad\0name"]:
            with self.subTest(path=p), self.assertRaises((ValueError, OSError)):
                self.call("read", p)
        with self.assertRaises(ValueError):
            self.call("create", "link/test", data=encode(b"no"))
        self.assertFalse((self.registry / "test").exists())
        (self.root / "link").unlink()
        for op, body in [("delete", {}), ("create", {"data": ""}), ("move", {"destination": "../x"}),
                         ("save", {"data": encode(b"\x00")}), ("upload", {"data": "invalid"}), ("copy", {"destination": ".test"})]:
            with self.subTest(op=op), self.assertRaises(ValueError):
                self.call(op, "index.html", **body)
        with self.assertRaises(ValueError):
            self.call("upload", "big", data=encode(b"x" * (sitefiles.MAX_UPLOAD + 1)))
        self.assertEqual(host.active_release(DOMAIN), self.initial)
        self.assertEqual((self.root / "index.html").read_bytes(), b"first\r\n")

    def test_wordpress_link_stays_outside_releases(self):
        self.start()
        spec = host.spec_for(DOMAIN)
        (self.registry / "spec.json").write_text(json.dumps({**spec, "wordpressPrefix": "wp_"}))
        (self.root / "wp-settings.php").touch()
        (self.root / "wp-content").mkdir(mode=0o750)
        media = self.home / "shared/uploads"
        media.mkdir(parents=True)
        (media / "photo.jpg").write_text("photo")
        (self.root / "wp-content/uploads").symlink_to(media)
        self.call("create", "wp-content/style.css", data=encode(b"body{}"))
        self.assertTrue((self.root / "wp-content/uploads").is_symlink())
        with self.assertRaises(ValueError):
            self.call("read", "wp-content/uploads/photo.jpg")
        with self.assertRaises(ValueError):
            self.call("move", "wp-content", destination="renamed")
        self.assertEqual((media / "photo.jpg").read_text(), "photo")

    def test_keep_job_scripts_and_pending_restores_intact(self):
        self.start()
        self.call("create", "job.php", data=encode(b"<?php"))
        (self.registry / "schedules.json").write_text(json.dumps({
            "daily": {"name": "daily", "enabled": True, "script": "public/job.php"}
        }))
        with self.assertRaisesRegex(ValueError, "enabled job"):
            self.call("delete", "job.php")
        self.assertTrue((self.root / "job.php").exists())
        (self.registry / "restore-intent").touch()
        with self.assertRaisesRegex(ValueError, "restoring"):
            self.call("save", "job.php", data=encode(b"replacement"))
        self.assertEqual((self.root / "job.php").read_bytes(), b"<?php")

    def http_fixture(self):
        self.dashboard = test_dashboard.DashboardTest()
        self.addCleanup(self.dashboard.doCleanups)
        self.dashboard.setUp()
        self.fixture(self.dashboard.work)
        host_root = patch.object(cli, "ROOT", self.dashboard.work)
        host_root.start()
        self.addCleanup(host_root.stop)
        server = socket.socket(socket.AF_UNIX)
        server.bind(str(self.dashboard.work / "ops.sock"))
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
                        try:
                            data = {"ok": True, **(cli.rpc(stream) or {})}
                        except (ValueError, OSError) as error:
                            data = {"ok": False, "error": str(error)}
                        conn.sendall((json.dumps(data) + "\n").encode())

        thread = Thread(target=serve, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(done.set)
        return self.dashboard.sign_in()

    def test_panel_permissions_data_and_revocation(self):
        operator = self.http_fixture()
        self.assertEqual(test_dashboard.Browser(self.dashboard.base).request(FILES)[1], "/login")
        status, _, body = operator.request(FILES)
        self.assertEqual(status, 200)
        self.assertIn(b"first release", body)
        reply = operator.post(FILES, op="create", path="", name="index.html", release="empty", file_text="  first\n")
        self.assertIn(b"Published release", reply[2])
        alice, path, _ = self.dashboard.enroll_client(operator, "alice", [DOMAIN])
        self.assertEqual(alice.request(FILES)[0], 404)
        self.assertEqual(alice.post(FILES, op="delete", path="index.html")[0], 404)
        operator.post(path, _method="PUT", name="Alice", **{"hosting[]": [DOMAIN], "file_domains[]": ["else.example"]})
        self.assertEqual(alice.request(FILES)[0], 404)
        denied = operator.request(path, fields={"_method": "PUT", "_token": operator.token,
                                  "name": "Alice", "file_domains[]": [DOMAIN]}, headers={"Accept": "application/json"})
        self.assertEqual(denied[0], 422)
        self.assertEqual(alice.request(FILES)[0], 404)
        grants = {"hosting[]": [DOMAIN], "file_domains[]": [DOMAIN]}
        self.assertEqual(operator.post(path, _method="PUT", name="Alice", **grants)[0], 200)
        self.assertIn(b"File manager", alice.request("/sites/" + DOMAIN)[2])
        self.assertEqual(alice.request("/sites/else.example/files")[0], 404)
        self.assertEqual(alice.request(FILES, fields={"op":"delete"})[0], 419)
        self.assertIn(b"  first\n", alice.request(FILES + "?tool=edit&path=index.html")[2])
        release = host.active_release(DOMAIN)
        content = "  leading and trailing  \n" * 4000
        result = alice.post(FILES, op="save", path="index.html", release=release, file_text=content)
        self.assertIn(b"Published release", result[2])
        self.assertEqual(alice.request(FILES + "?tool=download&path=index.html")[2], content.encode())
        conflict = alice.post(FILES, op="save", path="index.html", release=release, file_text="unsaved draft")
        self.assertEqual(conflict[0], 409)
        self.assertIn(b"unsaved draft", conflict[2])
        self.assertEqual(operator.post(path, _method="PUT", name="Alice", **{"hosting[]": [DOMAIN]})[0], 200)
        self.assertEqual(alice.request(FILES)[0], 404)
        self.assertEqual(alice.post(FILES, op="delete", path="index.html")[0], 404)

    def test_file_grants_follow_stable_site_until_deletion(self):
        operator = self.http_fixture()
        site = "/sites/" + DOMAIN
        primary = "orchard.test"
        self.assertEqual(operator.post(site + "/domains", operation="add", hostname=primary)[0], 200)
        self.assertEqual(operator.post(site + "/domains", operation="primary", hostname=primary)[1], "/sites/" + primary)
        alice, path, _ = self.dashboard.enroll_client(operator, "alice", [DOMAIN])
        grants = {"hosting[]": [DOMAIN], "file_domains[]": [DOMAIN]}
        self.assertEqual(operator.post(path, _method="PUT", name="Alice", **grants)[0], 200)
        self.assertIn(FILES.encode(), alice.request("/sites/" + primary)[2])
        self.assertIn(primary.encode(), alice.request(FILES)[2])
        self.assertEqual(alice.request("/sites/" + primary + "/files")[0], 404)

        def archive():
            self.assertEqual(operator.post(site + "/archive")[1], "/")
            with sqlite3.connect(self.dashboard.db) as db:
                return str(db.execute("SELECT id FROM site_archives WHERE domain=?", (DOMAIN,)).fetchone()[0])

        row = archive()
        for viewer in [operator, alice]:
            self.assertEqual(viewer.request(FILES)[0], 404)
            self.assertEqual(viewer.post(FILES, op="create", release="empty", name="index.html", file_text="test")[0], 404)
        self.assertEqual(operator.post(path, _method="PUT", name="Alice", **grants)[0], 200)
        self.assertEqual(operator.post(site + "/restore/" + row)[1], site)
        self.assertEqual(alice.request(FILES)[0], 200)

        row = archive()
        self.assertEqual(operator.post(site + "/archive/" + row, _method="DELETE", confirmation=DOMAIN)[1], "/sites/archived")
        with sqlite3.connect(self.dashboard.db) as db:
            self.assertEqual(db.execute("SELECT hosting, file_domains FROM pcp_clients").fetchone(), ("[]", "[]"))
        self.assertEqual(operator.post("/sites", domain=DOMAIN, client=path.split("/")[-1])[1], site)
        self.assertEqual(alice.request(site)[0], 200)
        self.assertEqual(alice.request(FILES)[0], 404)

    def test_new_file_grants_are_rejected_while_archived(self):
        operator = self.http_fixture()
        alice, path, _ = self.dashboard.enroll_client(operator, "alice", [DOMAIN])
        self.assertEqual(operator.post("/sites/" + DOMAIN + "/archive")[1], "/")
        self.assertNotIn(b'name="file_domains[]"', operator.request(path)[2])
        result = operator.request(path, fields={"_method": "PUT", "_token": operator.token, "name": "Alice",
                                  "hosting[]": [DOMAIN], "file_domains[]": [DOMAIN]}, headers={"Accept": "application/json"})
        self.assertEqual(result[0], 422)
        with sqlite3.connect(self.dashboard.db) as db:
            self.assertEqual(db.execute("SELECT file_domains FROM pcp_clients").fetchone()[0], "[]")
        self.assertEqual(alice.request(FILES)[0], 404)

    def test_upgrade_preserves_hosting_without_implicitly_granting_file_access(self):
        operator = self.http_fixture()
        # Simulate a catalog already upgraded through the MCP release, before file grants existed.
        with sqlite3.connect(self.dashboard.db) as db:
            db.execute("ALTER TABLE pcp_clients DROP COLUMN file_domains")
            db.execute("DELETE FROM migrations WHERE migration = '2026_12_16_000004_client_file_access'")
        alice, path, _ = self.dashboard.enroll_client(operator, "alice", [DOMAIN])
        self.assertNotIn(b'name="file_domains[]"', operator.request(path)[2])
        self.assertEqual(alice.request(FILES)[0], 404)
        subprocess.run(["php", "artisan", "migrate", "--force"], cwd=ROOT, env=self.dashboard.env,
                       capture_output=True, check=True)
        self.assertIn(b'name="file_domains[]"', operator.request(path)[2])
        self.assertEqual(alice.request("/sites/" + DOMAIN)[0], 200)
        self.assertEqual(alice.request(FILES)[0], 404)
