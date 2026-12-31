"""Offline edge launch tests using a private filesystem and fake host operations."""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "deploy/launch"), *sys.path]):
    import edge


SITE = "festival.example.org"
ALIAS = "www." + SITE
V4 = "9.9.9.9"
V6 = "2606:4700:4700::1111"
CERT = "-----BEGIN CERTIFICATE-----\nZmFrZQ==\n-----END CERTIFICATE-----\n"


class LaunchEdgeTest(unittest.TestCase):
    def replace(self, obj, key, *args, **kwargs):
        patcher = patch.object(obj, key, *args, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for key in ("BASE", "APACHE", "LE"):
            self.replace(edge, key, self.root / key)
        for path in (edge.APACHE / "sites-available", edge.APACHE / "sites-enabled",
                     edge.LE / "live", edge.LE / "renewal"):
            path.mkdir(parents=True)
        ca = self.root / "backend-ca.crt"
        ca.touch()
        self.config = dict(panel="panel.example.org", addresses=[V4, V6, "8.8.8.8"],
                           guest="192.168.122.13", ca=str(ca))
        key = str(uuid.uuid4())
        self.job = dict(id=key, release="f" * 40, domain=SITE, aliases=[ALIAS],
                        resolved={SITE: [V4, V6], ALIAS: [V4]})
        self.target = edge.APACHE / "sites-enabled" / f"zzz-pcp-launch-{key}.conf"
        self.existing = self.target.with_name("panel.conf")
        self.existing.write_text("ServerName panel.example.org\n")
        self.webroot = edge.BASE / f"launch-{key}" / "acme"
        self.journal = edge.BASE / ".launch" / (key + ".json")
        self.renewal = edge.LE / "renewal" / (SITE + ".conf")
        self.expired = False
        self.vhosts = ""
        self.log = []
        self.fail = None
        self.replace(edge.subprocess, "run", side_effect=AssertionError("Unexpected process"))
        self.replace(edge.http.client, "HTTPConnection", side_effect=AssertionError("Unexpected network"))
        self.replace(edge, "trusted", side_effect=self.check_path)
        self.runner = self.replace(edge, "run", side_effect=self.command)
        self.probe = self.replace(edge, "probe", side_effect=self.request)

    def check_path(self, path, directory=False):
        self.assertTrue(path.is_relative_to(self.root))
        if not path.exists():
            raise FileNotFoundError
        self.assertFalse(path.is_symlink())
        self.assertTrue(path.is_dir() if directory else path.is_file())

    def event(self, value):
        self.log.append(value)
        if self.fail == value:
            self.fail = None
            raise ValueError("simulated failure")

    def command(self, program, *args, **options):
        if program == edge.CTL and args == ("-S",):
            return self.vhosts
        if program == "/usr/bin/openssl":
            if args[-1] == "-enddate":
                return f"notAfter=Jan  1 00:00:00 {2000 if self.expired else 2099} GMT\n"
            return "X509v3 Subject Alternative Name:\n    DNS:" + SITE + ", DNS:" + ALIAS
        if program == edge.CERTBOT and args[0] == "certonly":
            self.event("certonly")
            self.assertEqual(args[args.index("--webroot-path") + 1], str(self.webroot))
            self.assertEqual(args[args.index("--cert-name") + 1], SITE)
            self.assertEqual(args[args.index("--deploy-hook") + 1], edge.RELOAD)
            self.assertEqual(args[-4:], ("-d", SITE, "-d", ALIAS))
            self.assertIn("--webroot", args)
            self.assertIn("--non-interactive", args)
            self.assertIn("--keep-until-expiring", args)
            self.assertNotIn("--agree-tos", args)
            live = edge.LE / "live" / SITE
            live.mkdir(exist_ok=self.expired)
            self.expired = False
            (live / "cert.pem").write_text(CERT)
            self.renewal.write_text(f"webroot_path = {self.webroot},\n")
        else:
            self.assertIn((program, *args), (
                (edge.CERTBOT, "show_account", "--non-interactive"),
                (edge.CTL, "configtest"),
                (edge.SYSTEMCTL, "is-active", "--quiet", "certbot.timer"),
                (edge.SYSTEMCTL, "is-enabled", "--quiet", "certbot.timer"),
                (edge.SYSTEMCTL, "reload", "apache2"),
            ))
            self.event(args[0])
        return ""

    def request(self, host, ip, port, path="/", **kwargs):
        if port == 80 and "redirect" in kwargs:
            self.assertEqual(kwargs["redirect"], f"https://{SITE}/")
            self.event("redirect")
        elif port == 80:
            http = self.target.read_text()
            self.assertIn("- [R=404,L]", http)
            self.assertNotIn("ProxyPass", http)
            self.assertNotIn("*:443", http)
            self.assertTrue(path.startswith("/.well-known/acme-challenge/"))
            self.assertEqual((self.webroot / path[1:]).read_bytes(), kwargs["expected"])
            self.event("challenge")
        elif port == 8746:
            self.assertEqual((host, ip, path), (SITE, self.config["guest"], "/"))
            self.assertEqual(kwargs, dict(ca=self.config["ca"], client=V4))
            self.event("guest")
        else:
            self.assertEqual(port, 443)
            self.assertEqual(kwargs, dict(certificate=b"fake", redirect=None if host == SITE else f"https://{SITE}/"))
            self.event("public")

    def launch(self, finish=None, verify_dns=None):
        edge.publish(self.config, self.job, lambda: self.event("stage"),
                     finish or (lambda: self.event("finish")), verify_dns or (lambda: self.event("dns")))

    def test_challenge_publication_and_repeat(self):
        self.launch()
        self.assertEqual(self.log, [
            "is-active", "is-enabled", "show_account", "configtest", "reload", "challenge", "challenge", "challenge",
            "dns", "certonly", "dns", "stage", "guest", "configtest", "reload",
            "redirect", "public", "redirect", "public", "redirect", "public", "finish",
        ])
        for port in (80, 443):
            self.assertCountEqual([c.args[:2] for c in self.probe.call_args_list if c.args[2] == port],
                                  [(SITE, V4), (SITE, V6), (ALIAS, V4)] * (2 if port == 80 else 1))
        self.assertEqual(list((self.webroot / ".well-known/acme-challenge").iterdir()), [])
        conf = self.target.read_text()
        for line in ("SSLProxyVerify require", "SSLProxyCheckPeerName on", "SSLProxyCheckPeerExpire on",
                     "ProxyPreserveHost On", "ProxyAddHeaders Off", 'set X-Forwarded-For "expr=%{REMOTE_ADDR}"',
                     "ProxyPass / https://192.168.122.13:8746/", "disablereuse=On", f"ServerName {ALIAS}",
                     f"SSLProxyCACertificateFile {self.config['ca']}", f"DocumentRoot {self.webroot}"):
            self.assertIn(line, conf)
        self.assertEqual(conf.count(f"https://{SITE}%{{REQUEST_URI}} [R=308,L,NE]"), 2)
        self.assertEqual(self.journal.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(self.journal.read_text())["phase"], "complete")
        self.log.clear()
        self.launch()
        self.assertEqual(self.log, [])
        self.job["release"] = "b" * 40
        with self.assertRaisesRegex(ValueError, "identifier"):
            self.launch()

    def test_validation_before_changes(self):
        for bad in (dict(id="../bad"), dict(id=self.job["id"].upper()), dict(release="a" * 39),
                    dict(aliases=[SITE]), dict(domain=self.config["panel"]), dict(domain=SITE + "\n"),
                    dict(resolved={SITE: [V4]}), dict(resolved={SITE: ["1.1.1.1"], ALIAS: [V4]})):
            with self.subTest(bad=bad), patch.dict(self.job, bad), self.assertRaises(ValueError):
                self.launch()
        for bad in (dict(guest="127.0.0.1"), dict(ca="/etc/../file"), dict(ca="/ca\nKeepAlive Off"),
                    dict(addresses=[V4, V6, "10.0.0.1"])):
            with self.subTest(bad=bad), patch.dict(self.config, bad), self.assertRaises(ValueError):
                self.launch()
        self.assertFalse(edge.BASE.exists())
        self.runner.assert_not_called()

    def test_map_disabled_aliases_and_wildcards(self):
        for directive in (f"port 80 namevhost {SITE} (/etc/other.conf:9)",
                          f"alias {ALIAS}", "wild alias *.example.org"):
            self.vhosts = "    " + directive
            with self.subTest(directive=directive), self.assertRaisesRegex(ValueError, "another Apache"):
                self.launch()
        self.vhosts = ""
        disabled = edge.APACHE / "sites-available" / "parked.conf"
        for text in (f"ServerName {SITE}:80", f'ServerAlias other.net "{ALIAS}"', "serverAlias *.example.org"):
            disabled.write_text(text)
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "reserved"):
                self.launch()
        self.assertEqual(self.log, [])
        self.assertFalse(self.target.exists())

    def test_existing_shared_certificate_or_renewal(self):
        shared = edge.LE / "live" / "other.net"
        shared.mkdir()
        with self.assertRaisesRegex(ValueError, "certificate covers"):
            self.launch()
        shared.rmdir()
        archived = edge.LE / "archive" / ALIAS
        archived.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "lineage"):
            self.launch()
        archived.rmdir()
        self.renewal.touch()
        with self.assertRaisesRegex(ValueError, "renewal covers"):
            self.launch()
        self.assertEqual(self.log, [])

    def test_no_adoption_of_orphaned_proxy_paths(self):
        self.target.write_text(edge.http_conf([SITE, ALIAS], self.webroot, False))
        with self.assertRaisesRegex(ValueError, "drift"):
            self.launch()
        self.target.unlink()
        self.webroot.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.launch()
        self.assertNotIn("certonly", self.log)

    def test_preflight_and_issuance_failure_never_stage_or_leave_http_enabled(self):
        for point in ("is-active", "is-enabled", "show_account", "configtest",
                      "reload", "challenge", "dns", "certonly"):
            self.fail = point
            with self.subTest(point=point), self.assertRaisesRegex(ValueError, "simulated"):
                self.launch()
            self.assertFalse(self.target.exists())
            self.assertNotIn("stage", self.log)
            self.assertEqual(self.existing.read_text(), "ServerName panel.example.org\n")

    def test_late_failure_removes_only_own_vhost_and_retry_reuses_cert(self):
        for point in ("stage", "guest", "redirect", "public", "finish"):
            self.fail = point
            with self.subTest(point=point), self.assertRaisesRegex(ValueError, "simulated"):
                self.launch()
            self.assertFalse(self.target.exists())
            self.assertTrue(self.renewal.is_file())
            self.assertEqual(self.existing.read_text(), "ServerName panel.example.org\n")
        self.job["release"] = "a" * 40

        def interrupted(*args, **kwargs):
            if args[2] == 443:
                raise SystemExit
            self.request(*args, **kwargs)

        with patch.object(edge, "probe", side_effect=interrupted), self.assertRaises(SystemExit):
            self.launch()
        self.assertEqual(json.loads(self.journal.read_text())["release"], self.job["release"])
        self.assert_pending_recovery()
        self.launch()
        self.assertEqual(self.log.count("certonly"), 1)
        self.assertEqual(self.log[-1], "finish")

    def assert_pending_recovery(self):
        original = self.target.stat()
        phase = self.journal.read_bytes()
        for point in ("is-active", "is-enabled", "dns"):
            self.fail = point
            with self.subTest(point=point), self.assertRaises(edge.RecoveryPending):
                self.launch()
            self.assertEqual(original.st_ino, self.target.stat().st_ino)
            self.assertEqual(self.journal.read_bytes(), phase)

    def test_renew_expired_managed_certificate_after_rollback(self):
        self.fail = "stage"
        with self.assertRaisesRegex(ValueError, "simulated"):
            self.launch()
        self.assertFalse(self.target.exists())
        self.expired = True
        self.log.clear()
        self.launch()
        self.assertEqual(self.log.count("challenge"), 3)
        self.assertEqual(self.log.count("certonly"), 1)
        self.assertLess(self.log.index("dns"), self.log.index("certonly"))
        self.assertLess(self.log.index("certonly"), self.log.index("stage"))
        self.assertEqual(self.log[-1], "finish")

    def test_preexisting_expired_certificate_is_not_ours_even_with_the_same_names(self):
        cert = edge.LE / "live" / SITE / "cert.pem"
        cert.parent.mkdir()
        cert.write_text("existing certificate")
        self.renewal.write_text(f"webroot_path = {self.webroot},\n")
        self.expired = True
        with self.assertRaisesRegex(ValueError, "certificate covers"):
            self.launch()
        self.assertFalse(self.journal.exists())
        self.assertFalse(self.target.exists())
        self.assertEqual(self.log, [])
        self.assertEqual(cert.read_text(), "existing certificate")

    def test_never_renew_an_external_certificate_added_during_setup(self):
        cert = edge.LE / "live" / SITE / "cert.pem"
        self.expired = True

        def external():
            cert.parent.mkdir()
            cert.write_text("external certificate")
            self.renewal.write_text("webroot_path = /srv/external,\n")

        # A separate operator created a lineage after our first preflight.
        with self.assertRaisesRegex(ValueError, "certificate covers"):
            self.launch(verify_dns=external)
        self.assertFalse(self.target.exists())
        with self.assertRaisesRegex(ValueError, "webroot"):
            self.launch()
        self.assertNotIn("certonly", self.log)
        self.assertEqual(cert.read_text(), "external certificate")
        self.assertEqual(self.renewal.read_text(), "webroot_path = /srv/external,\n")

    def test_do_not_adopt_altered_certificate_on_retry(self):
        self.fail = "stage"
        with self.assertRaises(ValueError):
            self.launch()
        self.renewal.write_text("webroot_path = /var/www/another-site,\n")
        with self.assertRaisesRegex(ValueError, "webroot"):
            self.launch()
        self.assertEqual(self.log.count("certonly"), 1)

    def test_recovery_after_issuance_before_confirmation_is_saved(self):
        def interrupted(*args, **kwargs):
            result = self.command(*args, **kwargs)
            if args[:2] == (edge.CERTBOT, "certonly"):
                raise SystemExit
            return result

        with patch.object(edge, "run", side_effect=interrupted), self.assertRaises(SystemExit):
            self.launch()
        self.assertEqual(json.loads(self.journal.read_text())["phase"], "issuing")
        self.assertIn("[R=404,L]", self.target.read_text())
        self.assert_pending_recovery()
        self.launch()
        self.assertEqual(self.log.count("certonly"), 1)
        self.assertEqual(self.log[-1], "finish")

    def test_lost_final_reply_retains_verified_site_through_dns_or_health_failure(self):
        def lost():
            raise edge.FinishUnconfirmed()

        with self.assertRaises(edge.FinishUnconfirmed):
            self.launch(finish=lost)
        self.assertEqual(json.loads(self.journal.read_text())["phase"], "finishing")
        before = self.target.stat()
        ca = Path(self.config["ca"])
        ca.unlink()
        with self.assertRaises(edge.FinishUnconfirmed):
            self.launch()
        ca.touch()
        for point in ("is-active", "dns", "guest", "public"):
            self.fail = point
            with self.subTest(point=point), self.assertRaises(edge.FinishUnconfirmed):
                self.launch()
            self.assertEqual(before.st_ino, self.target.stat().st_ino)
        self.launch()
        self.assertEqual(self.log.count("stage"), 1)
        self.assertEqual(self.log.count("certonly"), 1)
        self.assertEqual(self.log.count("reload"), 2)
        self.assertEqual(self.log[-1], "finish")

    def test_configuration_drift_during_failure_is_not_overwritten(self):
        def changed():
            self.target.write_text("# manual edit")
            raise ValueError("denied")

        with self.assertRaisesRegex(ValueError, "changed"):
            self.launch(finish=changed)
        self.assertEqual(self.target.read_text(), "# manual edit")
        with self.assertRaises(edge.FinishUnconfirmed):
            self.launch()


