"""Exercise private provider labels through the operator directory and credentialed feed."""

import json
import sqlite3
import subprocess
import unittest

if __package__:
    from . import test_dashboard as panel
else:
    import test_dashboard as panel


class NodeProviderTests(unittest.TestCase):
    setUp = panel.DashboardTest.setUp
    sign_in = panel.DashboardTest.sign_in
    enroll_client = panel.DashboardTest.enroll_client

    def start_dashboard(self, env):
        env.update(PCP_PUBLIC_HOST="node.example.org", PCP_DIRECTORY_FILE=str(self.work / "directory.json"))
        panel.DashboardTest.start_dashboard(self, env)

    def test_register_edit_clear_and_validate(self):
        op = self.sign_in()
        node = {"hostname": "peer.example.org", "addresses": "8.8.8.8"}
        html = op.post("/servers", **node, provider='  Host & "Cloud"  ')[2]
        tag = b'<span class="node-provider">Host &amp; &quot;Cloud&quot;</span>'
        self.assertIn(tag, html)
        self.assertIn(b'<option value="Host &amp; &quot;Cloud&quot;">', html)
        self.assertEqual(html.count(b'name="provider"'), 2)

        node["addresses"] = "1.1.1.1"
        html = op.post("/servers", **node)[2]
        self.assertIn(tag, html)
        self.assertIn(b"1.1.1.1", html)
        self.assertIn(b'<span class="node-provider">New provider</span>',
                      op.post("/servers", **node, provider="New provider")[2])
        for invalid in ["a" * 65, "<b>Example</b>", "one\ntwo"]:
            response = op.request("/servers", fields={"_token": op.token, **node, "provider": invalid},
                                  headers={"Accept": "application/json"})
            self.assertEqual(response[0], 422)
            self.assertIn("provider", json.loads(response[2])["errors"])

        client, _, _ = self.enroll_client(op, "customer")
        self.assertEqual(client.post("/servers", **node, provider="Bypass")[0], 403)
        self.assertIn(b"New provider", op.request("/servers")[2])
        self.assertIn(b"Unassigned", op.post("/servers", **node, provider="")[2])
        with sqlite3.connect(self.db) as db:
            self.assertIsNone(db.execute("SELECT provider FROM cloud_nodes").fetchone()[0])

    def test_provider_is_private_and_preserves_node_credentials(self):
        op = self.sign_in()
        op.post("/servers", hostname="node.example.org", addresses="8.8.8.8")
        peer = {"hostname": "peer.example.org", "addresses": "1.1.1.1"}
        op.post("/servers", **peer)
        token = json.loads(subprocess.check_output(["php", "artisan", "pcp:node-credentials", peer["hostname"]],
                                                  env=self.env, cwd=panel.ROOT))["token"]
        op.post("/servers", **peer, provider="Private label")
        code = r"""
require 'vendor/autoload.php';
$app = require 'bootstrap/app.php';
$req = Illuminate\Http\Request::create('https://node.example.org/cloud/nodes', 'GET');
$req->headers->set('X-PCP-Node-Token', trim(fgets(STDIN)));
echo $app->make(Illuminate\Contracts\Http\Kernel::class)->handle($req)->getContent();
"""
        feed = subprocess.check_output(["php", "-r", code], input=token.encode(), env=self.env, cwd=panel.ROOT)
        self.assertEqual(json.loads(feed), {"nodes": {"node.example.org": ["8.8.8.8"], "peer.example.org": ["1.1.1.1"]}})
        (self.work / "directory.json").write_text("{}")
        self.assertEqual(op.post("/servers", **peer, provider="Bypass")[0], 403)
