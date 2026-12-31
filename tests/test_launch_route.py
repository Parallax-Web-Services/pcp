"""Guest launch lifecycle against disposable files and the real native plan validator."""

import fcntl
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))

import launch_route as route
import siteconfig as host

DOMAIN = "new.example"
SHA = "b" * 40
JOB = "213109e2-144f-43db-ad9a-42137f3f52ba"
OTHER = "404424d6-db04-49e4-bf70-77c3c3ae953c"
ARGS = (DOMAIN, SHA, JOB)


class LaunchRouteTests(unittest.TestCase):
    def replace(self, module, **fields):
        change = patch.multiple(module, **fields)
        change.start()
        self.addCleanup(change.stop)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.base = self.root / "aperture"
        self.edge = self.base / "edge"
        self.slot = {"host": DOMAIN, "account": "s3", "slot": 3, "preview": host.account(DOMAIN),
                     "worker": {"mode": "php"}}
        self.panel = {"host": "panel.example", "slot": 1, "account": "panel", "public": True,
                      "worker": {"mode": "panel"}}
        self.plan = {"guest": "10.1.0.2", "proxy": "10.1.0.1", "panel": self.panel["host"],
                     "sites": [self.panel, self.slot]}
        self.replace(host, HOMES=self.root / "homes", REGISTRY=self.root / "sites",
                     APERTURE_PLAN=self.base / "native.json", publish=lambda name: None,
                     configure_web=self.configure)
        self.replace(route, POOLS=self.root / "pool.d", trusted=self.trusted, _admin=self.admin)
        self.replace(route.deployments, probe=self.probe)
        self.home = host.HOMES / DOMAIN
        self.store = host.REGISTRY / DOMAIN
        self.journal = self.store / "launch-route.json"
        self.php = route.POOLS / (host.account(DOMAIN) + ".conf")
        self.spec = {"user": host.account(DOMAIN), "domain": DOMAIN, "webroot": "public"}
        self.pool = self.edge / "pool.json"
        self.initial = {"mode": "round_robin", "max_in_flight_per_backend": 64,
                        "backends": [route._backend(self.panel)]}
        self.binding = self.edge / "vhosts" / DOMAIN
        self.leaf = self.edge / "live" / DOMAIN
        self.release = self.home / "releases" / SHA / "public"
        for path in [self.store, self.release, route.POOLS, self.binding.parent, self.leaf.parent]:
            path.mkdir(parents=True)
        (self.store / "ready").touch()
        (self.base / "lock").touch()
        (self.home / "current").symlink_to("releases/" + SHA)
        self.php.write_text(host.php_pool(DOMAIN, self.spec))
        host.atomic(self.store / "spec.json", json.dumps(self.spec))
        host.atomic(host.APERTURE_PLAN, json.dumps(self.plan))
        host.atomic(self.pool, json.dumps(self.initial), 0o640)
        self.probes = []
        self.reloads = []
        self.renewals = []
        self.healthy = True

        source = importlib.util.spec_from_file_location("test_gateway", ROOT / "ops/account-gateways/native.py")
        native = importlib.util.module_from_spec(source)
        with patch.object(sys, "path", sys.path.copy()), patch.dict(sys.modules):
            sys.modules.pop("install", None)
            source.loader.exec_module(native)
        self.replace(native, REGISTRY=host.REGISTRY, BASE=self.base, atomic=host.atomic)
        self.replace(native.gateway, BASE=self.base, gid=lambda _: os.getgid(), renew=self.renew,
                     atomic=lambda path, data, mode, gid: host.atomic(path, data, mode),
                     directory=lambda path, group: path.mkdir(exist_ok=True), run=self.run_gateway)
        self.replace(route, _native=lambda: native)
        change = patch.object(route.os, "chown")
        change.start()
        self.addCleanup(change.stop)

    def trusted(self, path, *, directory=False):
        self.assertTrue(path.is_relative_to(self.root))
        expected = stat.S_ISDIR if directory else stat.S_ISREG
        if not expected(path.lstat().st_mode) or path.stat().st_mode & 0o022:
            raise ValueError("Unsafe path.")

    def configure(self, domain, spec):
        # configure_web may invoke native.py sync. It needs to acquire its own lock.
        with (self.base / "lock").open() as fp:
            fcntl.flock(fp, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertEqual(host.spec_for(domain), spec)
        self.reloads.append(spec.get("publicHttps", False))
        self.php.write_text(host.php_pool(domain, spec))

    def probe(self, domain, path, release):
        self.probes.append((domain, path, release, host.spec_for(domain).get("publicHttps", False)))
        return {"ok": self.healthy}

    def run_gateway(self, *args, **kwargs):
        if args[0] == "systemctl":
            self.assertEqual(args[1:], ("kill", "-s", "HUP", "pcp-aperture@edge.service"))
        else:
            self.assertEqual(args, (route.BIN / "aperture", "vhost:add", DOMAIN, "--site", "site-3"))
            self.assertEqual(kwargs["env"]["APERTURE_VHOST_DIR"], str(self.binding.parent))
            self.binding.mkdir()
            (self.binding / "site").write_text("site-3")

    def renew(self, plan):
        self.assertEqual(plan["sites"], [dict(self.slot, public=True)])
        self.renewals.append(DOMAIN)
        self.leaf.mkdir(exist_ok=True)
        (self.leaf / "privkey.pem").write_text("fake")
        (self.leaf / "fullchain.pem").write_text("fake")

    def admin(self, path):
        if path == "/server-status?format=json":
            return {"backends": [dict(b, routing="available") for b in host.read(self.pool)["backends"]]}
        self.assertEqual(path, "/certificates")
        return {"loaded_hostnames": {DOMAIN: DOMAIN} if self.leaf.exists() else {}, "last_reload_ok": True}

    def test_preflight_rechecks_without_reserving_or_writing_any_files(self):
        def snapshot():
            return {path: (path.lstat().st_ino, path.read_bytes() if path.is_file() else None)
                    for path in self.root.rglob("*")}

        before = snapshot()
        with (patch.object(host, "atomic", side_effect=AssertionError),
              patch.object(route._native().gateway, "run", side_effect=AssertionError)):
            self.assertEqual(route.preflight(*ARGS)["status"], "ready")
            self.assertEqual(route.preflight(*ARGS)["status"], "ready")
            self.assertEqual(self.probes, [(DOMAIN, "/", SHA, False)] * 2)
            self.healthy = False
            with self.assertRaisesRegex(ValueError, "HTTPS preview"):
                route.preflight(*ARGS)
            with self.assertRaisesRegex(ValueError, "no longer active"):
                route.preflight(DOMAIN, "a" * 40, JOB)
        self.assertEqual(snapshot(), before)
        self.assertEqual(self.reloads, [])
        self.assertEqual(self.renewals, [])
        with self.assertRaisesRegex(ValueError, "HTTPS preview"):
            route.stage(*ARGS)
        self.assertFalse(self.journal.exists())

    def test_preflight_refuses_an_already_loaded_certificate_and_public_slot(self):
        original = self.admin

        def stale(path):
            status = original(path)
            if path == "/certificates":
                status["loaded_hostnames"][DOMAIN] = DOMAIN
            return status

        with patch.object(route, "_admin", side_effect=stale):
            with self.assertRaisesRegex(ValueError, "existing guest routes"):
                route.preflight(*ARGS)
        self.assertFalse(self.journal.exists())
        route.stage(*ARGS)
        with self.assertRaisesRegex(ValueError, "already"):
            route.preflight(*ARGS)
        self.assertEqual(host.read(self.journal)["status"], "staged")

    def test_socket_dispatch_requires_exact_launch_fields(self):
        import cli

        def rpc(phase, **extra):
            payload = {"action": "launch-" + phase, "domain": DOMAIN, "release": SHA, "id": JOB, **extra}
            return cli.rpc(io.BytesIO((json.dumps(payload) + "\n").encode()))

        with patch.object(cli, "ROOT", self.root):
            with self.assertRaisesRegex(ValueError, "Invalid site launch request"):
                rpc("stage", slot=2)
            self.assertEqual(rpc("preflight")["status"], "ready")
            self.assertEqual(rpc("stage")["status"], "staged")
            self.assertEqual(rpc("revert")["status"], "reverted")
            self.assertEqual(rpc("stage")["status"], "staged")
            self.assertEqual(rpc("finish")["status"], "finished")

    def test_promote_same_slot_retry_and_finish(self):
        response = route.stage(*ARGS)
        self.assertEqual(response["status"], "staged")
        self.assertEqual(self.probes, [(DOMAIN, "/", SHA, False), (DOMAIN, "/", SHA, True)])
        self.assertEqual(route.stage(*ARGS), response)
        self.assertEqual(self.renewals, [DOMAIN])
        self.assertEqual(self.reloads, [True])
        self.assertEqual(host.read(host.APERTURE_PLAN)["sites"], [self.panel, dict(self.slot, public=True)])
        self.assertEqual(host.read(self.pool)["backends"], self.initial["backends"] + [{
            "name": "route-3", "site": "site-3", "application_host": DOMAIN,
            "address": "127.0.0.1:19203", "health_path": "/_pcp_aperture_ready",
        }])
        self.assertEqual(stat.S_IMODE(self.journal.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.pool.stat().st_mode), 0o640)
        self.assertIn("env[PCP_PRIVATE_PREVIEW] = 0", self.php.read_text())
        self.assertIn(f"env[PCP_SITE_URL] = https://{DOMAIN}\n", self.php.read_text())
        self.assertEqual(route.finish(*ARGS)["status"], "finished")
        self.assertEqual(route.finish(*ARGS)["status"], "finished")
        with self.assertRaises(ValueError):
            route.revert(*ARGS)
        self.assertTrue(self.binding.exists())

    def test_first_release_registers_the_slot_used_by_the_guest_edge(self):
        native = route._native()
        existing = {"host": "existing.example", "slot": 2, "account": "s2", "worker": {"mode": "infinity"}}
        host.atomic(host.APERTURE_PLAN, json.dumps(dict(self.plan, sites=[self.panel, existing])))

        def sync(command, **kwargs):
            self.assertEqual(command, ["/usr/bin/python3", "-IB", "/opt/pcp-aperture/native.py", "sync", DOMAIN])
            native.sync(host.read(host.APERTURE_PLAN), DOMAIN)

        with (patch.object(host, "run", side_effect=sync),
              patch.object(native.gateway, "identity") as identity,
              patch.object(native, "restrict"), patch.object(native, "ready"),
              patch.object(native, "prepare_worker", return_value=("pcp-origin@3.service", True)),
              patch.object(native, "start"), patch.object(native, "route"),
              patch.object(native, "preview") as preview):
            host.sync_origin(DOMAIN)
        identity.assert_called_once_with("s3")
        self.assertEqual(preview.call_args.args[-1], 8443)
        self.assertEqual(host.read(host.APERTURE_PLAN)["sites"][-1], self.slot)
        route.stage(*ARGS)
        promoted = host.read(host.APERTURE_PLAN)
        self.assertEqual(promoted["sites"][-1], dict(self.slot, public=True))
        launched_pool = host.read(self.pool)
        # Compare the scoped pool update to the bundled installer's full render.
        panel = self.binding.parent / self.panel["host"]
        panel.mkdir()
        (panel / "site").write_text("site-1")
        gateway = native.gateway
        with patch.object(gateway, "active", return_value=False):
            gateway.configure(promoted, gateway.EDGE, [s for s in promoted["sites"] if s.get("public")],
                              native.checked(promoted))
        self.assertEqual(host.read(self.pool), launched_pool)

    def test_revert_after_release_change_preserves_other_routes(self):
        route.stage(*ARGS)
        additional = {"host": "elsewhere.example", "slot": 2, "account": "s2", "public": True,
                      "worker": {"mode": "infinity"}}
        for path, key, item in [(host.APERTURE_PLAN, "sites", additional),
                                (self.pool, "backends", route._backend(additional))]:
            data = host.read(path)
            data[key].append(item)
            host.atomic(path, json.dumps(data))
        (self.home / "current").unlink()
        (self.home / "current").symlink_to("releases/" + "a" * 40)
        with self.assertRaisesRegex(ValueError, "no longer active"):
            route.finish(*ARGS)
        self.assertEqual(route.revert(*ARGS)["status"], "reverted")
        self.assertEqual(route.revert(*ARGS)["status"], "reverted")
        self.assertEqual(self.reloads, [True, False])
        self.assertEqual(host.active_release(DOMAIN), "a" * 40)
        self.assertEqual(host.spec_for(DOMAIN), self.spec)
        self.assertEqual(host.read(host.APERTURE_PLAN)["sites"], [self.panel, self.slot, additional])
        self.assertEqual(host.read(self.pool)["backends"], self.initial["backends"] + [route._backend(additional)])
        self.assertFalse(self.binding.exists())
        self.assertFalse(self.leaf.exists())

    def test_wrong_job_never_takes_over_or_reverts(self):
        self.assertEqual(route.revert(*ARGS)["status"], "reverted")
        route.stage(*ARGS)
        for method in (route.stage, route.finish):
            with self.assertRaises(ValueError):
                method(DOMAIN, SHA, OTHER)
        route.revert(DOMAIN, SHA, OTHER)
        self.assertEqual(host.read(self.journal)["launch_id"], JOB)
        self.assertEqual(self.reloads, [True])
        self.assertTrue(self.binding.exists())

    def test_reject_bad_ids_stale_and_unhealthy(self):
        for bad in ((DOMAIN, SHA[:10], JOB), (DOMAIN, SHA, JOB.upper()), ("../site", SHA, JOB),
                    (DOMAIN, "0" * 40, JOB), (DOMAIN, SHA, "x")):
            with self.assertRaises(ValueError):
                route.stage(*bad)
        self.healthy = False
        with self.assertRaisesRegex(ValueError, "HTTPS preview"):
            route.stage(*ARGS)
        self.assertFalse(self.journal.exists())
        self.assertEqual(self.reloads, [])

    def test_reject_nonprivate_or_custom_settings(self):
        for change in ({"aliases": ["www.new.example"]}, {"account": "manual"}, {"source": "old.conf"},
                       {"public": True}, {"worker": {"mode": "wordpress"}},
                       {"worker": {"mode": "php", "rules": []}}):
            plan = dict(self.plan, sites=[self.panel, dict(self.slot, **change)])
            host.atomic(host.APERTURE_PLAN, json.dumps(plan))
            with self.subTest(change=change), self.assertRaises(ValueError):
                route.stage(*ARGS)
        host.atomic(host.APERTURE_PLAN, json.dumps(self.plan))
        for change in ({"wordpressPrefix": "wp_"}, {"publicHttps": True}, {"user": "another"}):
            host.atomic(self.store / "spec.json", json.dumps(dict(self.spec, **change)))
            with self.subTest(change=change), self.assertRaises(ValueError):
                route.stage(*ARGS)
        host.atomic(self.store / "spec.json", json.dumps(self.spec))
        self.php.write_text(self.php.read_text() + "; custom\n")
        with self.assertRaisesRegex(ValueError, "custom"):
            route.stage(*ARGS)
        self.assertFalse(self.journal.exists())
        self.assertEqual(self.reloads, [])

    def test_preexisting_pool_binding_or_certificate_is_never_claimed(self):
        self.leaf.mkdir()
        with self.assertRaisesRegex(ValueError, "registration"):
            route.stage(*ARGS)
        self.leaf.rmdir()
        self.binding.mkdir()
        (self.binding / "site").write_text("site-3")
        with self.assertRaisesRegex(ValueError, "registration"):
            route.stage(*ARGS)
        self.binding.rename(self.binding.parent / "elsewhere.example")
        with self.assertRaisesRegex(ValueError, "Another hostname"):
            route.stage(*ARGS)
        pool = host.read(self.pool)
        pool["backends"].append(route._backend(self.slot))
        host.atomic(self.pool, json.dumps(pool))
        with self.assertRaisesRegex(ValueError, "backend"):
            route.stage(*ARGS)
        self.assertEqual(self.reloads, [])
        self.assertFalse(self.journal.exists())

    def test_interrupted_promotion_resumes_and_failed_reload_rolls_back(self):
        with patch.object(route._native().gateway, "renew", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                route.stage(*ARGS)
        self.assertEqual(host.read(self.journal)["status"], "routing")
        self.assertEqual(route.stage(*ARGS)["status"], "staged")
        self.assertEqual(len(host.read(self.pool)["backends"]), 2)
        route.revert(*ARGS)
        with patch.object(route._native().gateway, "renew", side_effect=OSError("cannot reload")):
            with self.assertRaisesRegex(OSError, "cannot reload"):
                route.stage(DOMAIN, SHA, OTHER)
        self.assertEqual(host.read(self.journal)["status"], "reverted")
        self.assertEqual(host.spec_for(DOMAIN), self.spec)
        self.assertEqual(host.read(host.APERTURE_PLAN), self.plan)
        self.assertEqual(host.read(self.pool), self.initial)
        self.assertFalse(self.binding.exists())

    def test_drifted_binding_and_insecure_state_stop_cleanup(self):
        route.stage(*ARGS)
        self.journal.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "private"):
            route.revert(*ARGS)
        self.journal.chmod(0o600)
        (self.binding / "site").write_text("site-4")
        for method in (route.finish, route.revert):
            with self.assertRaisesRegex(ValueError, "binding changed"):
                method(*ARGS)
        self.assertEqual((self.binding / "site").read_text(), "site-4")
        self.assertEqual(self.reloads, [True])

    def test_protect_manually_replaced_certificate(self):
        route.stage(*ARGS)
        certificate = self.leaf / "fullchain.pem"
        certificate.write_text("replacement")
        for method in (route.finish, route.revert):
            with self.assertRaisesRegex(ValueError, "files changed"):
                method(*ARGS)
        self.assertEqual(certificate.read_text(), "replacement")

    def test_private_settings_restored_while_edge_down_and_rollback_retries(self):
        route.stage(*ARGS)
        with patch.object(route._native().gateway, "run", side_effect=OSError("unavailable")):
            with self.assertRaisesRegex(ValueError, "Retry"):
                route.revert(*ARGS)
        self.assertEqual(host.spec_for(DOMAIN), self.spec)
        self.assertEqual(host.read(host.APERTURE_PLAN), self.plan)
        self.assertEqual(host.read(self.pool), self.initial)
        self.assertEqual(route.revert(*ARGS)["status"], "reverted")

    def test_failed_post_change_health_check_never_adds_a_route(self):
        with patch.object(route.deployments, "probe", side_effect=[{"ok": True}, {"ok": False}]):
            with self.assertRaisesRegex(ValueError, "HTTPS preview"):
                route.stage(*ARGS)
        self.assertEqual(self.reloads, [True, False])
        self.assertEqual(self.renewals, [])
        self.assertEqual(host.spec_for(DOMAIN), self.spec)
        self.assertEqual(host.read(host.APERTURE_PLAN), self.plan)
        self.assertEqual(host.read(self.pool), self.initial)
        self.assertEqual(host.read(self.journal)["status"], "reverted")

    def test_reject_migration_and_missing_release_directory(self):
        marker = self.store / "migration.json"
        marker.write_text("{}")
        with self.assertRaisesRegex(ValueError, "Migrated"):
            route.stage(*ARGS)
        marker.unlink()
        self.release.rmdir()
        with self.assertRaises(FileNotFoundError):
            route.stage(*ARGS)
        self.assertFalse(self.journal.exists())

    def test_php_pool_keeps_wordpress_preview_and_uploads(self):
        wordpress = dict(self.spec, wordpressPrefix="wp_")
        private = host.php_pool(DOMAIN, wordpress)
        public = host.php_pool(DOMAIN, dict(wordpress, publicHttps=True))
        self.assertIn("wordpress-preview.php", private)
        self.assertNotIn("wordpress-preview.php", public)
        for text in (private, public):
            self.assertIn(f"upload_tmp_dir] = {self.home}/shared/php-uploads", text)


if __name__ == "__main__":
    unittest.main()
