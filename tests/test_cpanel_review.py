import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from panel import dns_review, parachute

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))
import sitearchive

spec = importlib.util.spec_from_file_location("parachute_batch", ROOT / "tools/parachute-batch.py")
batch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(batch)


def record(code="NOERROR", addresses=()):
    return {"code": code, "addresses": list(addresses), "cnames": [], "ttl": 60}


def site(domain="shop.example.test", directory="public_html", action="archive"):
    return {"domain": domain, "aliases": [], "sourceAccount": "shop", "sourceAddresses": ["8.8.8.8"],
            "documentRoot": directory, "filesRoot": directory, "accountDatabases": ["shop_main", "shop_old"],
            "decision": {"action": action, "databaseMode": "selected", "databases": ["shop_main", "shop_old"]}}


class CpanelReviewTests(unittest.TestCase):
    def test_web_resolution_across_both_providers(self):
        def check(answers):
            def lookup(query):
                _, provider, kind = query
                return query, answers[provider][kind]
            with patch.object(dns_review, "lookup", side_effect=lookup):
                return dns_review.web_resolution("shop.example.org")

        for code, expected in [("NOERROR", "empty"), ("NXDOMAIN", "missing"), ("SERVFAIL", "servfail"),
                               ("UNAVAILABLE", "unknown")]:
            answers = {p: {k: record(code) for k in dns_review.TYPES} for p in dns_review.RESOLVERS}
            self.assertEqual(check(answers)["state"], expected)
        v6 = "2606:4700:4700::1111"
        answers = {p: {"A": record(), "AAAA": record(addresses=[v6])} for p in dns_review.RESOLVERS}
        self.assertEqual(check(answers)["state"], "resolved")
        self.assertEqual(check(answers)["addresses"], [v6])
        answers["Google"]["AAAA"] = record("SERVFAIL")
        self.assertEqual(check(answers)["state"], "partial")
        answers["Google"]["AAAA"] = record()
        self.assertEqual(check(answers)["state"], "partial")

    def test_ns_fallback_is_per_resolver_and_does_not_override_web_routing(self):
        row = site("shop.example.test")
        row["aliases"] = ["v6.example.test", "missing.example.test", "www.example.test", "*.example.test"]
        calls = []

        def lookup(query):
            name, resolver, kind = query
            calls.append(query)
            if name.startswith("missing."):
                answer = record("NXDOMAIN") if kind != "NS" else {"code": "NXDOMAIN", "nameservers": [], "ttl": None}
            elif kind == "NS":
                answer = {"code": "NOERROR", "nameservers": ["ns.example.test"], "ttl": 90}
            elif kind == "A" and (name == row["domain"] or name.startswith("www.") and resolver == "Google"):
                answer = record(addresses=["8.8.8.8"])
            elif kind == "AAAA" and name.startswith("v6."):
                answer = record(addresses=["2606:4700:4700::1111"])
            else:
                answer = record()
            return query, answer

        with patch.object(dns_review, "lookup", side_effect=lookup), patch.object(dns_review, "parent_delegation") as parent:
            results = dns_review.audit([row])[row["domain"]]["names"]
        parent.assert_not_called()
        self.assertFalse(any(q[0].startswith("*.") for q in calls))
        self.assertEqual({(n,r) for n,r,k in calls if k == "NS"},
                         {("www.example.test","Cloudflare"), *[(n,r) for n in row["aliases"][:2] for r in dns_review.RESOLVERS]})
        self.assertEqual(results[row["domain"]]["status"], "source")
        self.assertEqual(results["v6.example.test"]["status"], "other")
        self.assertEqual(results["missing.example.test"]["status"], "missing")
        self.assertEqual(results["www.example.test"]["status"], "mixed")

    def test_parent_referral_survives_servfail_and_manifest_roundtrip(self):
        row = site("shop.example.test")
        def dig(name, kind, server=None):
            if name == "test" and server is None:
                return [("answer","test","ns.registry.test")]
            if name == "ns.registry.test":
                return [("answer",name,"8.8.8.8")]
            if server == "8.8.8.8":
                return [("authority","example.test","ns.host.test"), ("authority","test","ignore.test"),
                        ("authority","ample.test","ignore.test"), ("answer","shop.example.test","ignore.test")]
            return []

        def failed(query):
            return query, ({"code": "SERVFAIL", "nameservers": [], "ttl": None} if query[2] == "NS" else record("SERVFAIL"))

        with patch.object(dns_review, "lookup", side_effect=failed), patch.object(dns_review, "dig", side_effect=dig):
            row["dns"] = dns_review.audit([row])[row["domain"]]
        result = row["dns"]["names"][row["domain"]]
        self.assertEqual((result["status"], result["addresses"]), ("unknown", []))
        self.assertEqual(result["delegation"], {"zone":"example.test", "parent":"test", "nameservers":["ns.host.test"]})
        doc = {"format":parachute.FORMAT, "source":"cPanel / WHM", "sourceServer":"server.example.test","sites":[row]}
        saved = parachute.normalize(json.dumps(doc).encode(), "parachute")[0]
        self.assertEqual(saved["sites"][0]["dns"]["names"], row["dns"]["names"])
        result["delegation"]["zone"] = "ample.test"
        with self.assertRaisesRegex(ValueError, "delegation"):
            parachute.normalize(json.dumps(doc).encode(), "parachute")

    def test_dig_accepts_only_requested_rr_type_and_public_destination(self):
        output = """;; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 1
;; AUTHORITY SECTION:
example.test. 3600 IN NS ns1.dns.test.
example.test. 3600 IN A 8.8.8.8
;; ADDITIONAL SECTION:
ns1.dns.test. 3600 IN A 8.8.8.8
"""
        with patch.object(dns_review.subprocess, "run", return_value=subprocess.CompletedProcess([],0,output)) as run:
            self.assertEqual(dns_review.dig("example.test", "NS", "10.0.0.1"), [])
            run.assert_not_called()
            self.assertEqual(dns_review.dig("example.test", "NS", "8.8.8.8"), [("authority","example.test","ns1.dns.test")])

    def test_archive_auto_uses_only_a_local_configured_and_mapped_database(self):
        for config, fields, markers in [
            (".env", b"DB_CONNECTION=mysql\nDB_HOST=localhost\nDB_DATABASE='shop_main'\n", ["artisan","bootstrap/app.php"]),
            ("app/etc/local.xml", b"<config><global><resources><default_setup><connection><host>127.0.0.1</host><dbname>shop_main</dbname></connection></default_setup></resources></global></config>", ["app/Mage.php"]),
        ]:
            with self.subTest(config=config), tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp)
                row = site()
                row["decision"] = {"action":"archive", "databaseMode":"auto", "databases":[]}
                source = io.BytesIO()
                with tarfile.open(fileobj=source, mode="w") as tar:
                    sitearchive.add_bytes(tar, config, fields)
                    for marker in markers:
                        sitearchive.add_bytes(tar, marker, b"")
                with tarfile.open(fileobj=io.BytesIO(), mode="w") as tar:
                    source.seek(0)
                    sitearchive.copy_files(tar, source, Path("public_html"), Path("public_html"), work)
                self.assertEqual(sitearchive.archive_databases(row, work, False), ["shop_main"])
                row["accountDatabases"] = []
                with self.assertRaisesRegex(ValueError, "not mapped"):
                    sitearchive.archive_databases(row, work, False)
                for filename in ("dotenv", "magento.xml"):
                    if (work / filename).exists():
                        (work / filename).write_bytes(fields.replace(b"localhost", b"external.test").replace(b"127.0.0.1", b"external.test"))
                with self.assertRaisesRegex(ValueError, "connection"):
                    sitearchive.archive_databases(row, work, False)

    def test_dns_errors_missing_mixed_and_proxy_addresses(self):
        def status(first, second):
            providers = {name: {"A": a, "AAAA": record()} for name, a in zip(dns_review.RESOLVERS, [first, second])}
            return dns_review.summarize(providers, ["8.8.8.8"])["status"]

        origin, proxy = record(addresses=["8.8.8.8"]), record(addresses=["1.1.1.1"])
        self.assertEqual(status(origin, origin), "source")
        self.assertEqual(status(proxy, proxy), "other")
        self.assertEqual(status(origin, proxy), "mixed")
        self.assertEqual(status(record(), record()), "missing")
        self.assertEqual(status(record("SERVFAIL"), origin), "unknown")

    def test_names_and_decisions_roundtrip_and_skip_needs_no_connections(self):
        row = site(action="skip")
        row["aliases"] = ["alias.example.test"]
        answers = {resolver: {"A": record(addresses=["8.8.8.8"]), "AAAA": record()} for resolver in dns_review.RESOLVERS}
        row["dns"] = {"checkedAt": "2026-01-01T12:00:00Z", "names": {row["domain"]: {"responses": {}},
                      "alias.example.test": {"responses": answers, "status": "other"}}}
        doc = {"format": parachute.FORMAT, "source": "cPanel / WHM", "sourceServer": "source.example.test", "sites": [row]}
        result, fingerprint = parachute.normalize(json.dumps(doc).encode(), "parachute")
        self.assertEqual(result["sites"][0]["dns"]["names"]["alias.example.test"]["status"], "source")
        data = json.dumps(result).encode()
        self.assertEqual(parachute.normalize(data, "parachute"), (result, fingerprint))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "review.json"
            path.write_bytes(data)
            proc = subprocess.run([sys.executable, str(ROOT / "tools/parachute-batch.py"), str(path),
                                   "--execute", "--ssh-config", str(Path(tmp) / "absent-config")], check=True, capture_output=True)
            self.assertIn(b"skip     shop.example.test", proc.stdout)

    def test_nested_paths_are_excluded_even_when_skip_is_pending(self):
        parent = site()
        child = site("other.example.test", "public_html/other", "review")
        sibling = site("sibling.example.test", "public_html2")
        self.assertEqual(batch.exclusions(parent, [parent, child, sibling], "public_html"), ["other"])
        child["documentRoot"] = None
        with self.assertRaisesRegex(ValueError, "Verify the directory"):
            batch.exclusions(parent, [parent, child], "public_html")

    def test_file_and_multiple_schema_archive_and_atomic_destination_receipt(self):
        tree = io.BytesIO()
        with tarfile.open(fileobj=tree, mode="w") as contents:
            sitearchive.add_bytes(contents, "./asset.txt", b"Original content")
            link = tarfile.TarInfo("./alias")
            link.type, link.linkname = tarfile.SYMTYPE, "asset.txt"
            contents.addfile(link)
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            bundle = work / "site.tar.gz"
            inputs = [io.BytesIO(tree.getvalue()), io.BytesIO(b"CREATE TABLE a(id INT);"), io.BytesIO(b"CREATE TABLE b(id INT);")]
            with patch.object(sitearchive, "ssh_stream", side_effect=inputs):
                digest = sitearchive.archive_site(site(), "old-host", None, ["other"], bundle)
            with tarfile.open(bundle, "r:gz") as tar:
                self.assertEqual(tar.extractfile("homedir/public_html/asset.txt").read(), b"Original content")
                self.assertTrue(tar.getmember("homedir/public_html/alias").issym())
                self.assertEqual(tar.extractfile("mysql/shop_old.sql").read(), b"CREATE TABLE b(id INT);")
                self.assertEqual(json.load(tar.extractfile("parachute-site.json"))["databases"], ["shop_main", "shop_old"])
            data = bundle.read_bytes()
            self.assertEqual(digest, hashlib.sha256(data).hexdigest())
            with patch.object(sitearchive, "ROOT", work):
                with self.assertRaisesRegex(ValueError, "integrity"):
                    sitearchive.store_archive("shop.example.test", digest, io.BytesIO(data[:-1]))
                self.assertEqual(list((work / "archives/shop.example.test").iterdir()), [])
                receipt = sitearchive.store_archive("shop.example.test", digest, io.BytesIO(data))
                self.assertEqual(receipt, sitearchive.store_archive("shop.example.test", digest, io.BytesIO(data)))
                self.assertEqual(Path(receipt["path"]).stat().st_mode & 0o777, 0o600)
                self.assertFalse((work / "sites").exists())

    def test_archive_fails_without_a_required_schema_and_leaves_no_bundle(self):
        row = site()
        row["decision"]["databaseMode"] = "none"
        tree = io.BytesIO()
        with tarfile.open(fileobj=tree, mode="w") as contents:
            sitearchive.add_bytes(contents, "./wp-settings.php", b"<?php")
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "site.tar.gz"
            with patch.object(sitearchive, "ssh_stream", return_value=io.BytesIO(tree.getvalue())), \
                    self.assertRaisesRegex(ValueError, "requires its database"):
                sitearchive.archive_site(row, "source", None, [], bundle)
            self.assertFalse(bundle.exists())
