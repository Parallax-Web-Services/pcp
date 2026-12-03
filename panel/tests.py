import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, SimpleTestCase
from django.urls import reverse
from .models import ImportBatch, Site
from .parachute import FORMAT, normalize
from . import package


class ParachuteTest(SimpleTestCase):
    def test_legacy_capture_returns_only_primary_domains(self):
        script = Path(__file__).resolve().parents[1] / "tools/cpanel-domains.sh"
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "one").write_text(
                "USER=user\nDNS=primary.example\nDNS1=alias.example\nCONTACTEMAIL=operator@example.test\n"
            )
            (folder / "two").symlink_to(folder / "one")
            self.assertEqual(
                subprocess.check_output(["sh", script, folder], text=True),
                "primary.example\n",
            )

    def test_pack_uses_committed_code_and_verifies_the_named_site(self):
        tools = Path(__file__).resolve().parents[1] / "tools"
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            repo = work / "project"
            (repo / "httpdocs").mkdir(parents=True)
            (repo / "httpdocs/index.php").write_text("<?php echo 42;")
            subprocess.run(["git", "init", "--quiet", repo], check=True)
            subprocess.run(["git", "-C", repo, "add", "."], check=True)
            subprocess.run(
                [
                    "git",
                    "-C",
                    repo,
                    "-c",
                    "user.name=Example",
                    "-c",
                    "user.email=demo@example.test",
                    "commit",
                    "-qm",
                    "Application",
                ],
                check=True,
            )
            uploads = work / "uploads"
            uploads.mkdir()
            (uploads / "logo.txt").write_text("Logo")
            (work / "site.sql").write_text("SELECT 1;")
            (work / "plan.json").write_text(
                json.dumps(normalize(b"site.example\n", "plesk")[0])
            )
            args = [
                sys.executable,
                tools / "parachute-pack.py",
                "--plan",
                work / "plan.json",
                "--repository",
                repo,
                "--webroot",
                "httpdocs",
                "--database",
                work / "site.sql",
                "--uploads",
                uploads,
                "--output",
                work / "handoff",
                "--site",
            ]
            rejected = subprocess.run([*args, "unknown.example"], capture_output=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertFalse((work / "handoff").exists())
            subprocess.run([*args, "site.example"], check=True, capture_output=True)
            handoff = work / "handoff"
            manifest = json.loads((handoff / "manifest.json").read_text())
            self.assertEqual(manifest["sourcePlatform"], "Plesk")
            self.assertEqual(
                manifest["files"],
                {n: package.digest(handoff / n) for n in package.FILES},
            )
            self.assertEqual(handoff.stat().st_mode & 0o777, 0o700)
            expected = subprocess.check_output(
                ["git", "-C", repo, "rev-parse", "HEAD"], text=True
            ).strip()
            self.assertEqual(manifest["release"], expected)

    def test_three_sources_round_trip_without_raw_provider_metadata(self):
        examples = [
            (
                "whm",
                json.dumps(
                    {
                        "metadata": {"result": 1},
                        "data": {
                            "acct": [
                                {
                                    "domain": "News.Example.",
                                    "email": "private@example.test",
                                }
                            ]
                        },
                    }
                ),
            ),
            (
                "forge",
                json.dumps(
                    {
                        "data": [
                            {
                                "attributes": {
                                    "name": "news.example",
                                    "aliases": ["www.news.example"],
                                    "php_version": "php83",
                                    "deploy_token": "secret",
                                }
                            }
                        ],
                        "links": {"next": "page2"},
                    }
                ),
            ),
            ("plesk", "news.example\n"),
        ]
        for source, raw in examples:
            with self.subTest(source=source):
                doc, digest = normalize(raw.encode(), source)
                self.assertEqual(doc["sites"][0]["domain"], "news.example")
                self.assertEqual(doc["additionalPagesAdvertised"], source == "forge")
                canonical = json.dumps(doc)
                self.assertNotIn("private@", canonical)
                self.assertNotIn("secret", canonical)
                self.assertEqual(normalize(canonical.encode(), "parachute")[1], digest)

    def test_portable_manifest_keeps_operator_checks_and_aliases(self):
        doc = {
            "format": FORMAT,
            "source": "cPanel / WHM",
            "destination": "My own server or VM",
            "inventoryType": "local-capture",
            "sites": [
                {
                    "domain": "shop.example",
                    "aliases": ["*.shop.example"],
                    "phpVersion": None,
                    "checklist": [
                        {"id": "archive", "task": "Restore a backup", "verified": True}
                    ],
                }
            ],
        }
        received, _ = normalize(json.dumps(doc).encode(), "parachute")
        self.assertEqual(received["sites"], doc["sites"])
        doc["destination"] = "Laravel Cloud"
        with self.assertRaises(ValueError):
            normalize(json.dumps(doc).encode(), "parachute")

    def test_bad_rows_cannot_partially_import(self):
        for raw, kind in [
            (b"a.example\na.example\n", "plesk"),
            (b"a.example\nhttps://wrong.example", "plesk"),
            (b'{"status":0,"data":{"acct":[{"domain":"a.example"}]}}', "whm"),
        ]:
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                normalize(raw, kind)


class OperatorFlowTest(TestCase):
    def setUp(self):
        self.operator = get_user_model().objects.create_user(
            "operator", password="test-password", is_staff=True
        )

    def test_review_apply_repeat_and_download(self):
        self.assertEqual(self.client.get("/").status_code, 302)
        self.client.force_login(self.operator)

        def upload():
            return self.client.post(
                "/imports/",
                {
                    "kind": "plesk",
                    "inventory": SimpleUploadedFile("sites.txt", b"site.example\n"),
                },
            )

        preview = upload()
        self.assertEqual(preview.status_code, 302)
        self.assertFalse(Site.objects.exists())
        batch = ImportBatch.objects.get()
        self.assertEqual(upload().url, preview.url)
        for _ in range(2):
            self.client.post(reverse("apply", args=[batch.pk]))
        self.assertEqual(Site.objects.count(), 1)
        self.assertEqual(
            self.client.get(reverse("download", args=[batch.pk])).json()["format"],
            FORMAT,
        )
        self.assertContains(
            self.client.get("/sites/site.example/"), "Prepare private site"
        )

    def test_operator_boundary_and_csrf(self):
        normal = get_user_model().objects.create_user("reader", password="x")
        self.client.force_login(normal)
        self.assertEqual(self.client.get("/imports/").status_code, 403)
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.operator)
        self.assertEqual(protected.post("/imports/", {}).status_code, 403)

    def test_site_checks_export_and_reimport_without_preparing_a_host(self):
        self.client.force_login(self.operator)
        preview = self.client.post(
            "/imports/",
            {
                "kind": "plesk",
                "inventory": SimpleUploadedFile(
                    "sites.txt", b"one.example\ntwo.example\n"
                ),
            },
        )
        batch = ImportBatch.objects.get()
        url = reverse("checklist", args=[batch.pk, "one.example"])
        self.assertContains(self.client.get(url), "Migration checklist")
        doc = self.client.get(reverse("download", args=[batch.pk])).json()
        repeated = self.client.post(
            "/imports/",
            {
                "kind": "parachute",
                "inventory": SimpleUploadedFile("plan.json", json.dumps(doc).encode()),
            },
        )
        self.assertEqual(repeated.url, preview.url)
        self.client.post(url, {"verified": ["login", "jobs"]})
        self.assertEqual(
            self.client.post(url, {"verified": ["unknown_step"]}).status_code, 400
        )
        updated = self.client.get(reverse("download", args=[batch.pk])).json()
        self.assertEqual(
            [c["id"] for c in updated["sites"][0]["checklist"] if c["verified"]],
            ["login", "jobs"],
        )
        self.assertFalse(any(c["verified"] for c in updated["sites"][1]["checklist"]))
        self.assertFalse(Site.objects.exists())

    @patch("panel.host.request_action")
    def test_requested_runtime_cannot_be_silently_downgraded(self, action):
        self.client.force_login(self.operator)
        self.client.post(
            "/imports/",
            {
                "kind": "forge",
                "inventory": SimpleUploadedFile(
                    "forge.json",
                    b'{"sites":[{"name":"demo.example","php_version":"php84"}]}',
                ),
            },
        )
        self.client.post(reverse("apply", args=[ImportBatch.objects.get().pk]))
        resp = self.client.post(
            "/sites/demo.example/action/", {"operation": "prepare"}, follow=True
        )
        self.assertContains(resp, "different PHP version")
        action.assert_not_called()
