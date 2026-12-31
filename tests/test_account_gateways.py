"""Account gateway plan, isolated origins, activation and rollback tests."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
OPS = ROOT / "ops/account-gateways"


def load(name, source):
    spec = importlib.util.spec_from_file_location(name, source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gateways = load("gateways", OPS / "install.py")
edge = load("edge", OPS / "switch-edge.py")
siteconfig = load("siteconfig", ROOT / "host/siteconfig.py")


class AccountGateways(unittest.TestCase):
    def setUp(self):
        self.site = dict(host="panel.example.test", account="panel", slot=1,
                         source="panel.conf", public=True)
        self.preview = dict(host="shop.example.test", account="shop", slot=2,
                            preview="pcpabc123abc123")
        self.plan = dict(guest="192.168.1.2", proxy="192.168.1.1",
                         panel=self.site["host"], sites=[self.site, self.preview])

    def test_grouping_and_port_conflicts(self):
        second = dict(self.preview, host="docs.example.test", slot=3, preview="pcpabc123abc124")
        self.plan["sites"].append(second)
        self.assertEqual(len(gateways.checked(self.plan)["shop"]), 2)
        for bad in [dict(slot=1), dict(host="shop.example.test"), dict(account="edge"),
                    dict(source="../unsafe.conf"), dict(public=True), dict(aliases=["panel.example.test"])]:
            self.plan["sites"][-1] = {**second, **bad}
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                gateways.checked(self.plan)

    def test_filter_has_no_global_flush_or_unrestricted_admin(self):
        with patch.object(gateways, "uid", side_effect={"panel":101,"shop":102,"edge":103}.__getitem__):
            rules = gateways.firewall(self.plan, gateways.checked(self.plan))
        self.assertNotIn("flush ruleset", rules)
        self.assertIn("tcp dport 19300 meta skuid != { 0 } reject", rules)
        self.assertIn("tcp dport 19501 meta skuid != { 0, 101 } reject", rules)
        self.assertIn("tcp dport 8746 ip saddr != 192.168.1.1 drop", rules)
        self.assertIn("udp dport 8746 drop", rules)

    def test_origin_preserves_application_policy(self):
        s = {**self.preview, "source":"shop.conf", "public":True}
        text = """server {
    listen 192.168.1.2:8742 ssl;
    server_name shop.example.test;
    allow 192.168.1.1;
    deny all;
    add_header Cache-Control "private, no-store" always;
    location / {
        proxy_set_header Host shop.example.test;
        proxy_ssl_verify on;
        proxy_pass https://127.0.0.1:8443;
    }
}
"""
        config = gateways.origin(s, text)
        self.assertIn("127.0.0.1:19502 ssl", config)
        self.assertIn("proxy_pass https://127.0.0.1:19402;", config)
        self.assertIn("shop.example.test:8443 shop.example.test:8443", config)
        self.assertIn("private, no-store", config)
        self.assertIn("proxy_ssl_verify on", config)
        with self.assertRaises(ValueError):
            gateways.origin(self.site, text)

    def test_legacy_sites_unchanged_and_managed_previews_keep_their_gateway(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            vhost = folder / "app.conf"
            origins = folder / "origins"
            origins.mkdir()
            body = "    server_name shop.example.test;\n"
            config = "server {\n    listen 127.0.0.1:8443 ssl;\n"+body+"}\n"
            self.assertEqual(siteconfig.web_config_target(vhost, config, origins), (vhost, config))
            vhost.write_text(gateways.preview_proxy(self.preview, 19202))
            self.assertIn("proxy_pass http://127.0.0.1:19202;", vhost.read_text())
            with self.assertRaises(ValueError):
                siteconfig.web_config_target(vhost, config, origins)
            (origins/vhost.name).write_text(body)
            self.assertEqual(siteconfig.web_config_target(vhost, config, origins),
                             (origins/vhost.name, body))

    def test_nginx_rejection_restores_all_prior_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp)/"old", Path(tmp)/"new"
            a.write_text("old")
            with patch.object(gateways.os, "fchown"), patch.object(gateways, "run", side_effect=[
                subprocess.CalledProcessError(1, "nginx"), None, None
            ]), self.assertRaises(subprocess.CalledProcessError):
                gateways.write_nginx({a:"changed", b:"added"})
            self.assertEqual(a.read_text(), "old")
            self.assertFalse(b.exists())

    def test_edge_keeps_tls_and_alias_redirects(self):
        text = (ROOT/"ops/apache/https.conf.in").read_text().replace(
            "@HOST@", self.site["host"]).replace("@GUEST@", self.plan["guest"])
        new = edge.change(text, self.site["host"])
        self.assertIn("SSLProxyVerify require", new)
        self.assertIn("SSLProxyCheckPeerName on", new)
        self.assertIn("disablereuse=On", new)
        self.assertEqual(new.count("192.168.1.2:8746/"), 2)
        with self.assertRaises(ValueError):
            edge.change(text.replace("SSLProxyVerify require","SSLProxyVerify none"), self.site["host"])


if __name__ == "__main__":
    unittest.main()
