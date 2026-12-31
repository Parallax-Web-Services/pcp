"""Public DNS launch gates, with no network access or panel dependencies."""

import importlib.util
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("dns_verify", ROOT / "deploy/launch/dns_verify.py")
dns = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dns)
SITE = "festival.example.org"
ALIAS = "www." + SITE
TOKEN = "abcdef12" * 6
PROOF = "pcp-verification=" + TOKEN
V4 = "9.9.9.9"
V6 = "2606:4700:4700::1111"
RESOLVER = "8.8.8.8"
CHALLENGE = "_pcp-verify." + ALIAS


def answer(*rows, status="NOERROR", flags="qr rd ra", count=None):
    return (
        f";; ->>HEADER<<- opcode: QUERY, status: {status}, id: 42\n"
        f";; flags: {flags}; QUERY: 1, ANSWER: {len(rows) if count is None else count}, AUTHORITY: 0, ADDITIONAL: 1\n"
        ";; OPT PSEUDOSECTION:\n; EDNS: version: 0, flags:; udp: 1232\n"
        + (";; ANSWER SECTION:\n" if rows else "")
        + "".join(f"{name}.\t300\tIN\t{kind}\t{value}\n" for name, kind, value in rows)
    )


class LaunchDnsTest(unittest.TestCase):
    def setUp(self):
        self.job = {"domain": SITE, "aliases": [ALIAS], "token": TOKEN}
        self.ips = [V4, V6]
        self.responses = {}
        for resolver in ("1.1.1.1", "8.8.8.8"):
            for name in (SITE, ALIAS):
                owner = "_pcp-verify." + name
                self.responses[owner, resolver, "TXT"] = answer((owner, "TXT", f'"{PROOF}"'))
                self.responses[name, resolver, "A"] = answer((name, "A", V4))
                self.responses[name, resolver, "AAAA"] = answer((name, "AAAA", V6))
        runner = patch.object(dns.subprocess, "run", side_effect=self.lookup)
        self.run_dig = runner.start()
        self.addCleanup(runner.stop)

    def lookup(self, cmd, **kwargs):
        self.assertEqual(cmd[:2], ["/usr/bin/dig", "-r"])
        self.assertTrue(0 < kwargs["timeout"] <= 3)
        self.assertIs(kwargs["stdin"], subprocess.DEVNULL)
        self.assertNotIn(TOKEN, str(cmd))
        owner = cmd[cmd.index("-q") + 1]
        self.assertTrue(owner.endswith("."))
        key = owner[:-1], cmd[2][1:], cmd[cmd.index("-t") + 1]
        data = self.responses[key]
        if isinstance(data, Exception):
            raise data
        return subprocess.CompletedProcess(cmd, 0, data)

    def refused(self, message):
        with self.assertRaisesRegex(ValueError, message) as error:
            dns.verify(self.job, self.ips)
        self.assertNotIn(TOKEN, str(error.exception))

    def test_exact_ownership_dual_stack_and_unordered_cname_chain(self):
        for resolver in ("1.1.1.1", "8.8.8.8"):
            self.responses[CHALLENGE, resolver, "TXT"] = answer((CHALLENGE, "TXT", f'"pcp-verification=" "{TOKEN}"'))
            for kind, value in [("A", V4), ("AAAA", "2606:4700:4700:0:0:0:0:1111")]:
                self.responses[ALIAS, resolver, kind] = answer(
                    (SITE, kind, value), ("static.example.org", "CNAME", SITE + "."),
                    (ALIAS.upper(), "CNAME", "Static.Example.org."),
                )
        self.assertEqual(dns.verify(self.job, self.ips), {SITE: sorted(self.ips), ALIAS: sorted(self.ips)})
        self.assertEqual(self.run_dig.call_count, 12)

    def test_single_stack_and_explicit_alias_coverage(self):
        self.job["aliases"] = []
        for resolver in ("1.1.1.1", "8.8.8.8"):
            self.responses[SITE, resolver, "AAAA"] = answer()
        self.assertEqual(dns.verify(self.job, self.ips), {SITE: [V4]})
        for resolver in ("1.1.1.1", "8.8.8.8"):
            self.responses[SITE, resolver, "A"] = answer()
            self.responses[SITE, resolver, "AAAA"] = answer((SITE, "AAAA", V6))
        self.assertEqual(dns.verify(self.job, self.ips), {SITE: [V6]})
        self.responses[SITE, RESOLVER, "AAAA"] = answer()
        self.refused("No addresses")

    def test_exact_txt_required_for_alias_on_both_resolvers(self):
        proof = CHALLENGE, "TXT", f'"{PROOF}"'
        for data in (
            answer(), answer(status="NXDOMAIN"), answer(("_pcp-verify." + SITE, "TXT", proof[2])),
            answer((CHALLENGE, "TXT", '"pcp-verification=stale"')),
            answer(proof, (CHALLENGE, "TXT", '"pcp-verification=stale"')),
            answer((CHALLENGE, "CNAME", "other.example.org."), ("other.example.org", "TXT", proof[2])),
            answer() + ";; AUTHORITY SECTION:\n" + CHALLENGE + '. 30 IN TXT "' + PROOF + '"\n',
        ):
            self.responses[CHALLENGE, RESOLVER, "TXT"] = data
            self.refused(CHALLENGE)

    def test_unapproved_or_conflicting_addresses_block_launch(self):
        self.responses[ALIAS, RESOLVER, "AAAA"] = answer((ALIAS, "AAAA", V6), (ALIAS, "AAAA", "2001:4860:4860::8888"))
        self.refused("AAAA.*" + ALIAS)
        self.responses[ALIAS, RESOLVER, "AAAA"] = answer()
        self.refused("disagree.*" + ALIAS)
        self.responses[ALIAS, RESOLVER, "AAAA"] = answer((ALIAS, "AAAA", V6))
        self.responses[ALIAS, RESOLVER, "A"] = answer((ALIAS, "A", "8.8.4.4"))
        self.refused("A record.*" + ALIAS)
        self.ips.append("8.8.4.4")
        self.refused("disagree.*" + ALIAS)

    def test_bad_dns_never_counts_as_an_empty_family(self):
        for failure in (
            answer(status="SERVFAIL"), answer(status="NXDOMAIN"), answer(flags="qr tc rd ra"),
            answer(count=1), "malformed", subprocess.TimeoutExpired("dig", 3), OSError(TOKEN),
            answer((ALIAS, "AAAA", "::1")), answer((ALIAS, "AAAA", V4)),
            answer((ALIAS, "AAAA", "invalid")),
        ):
            self.responses[ALIAS, RESOLVER, "AAAA"] = failure
            self.refused(ALIAS)

    def test_malformed_cnames_and_unrelated_answers_are_refused(self):
        record = ALIAS, "CNAME", SITE + "."
        for malformed in (
            answer(record, (SITE, "CNAME", ALIAS + ".")),
            answer(record, (ALIAS, "CNAME", "elsewhere.example.org.")),
            answer(record, (ALIAS, "A", V4)), answer(record, ("elsewhere.example.org", "A", V4)),
            answer((ALIAS, "CNAME", "internal.local.")), answer(record, (SITE, "A", V4)),
        ):
            self.responses[ALIAS, RESOLVER, "A"] = malformed
            self.refused("CNAME")

    def test_reject_invalid_jobs_and_addresses_before_invoking_dig(self):
        for changes in (
            {"aliases": [SITE]}, {"aliases": "alias"}, {"aliases": [None]}, {"domain": "127.0.0.1"},
            {"domain": "@localhost"}, {"domain": "foo.example.org\n"}, {"domain": "*.example.org"},
            {"domain": "internal.local"}, {"domain": "x" * 64 + ".example.org"},
            {"aliases": [f"site{n}.example.org" for n in range(10)]},
            {"token": TOKEN.upper()}, {"token": TOKEN[:-1]}, {"token": None},
        ):
            with patch.dict(self.job, changes):
                self.refused("domain|hostname|token")
        for invalid in ([], "9.9.9.9", [None], [V4, "192.168.0.2"], ["224.0.0.1"], ["ff02::1"],
                        ["fe80::1%eth0"], ["::ffff:9.9.9.9"], ["127.0.0.1"]):
            self.ips = invalid
            self.refused("public IPv4")
        self.run_dig.assert_not_called()
