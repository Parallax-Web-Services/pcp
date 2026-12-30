"""Check routing decisions, node credentials and operator-only onboarding without public traffic."""

import json
import re
import sqlite3
import subprocess
import unittest
from unittest.mock import patch

from panel import dns_review as dns

if __package__:
    from . import test_dashboard as panel
else:
    import test_dashboard as panel


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.directory = {"local.example.org": ["8.8.8.8", "2001:4860:4860::8888"], "peer.example.org": ["1.1.1.1"]}
        self.target = {"node": "local.example.org", "redirect": None, "title": None}

    def route(self, ips, state="resolved"):
        return dns.destination("shop.example.org", {"addresses": ips, "state": state}, self.directory, self.target)

    @patch.object(dns, "https_check")
    def test_unapproved_and_incomplete_answers_never_trigger_probes(self, check):
        for state in ["missing", "partial", "unknown", "empty", "servfail"]:
            self.assertEqual(self.route(["8.8.8.8"], state)["status"], state)
        self.assertEqual(self.route(["1.1.1.1"])["status"], "peer")
        self.assertEqual(self.route(["8.8.8.8", "2606:4700:4700::1111"])["status"], "mixed")
        self.assertEqual(self.route(["1.1.1.1", "9.9.9.9"])["status"], "mixed")
        self.assertEqual(self.route(["10.0.0.1"])["status"], "elsewhere")
        self.directory = {}
        self.assertEqual(self.route(["8.8.8.8"])["status"], "unconfigured")
        self.directory = None
        self.assertEqual(self.route(["8.8.8.8"])["status"], "unavailable")
        check.assert_not_called()

    @patch.object(dns, "https_check")
    def test_shared_ingress_title_and_redirect_checks(self, check):
        check.return_value = {"code": 200, "title": "Store & Co"}
        ips = ["8.8.8.8"]
        self.assertEqual(self.route(ips)["status"], "match")
        self.directory["edge.example.org"] = ips
        self.assertEqual(self.route(ips)["status"], "shared")
        self.target["title"] = "Store & Co"
        self.assertEqual(self.route(ips)["status"], "site_match")
        check.return_value = {"code": 200, "title": "Default site"}
        self.assertEqual(self.route(ips)["status"], "wrong_site")
        self.target.update(title=None, redirect="https://shop.example.org/sign-in")
        self.assertEqual(self.route(ips)["status"], "redirect_mismatch")
        check.return_value = {"code": 302, "location": self.target["redirect"]}
        self.assertEqual(self.route(ips)["status"], "redirect")
        check.side_effect = [{"code": 301, "location": self.target["redirect"]}, {"error": "tls"}]
        self.assertEqual(self.route(self.directory["local.example.org"])["status"], "https_error")

    @patch.object(dns, "SiteConnection")
    def test_https_probe_is_bounded_and_does_not_follow_redirects(self, connection):
        for address in ["::1", "169.254.169.254", "127.0.0.1", "224.0.0.1", "fc00::1"]:
            self.assertEqual(dns.https_check("shop.example.org", address)["error"], "blocked")
        connection.assert_not_called()
        reply = connection.return_value.getresponse.return_value
        reply.status = 302
        reply.getheader.return_value = "/sign-in?token=private"
        result = dns.https_check("shop.example.org", "8.8.8.8")
        self.assertEqual(result["location"], "https://shop.example.org/sign-in")
        self.assertTrue(result["redacted"])
        self.assertNotIn("private", json.dumps(result))
        connection.return_value.request.assert_called_once()
        reply.read.assert_not_called()
        reply.status = 200
        reply.headers.get_content_type.return_value = "text/html"
        reply.read.return_value = b"<title>  News &amp; Views </title>"
        self.assertEqual(dns.https_check("shop.example.org", "8.8.8.8", True)["title"], "News & Views")
        reply.read.assert_called_once_with(65536)


