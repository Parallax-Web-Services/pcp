"""Check the host action boundary using in-memory policy, file metadata, pipes and process calls."""

import io
import json
from pathlib import Path
import stat
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from host import approved_actions as actions


SITE = "shop.test"
NAME = "www.shop.test"
SHA = "a2" * 20
UNIT = "php-fpm@shop.service"
IP4 = "8.8.8.8"
IP6 = "2606:4700:4700::1111"
HOST = "/usr/local/sbin/parallax-cp"
HOOK = "/etc/parallax-cp/set-dns-address"
BUNDLES = Path("/var/lib/parallax-cp-host/approved-bundles") / SITE
RULES = {
    "backup": True, "deploy": True, "reload-service": UNIT,
    "renew-tls": [NAME], "dns-address": {NAME: [IP4, IP6]},
}
DENIED = {"ok": False, "error": "Operation unconfirmed. Check host policy and state."}


def request(action, **fields):
    return {"domain": SITE, "action": action, **fields}


def metadata(mode, uid=0):
    return SimpleNamespace(st_uid=uid, st_mode=mode)


class ApprovedActionTests(unittest.TestCase):
    def setUp(self):
        # No real process or file can be accessed, even if an invalid request is accepted.
        runner = patch.object(actions.subprocess, "run", autospec=True)
        self.run_command = runner.start()
        self.addCleanup(runner.stop)
        self.files = {}
        for path in (actions.POLICY, Path(HOOK), BUNDLES / (SHA + ".bundle"), BUNDLES / ("b" * 64 + ".bundle")):
            self.files[path] = metadata(stat.S_IFREG | 0o600)
            for parent in path.parents:
                self.files[parent] = metadata(stat.S_IFDIR | 0o755)
        self.requests = [
            request("backup"), request("reload-service"), request("deploy", release=SHA),
            request("renew-tls", hostname=NAME), request("dns-address", hostname=NAME, address=IP4),
        ]

    def submit(self, packet, rules=RULES):
        self.run_command.reset_mock()
        line = packet if isinstance(packet, bytes) else json.dumps(packet).encode() + b"\n"
        stdin = SimpleNamespace(buffer=io.BytesIO(line))
        output = io.StringIO()
        with patch.object(actions.sys, "stdin", stdin), patch.object(actions.sys, "stdout", output), \
                patch.object(Path, "lstat", autospec=True, side_effect=self.files.__getitem__), \
                patch.object(Path, "read_text", autospec=True, return_value=json.dumps({SITE: rules})):
            actions.main()
        return json.loads(output.getvalue())

    def reject(self, packet, rules=RULES):
        self.assertEqual(self.submit(packet, rules), DENIED)
        self.run_command.assert_not_called()

    def test_only_fixed_commands_with_restricted_environment(self):
        expected = [
            [HOST, "backup", SITE],
            ["/usr/bin/systemctl", "reload", UNIT],
            [HOST, "deploy", SITE, str(BUNDLES / (SHA + ".bundle")), SHA],
            ["/usr/bin/certbot", "renew", "--non-interactive", "--cert-name", NAME],
            [HOOK, NAME, "A", IP4],
        ]
        long_sha = "b" * 64
        cases = list(zip(self.requests, expected)) + [
            (request("deploy", release=long_sha), [HOST, "deploy", SITE, str(BUNDLES / (long_sha + ".bundle")), long_sha]),
            (request("dns-address", hostname=NAME, address="2606:4700:4700:0:0:0:0:1111"), [HOOK, NAME, "AAAA", IP6]),
        ]
        for packet, argv in cases:
            with self.subTest(packet=packet):
                self.assertEqual(self.submit(packet), {"ok": True})
                self.run_command.assert_called_once_with(
                    argv, cwd="/", env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C", "HOME": "/root"},
                    check=True, timeout=80, stdin=actions.subprocess.DEVNULL, stdout=actions.subprocess.DEVNULL,
                    stderr=actions.subprocess.DEVNULL,
                )

    def test_each_action_requires_an_exact_site_policy_and_fields(self):
        for packet in self.requests:
            with self.subTest(action=packet["action"]):
                self.reject(packet, {})
                self.reject({**packet, "domain": "unassigned.test"})
                self.reject({**packet, "command": "another"})
        self.reject(request("unknown"))
        self.reject(request("backup"), {"backup": 1})
        self.reject(request("reload-service", unit="alternate.service"))
        for unit in [True, "web.socket", "--all.service", "web.service\n", "path/web.service", "web;other.service"]:
            self.reject(request("reload-service"), {"reload-service": unit})
        self.reject(request("deploy", release=SHA), {"deploy": "true"})
        self.reject(request("deploy"))
        for release in [None, SHA.upper(), SHA[:-1], SHA + "b", "../" + SHA, "f" * 65, "b" * 40]:
            self.reject(request("deploy", release=release))
        self.reject(request("renew-tls", hostname=SITE))
        self.reject(request("renew-tls", hostname=NAME), {"renew-tls": NAME})
        for name in ["*.shop.test", "bad/name.test", "-bad.test", "a" * 64 + ".test"]:
            self.reject(request("renew-tls", hostname=name), {"renew-tls": [name]})

    def test_dns_requires_explicit_hostname_and_public_unicast_address(self):
        self.reject(request("dns-address", hostname=SITE, address=IP4))
        self.reject(request("dns-address", hostname=NAME, address="1.1.1.1"))
        self.reject(request("dns-address", hostname=NAME, address=IP4), {"dns-address": {NAME: IP4}})
        for address in [None, 134744072, "invalid", "127.0.0.1", "10.1.2.3", "169.254.0.1", "224.0.0.1",
                        "::1", "fc00::1", "fe80::1", "ff02::1"]:
            with self.subTest(address=address):
                self.reject(request("dns-address", hostname=NAME, address=address),
                            {"dns-address": {NAME: [address, IP4]}})

    def test_policy_bundle_hook_and_all_ancestors_must_be_protected(self):
        for path, packet in [(actions.POLICY, self.requests[0]), (BUNDLES / (SHA + ".bundle"), self.requests[2]),
                             (Path(HOOK), self.requests[4])]:
            for entry in (path, *path.parents):
                valid = self.files[entry]
                wrong_type = stat.S_IFDIR if entry == path else stat.S_IFREG
                for invalid in [metadata(valid.st_mode, uid=1000), metadata(valid.st_mode | 0o020),
                                metadata(valid.st_mode | 0o002), metadata(stat.S_IFLNK | 0o700),
                                metadata(wrong_type | 0o700)]:
                    with self.subTest(path=path, entry=entry, invalid=invalid), patch.dict(self.files, {entry: invalid}):
                        self.reject(packet)

    def test_bad_packets_and_failed_operations_do_not_leak_host_details(self):
        for packet in [b"", b"bad json\n", b"[]\n", json.dumps(self.requests[0]).encode(),
                       b" " * 4096 + json.dumps(self.requests[0]).encode() + b"\n"]:
            self.reject(packet)
        for error in [actions.subprocess.TimeoutExpired("private-command", 80),
                      actions.subprocess.CalledProcessError(1, "private-command", stderr="secret"),
                      OSError("private-path")]:
            self.run_command.side_effect = error
            self.assertEqual(self.submit(self.requests[0]), DENIED)
            self.run_command.assert_called_once()
