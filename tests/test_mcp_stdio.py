"""Exercise the worker and native client entries. The only executable on PATH is a fake ssh."""

import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import tempfile
import unittest

try:
    import tomllib
except ImportError:  # Python 3.10 lacks the standard-library TOML parser.
    tomllib = None

ROOT = Path(__file__).resolve().parents[1]
PHP = shutil.which("php")
INITIALIZE = ("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                             "clientInfo": {"name": "fixture", "version": "1"}})


def call(tool, **params):
    return "tools/call", {"name": tool, "arguments": params}


def packet(sequence, message):
    method, params = message
    return json.dumps(dict(jsonrpc="2.0", id=sequence, method=method, params=params)) + "\n"


class WorkerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="pcp worker ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.profiles = self.home / "worker files"
        self.audit = self.profiles / "audit.jsonl"
        self.log = self.home / "calls"
        fake = self.home / "ssh"
        fake.write_text(r"""#!/bin/sh
set -eu
while [ "$#" -gt 0 ] && [ "$1" != "--" ]; do shift; done
[ "$#" = 3 ] && [ "$2" = "authorized-host" ] || exit 1
echo called >> "$PROBE_LOG"
if [ -n "${DENIED:-}" ]; then echo "private-account@not-public: Permission denied" >&2; exit 255; fi
case "$3" in
    *'/proc/uptime'*'/proc/stat'*'df -Pk /'*) printf '300.06\n0.01 0.12 0.15\n123456 200000 8\n1000 400 600 40%%\n' ;;
    *systemctl*"-- 'nginx.service'") printf 'ActiveState=active\nLoadState=loaded\n' ;;
    *"curl --disable --noproxy '*'"*"-- 'http://127.0.0.1:8888/ready'") printf '%s 0.008123' "${STATUS:-204}" ;;
    *) exit 1 ;;
esac
""")
        fake.chmod(0o700)
        self.env = {**os.environ, "HOME": tmp.name, "PATH": tmp.name, "PROBE_LOG": str(self.log),
                    "APP_ENV": "production", "PCP_WORKER_HOME": str(self.profiles), "DENIED": "", "STATUS": ""}
        self.env.pop("PCP_ENV_FILE", None)

    def cli(self, *args, ok=True):
        result = subprocess.run([PHP, "bin/pcp-worker", *args], cwd=ROOT, capture_output=True, timeout=10,
                                text=True, env=self.env)
        self.assertEqual(result.returncode, 0 if ok else 1, result.stderr + result.stdout)
        return result.stdout if ok else result.stderr + result.stdout

    def register(self):
        self.cli("add", "west", "authorized-host", "--service=nginx.service", "--app=store:8888/ready")
        toml = self.cli("config", "west")
        entry = json.loads(self.cli("config", "west", "--format=json"))["mcpServers"]["pcp_west"]
        self.assertTrue(toml.startswith("[mcp_servers.pcp_west]\n"))
        if tomllib:
            self.assertEqual(tomllib.loads(toml)["mcp_servers"]["pcp_west"], entry)
        for private in ["authorized-host", "127.0.0.1:8888", "/ready"]:
            self.assertNotIn(private, json.dumps(entry))
        return entry

    def exchange(self, messages, entry=None):
        entry = entry or {"command": PHP, "args": ["artisan", "pcp:mcp-ssh", "authorized-host"]}
        data = "".join(packet(i, message) for i, message in enumerate(messages, 1))
        result = subprocess.run([entry["command"], *entry["args"]], input=data, cwd=ROOT, capture_output=True,
                                timeout=15, text=True, env={**self.env, **entry.get("env", {})})
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        for private in ["authorized-host", "private-account", "/ready", "127.0.0.1:8888"]:
            self.assertNotIn(private, result.stdout)
        replies = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual([r["id"] for r in replies], list(range(1, len(messages) + 1)))
        return replies

    def test_legacy_worker_only_offers_the_fixed_probe(self):
        replies = self.exchange([
            INITIALIZE, ("tools/list", {}),
            call("pcp_ssh_health", host="other"), call("pcp_ssh_health", command="anything"),
            call("pcp_ssh_health"), call("pcp_list_sites"),
        ])
        self.assertEqual([t["name"] for t in replies[1]["result"]["tools"]], ["pcp_ssh_health"])
        for reply in replies[2:4]:
            self.assertTrue(reply["result"]["isError"])
        health = replies[4]["result"]["structuredContent"]
        self.assertEqual(health["uptimeSeconds"], 300)
        self.assertEqual(health["logicalCpuCount"], 8)
        self.assertEqual(health["totalMemoryBytes"], 200000 * 1024)
        self.assertRegex(health["checkedAt"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(replies[5]["error"]["code"], -32602)
        self.assertEqual(self.log.read_text(), "called\n")

    def test_onboarding_and_removal_leave_client_files_alone(self):
        client = self.home / ".codex/config.toml"
        client.parent.mkdir()
        client.write_text("# kept")
        self.cli("install")
        self.cli("install")
        self.assertTrue((self.home / ".local/bin/pcp-worker").samefile(ROOT / "bin/pcp-worker"))
        entry = self.register()
        self.cli("add", "west", "another", ok=False)
        self.cli("add", "east", "another")
        self.assertEqual(json.loads(self.cli("list")), [
            {"label": "east", "applications": [], "services": []},
            {"label": "west", "applications": ["store"], "services": ["nginx.service"]},
        ])
        self.assertEqual(self.profiles.stat().st_mode & 0o777, 0o700)
        for path in [self.profiles / "west.json", self.audit]:
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.log.exists())
        checks = json.loads(self.cli("test", "west"))
        self.assertTrue(checks["ok"])
        self.assertEqual([r["ok"] for r in checks["checks"]], [True] * 3)
        self.env["STATUS"] = "503"
        checks = json.loads(self.cli("test", "west", ok=False))
        self.assertFalse(checks["ok"])
        self.assertEqual(checks["checks"][-1]["httpStatus"], 503)
        self.cli("remove", "west")
        self.cli("test", "west", ok=False)
        self.assertEqual(len(json.loads(self.cli("list"))), 1)
        self.assertEqual(client.read_text(), "# kept")
        self.assertNotEqual(self.register()["args"], entry["args"])
        stale = subprocess.run([entry["command"], *entry["args"]], input="", cwd=ROOT, text=True,
                               capture_output=True, env=self.env, timeout=10)
        self.assertNotEqual(stale.returncode, 0)
        self.assertEqual(stale.stdout, "")
        self.assertIn("removed or changed", stale.stderr)

    def test_installer_and_profile_validation_fail_closed(self):
        destination = self.home / ".local/bin/pcp-worker"
        destination.parent.mkdir(parents=True)
        destination.write_text("existing")
        self.cli("install", ok=False)
        self.assertEqual(destination.read_text(), "existing")
        for args in [
            ["../west", "test"], ["west", "user@host"], ["west", "-Ffile"], ["west", "test", "--service=*.service"],
            ["west", "test", "--service=x';false;.service"], ["west", "test", "--app=store:80/../private"],
            ["west", "test", "--app=store:80/health?token=secret"], ["west", "test", "--app=store:0/health"],
            ["west", "test", "--app=shop:80/up", "--app=shop:8000/up"], ["west", "test", "--app=x:66000/ready"],
            ["west", "test", "--app=x:https://example.test/ready"], ["west", "test", "--app=x:80/up;cmd"],
        ]:
            with self.subTest(args=args):
                self.cli("add", *args, ok=False)
        self.assertEqual(json.loads(self.cli("list")), [])
        (self.profiles / "west.json").symlink_to(destination)
        self.cli("add", "west", "test", ok=False)
        self.cli("test", "west", ok=False)
        self.cli("remove", "west", ok=False)
        self.assertEqual(destination.read_text(), "existing")
        self.assertFalse(self.log.exists())

    def test_managed_worker_enforces_allowlist_and_redacts_audit(self):
        entry = self.register()
        replies = self.exchange([
            INITIALIZE, ("tools/list", {}), call("pcp_ssh_health"),
            call("pcp_ssh_service", name="nginx.service"),
            call("pcp_ssh_application", name="store"),
            call("pcp_ssh_service", name="unlisted.service"),
            call("pcp_ssh_service", name=["nginx.service"]),
            call("pcp_ssh_application", name="store", url="not-public"),
            call("pcp_ssh_application", name="http://example.test/"),
            call("pcp_ssh_health", command="not-public"),
        ], entry)
        self.assertIn("west", replies[0]["result"]["serverInfo"]["name"])
        tools = {tool["name"]: tool for tool in replies[1]["result"]["tools"]}
        self.assertEqual(set(tools), {"pcp_ssh_health", "pcp_ssh_service", "pcp_ssh_application"})
        for tool, name in [("pcp_ssh_service", "nginx.service"), ("pcp_ssh_application", "store")]:
            self.assertEqual(tools[tool]["inputSchema"]["properties"]["name"]["enum"], [name])
        self.assertEqual(replies[2]["result"]["structuredContent"]["target"], "west")
        self.assertEqual(replies[3]["result"]["structuredContent"]["activeState"], "active")
        self.assertEqual(replies[4]["result"]["structuredContent"]["durationMs"], 8)
        for reply in replies[5:]:
            self.assertTrue(reply["result"]["isError"])
        self.assertEqual(self.log.read_text(), "called\n" * 3)
        self.env["DENIED"] = "1"
        denied = self.exchange([INITIALIZE, call("pcp_ssh_health")], entry)[1]["result"]
        self.assertTrue(denied["isError"])
        self.assertIn("authentication failed", denied["content"][0]["text"])
        audit = self.audit.read_text()
        for private in ["authorized-host", "not-public", "private-account", "unlisted", "example.test", "/ready", "127.0.0.1:8888"]:
            self.assertNotIn(private, audit)
        events = [json.loads(line) for line in audit.splitlines()]
        self.assertEqual(events[-1]["outcome"], "auth")
        self.assertEqual(events[-1]["id"], events[-2]["id"])
        self.assertEqual(sum(e["outcome"] == "arguments" for e in events), 5)

    def test_removing_profile_disables_running_worker(self):
        entry = self.register()
        with subprocess.Popen([entry["command"], *entry["args"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, cwd=ROOT, text=True, env=self.env) as server:
            try:
                server.stdin.write(packet(1, INITIALIZE))
                server.stdin.flush()
                self.assertTrue(select.select([server.stdout], [], [], 10)[0])
                self.assertEqual(json.loads(server.stdout.readline())["id"], 1)
                self.cli("remove", "west")
                stdout, _ = server.communicate(packet(2, call("pcp_ssh_health")), timeout=10)
                self.assertTrue(json.loads(stdout)["result"]["isError"])
                self.assertFalse(self.log.exists())
            finally:
                if server.poll() is None:
                    server.kill()

    def test_worker_blocks_probe_if_audit_is_unavailable(self):
        entry = self.register()
        self.audit.chmod(0o644)
        result = self.exchange([INITIALIZE, call("pcp_ssh_health")], entry)[1]["result"]
        self.assertTrue(result["isError"])
        self.assertIn("audit unavailable", result["content"][0]["text"])
        self.assertFalse(self.log.exists())
        self.assertIn("Connection removed", self.cli("remove", "west", ok=False))
        self.assertFalse((self.profiles / "west.json").exists())
