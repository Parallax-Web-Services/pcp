import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest import TestCase
from .parachute import FORMAT, normalize
from . import package


class ParachuteTest(TestCase):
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
