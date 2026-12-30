"""MCP integration with disposable panel accounts, local-only sites and a fresh SQLite catalog."""

import json
import re
import sqlite3
import unittest

if __package__:
    from . import test_dashboard as panel
else:
    import test_dashboard as panel


class McpTests(unittest.TestCase):
    setUp = panel.DashboardTest.setUp
    sign_in = panel.DashboardTest.sign_in
    enroll_client = panel.DashboardTest.enroll_client

    def start_dashboard(self, env):
        env.update(APP_ENV="local", PCP_PUBLIC_HOST=getattr(self, 'hostname', 'node.example.org'),
                   PCP_DIRECTORY_FILE=str(self.work / "directory.json"))
        panel.DashboardTest.start_dashboard(self, env)

    def issue(self, browser, name, days=None):
        fields = {"name": name}
        if days is not None:
            fields["days"] = days
        status, _, html = browser.post("/account/mcp", **fields)
        self.assertEqual(status, 200)
        match = re.search(rb'<code\b[^>]*\bid="mcp-token"[^>]*>(pcp_[0-9a-f]{64})</code>', html)
        self.assertIsNotNone(match)
        token = match[1].decode()
        status, _, page = browser.request("/account/mcp")
        self.assertEqual(status, 200)
        self.assertIn(name.encode(), page)
        self.assertNotIn(token.encode(), page)
        with sqlite3.connect(self.db) as db:
            key, digest, lifetime = db.execute(
                "SELECT id, token_hash, julianday(expires_at) - julianday('now') "
                "FROM pcp_mcp_tokens ORDER BY id DESC LIMIT 1"
            ).fetchone()
        self.assertTrue(digest)
        self.assertNotIn(token, digest)
        self.assertNotIn(digest.encode(), page)
        self.assertAlmostEqual(lifetime, days or 30, delta=0.01)
        return token, f"/account/mcp/{key}"

    def rpc(self, token=None, method="tools/list", params=None, *, origin=None, browser=None):
        headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        if origin:
            headers["Origin"] = origin
        request = {"jsonrpc": "2.0", "id": 17, "method": method, "params": params or {}}
        status, _, body = (browser or panel.Browser(self.base)).request(
            "/mcp", data=json.dumps(request).encode(), headers=headers
        )
        return status, body

    def reply(self, token, method, params=None, *, browser=None):
        status, body = self.rpc(token, method, params, browser=browser)
        self.assertEqual(status, 200)
        self.assertNotIn(token.encode(), body)
        response = json.loads(body)
        self.assertEqual(response["jsonrpc"], "2.0")
        self.assertEqual(response["id"], 17)
        return response

    def tools(self, token, *, browser=None):
        response = self.reply(token, "tools/list", browser=browser)
        return {tool["name"] for tool in response["result"]["tools"]}

    def call(self, token, name, **arguments):
        response = self.reply(token, "tools/call", {"name": name, "arguments": arguments})
        self.assertNotIn("error", response)
        result = response["result"]
        self.assertFalse(result.get("isError"))
        return json.loads(result["content"][0]["text"])

    def denied(self, token, name, **arguments):
        status, body = self.rpc(token, "tools/call", {"name": name, "arguments": arguments})
        response = json.loads(body)
        if status == 400:
            self.assertEqual(response["error"]["code"], -32602)
        else:
            self.assertEqual(status, 200)
            self.assertTrue(response["result"]["isError"])

    def test_independent_installations_and_protocol(self):
        other = McpTests()
        self.addCleanup(other.doCleanups)
        other.hostname = "independent.example.org"
        other.setUp()
        first, second = self.sign_in(), other.sign_in()
        token, _ = self.issue(first, "First")
        another, _ = other.issue(second, "Second")
        self.assertIn(b"https://independent.example.org/mcp", second.request("/account/mcp")[2])
        self.assertEqual(other.rpc(token)[0], 401)
        self.assertEqual(self.rpc(another)[0], 401)
        info = other.reply(another, "initialize", {
            "protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}
        })["result"]
        self.assertEqual(info["protocolVersion"], "2025-11-25")
        self.assertIn("tools", info["capabilities"])
        tools = other.reply(another, "tools/list")["result"]["tools"]
        self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in tools))
        self.assertNotIn("pcp_ssh_health", [t["name"] for t in tools])
        other.denied(another, "pcp_ssh_health")
        other.denied(another, "pcp_list_sites", limit=101)
        other.denied(another, "pcp_check_destination", domain="unknown.test")

    def test_account_tokens_expiry_revocation_and_stateless_auth(self):
        operator = self.sign_in()
        self.assertEqual(operator.request("/account/mcp", fields={"name": "Missing CSRF"})[0], 419)
        for fields in [{"name": ""}, {"name": "Short", "days": 0}, {"name": "Long", "days": 91}]:
            response = operator.request("/account/mcp", fields={"_token": operator.token, **fields},
                                        headers={"Accept": "application/json"})
            self.assertEqual(response[0], 422)
        token, path = self.issue(operator, "Desktop integration")
        self.assertEqual(self.rpc()[0], 401)
        self.assertEqual(self.rpc(browser=operator)[0], 401)
        self.assertEqual(self.rpc("pcp_" + "0" * 64)[0], 401)
        self.assertEqual(self.rpc(token, origin="https://outside.test")[0], 403)
        self.assertIn("pcp_list_sites", self.tools(token))
        self.denied(token, "pcp_list_sites", limit=0)
        self.denied(token, "pcp_list_sites", includeArchived=True)
        with sqlite3.connect(self.db) as db:
            owner, used = db.execute("SELECT user_id, last_used_at FROM pcp_mcp_tokens").fetchone()
            self.assertEqual(owner, 1)
            self.assertIsNotNone(used)
        self.assertEqual(operator.request(path, fields={"_method": "DELETE"})[0], 419)
        self.assertEqual(operator.post(path, _method="DELETE")[0], 200)
        self.assertEqual(self.rpc(token)[0], 401)

        expired, _ = self.issue(operator, "One day", days=1)
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE pcp_mcp_tokens SET expires_at='2000-01-01 00:00:00'")
        self.assertEqual(self.rpc(expired)[0], 401)

    def test_capabilities_are_scoped_to_bearer_and_server_feed_omits_secrets(self):
        operator = self.sign_in()
        client, _, _ = self.enroll_client(operator, "client")
        staff_token, staff_path = self.issue(operator, "Operator desktop", days=90)
        client_token, client_path = self.issue(client, "Client desktop")
        self.assertNotIn(b"Operator desktop", client.request("/account/mcp")[2])
        self.assertNotIn(b"Client desktop", operator.request("/account/mcp")[2])
        self.assertEqual(client.post(staff_path, _method="DELETE")[0], 404)
        self.assertEqual(operator.post(client_path, _method="DELETE")[0], 404)

        shared_tools = {"pcp_list_sites", "pcp_get_site", "pcp_check_destination"}
        self.assertEqual(self.tools(client_token, browser=operator), shared_tools)
        self.assertTrue(shared_tools | {"pcp_list_servers"} <= self.tools(staff_token))
        self.denied(client_token, "pcp_list_servers")
        self.denied(staff_token, "pcp_unknown_tool")

        with sqlite3.connect(self.db) as db:
            db.execute("INSERT INTO cloud_nodes (hostname, addresses, provider, token_hash) VALUES (?,?,?,?)",
                       ("node.example.org", '["192.0.2.1"]', "Example Hosting", "7" * 64))
        servers = self.call(staff_token, "pcp_list_servers")
        self.assertEqual(servers["servers"], [{"hostname": "node.example.org", "addresses": ["192.0.2.1"],
                                               "provider": "Example Hosting", "local": True}])
        self.assertNotIn("7" * 64, json.dumps(servers))

    def test_domain_aliases_live_grants_and_archive_visibility(self):
        operator = self.sign_in()
        operator.post("/sites", domain="original.test", aliases="www.original.test public.test www.public.test")
        operator.post("/sites", domain="other.test", aliases="outside.test")
        client, profile, _ = self.enroll_client(operator, "alice", ["original.test"])
        token, _ = self.issue(client, "Project account")
        staff_token, _ = self.issue(operator, "Operator account")
        operator.post("/sites/original.test/domains", operation="primary", hostname="public.test")

        listing = self.call(token, "pcp_list_sites")
        self.assertEqual(listing["total"], 1)
        site, = listing["sites"]
        self.assertEqual(site["primary"], "public.test")
        self.assertEqual(site["domainCount"], 2)
        self.assertCountEqual(site["indexDomains"], ["public.test", "original.test"])
        self.assertIn("localStatus", site)
        self.assertIn("php", site)
        self.assertEqual(self.call(token, "pcp_list_sites", query="outside.test")["total"], 0)
        self.assertEqual(self.call(token, "pcp_list_sites", query="www.original.test")["sites"], [site])
        details = self.call(token, "pcp_get_site", domain="www.original.test")
        self.assertEqual(details["primary"], "public.test")
        self.assertIn("www.public.test", details["aliases"])
        self.assertNotIn("node", details["destination"])
        check = self.call(token, "pcp_check_destination", domain="original.test")
        self.assertEqual(check["state"], "private")
        self.assertEqual(check["primary"], "public.test")
        self.assertNotIn("node", check["destination"])
        self.denied(token, "pcp_get_site", domain="outside.test")
        self.denied(token, "pcp_check_destination", domain="other.test")

        operator.post(profile, _method="PUT", name="Alice", **{"hosting[]": ["other.test"]})
        self.denied(token, "pcp_get_site", domain="public.test")
        self.assertEqual(self.call(token, "pcp_get_site", domain="outside.test")["primary"], "other.test")
        operator.post("/sites/other.test/archive")
        self.assertEqual(self.call(token, "pcp_list_sites")["total"], 0)
        self.assertEqual(self.call(staff_token, "pcp_list_sites")["total"], 1)
        for credential in [token, staff_token]:
            self.denied(credential, "pcp_get_site", domain="outside.test")
            self.denied(credential, "pcp_check_destination", domain="other.test")

    def test_disabled_and_temporary_accounts_cannot_use_tokens(self):
        operator = self.sign_in()
        client, profile, _ = self.enroll_client(operator, "disabled")
        token, _ = self.issue(client, "Disabled account")
        self.assertEqual(self.rpc(token)[0], 200)
        operator.post(profile + "/status", active=0)
        self.assertEqual(self.rpc(token)[0], 401)
        operator.post(profile + "/status", active=1)
        self.assertEqual(self.rpc(token)[0], 401)

        client, profile, _ = self.enroll_client(operator, "pending")
        token, _ = self.issue(client, "Before password reset")
        self.assertEqual(self.rpc(token)[0], 200)
        _, _, reset = operator.post(profile + "/reset")
        self.assertEqual(self.rpc(token)[0], 401)
        temporary = re.search(rb'id="temporary-password">([^<]+)', reset)
        self.assertIsNotNone(temporary)
        pending = panel.Browser(self.base)
        pending.request("/login")
        result = pending.post("/login", username="pending", password=temporary[1].decode())
        self.assertEqual(result[1], "/account/password")
        self.assertEqual(pending.request("/account/mcp")[1], "/account/password")
        self.assertEqual(pending.post("/account/mcp", name="Blocked")[1], "/account/password")