class DirectoryTests(unittest.TestCase):
    setUp = panel.DashboardTest.setUp
    sign_in = panel.DashboardTest.sign_in
    enroll_client = panel.DashboardTest.enroll_client

    def start_dashboard(self, env):
        env.update(PCP_PUBLIC_HOST="node.example.org", PCP_DIRECTORY_FILE=str(self.work / "directory.json"))
        panel.DashboardTest.start_dashboard(self, env)

    def test_operator_controls_and_cleanup(self):
        op = self.sign_in()
        op.post("/sites", domain="shop.example.org")
        path = "/sites/shop.example.org"
        for ip in ["127.0.0.1", "10.1.0.1", "not-an-ip", "::1", "ff02::1", "224.0.0.1"]:
            op.post("/servers", hostname="invalid-node.example.org", addresses=ip)
        self.assertNotIn(b"invalid-node", op.request("/servers")[2])
        op.post("/servers", hostname="node.example.org", addresses="8.8.8.8, 2001:4860:4860::8888")
        op.post("/servers", hostname="peer.example.org", addresses="1.1.1.1")
        self.assertIn(b"peer.example.org", op.request(path + "?tab=settings")[2])
        self.assertEqual(op.request(path + "/destination", fields={})[0], 419)
        for form in [{"node": "unknown.example.org"}, {"redirect": "https://name:secret@example.org/"},
                     {"redirect": "https://example.org/?key=secret"}, {"redirect": "http://example.org/"},
                     {"redirect": "https://example.org/", "title": "Two expectations"}]:
            response = op.request(path + "/destination", fields={"_token": op.token, **form},
                                  headers={"Accept": "application/json"})
            self.assertEqual(response[0], 422, form)
        self.assertEqual(op.post(path + "/destination", node="peer.example.org", redirect="https://example.org")[1], path)
        self.assertIn(b'https://example.org/', op.request(path + "?tab=settings")[2])
        client, _, _ = self.enroll_client(op, "client", ["shop.example.org"])
        self.assertEqual(client.post(path + "/destination", title="Fake")[0], 403)
        self.assertEqual(client.request("/servers")[0], 403)
        self.assertEqual(client.post("/servers", hostname="evil.example.org", addresses="8.8.8.8")[0], 403)
        self.assertNotIn(b"Edit expected destination", client.request(path)[2])
        op.post("/servers/peer.example.org", _method="DELETE")
        self.assertIn(b"peer.example.org", op.request("/servers")[2])
        op.post(path + "/archive")
        self.assertEqual(op.post(path + "/destination", title="Fake")[0], 404)
        archive = re.search(rb"/restore/(\d+)", op.request(path)[2])[1].decode()
        op.post(path + "/archive/" + archive, _method="DELETE", confirmation="shop.example.org")
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM site_destinations").fetchone()[0], 0)
        op.post("/servers/peer.example.org", _method="DELETE")
        self.assertNotIn(b"peer.example.org", op.request("/servers")[2])

    def test_read_only_directory_and_token_rotation(self):
        op = self.sign_in()
        for host in ["node.example.org", "peer.example.org"]:
            op.post("/servers", hostname=host, addresses="8.8.8.8")
        self.assertIn(b"Shared IP", op.request("/servers")[2])
        self.assertEqual(op.request("/cloud/nodes")[0], 404)

        def issue():
            return json.loads(subprocess.check_output(["php", "artisan", "pcp:node-credentials", "peer.example.org"],
                                                      env=self.env, cwd=panel.ROOT))

        def read(token):
            code = r'''
require 'vendor/autoload.php';
$app = require 'bootstrap/app.php';
$request = Illuminate\Http\Request::create('https://node.example.org/cloud/nodes', 'GET');
$request->headers->set('X-PCP-Node-Token', trim(fgets(STDIN)));
$res = $app->make(Illuminate\Contracts\Http\Kernel::class)->handle($request);
echo $res->getStatusCode() === 200 ? $res->getContent() : $res->getStatusCode();
'''
            return json.loads(subprocess.check_output(["php", "-r", code], input=token.encode(), env=self.env, cwd=panel.ROOT))

        first = issue()
        self.assertEqual(first["directory"], "node.example.org")
        self.assertEqual(read(first["token"]), {"nodes": {"node.example.org": ["8.8.8.8"], "peer.example.org": ["8.8.8.8"]}})
        self.assertEqual(op.request("/cloud/nodes", headers={"X-PCP-Node-Token": first["token"]})[0], 404)
        second = issue()
        self.assertEqual(read(first["token"]), 404)
        self.assertIn("nodes", read(second["token"]))
        (self.work / "directory.json").write_text("{}")
        self.assertEqual(op.post("/servers", hostname="evil.example.org", addresses="8.8.8.8")[0], 403)
        self.assertIn(b"directory is unavailable", op.request("/servers")[2])

    def test_startup_checklists_are_independent_and_staff_only(self):
        op = self.sign_in()
        path = "/startup-kits"
        self.assertIn(b"Web hosting company", op.request(path)[2])
        self.assertIn(b"1 of 6 complete", op.post(path + "/host/identity", complete=1)[2])
        self.assertIn(b"0 of 6 complete", op.request(path + "?kit=agency")[2])
        self.assertIn(b"0 of 6 complete", op.post(path + "/host/identity", complete=0)[2])
        self.assertEqual(op.post(path + "/agency/invalid", complete=1)[0], 404)
        client, _, _ = self.enroll_client(op, "customer")
        self.assertEqual(client.request(path)[0], 403)
        self.assertEqual(client.post(path + "/host/identity", complete=1)[0], 403)
