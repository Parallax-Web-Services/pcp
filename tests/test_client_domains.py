"""Check that a client's hosting assignments follow the site, not each alias."""

import json
import sqlite3
import subprocess
import unittest

if __package__:
    from . import test_dashboard as panel
else:
    import test_dashboard as panel


class ClientDomainTests(unittest.TestCase):
    setUp = panel.DashboardTest.setUp
    start_dashboard = panel.DashboardTest.start_dashboard
    sign_in = panel.DashboardTest.sign_in
    enroll_client = panel.DashboardTest.enroll_client

    def test_grants_count_sites_and_follow_their_primary_domain(self):
        op = self.sign_in()
        op.post("/sites", domain="alpha.example", aliases="www.alpha.example")
        alice, profile, _ = self.enroll_client(op, "alice", ["alpha.example"])
        client_id = profile.split("/")[-1]
        create = "/sites/create?client=" + client_id
        self.assertIn(create.encode(), op.request(profile)[2])
        self.assertIn(f'<option value="{client_id}" selected'.encode(), op.request(create)[2])
        op.post("/sites", domain="bravo.example", aliases="www.bravo.example shop.bravo.example", client=client_id)
        for operation in ["add", "primary"]:
            self.assertEqual(op.post("/sites/alpha.example/domains", operation=operation,
                                     hostname="new.example")[0], 200)
        self.assertEqual(alice.request("/sites/new.example")[0], 200)

        directory = op.request("/clients")[2]
        self.assertIn("2 sites · 4 domains".encode(), directory)
        self.assertIn(b'/sites/alpha.example?tab=domains">new.example</a>', directory)
        self.assertIn(b"<small>alpha.example</small>", directory)
        self.assertIn(b"shop.bravo.example", directory)
        self.assertNotIn(b"www.alpha.example", directory)
        self.assertNotIn(b"www.bravo.example", directory)
        edit = op.request(profile)[2]
        self.assertIn(b'Manage domains for new.example', edit)
        self.assertIn(b'Also alpha.example, www.alpha.example', edit)
        self.assertEqual(edit.count(b'name="hosting[]"'), 2)
        self.assertIn(b'name="hosting[]" value="alpha.example" checked', edit)
        self.assertIn(b'name="hosting[]" value="bravo.example" checked', edit)

        # Attaching an alias cannot create a separate site permission.
        self.assertEqual(alice.request("/clients")[0], 403)
        response = op.request(profile, fields={"_token": op.token, "_method": "PUT", "name": "Alice",
                                               "hosting[]": ["new.example"]}, headers={"Accept": "application/json"})
        self.assertEqual(response[0], 422)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(json.loads(db.execute("SELECT hosting FROM pcp_clients").fetchone()[0]),
                             ["alpha.example", "bravo.example"])

        op.post("/sites/alpha.example/archive")
        for page in [op.request(profile)[2], op.request("/clients")[2]]:
            self.assertIn(b"access paused", page)
            self.assertNotIn(b"/sites/alpha.example?tab=domains", page)
        self.assertNotIn(b'new.example', op.request("/clients/create")[2])
        self.assertEqual(alice.request("/sites/alpha.example")[0], 404)
        self.assertEqual(alice.request("/sites/bravo.example")[0], 200)

    def test_directory_counts_each_apex_once_and_edit_keeps_its_www_alias(self):
        op = self.sign_in()
        op.post("/sites", domain="church.org", aliases="www.church.org church.com www.church.com")
        _, profile, _ = self.enroll_client(op, "church", ["church.org"])
        directory = op.request("/clients")[2]
        self.assertIn("1 site · 2 domains".encode(), directory)
        self.assertIn(b">church.org</a>", directory)
        self.assertIn(b"church.com", directory)
        self.assertNotIn(b"www.church.", directory)
        edit = op.request(profile)[2]
        self.assertIn(b"www.church.org", edit)
        self.assertIn(b"www.church.com", edit)

    def test_builder_only_account_lists_its_domains_without_hosting(self):
        root = panel.ROOT.parent / "fellowship"
        if not (root / "public/build/manifest.json").is_file():
            self.skipTest("Requires a built Fellowship checkout.")
        database = self.work / "database/database.sqlite"
        database.parent.mkdir()
        database.touch()
        env = {**self.env, "PCP_INFINITY_ROOT": str(root), "PCP_INFINITY_DATA": str(self.work),
               "PCP_INFINITY_OPERATOR": "operator", "PCP_INFINITY_TEAM": "nexus:42",
               "PCP_INFINITY_PUBLIC_URL": "https://example.test"}
        subprocess.run(["php", "artisan", "migrate", "--force", "--database=infinity", "--realpath",
                        "--path=" + str(root / "modules/infinity/database/migrations")],
                       env=env, cwd=panel.ROOT, check=True, capture_output=True)
        self.start_dashboard(env)
        op = self.sign_in()
        slug = json.loads(op.post("/infinity/studio", name="Church", team="nexus:42")[2])["slug"]
        with sqlite3.connect(database) as db:
            db.executemany("INSERT INTO infinity_domains(host,site_id,canonical) VALUES (?,1,?)",
                           [("church.org", 1), ("church.com", 0), ("www.church.org", 0)])
        op.post("/sites", domain="church.com")
        client, profile, _ = self.enroll_client(op, "publisher", builders=["nexus:42/fellowship/1/" + slug])
        listing = op.request("/clients")[2]
        self.assertIn(b"No hosting", listing)
        self.assertIn(b"church.org, church.com", listing)
        self.assertNotIn(b"www.church.org", listing)
        edit = op.request(profile)[2]
        self.assertIn(b"church.org, church.com", edit)
        self.assertIn(b"www.church.org", edit)
        self.assertEqual(client.request("/sites/church.com")[0], 404)