class ProbeTest(unittest.TestCase):
    @patch.object(edge.time, "sleep")
    @patch.object(edge.ssl, "create_default_context")
    @patch.object(edge.http.client, "HTTPConnection")
    def test_pinned_destination_server_name_and_response(self, connection, context, sleep):
        conn = connection.return_value
        response = conn.getresponse.return_value.__enter__.return_value
        response.status = 200
        edge.probe(SITE, "192.168.122.13", 8746, ca="/ca.crt", client=V4)
        connection.assert_called_once_with("192.168.122.13", 8746, timeout=5)
        context.assert_called_once_with(cafile="/ca.crt")
        wrap = context.return_value.wrap_socket
        self.assertEqual(wrap.call_args.kwargs["server_hostname"], SITE)
        conn.request.assert_called_once_with("GET", "/", headers={"Host": SITE, "X-Forwarded-For": V4})
        response.read.return_value = b"wrong"
        with self.assertRaises(ValueError):
            edge.probe(SITE, V4, 80, expected=b"right")
        response.status = 308
        response.getheader.return_value = "https://elsewhere.invalid/"
        with self.assertRaises(ValueError):
            edge.probe(ALIAS, V6, 443, redirect=f"https://{SITE}/")
        response.getheader.return_value = f"https://{SITE}/"
        wrap.return_value.getpeercert.return_value = b"different"
        with self.assertRaises(ValueError):
            edge.probe(ALIAS, V6, 443, redirect=f"https://{SITE}/", certificate=b"leaf")
        wrap.return_value.getpeercert.return_value = b"leaf"
        edge.probe(ALIAS, V6, 443, redirect=f"https://{SITE}/", certificate=b"leaf")


if __name__ == "__main__":
    unittest.main()
