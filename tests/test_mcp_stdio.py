"""The optional worker is pinned to one SSH alias outside the client's control."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class WorkerTests(unittest.TestCase):
    def test_worker_only_offers_the_fixed_probe(self):
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder) / "ssh"
            fake.write_text("""#!/bin/sh
while [ "$#" -gt 0 ] && [ "$1" != "--" ]; do shift; done
[ "$2" = "authorized-host" ] || exit 1
echo called >> "$PROBE_LOG"
printf '300.06\\n0.01 0.12 0.15\\n123456\\n1000 400 600 40%%\\n'
""")
            fake.chmod(0o700)
            log = Path(folder) / "calls"
            env = {**os.environ, "PATH": folder, "PROBE_LOG": str(log), "APP_ENV": "production"}
            env.pop("PCP_ENV_FILE", None)
            messages = [
                ("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                "clientInfo": {"name": "fixture", "version": "1"}}),
                ("tools/list", {}),
                ("tools/call", {"name": "pcp_ssh_health", "arguments": {"host": "other"}}),
                ("tools/call", {"name": "pcp_ssh_health", "arguments": {"command": "anything"}}),
                ("tools/call", {"name": "pcp_ssh_health", "arguments": {}}),
                ("tools/call", {"name": "pcp_list_sites", "arguments": {}}),
            ]
            data = "".join(json.dumps(dict(jsonrpc="2.0", id=i, method=m, params=p)) + "\n"
                           for i, (m, p) in enumerate(messages, 1))
            result = subprocess.run([shutil.which("php"), "artisan", "pcp:mcp-ssh", "authorized-host"],
                                    input=data, cwd=ROOT, capture_output=True, check=True, timeout=15,
                                    text=True, env=env)
            replies = [json.loads(line) for line in result.stdout.splitlines()]
            self.assertEqual([r["id"] for r in replies], list(range(1, 7)))
            self.assertEqual([t["name"] for t in replies[1]["result"]["tools"]], ["pcp_ssh_health"])
            for reply in replies[2:4]:
                self.assertTrue(reply["result"]["isError"])
            self.assertEqual(replies[4]["result"]["structuredContent"]["uptimeSeconds"], 300)
            self.assertEqual(replies[5]["error"]["code"], -32602)
            self.assertEqual(log.read_text(), "called\n")
            self.assertNotIn("authorized-host", result.stdout)
