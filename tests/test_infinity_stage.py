"""Exercise operator staging and the installed-release switch in a disposable host tree."""

import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))
import approved_actions as adapter
import cli
import infinity_stage as staging
import releases
import schedules
import siteconfig as host

DOMAIN = "festival.example"
PREVIOUS = "b" * 40
TOKEN = "fixture-release-token"
INSTALLER = os.getenv("PCP_TEST_INFINITY_INSTALLER")


class StageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for module, fields in [
            (adapter, {"POLICY": self.root / "policy.json", "BUNDLES": self.root / "bundles"}),
            (staging, {"INSTALLER": self.root / "install.py"}),
            (host, {"ROOT": self.root, "HOMES": self.root / "homes", "REGISTRY": self.root / "sites"}),
            (releases, {"HOMES": self.root / "homes", "REGISTRY": self.root / "sites"}),
            (schedules, {"REGISTRY": self.root / "sites"}),
        ]:
            change = patch.multiple(module, **fields)
            change.start()
            self.addCleanup(change.stop)
        self.build = {"origin": "https://ci.example", "build": "42", "revision": "a" * 40, "sha256": "d" * 64}
        self.rules = {"deploy": True, "infinity-static": self.build}
        self.policy()
        self.folder = adapter.BUNDLES / DOMAIN
        self.folder.mkdir(parents=True)
        self.home = host.HOMES / DOMAIN
        (self.home / "releases" / PREVIOUS).mkdir(parents=True)
        (self.home / "current").symlink_to("releases/" + PREVIOUS)
        registry = host.REGISTRY / DOMAIN
        registry.mkdir(parents=True)
        (registry / "ready").touch()
        self.spec = registry / "spec.json"
        self.spec.write_text(json.dumps({"domain": DOMAIN, "webroot": "public_html"}))
        # No elevated rights in tests. Assert the places checked by the root ownership guard.
        self.real_guard = adapter.trusted
        change = patch.object(adapter, "trusted")
        self.trusted = change.start()
        self.addCleanup(change.stop)
        staging.INSTALLER.write_text("""
import os, sys
from pathlib import Path
assert sys.flags.isolated and 'fixture-release-token' not in sys.argv
assert os.environ['SLIPSTREAM_RELEASE_TOKEN'] == 'fixture-release-token'
assert os.environ['SLIPSTREAM_URL'] == 'https://ci.example'
assert sys.argv[1:-1] == ['--id', '42', '--commit', 'a'*40, '--sha256', 'd'*64, '--target']
target = Path(sys.argv[-1])
target.mkdir()
(target / 'index.html').write_text('<h1>Festival</h1>')
(target / 'style.css').write_text('body{}')
""")

    def policy(self):
        adapter.POLICY.write_text(json.dumps({DOMAIN: self.rules}))

    def stage(self):
        with patch.dict(os.environ, SLIPSTREAM_RELEASE_TOKEN=TOKEN, SLIPSTREAM_URL="https://wrong.example"):
            return staging.stage(DOMAIN)

    def test_stages_reproducible_site_bound_bundle_and_preserves_activation_and_rollback(self):
        result = self.stage()
        self.assertEqual(result, self.stage())
        self.assertEqual(host.active_release(DOMAIN), PREVIOUS)
        self.assertEqual(result["active"], PREVIOUS)
        self.assertEqual(result["status"], "staged")
        self.assertNotIn(TOKEN, json.dumps(result))
        self.trusted.assert_any_call(adapter.POLICY)
        self.trusted.assert_any_call(staging.INSTALLER)
        self.trusted.assert_any_call(self.folder, directory=True)
        sha = result["release"]
        self.assertRegex(sha, r"^[a-f0-9]{40}$")
        self.assertNotEqual(sha, self.build["revision"])
        bundle = self.folder / (sha + ".bundle")
        self.assertEqual(list(self.folder.iterdir()), [bundle])
        self.assertEqual(stat.S_IMODE(bundle.stat().st_mode), 0o600)
        self.assertEqual(adapter.command({"domain": DOMAIN, "action": "deploy", "release": sha}, {DOMAIN: self.rules}),
                         [adapter.HOST, "deploy", DOMAIN, str(bundle), sha])
        # Read the exact archive format used by releases.deploy. No service or site is provisioned.
        repo = self.root / "checkout"
        subprocess.run(["git", "clone", "--quiet", "--bare", bundle, repo], check=True)
        git = ["git", "--git-dir", repo]
        message = subprocess.check_output([*git, "log", "-1", "--format=%b", sha])
        self.assertEqual(json.loads(message), {**self.build, "domain": DOMAIN, "webroot": "public_html"})
        archive = subprocess.check_output([*git, "archive", "--format=tar", sha])
        with tarfile.open(fileobj=io.BytesIO(archive)) as tree:
            self.assertEqual(tree.getnames(), ["public_html", "public_html/index.html", "public_html/style.css"])
            self.assertEqual(tree.extractfile("public_html/index.html").read(), b"<h1>Festival</h1>")
        (self.home / "releases" / sha).mkdir()
        with patch.object(releases, "publish", side_effect=host.active_release):
            self.assertEqual(releases.activate(DOMAIN, sha), sha)
            self.assertEqual(releases.activate(DOMAIN, PREVIOUS), PREVIOUS)
        bundle.write_bytes(b"existing bundle")
        with self.assertRaisesRegex(ValueError, "different bundle"):
            self.stage()
        self.assertEqual(bundle.read_bytes(), b"existing bundle")

    def test_unapproved_input_and_panel_packets_cannot_start_a_download(self):
        with patch.object(staging, "download") as download:
            for key, value in (("revision", "../bad"), ("sha256", "a"*63), ("origin", "http://ci.example"),
                               ("build", "0"), ("target", "/tmp")):
                with self.subTest(key=key), patch.dict(self.build, {key: value}):
                    self.policy()
                    with self.assertRaises(ValueError):
                        self.stage()
            self.rules["deploy"] = False
            self.policy()
            with self.assertRaises(ValueError):
                self.stage()
            with self.assertRaises(ValueError):
                staging.stage("other.example")
            with self.assertRaises(ValueError):
                staging.stage("../" + DOMAIN)
            packet = {"action": "stage-infinity", "domain": DOMAIN}
            with self.assertRaises(ValueError):
                cli.rpc(io.BytesIO(json.dumps(packet).encode() + b"\n"))
            with self.assertRaises(ValueError):
                adapter.command(packet, {DOMAIN: self.rules})
            download.assert_not_called()

    def test_protection_and_invalid_artifact_fail_closed(self):
        self.folder.chmod(0o777)
        with self.assertRaises(ValueError):
            self.real_guard(self.folder, directory=True)
        self.folder.chmod(0o700)
        with patch.dict(os.environ, SLIPSTREAM_RELEASE_TOKEN=""), self.assertRaisesRegex(ValueError, "TOKEN"):
            staging.stage(DOMAIN)
        staging.INSTALLER.write_text("raise SystemExit(1)")
        with self.assertRaisesRegex(ValueError, "verification failed"):
            self.stage()
        staging.INSTALLER.write_text("import os, sys; os.mkdir(sys.argv[-1])")
        with self.assertRaisesRegex(ValueError, "index.html"):
            self.stage()
        self.spec.write_text(json.dumps({"domain": DOMAIN, "webroot": "../other"}))
        with self.assertRaisesRegex(ValueError, "static document root"):
            self.stage()
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertEqual(host.active_release(DOMAIN), PREVIOUS)

    def test_changing_the_approval_midway_leaves_no_bundle(self):
        download = staging.download

        def change(build, target):
            download(build, target)
            self.build["build"] = "43"
            self.policy()

        with patch.object(staging, "download", change), self.assertRaisesRegex(ValueError, "approval changed"):
            self.stage()
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertEqual(host.active_release(DOMAIN), PREVIOUS)

    @unittest.skipUnless(INSTALLER, "Set PCP_TEST_INFINITY_INSTALLER to the reviewed Slipstream install.py")
    def test_real_installer_with_loopback_approved_zip_and_mismatched_revision_and_digest(self):
        shutil.copyfile(INSTALLER, staging.INSTALLER)
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("index.html", "<h1>Festival</h1>")
        artifact = data.getvalue()
        digest = hashlib.sha256(artifact).hexdigest()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path != "/api/infinity-ci/releases/42/artifact" or self.headers.get("Authorization") != "Bearer " + TOKEN:
                    return self.send_error(403)
                self.send_response(200)
                self.send_header("X-CI-Revision", "a"*40)
                self.send_header("X-CI-Sha256", digest)
                self.end_headers()
                self.wfile.write(artifact)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.build.update(origin=f"http://127.0.0.1:{server.server_port}", sha256=digest)
        for bad in ({"sha256": "e"*64}, {"revision": "c"*40}):
            with patch.dict(self.build, bad):
                self.policy()
                with self.assertRaisesRegex(ValueError, "verification failed"):
                    self.stage()
                self.assertEqual(list(self.folder.iterdir()), [])
        self.policy()
        self.assertEqual(self.stage()["status"], "staged")
        self.assertEqual(host.active_release(DOMAIN), PREVIOUS)
