"""Test the Laravel HTTP middleware and an upgrade from the pilot's password format."""

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import subprocess
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from http.cookiejar import CookieJar
from io import BytesIO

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

    def post(self, path, **fields):
        return self.request(path, fields={"_token": self.token, **fields})


class DashboardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        work = Path(self.tmp.name)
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
        env = {
            **os.environ,
            "APP_ENV": "production",
            "APP_DEBUG": "false",
            "APP_KEY": "base64:" + base64.b64encode(os.urandom(32)).decode(),
            "DB_DATABASE": str(self.db),
            "LARAVEL_STORAGE_PATH": str(work / "storage"),
            "PCP_HOST_RECEIPTS": str(work / "receipts"),
            "LOG_CHANNEL": "stderr",
        }
        env.pop("PCP_ENV_FILE", None)
        subprocess.run(
            ["php", "artisan", "migrate", "--force"],
            cwd=ROOT,
            env=env,
            check=True,
            capture_output=True,
        )
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        self.base = f"http://127.0.0.1:{port}"
        self.server = subprocess.Popen(
            ["php", "-S", f"127.0.0.1:{port}", "-t", "public", "public/index.php"],
            cwd=ROOT,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        def stop():
            self.server.terminate()
            self.server.wait(timeout=5)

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
        for path in ["/", "/imports", "/imports/toolkit.zip", "/sites/fixture.example"]:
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

    def sign_in(self):
        browser = Browser(self.base)
        browser.request("/login")
        self.assertEqual(
            browser.post("/login", username="operator", password=self.password)[1], "/"
        )
        return browser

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
        browser.post("/logout")
        self.assertEqual(
            browser.request(
                review + "/manifest.json", headers={"Accept": "application/json"}
            )[0],
            401,
        )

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
