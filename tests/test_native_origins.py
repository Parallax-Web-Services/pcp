"""PCP activation, isolation and migration invariants."""

import importlib.util
import json
from pathlib import Path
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


origins = load("origins", OPS / "native.py")
gateway = origins.gateway
siteconfig = load("siteconfig", ROOT / "host/siteconfig.py")


class NativeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.enterContext(patch.object(origins, "REGISTRY", self.folder))
        self.enterContext(patch.object(origins, "BASE", self.folder))
        self.panel = dict(
            host="panel.example.test",
            account="panel",
            slot=1,
            public=True,
            worker={"mode": "panel"},
        )
        self.plan = dict(
            panel=self.panel["host"], proxy="10.1.1.1", guest="10.1.1.2", sites=[self.panel]
        )
        self.host = "shop.example.test"
        self.spec = dict(
            domain=self.host,
            user=siteconfig.account(self.host),
            webroot="public_html",
            wordpressPrefix="wp_",
        )
        (self.folder / self.host).mkdir()
        (self.folder / self.host / "ready").touch()
        self.write_spec()

    def write_spec(self):
        (self.folder / self.host / "spec.json").write_text(json.dumps(self.spec))

    def test_preview_assignment_is_private_and_stable(self):
        s, added = origins.register(self.plan, self.host)
        self.assertTrue(added)
        self.assertEqual(s["worker"]["mode"], "wordpress")
        self.assertFalse(s.get("public"))
        self.assertEqual(s["slot"], 2)
        s["worker"]["owner_only"] = True
        self.assertEqual(origins.register(self.plan, self.host), (s, False))
        self.assertTrue(s["worker"]["owner_only"])
        with patch.object(Path, "is_socket", return_value=True):
            slot, cfg, drop = origins.service(s)
        self.assertEqual(slot, "2")
        self.assertIn(self.spec["user"] + ".sock:/fpm.sock", drop)
        self.assertNotIn("parallax-dashboard", drop)
        self.assertEqual(cfg["port"], 19602)
        self.assertEqual(cfg["hosts"], [self.host])
        self.assertTrue(cfg["preview"])
        self.assertTrue(cfg["session_script"].endswith("/private/check-session.php"))

    def test_cannot_grant_public_access_or_override_pool(self):
        self.spec["publicHttps"] = True
        self.write_spec()
        with self.assertRaises(ValueError):
            origins.register(self.plan, self.host)
        self.spec["publicHttps"] = False
        self.write_spec()
        s, _ = origins.register(self.plan, self.host)
        for field in ("socket", "hosts", "port", "session_script", "root"):
            s["worker"][field] = "override"
            with self.assertRaises(ValueError):
                origins.checked(self.plan)
            del s["worker"][field]
        self.spec["user"] = "pcp000000000000"
        self.write_spec()
        with self.assertRaises(ValueError):
            origins.checked(self.plan)

    def test_filter_only_allows_the_right_gateway_and_root(self):
        site, _ = origins.register(self.plan, self.host)
        groups = origins.checked(self.plan)
        ids = {"panel": 101, site["account"]: 102, "edge": 103, "preview": 104}
        with patch.object(gateway, "uid", side_effect=ids.__getitem__):
            rules = gateway.firewall(self.plan, groups, native=True)
            stage = gateway.firewall(self.plan, groups, native=True, staging=True)
        self.assertIn("19601 meta skuid != { 0, 101 }", rules)
        self.assertIn("19602 meta skuid != { 0, 102 }", rules)
        self.assertIn("19202 meta skuid != { 0, 103, 104 }", rules)
        self.assertIn("19340 meta skuid != { 0 }", rules)
        self.assertNotIn("19402", rules)
        self.assertIn("19402", stage)

    def test_rollback_refuses_registry_changes(self):
        prior = {**self.plan, "sites": [{k: v for k, v in self.panel.items() if k != "worker"}]}
        (self.folder / "plan.json").write_text(json.dumps(prior))
        origins.validate_migration(self.plan)
        origins.register(self.plan, self.host)
        with self.assertRaises(ValueError):
            origins.rollback(self.plan, origins.checked(self.plan))

    def test_native_configuration_and_first_activation(self):
        plan = self.folder / "native.json"
        plan.touch()
        with (
            patch.object(siteconfig, "APERTURE_PLAN", plan),
            patch.object(siteconfig, "HOMES", self.folder),
            patch.object(siteconfig, "atomic"),
            patch.object(siteconfig, "web_config_target", side_effect=AssertionError),
            patch.object(siteconfig, "run") as execute,
        ):
            siteconfig.configure_web(self.host, dict(user=self.spec["user"], webroot="public"))
            self.assertEqual(
                execute.call_args_list[-1].args[0], ["systemctl", "reload", "php8.3-fpm"]
            )
            self.assertNotIn("nginx", str(execute.call_args_list))
            (self.folder / self.host / "current").symlink_to("releases/" + "a" * 40)
            siteconfig.sync_origin(self.host)
            self.assertEqual(execute.call_args.args[0][-2:], ["sync", self.host])


if __name__ == "__main__":
    unittest.main()
