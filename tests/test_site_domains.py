"""Primary names, hosting-only inventory, per-domain checks and client boundaries."""

import json
import re
import sqlite3
import unittest

if __package__:
    from . import test_dashboard as panel
else:
    import test_dashboard as panel


class SiteDomainTests(unittest.TestCase):
    setUp = panel.DashboardTest.setUp
    start_dashboard = panel.DashboardTest.start_dashboard
    sign_in = panel.DashboardTest.sign_in
    enroll_client = panel.DashboardTest.enroll_client

    def test_www_aliases_stay_in_the_drilldown_and_out_of_the_index(self):
        op = self.sign_in()
        op.post("/sites", domain="church.com", aliases="www.church.com")
        site = "/sites/church.com"
        self.assertNotIn(b'more-domains', op.request("/")[2])
        for name in ["church.org", "www.church.org"]:
            op.post(site + "/domains", operation="add", hostname=name)
        op.post(site + "/domains", operation="primary", hostname="church.org")
        client, _, _ = self.enroll_client(op, "owner", ["church.com"])
        for viewer in [op, client]:
            listing = viewer.request("/")[2]
            self.assertIn(b'title="church.org, church.com">2 domains</a>', listing)
            self.assertNotIn(b"www.church.", listing)
            self.assertIn(b">church.org</a>", viewer.request("/?q=www.church.com")[2])
            details = viewer.request("/sites/church.org?tab=domains")[2]
            self.assertIn(b"Domains <small>2</small>", details)
            self.assertIn(b"/dns?hostname=www.church.com", details)
            self.assertIn(b"/dns?hostname=www.church.org", details)
            self.assertEqual(details.count(b'data-dns-setup="'), 4)
            self.assertIn(b'data-dns-setup="church.org"', details)
            self.assertIn(b'data-dns-setup="www.church.org"', details)
            self.assertIn(b'Keep MX, TXT and mail records intact.', details)
            self.assertNotIn(b'data-dns-setup=', listing)
        op.post(site + "/domains", operation="primary", hostname="www.church.org")
        listing = op.request("/")[2]
        self.assertIn(b">www.church.org</a>", listing)
        self.assertIn(b">2 domains</a>", listing)

    def test_primary_promotion_keeps_host_identity_and_each_destination(self):
        op = self.sign_in()
        receipts = self.work / "receipts"
        receipts.mkdir()
        base, target = "source.example.org", "main.example.org"
        site = "/sites/" + base
        primary = "/sites/" + target
        state = json.dumps(dict(php="8.3", webroot="public", user="fixture", certificate_expires="2030",
                                active="31" * 32, releases=[], backups=[]))
        receipt = receipts / (base + ".json")
        receipt.write_text(state)
        own, profile, _ = self.enroll_client(op, "owner", [base])
        other, _, _ = self.enroll_client(op, "outside")
        self.assertEqual(op.request(site + "/domains", fields={})[0], 419)
        self.assertEqual(op.post(site + "/destination", redirect="https://" + target)[0], 200)
        self.assertEqual(op.post(site + "/domains", operation="add", hostname=target.upper() + ".")[0], 200)
        promoted = op.post(site + "/domains", operation="primary", hostname=target)
        self.assertEqual(promoted[1], primary)
        self.assertIn(b"Hosting record", promoted[2])
        self.assertIn(b"Make primary", promoted[2])
        self.assertIn(target.encode(), op.request(profile)[2])
        for viewer in [op, own]:
            for path in [site, primary]:
                status, _, page = viewer.request(path)
                self.assertEqual(status, 200)
                self.assertIn(b'<h1 class="site-name">main.example.org</h1>', page)
                self.assertIn(b'href="https://main.example.org/"', page)
                self.assertIn(b"/sites/source.example.org/dns?hostname=main.example.org", page)
            self.assertIn(b">main.example.org</a>", viewer.request("/?q=source.example.org")[2])
            self.assertIn(b">main.example.org</a>", viewer.request("/?q=main.example.org")[2])
            self.assertIn(b'/sites/source.example.org/dns"', viewer.request(primary + "?tab=domains")[2])
            self.assertEqual(viewer.request(site + "/dns?hostname=outside.example.org")[0], 404)
        self.assertEqual(own.post(site + "/domains", operation="remove", hostname=base)[0], 403)
        self.assertNotIn(b'Make primary', own.request(primary + "?tab=domains")[2])
        self.assertEqual(other.request(primary)[0], 404)
        self.assertEqual(other.request(site + "?tab=domains")[0], 404)
        self.assertNotIn(target.encode(), other.request("/")[2])
        self.assertEqual(op.post(site + "/destination", hostname=target, title="Main")[1], primary)
        self.assertEqual(op.post(site + "/destination", hostname="outside.example.org", title="Other")[0], 404)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT * FROM panel_site").fetchall(), [])
            self.assertEqual(db.execute("SELECT domain,redirect,title FROM site_destinations ORDER BY domain").fetchall(),
                             [(target, None, "Main"), (base, "https://" + target + "/", None)])
        self.assertIn(b"already in use", op.post("/sites", domain=target)[2])
        self.assertIn(b"already in use", op.post("/sites", domain="other.example.org", aliases=target)[2])
        self.assertIn(b"Keep the primary", op.post(site + "/domains", operation="remove", hostname=target)[2])
        op.post(site + "/archive")
        self.assertEqual(own.request(primary)[0], 404)
        self.assertEqual(op.post(site + "/domains", operation="add", hostname="late.example.org")[0], 404)
        self.assertIn(target.encode(), op.request("/sites/archived?q=main.example.org")[2])
        archive = re.search(rb"/restore/(\d+)", op.request(site)[2])[1].decode()
        op.post(site + "/archive/" + archive, _method="DELETE", confirmation=base)
        self.assertEqual(op.request(primary)[0], 404)
        self.assertEqual(receipt.read_text(), state)
        with sqlite3.connect(self.db) as db:
            for table in ["site_domains", "site_destinations"]:
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)

    def test_add_site_to_client_and_revert_primary(self):
        op = self.sign_in()
        op.post("/sites", domain="first.example.org")
        op.post("/sites", domain="other.example.org", aliases="taken.example.org")
        client, path, _ = self.enroll_client(op, "client", ["first.example.org"])
        user = path.split("/")[-1]
        self.assertIn(('value="' + user + '" selected').encode(), op.request("/sites/create?client=" + user)[2])
        op.post("/sites", domain="second.example.org", aliases="alias.example.org", client=user)
        site = "/sites/second.example.org"
        for host in ["first.example.org", "taken.example.org", "alias.example.org"]:
            self.assertIn(b"already in use", op.post(site + "/domains", operation="add", hostname=host)[2])
        self.assertEqual(op.post(site + "/domains", operation="primary", hostname="taken.example.org")[0], 404)
        self.assertEqual(op.post(site + "/domains", operation="primary", hostname="alias.example.org")[1],
                         "/sites/alias.example.org")
        listing = client.request("/")[2]
        self.assertIn(b"first.example.org", listing)
        self.assertIn(b"alias.example.org", listing)
        self.assertNotIn(b"other.example.org", listing)
        self.assertEqual(op.post(site + "/domains", operation="primary", hostname="second.example.org")[1], site)
        op.post(site + "/domains", operation="remove", hostname="alias.example.org")
        self.assertEqual(op.request("/sites/alias.example.org")[0], 404)
        self.assertNotIn(b"alias.example.org", client.request(site + "?tab=domains")[2])
        self.assertEqual(client.request("/sites/other.example.org")[0], 404)

    def test_existing_host_cannot_be_taken_over_by_promoting_an_older_alias(self):
        op = self.sign_in()
        alias = "separate.example.org"
        op.post("/sites", domain="original.example.org", aliases=alias)
        receipts = self.work / "receipts"
        receipts.mkdir()
        (receipts / (alias + ".json")).write_text("{}")
        site = "/sites/original.example.org"
        result = op.post(site + "/domains", operation="primary", hostname=alias)
        self.assertIn(b"already in use", result[2])
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM site_domains").fetchone(), (0,))
