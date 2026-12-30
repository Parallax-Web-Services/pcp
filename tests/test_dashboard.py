"""Test the Laravel HTTP middleware and an upgrade from the pilot's password format."""

import base64
import hashlib
from html import unescape
import json
import os
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from http.cookiejar import CookieJar
from io import BytesIO

from host.native import ActivationError, Operations, rpc

ROOT = Path(__file__).resolve().parents[1]


class Browser:
    def __init__(self, base):
        self.base = base
        self.jar = CookieJar()
        self.client = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )
        self.token = ""

    def request(self, path, *, fields=None, data=None, headers=None):
        if fields is not None:
            data = urllib.parse.urlencode(fields, doseq=True).encode()
        req = urllib.request.Request(self.base + path, data=data, headers=headers or {})
        try:
            reply = self.client.open(req, timeout=10)
        except urllib.error.HTTPError as error:
            reply = error
        with reply:
            body = reply.read()
            token = re.search(rb'<meta name="csrf-token" content="([^"]+)"', body)
            if token:
                self.token = token[1].decode()
            return reply.status, urllib.parse.urlparse(reply.geturl()).path, body

    def post(self, path, /, **fields):
        return self.request(path, fields={"_token": self.token, **fields})


class DashboardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        work = Path(self.tmp.name)
        self.work = work
        self.db = work / "panel.sqlite3"
        self.password = secrets.token_hex(22)
        encoded = base64.b64encode(
            hashlib.pbkdf2_hmac("sha256", self.password.encode(), b"pilot", 1000)
        ).decode()
        with sqlite3.connect(self.db) as db:
            db.execute(
                "CREATE TABLE auth_user (id INTEGER PRIMARY KEY,username TEXT,password TEXT,is_active INTEGER,is_staff INTEGER)"
            )
            db.execute(
                "INSERT INTO auth_user VALUES (1,?,?,1,1)",
                ("operator", "pbkdf2_sha256$1000$pilot$" + encoded),
            )
        for sub in (
            "framework/cache/data",
            "framework/views",
            "framework/sessions",
            "logs",
        ):
            (work / "storage" / sub).mkdir(parents=True)
        self.transfer_spool = work / "transfers"
        for name in ("incoming", "status"):
            (self.transfer_spool / name).mkdir(parents=True)
        self.connections = work / "connections"
        self.connections.mkdir()
        env = {
            **os.environ,
            "APP_ENV": "production",
            "PCP_TRANSFER_SPOOL": str(self.transfer_spool),
            "PCP_TRANSFER_CONNECTIONS": str(self.connections),
            "APP_DEBUG": "false",
            "APP_KEY": "base64:" + base64.b64encode(os.urandom(32)).decode(),
            "DB_DATABASE": str(self.db),
            "LARAVEL_STORAGE_PATH": str(work / "storage"),
            "PCP_HOST_RECEIPTS": str(work / "receipts"),
            "PCP_OPS_SOCKET": str(work / "ops.sock"),
            "LOG_CHANNEL": "stderr",
        }
        env.pop("PCP_ENV_FILE", None)
        env.pop("PCP_NATIVE_OPS_SOCKET", None)
        self.env = env
        subprocess.run(
            ["php", "artisan", "migrate", "--force"],
            cwd=ROOT,
            env=env,
            check=True,
            capture_output=True,
        )
        self.start_dashboard(env)

    def start_dashboard(self, env):
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        self.base = f"http://127.0.0.1:{port}"
        self.server = subprocess.Popen(
            ["php", "-S", f"127.0.0.1:{port}", "-t", "public", "bin/dashboard-router.php"],
            cwd=ROOT,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        server = self.server

        def stop():
            server.terminate()
            server.wait(timeout=5)

        self.addCleanup(stop)
        for _ in range(100):
            try:
                if Browser(self.base).request("/login")[0] == 200:
                    break
            except OSError:
                pass
            time.sleep(0.05)
        else:
            raise RuntimeError("Laravel did not start.")

    def test_private_routes_and_login(self):
        browser = Browser(self.base)
        self.assertEqual(browser.request("/imports/")[1], "/login")
        for path in ["/", "/hosting-plan", "/imports", "/imports/toolkit.zip", "/sites/fixture.example"]:
            self.assertEqual(
                browser.request(path, headers={"Accept": "application/json"})[0], 401
            )
        self.assertEqual(
            browser.request(
                "/login", fields={"username": "operator", "password": self.password}
            )[0],
            419,
        )
        self.assertEqual(browser.request("/")[1], "/login")
        self.assertEqual(
            browser.post("/login", username="operator", password="wrong")[1], "/login"
        )
        self.assertEqual(
            browser.post("/login", username="operator", password=self.password)[1], "/"
        )
        with sqlite3.connect(self.db) as db:
            self.assertTrue(
                db.execute("SELECT password FROM pcp_operators")
                .fetchone()[0]
                .startswith("$argon2id$")
            )
        self.assertEqual(browser.post("/logout")[1], "/login")
        self.assertEqual(
            browser.request("/imports", headers={"Accept": "application/json"})[0], 401
        )
        self.assertEqual(browser.request("/register")[0], 404)

    def sign_in(self, username="operator"):
        browser = Browser(self.base)
        browser.request("/login")
        self.assertEqual(
            browser.post("/login", username=username, password=self.password)[1], "/"
        )
        return browser

    def enroll_client(self, operator, username, hosting=None, builders=None):
        status, path, body = operator.post(
            "/clients", username=username, name=username.title(),
            **{"hosting[]": hosting or [], "builders[]": builders or [], "is_staff": "1"},
        )
        self.assertEqual(status, 200)
        self.assertRegex(path, r"^/clients/\d+$")
        secret = re.search(rb'id="temporary-password">([^<]+)', body)
        self.assertIsNotNone(secret)
        self.assertNotIn(b'id="temporary-password"', operator.request(path)[2])
        browser = Browser(self.base)
        browser.request("/login")
        result = browser.post("/login", username=username, password=secret[1].decode())
        self.assertEqual(result[1], "/account/password")
        self.assertEqual(browser.request("/")[1], "/account/password")
        password = secrets.token_hex(15)
        self.assertEqual(browser.post("/account/password", password=password, password_confirmation=password)[1], "/")
        return browser, path, password

    def test_client_hosting_and_lifecycle(self):
        op = self.sign_in()
        for domain in ["alpha.example", "beta.example"]:
            self.assertEqual(op.post("/sites", domain=domain)[1], "/sites/" + domain)
        self.assertEqual(op.request("/clients/create")[0], 200)
        op.post("/clients", username="badgrant", name="No", **{"hosting[]": ["unknown.example"]})
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM pcp_clients").fetchone()[0], 0)
        alice, path, password = self.enroll_client(op, "alice", ["alpha.example"])
        bob, _, _ = self.enroll_client(op, "bob", ["beta.example"])
        for client, own, other in [(alice, "alpha.example", "beta.example"), (bob, "beta.example", "alpha.example")]:
            body = client.request("/")[2]
            self.assertIn(own.encode(), body)
            self.assertNotIn(other.encode(), body)
            self.assertNotIn(b"Import sites", body)
            self.assertIn(b"Prepare private site", client.request("/sites/" + own)[2])
            self.assertEqual(client.request("/sites/" + other)[0], 404)
            self.assertEqual(client.post("/sites/" + other + "/action", operation="prepare")[0], 404)
            self.assertEqual(client.post("/sites/" + other + "/native", key="invalid")[0], 404)
            for route in ["/clients", "/clients/create", "/imports", "/hosting-plan", "/sites/create", "/transfers/new"]:
                self.assertEqual(client.request(route)[0], 403, route)
            self.assertEqual(client.post("/sites", domain="blocked.example")[0], 403)
            self.assertEqual(client.post(path + "/reset")[0], 403)
        # Only an authorized site action should reach the host socket.
        packets = []
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(str(self.work / "ops.sock"))
            server.listen()
            server.settimeout(5)

            def handle():
                conn, _ = server.accept()
                with conn:
                    packets.append(json.loads(conn.recv(4096)))
                    conn.sendall(b'{"ok":true}\n')

            worker = Thread(target=handle, daemon=True)
            worker.start()
            self.assertEqual(bob.post("/sites/alpha.example/action", operation="prepare")[0], 404)
            reply = alice.post("/sites/alpha.example/action", operation="prepare", webroot="public", domain="beta.example")
            worker.join(timeout=5)
            self.assertEqual(packets, [{"action": "prepare", "domain": "alpha.example", "webroot": "public"}])
            self.assertIn(b"The host confirmed the operation", reply[2])
        self.assertEqual(op.post(path, _method="PUT", name="Alice")[0], 200)
        self.assertEqual(alice.request("/sites/alpha.example")[0], 404)
        self.assertIn(b"No sites assigned", alice.request("/")[2])
        op.post(path + "/status", active=0)
        op.post(path + "/status", active=1)
        self.assertEqual(alice.request("/")[0], 403)
        alice.request("/login")
        self.assertEqual(alice.post("/login", username="alice", password=password)[1], "/")
        self.assertIn(b'id="temporary-password"', op.post(path + "/reset")[2])
        self.assertEqual(alice.request("/")[0], 403)
        alice.request("/login")
        self.assertEqual(alice.post("/login", username="alice", password=password)[1], "/login")
        self.assertEqual(bob.request("/sites/beta.example")[0], 200)

    def test_site_archive_and_delete(self):
        op = self.sign_in()
        domain = "alpha.example"
        path = "/sites/" + domain
        self.assertEqual(op.post("/sites", domain=domain, aliases="alias.example")[1], path)
        op.post("/sites", domain="beta.example")
        client, profile, _ = self.enroll_client(op, "alice", [domain, "beta.example"])
        self.assertIn(b"Archive site", op.request(path + "?tab=settings")[2])
        self.assertNotIn(b"Archive site", client.request(path)[2])
        self.assertEqual(client.request("/sites/archived")[0], 403)
        self.assertEqual(client.post(path + "/archive")[0], 403)
        self.assertEqual(op.post("/sites/absent.example/archive")[0], 404)
        self.assertEqual(op.request(path + "/archive", fields={})[0], 419)
        self.assertEqual(op.post(path + "/archive/1", _method="DELETE", confirmation=domain)[0], 404)

        self.assertEqual(op.post(path + "/archive")[1], "/")
        self.assertEqual(op.post(path + "/archive")[0], 409)
        self.assertNotIn(domain.encode(), op.request("/?q=alias.example")[2])
        self.assertIn(domain.encode(), op.request("/sites/archived?q=ALIAS")[2])
        self.assertNotIn(domain.encode(), op.request("/sites/archived?q=beta")[2])
        self.assertNotIn(domain.encode(), client.request("/")[2])
        self.assertEqual(client.request(path)[0], 404)
        self.assertEqual(op.request(path + "/dns")[0], 404)
        for user in (op, client):
            self.assertEqual(user.post(path + "/action", operation="prepare")[0], 404)
        self.assertIn(b"access paused", op.request(profile)[2])
        self.assertIn(b"access paused", op.post(profile, _method="PUT", name="Alice",
                                                **{"hosting[]": [domain, "beta.example"]})[2])
        self.assertNotIn(domain.encode(), op.request("/clients/create")[2])
        token = secrets.token_hex(32)
        rejected = op.post("/transfers", token=token, destination=domain, mode="backup", size=12)
        self.assertIn(b"Restore the archived site", rejected[2])
        self.assertFalse((self.transfer_spool / "incoming" / (token + ".meta")).exists())
        self.assertIn(b"already in use", op.post("/sites", domain="alias.example")[2])
        body = op.request(path)[2]
        self.assertNotIn(b"Prepare private site", body)
        archive_id = re.search(rb'/restore/(\d+)"', body)[1].decode()
        self.assertEqual(client.post(path + "/restore/" + archive_id)[0], 403)
        self.assertEqual(op.post(path + "/restore/" + archive_id)[1], path)
        self.assertEqual(client.request(path)[0], 200)
        self.assertIn(domain.encode(), op.request("/?q=alias.example")[2])

        op.post(path + "/archive")
        delete = path + "/archive/"
        current = re.search(rb'/restore/(\d+)"', op.request(path)[2])[1].decode()
        self.assertNotEqual(current, archive_id)
        self.assertEqual(op.post(delete + archive_id, _method="DELETE", confirmation=domain)[0], 404)
        self.assertEqual(client.post(delete + current, _method="DELETE", confirmation=domain)[0], 403)
        self.assertIn(b"exactly", op.post(delete + current, _method="DELETE", confirmation="beta.example")[2])
        self.assertIn(b"Restore site", op.request(path)[2])
        self.assertEqual(op.post(delete + current, _method="DELETE", confirmation=domain)[1], "/sites/archived")
        self.assertEqual(op.request(path)[0], 404)
        self.assertEqual(op.post(path + "/restore/" + current)[0], 404)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT domain FROM panel_site").fetchall(), [("beta.example",)])
            self.assertEqual(json.loads(db.execute("SELECT hosting FROM pcp_clients").fetchone()[0]), ["beta.example"])
        self.assertEqual(op.post("/sites", domain=domain)[1], path)
        self.assertEqual(client.request(path)[0], 404)

    def test_host_inventory_does_not_resurrect_archived_or_deleted_sites(self):
        receipts = self.work / "receipts"
        receipts.mkdir()
        domain = "fixture.pcp.test"
        path = "/sites/" + domain
        receipt = receipts / (domain + ".json")
        state = json.dumps(dict(php="8.3", webroot="public", user="fixture", certificate_expires="2030",
                                active=None, releases=[], backups=[]))
        receipt.write_text(state)
        op = self.sign_in()
        self.assertIn(domain.encode(), op.request("/")[2])
        for action in ("restore", "delete"):
            self.assertEqual(op.post(path + "/archive")[1], "/")
            self.assertNotIn(domain.encode(), op.request("/")[2])
            self.assertIn(domain.encode(), op.request("/sites/archived")[2])
            archive_id = re.search(rb'/restore/(\d+)"', op.request(path)[2])[1].decode()
            if action == "restore":
                self.assertEqual(op.post(path + "/restore/" + archive_id)[1], path)
            else:
                self.assertEqual(op.post(path + "/archive/" + archive_id, _method="DELETE",
                                         confirmation=domain)[1], "/sites/archived")
                self.assertNotIn(domain.encode(), op.request("/")[2])
                self.assertNotIn(domain.encode(), op.request("/sites/archived")[2])
                self.assertEqual(op.request(path)[0], 404)
                self.assertEqual(op.post("/sites", domain=domain)[1], path)
            self.assertEqual(receipt.read_text(), state)
            self.assertIn(domain.encode(), op.request("/")[2])

    def test_workspace_roles_and_public_site_links(self):
        operator = self.sign_in()
        domain = "demo.example.org"
        path = "/sites/" + domain
        operator.post("/sites", domain=domain)
        operator.post("/sites", domain="private.pcp.test")
        home = operator.request("/")[2]
        for link in [b"Servers", b"Clients", b"Migrations", b"Email", b"workspace.js"]:
            self.assertIn(link, home)
        for body in [home, operator.request(path)[2]]:
            self.assertIn(b'href="https://demo.example.org/" target="_blank" rel="noopener noreferrer"', body)
            self.assertIn(b'/sites/demo.example.org/dns"', body)
            self.assertNotIn(b'https://private.pcp.test/', body)
        self.assertEqual(operator.request("/sites/absent.example.org/dns")[0], 404)
        self.assertEqual(operator.request(path + "/dns", fields={})[0], 419)
        self.assertEqual(operator.request(path + "?tab=schedules")[0], 404)
        client, _, _ = self.enroll_client(operator, "user", ["private.pcp.test"])
        client_home = client.request("/")[2]
        self.assertIn(b"My account", client_home)
        self.assertIn(b"My sites", client_home)
        for link in [b"Servers", b"Clients", b"Migrations", b"HEDWIG", b"Infinity Builder", domain.encode()]:
            self.assertNotIn(link, client_home)
        self.assertEqual(client.request(path + "/dns")[0], 404)
        self.assertEqual(client.post(path + "/dns")[0], 404)
        assigned = "/sites/private.pcp.test"
        self.assertEqual(json.loads(client.request(assigned + "/dns")[2])["state"], "private")
        self.assertEqual(client.request(assigned + "?tab=settings")[0], 404)
        self.assertNotIn(b"Settings", client.request(assigned)[2])
        self.assertIn(b"Site releases", client.request(assigned + "?tab=deployments")[2])
        self.assertIn(b"No backups recorded", client.request(assigned + "?tab=backups")[2])

    def test_expired_client_setup(self):
        op = self.sign_in()
        reply = op.post("/clients", username="pending", name="Pending")
        temporary = re.search(rb'id="temporary-password">([^<]+)', reply[2])[1].decode()
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE pcp_clients SET temporary_until='2000-01-01 00:00:00'")
        new = Browser(self.base)
        new.request("/login")
        self.assertEqual(new.post("/login", username="pending", password=temporary)[1], "/login")
        self.assertIn(b"Expired", op.request("/clients")[2])

    def test_client_infinity_permissions(self):
        root = ROOT.parent / "fellowship"
        if not (root / "public/build/manifest.json").is_file():
            self.skipTest("Requires the built Fellowship checkout.")
        (self.work / "database").mkdir()
        (self.work / "database/database.sqlite").touch()
        env = {**self.env, "PCP_INFINITY_ROOT": str(root), "PCP_INFINITY_DATA": str(self.work),
               "PCP_INFINITY_OPERATOR": "operator", "PCP_INFINITY_TEAM": "nexus:42",
               "PCP_INFINITY_PUBLIC_URL": "https://example.test"}
        subprocess.run(["php", "artisan", "migrate", "--force", "--database=infinity", "--realpath",
                        "--path=" + str(root / "modules/infinity/database/migrations")],
                       env=env, cwd=ROOT, check=True, capture_output=True)
        self.start_dashboard(env)
        op = self.sign_in()
        prefix = "/infinity/studio"
        def create(name):
            return json.loads(op.post(prefix, name=name, team="nexus:42")[2])["slug"]
        own, other = create("Elm Church"), create("Private Church")
        grant = "nexus:42/fellowship/1/" + own
        client, path, _ = self.enroll_client(op, "publisher", builders=[grant])
        self.assertNotIn(other.encode(), client.request("/infinity")[2])
        own_path = prefix + "/" + own
        content = client.request(own_path)[2]
        self.assertIn(b"Elm Church", content)
        self.assertNotIn(other.encode(), content)
        self.assertNotIn(b"Private Church", content)
        self.assertNotIn(b"Assign a domain", client.request("/infinity")[2])
        self.assertEqual(client.post(own_path + "/domains", domain="elm.example")[0], 403)
        self.assertEqual(op.post(own_path + "/domains", domain="elm.example")[0], 200)
        self.assertIn(b"elm.example", client.request(own_path)[2])
        self.assertEqual(client.post(prefix, name="Another", team="nexus:42")[0], 403)
        self.assertEqual(client.request(prefix + "?new=1")[0], 403)
        for suffix in ["", "/preview", "/preview/assets/church.css", "/preview/media/941d0353-407a-468c-9034-ce835da34d2c"]:
            self.assertEqual(client.request(prefix + "/" + other + suffix)[0], 404)
        for suffix in ["/publish", "/restore", "/images"]:
            self.assertEqual(client.post(prefix + "/" + other + suffix, version="1")[0], 404)
        self.assertEqual(client.post(prefix + "/" + other, _method="PUT")[0], 404)
        self.assertEqual(client.request(own_path + "/preview")[0], 200)
        self.assertEqual(client.post(own_path + "/publish", version="1")[0], 200)
        self.assertIn(b"Elm Church", client.request("/infinity/sites/" + own)[2])
        self.assertEqual(op.post(prefix + "/" + other + "/publish", version="1")[0], 200)
        self.assertEqual(client.request("/infinity/sites/" + other)[0], 404)
        self.assertEqual(op.post(path, _method="PUT", name="Publisher")[0], 200)
        self.assertEqual(client.request(own_path)[0], 403)
        self.assertEqual(client.post(own_path + "/publish", version="1")[0], 403)

    def test_inventory_review_and_site_compatibility(self):
        browser = self.sign_in()
        boundary = "pcp-fixture"
        upload = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="kind"\r\n\r\nforge\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="inventory"; filename="forge.json"\r\nContent-Type: application/json\r\n\r\n'
            '{"sites":[{"name":"fixture.example","php_version":"php84"}]}\r\n'
            f"--{boundary}--\r\n"
        ).encode()

        def preview():
            return browser.request(
                "/imports/",
                data=upload,
                headers={
                    "X-CSRF-TOKEN": browser.token,
                    "Content-Type": "multipart/form-data; boundary=" + boundary,
                },
            )

        code, review, body = preview()
        self.assertEqual(code, 200)
        self.assertIn(b"Add to site directory", body)
        self.assertRegex(review, r"^/imports/[0-9a-f-]{36}$")
        self.assertEqual(preview()[1], review)
        checks = review + "/sites/fixture.example"
        browser.post(checks, **{"verified[]": ["login", "jobs"]})
        document = json.loads(browser.request(review + "/manifest.json")[2])
        self.assertEqual(
            [x["id"] for x in document["sites"][0]["checklist"] if x["verified"]],
            ["login", "jobs"],
        )
        browser.post(review + "/apply")
        self.assertIn(
            b"Prepare private site", browser.request("/sites/fixture.example/")[2]
        )
        self.assertIn(
            b"different PHP version",
            browser.post("/sites/fixture.example/action", operation="prepare")[2],
        )
        with zipfile.ZipFile(
            BytesIO(browser.request("/imports/toolkit.zip")[2])
        ) as kit:
            self.assertIsNone(kit.testzip())
            self.assertIn("panel/migration-checks.json", kit.namelist())
            kit.extractall(self.work / "toolkit")
            subprocess.run([sys.executable, self.work / "toolkit/tools/parachute-batch.py", "--help"],
                           cwd=self.work / "toolkit", check=True, capture_output=True)
        browser.post("/logout")
        self.assertEqual(
            browser.request(
                review + "/manifest.json", headers={"Accept": "application/json"}
            )[0],
            401,
        )

    def test_cpanel_review_preserves_choices_and_only_applies_migrations(self):
        browser = self.sign_in()
        rows = [{"domain": name + ".example.test", "sourceAccount": "owner",
                 "documentRoot": "public_html/" + name, "sourceAddresses": ["8.8.8.8"], "accountDatabases": []}
                for name in ("archived", "skipped", "moved")]
        document = {"format": "parachute.hosting-migration.v1", "source": "cPanel / WHM",
                    "sourceServer": "host.example.test", "createdAt": "2026-01-01T01:00:00Z", "sites": rows}

        def upload():
            boundary = "review-test"
            multipart = (f'--{boundary}\r\nContent-Disposition: form-data; name="kind"\r\n\r\nparachute\r\n'
                         f'--{boundary}\r\nContent-Disposition: form-data; name="inventory"; filename="sites.json"\r\n'
                         f'Content-Type: application/json\r\n\r\n{json.dumps(document)}\r\n--{boundary}--\r\n')
            return browser.request("/imports", data=multipart.encode(), headers={
                "X-CSRF-TOKEN": browser.token, "Content-Type": "multipart/form-data; boundary=" + boundary})

        status, review, body = upload()
        self.assertEqual(status, 200)
        self.assertIn(b"3 awaiting a decision", body)
        for row, choice in zip(rows, ("archive", "skip", "migrate")):
            domain = row["domain"]
            body = browser.request(review + "?site=" + domain)[2]
            self.assertEqual(body.count(b'class="card site-step"'), 1)
            section = body.split(('id="site-' + domain + '"').encode())[1].split(b"</section>")[0]
            version = re.search(rb'name="version" value="([a-f0-9]+)"', section)[1].decode()
            fields = {"action": choice, "databaseMode": "auto", "version": version}
            endpoint = review + "/sites/" + domain + "/decision"
            self.assertEqual(browser.post(endpoint, **fields)[0], 200)
            self.assertEqual(browser.post(endpoint, **fields)[0], 409)
        self.assertEqual(upload()[1], review)
        download = lambda: json.loads(browser.request(review + "/manifest.json")[2])["sites"]
        self.assertEqual([r["decision"]["action"] for r in download()], ["archive", "skip", "migrate"])
        browser.post(review + "/apply")
        with sqlite3.connect(self.db) as connection:
            self.assertEqual(connection.execute("SELECT domain FROM panel_site").fetchall(), [("moved.example.test",)])
        rows[0]["documentRoot"] = "new/place"
        document["createdAt"] = "2026-01-02T01:00:00Z"
        upload()
        self.assertEqual([r["decision"]["action"] for r in download()], ["review", "skip", "migrate"])

    def test_queued_backup_handles_repeated_chunks_and_generates_a_private_name(self):
        browser = self.sign_in()
        token = secrets.token_hex(32)
        headers = {"Accept": "application/json", "X-CSRF-TOKEN": browser.token}
        fields = {"mode": "backup", "size": 6, "token": token}
        status, _, response = browser.request("/transfers", fields=fields, headers=headers)
        self.assertEqual(status, 200)
        job = urllib.parse.urlparse(json.loads(response)["url"]).path
        self.assertEqual(json.loads(browser.request(job, headers=headers)[2])["phase"], "uploading")

        def chunk(offset, contents):
            boundary = "upload-chunk"
            body = (f'--{boundary}\r\nContent-Disposition: form-data; name="offset"\r\n\r\n{offset}\r\n'
                    f'--{boundary}\r\nContent-Disposition: form-data; name="chunk"; filename="part"\r\n'
                    f'Content-Type: application/octet-stream\r\n\r\n{contents}\r\n--{boundary}--\r\n').encode()
            return browser.request(job + "/chunks", data=body,
                                   headers={**headers, "Content-Type": "multipart/form-data; boundary=" + boundary})

        self.assertEqual(chunk(3, "def")[0], 409)
        self.assertEqual(json.loads(chunk(0, "abc")[2]), {"offset": 3, "complete": False})
        self.assertEqual(chunk(0, "bad")[0], 409)
        self.assertEqual(json.loads(chunk(0, "abc")[2]), {"offset": 3, "complete": False})
        self.assertEqual(json.loads(chunk(3, "def")[2]), {"offset": 6, "complete": True})
        self.assertEqual(chunk(3, "def")[0], 200)
        self.assertEqual(browser.request("/transfers", fields=fields, headers=headers)[0], 200)
        self.assertEqual(browser.request("/transfers", fields={**fields, "size": 7}, headers=headers)[0], 409)
        state = json.loads(browser.request(job, headers=headers)[2])
        self.assertEqual(state["destination"], "restore-" + token[:12] + ".pcp.test")
        self.assertEqual(state["phase"], "queued")
        self.assertEqual((self.transfer_spool / "incoming" / (token + ".upload")).read_bytes(), b"abcdef")
        self.assertEqual(len(list((self.transfer_spool / "incoming").glob("*.ready"))), 1)
        self.assertEqual(Browser(self.base).request(job, headers={"Accept": "application/json"})[0], 401)

    def test_aperture_preview_matches_cli(self):
        browser = self.sign_in()
        path = "/hosting-plan"
        self.assertEqual(browser.request(path)[0], 200)
        self.assertIn(b".plan-json", browser.request("/style.css")[2])
        fields = {
            "profile": "laravel-php",
            "site": "shop",
            "hostname": "Shop.Example.Test.",
            "origin": "/run/pcp/shop.sock",
        }
        self.assertEqual(browser.request(path, fields=fields)[0], 419)
        status, _, body = browser.post(path, **fields)
        self.assertEqual(status, 200)
        rendered = re.search(rb'<textarea id="plan-json"[^>]*>(.*?)</textarea>', body, re.S)
        self.assertIsNotNone(rendered)
        expected = subprocess.check_output(
            ["php", "bin/pcp", "plan", *fields.values()], cwd=ROOT, timeout=5,
        )
        self.assertEqual(json.loads(unescape(rendered.group(1).decode())), json.loads(expected))
        fields.update(profile="wordpress", origin="")
        blocked = browser.post(path, **fields)[2]
        self.assertIn(b"Native origin qualification required", blocked)
        self.assertNotIn(b'id="plan-json"', blocked)
        fields.update(profile="static", origin="192.0.2.1:80")
        self.assertIn(b"Use an IPv4 loopback HTTP origin", browser.post(path, **fields)[2])

    def test_native_activation_from_parachute(self):
        class Gateway:
            ready = False

            def activate(self, hostname, target):
                if not self.ready:
                    raise ActivationError("Waiting for the origin.")

        gateway = Gateway()
        configured = "existing.example"
        routes = {configured: {"site": "existing", "health_path": "/index.html"}}
        operations = Operations(self.work, routes, gateway)
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        socket_path = self.work / "native.sock"
        listener.bind(str(socket_path))
        listener.listen()
        listener.settimeout(0.1)
        stopped = Event()

        def serve():
            while not stopped.is_set():
                try:
                    connection, _ = listener.accept()
                except TimeoutError:
                    continue
                with connection:
                    rpc(connection, os.getuid(), operations, panel=True)

        daemon = Thread(target=serve, daemon=True)
        daemon.start()

        def stop_native():
            stopped.set()
            daemon.join(timeout=3)
            listener.close()

        self.addCleanup(stop_native)
        self.start_dashboard({**self.env, "PCP_NATIVE_OPS_SOCKET": str(socket_path)})

        browser = self.sign_in()
        site_path = f"/sites/{configured}"
        self.assertIn(configured.encode(), browser.request("/")[2])
        self.assertIn(b"Activate route", browser.request(site_path)[2])
        manifest = json.dumps({
            "format": "parachute.hosting-migration.v1",
            "source": "cPanel / WHM",
            "sites": [{"domain": configured}, {"domain": "unconfigured.example"}],
        })
        boundary = "pcp-native-fixture"
        upload = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="kind"\r\n\r\nparachute\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="inventory"; filename="plan.json"\r\n'
            f"Content-Type: application/json\r\n\r\n{manifest}\r\n--{boundary}--\r\n"
        ).encode()
        status, review, _ = browser.request(
            "/imports/", data=upload, headers={
                "X-CSRF-TOKEN": browser.token,
                "Content-Type": "multipart/form-data; boundary=" + boundary,
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(browser.post(review + "/apply")[0], 200)
        self.assertIsNone(operations.inspect("panel:1", configured)["operation"])
        self.assertIn(b"Open site", browser.request(review + site_path)[2])
        self.assertNotIn(b"Activate route", browser.request("/sites/unconfigured.example")[2])
        self.assertEqual(browser.post(site_path + "/action", operation="prepare")[0], 404)

        _, _, site_body = browser.request(site_path)
        self.assertIn(b"Parachute migration", site_body)
        key = re.search(rb'name="key" value="([^"]+)"', site_body).group(1).decode()
        self.assertEqual(browser.request(site_path + "/native", fields={"key": key})[0], 419)
        self.assertEqual(browser.post(site_path + "/native", **{"key[]": ["malformed"]})[0], 200)
        waiting = browser.post(site_path + "/native", key=key)[2]
        first = operations.inspect("panel:1", configured)["operation"]
        self.assertIn(b"Retry activation", waiting)
        self.assertIn(key.encode(), waiting)
        self.assertIn(first["id"].encode(), waiting)
        gateway.ready = True
        verified = browser.post(site_path + "/native", key=key)[2]
        self.assertIn(b"Route verified", verified)
        self.assertIn(first["id"].encode(), verified)
        browser.post(site_path + "/native", key=key)
        receipt = operations.inspect("panel:1", configured)["operation"]
        self.assertEqual((receipt["id"], receipt["status"], receipt["attempts"]), (first["id"], "verified", 2))

        with sqlite3.connect(self.db) as db:
            db.execute("""INSERT INTO pcp_operators (username, password, is_active, is_staff)
                          SELECT 'second-operator', password, 1, 1 FROM pcp_operators WHERE id=1""")
        other = self.sign_in("second-operator")
        self.assertNotIn(first["id"].encode(), other.request(site_path)[2])
        refused = browser.post("/sites/unconfigured.example/native", key=key)[2]
        self.assertIn(b"outside the configured routes", refused)
        self.assertIsNone(operations.inspect("panel:1", "unconfigured.example")["operation"])
        browser.post(site_path + "/archive")
        self.assertEqual(browser.post(site_path + "/native", key=key)[0], 404)
        self.assertNotIn(configured.encode(), browser.request("/?q=existing")[2])
        self.assertIn(b"Restore site", browser.request(site_path)[2])

    def test_operator_access_revocation(self):
        browser = self.sign_in()
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE pcp_operators SET is_staff=0")
        self.assertEqual(browser.request("/imports")[0], 403)
        browser.request("/login")
        self.assertEqual(
            browser.post("/login", username="operator", password=self.password)[1],
            "/login",
        )

    def test_login_throttle(self):
        browser = Browser(self.base)
        browser.request("/login")
        for _ in range(6):
            result = browser.post("/login", username="rate-check", password="invalid")
        self.assertEqual(result[0], 429)
