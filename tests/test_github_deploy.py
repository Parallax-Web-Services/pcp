"""Local Git and disposable host fixtures. No network, credentials or privileged user needed."""

import base64
import fcntl
import io
import json
import os
from pathlib import Path
import pwd
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
import approved_actions
import cli
import deployments
import github_deploy as github
import releases
import schedules
import siteconfig as host


DOMAIN = "site.example"
REPOSITORY = "Test-A/web.site"
BRANCH = "release/v1.0"
TOKEN = "github_pat_example"


class GithubDeployTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        homes = root / "homes"
        registry = root / "registry"
        self.home = homes / DOMAIN
        self.site = registry / DOMAIN
        (self.home / "releases").mkdir(parents=True)
        self.site.mkdir(parents=True)
        (self.site / "ready").touch()
        (self.site / "spec.json").write_text(json.dumps({
            "domain": DOMAIN, "webroot": "public", "user": pwd.getpwuid(os.geteuid()).pw_name,
        }))
        self.credential = self.site / "github-credential.json"
        self.repo = root / "upstream"
        self.repo.mkdir()
        self.git("init", "--quiet", "--template=", "--initial-branch=" + BRANCH)
        (self.repo / "public").mkdir()
        self.sha = self.commit("first")
        self.calls = []
        for module in (host, releases, schedules):
            self.mock(module, "HOMES", homes)
            self.mock(module, "REGISTRY", registry)
        self.mock(host, "ROOT", root)
        self.mock(github, "_worker", return_value={})
        self.trust = self.mock(approved_actions, "trusted")
        self.mock(releases, "run")
        self.mock(releases, "grant_web")
        self.mock(releases, "sync_origin")
        self.mock(releases, "publish", side_effect=host.active_release)
        self.mock(os, "chown")
        self.popen = subprocess.Popen
        self.mock(subprocess, "Popen", side_effect=self.local_git)

    def mock(self, obj, name, *args, **kwargs):
        change = patch.object(obj, name, *args, **kwargs)
        self.addCleanup(change.stop)
        return change.start()

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Example", "-c", "user.email=test@example.org", *args],
            cwd=self.repo, env={"PATH": "/usr/bin:/bin", "GIT_CONFIG_GLOBAL": "/dev/null",
                                "GIT_CONFIG_NOSYSTEM": "1"},
        ).decode().strip()

    def commit(self, content):
        (self.repo / "public/index.html").write_text(content)
        self.git("add", ".")
        self.git("commit", "--quiet", "-m", "fixture")
        return self.git("rev-parse", "HEAD")

    def local_git(self, cmd, **kwargs):
        # The production command must have a hardcoded HTTPS destination. Only
        # this fixture replaces it with an isolated local Git transport.
        if cmd[0] == "/usr/bin/prlimit":
            env = kwargs["env"]
            self.calls.append((cmd, env))
            self.assertEqual(env["GIT_ALLOW_PROTOCOL"], "https")
            self.assertEqual(env["GIT_CONFIG_GLOBAL"], "/dev/null")
            self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
            self.assertNotIn("GIT_SSH_COMMAND", env)
            self.assertIn("http.followRedirects=false", cmd)
            self.assertIn("core.hooksPath=/dev/null", cmd)
            self.assertIs(kwargs["stderr"], subprocess.DEVNULL)
            if "ls-remote" in cmd or "fetch" in cmd:
                self.assertTrue(cmd[-2].startswith("https://github.com/"))
                self.assertTrue(cmd[-1].startswith("refs/heads/"))
                cmd = [*cmd[:-2], self.repo.as_uri(), cmd[-1]]
                kwargs["env"] = {**env, "GIT_ALLOW_PROTOCOL": "file"}
        return self.popen(cmd, **kwargs)

    def deploy(self, previous="empty", **kwargs):
        return github.deploy(DOMAIN, REPOSITORY, BRANCH, self.sha, previous, **kwargs)

    def test_rpc_rejects_missing_or_injected_fields_and_runs_only_the_two_operations(self):
        def rpc(payload):
            return cli.rpc(io.BytesIO(json.dumps(payload).encode() + b"\n"))

        head = dict(action="github-head", domain=DOMAIN, repository=REPOSITORY, branch=BRANCH)
        deploy = dict(head, action="github-deploy", previous="empty", health_path=None, release=self.sha)
        for packet in (head, deploy):
            for field in packet:
                with self.subTest(missing=field), self.assertRaises(ValueError):
                    rpc({k: v for k, v in packet.items() if k != field})
            for field in ("token", "url", "key", "command", "target", "credentials"):
                with self.subTest(added=field), self.assertRaises(ValueError):
                    rpc({**packet, field: "forbidden"})
        for changed in ({"action": "github"}, {"domain": "../site.example"}, {"branch": 1},
                        {"repository": ["repo"]}, {"branch": "x" * 4096}, {"health_path": ""}):
            with self.assertRaises(ValueError):
                rpc({**deploy, **changed})
        self.assertFalse(self.calls)
        with patch.object(cli, "operations_lock", side_effect=AssertionError("lock acquired before Git fetch")):
            self.assertEqual(rpc(head), {"head": self.sha})
            self.assertIsNone(rpc(deploy))
        self.assertEqual(host.active_release(DOMAIN), self.sha)

    def test_branch_preview_immutable_install_and_health_rollback(self):
        with patch.dict(os.environ, {"GIT_SSH_COMMAND": "false"}):
            self.assertEqual(github.head(DOMAIN, REPOSITORY, BRANCH), self.sha)
            self.assertIsNone(self.deploy())
        self.assertTrue(all("GIT_CONFIG_VALUE_0" not in env for _, env in self.calls))
        self.assertEqual(host.active_release(DOMAIN), self.sha)
        self.assertEqual((self.home / "current/public/index.html").read_text(), "first")
        self.assertFalse((self.home / "current/.git").exists())
        self.assertEqual(deployments.state(DOMAIN)["events"][0]["source"], "github")
        self.assertTrue(any("--depth=1" in cmd and "--no-recurse-submodules" in cmd for cmd, _ in self.calls))
        previous = self.sha
        self.sha = self.commit("broken")
        deployments.save(DOMAIN, {**deployments.state(DOMAIN), "path": "/health"})
        checks = [{"ok": False, "http": 500, "message": "Failed"}, {"ok": True, "http": 200}]
        with patch.object(deployments, "probe", side_effect=checks), self.assertRaises(ValueError):
            self.deploy(previous)
        self.assertEqual(host.active_release(DOMAIN), previous)
        self.assertEqual(deployments.state(DOMAIN)["events"][0]["status"], "rolled_back")
        self.assertEqual((self.home / "current/public/index.html").read_text(), "first")
        good = {"ok": True, "http": 200, "message": "Ready"}
        with patch.object(deployments, "probe", return_value=good), patch.object(releases, "install_release") as install:
            self.deploy(previous, health_path="/health")
            install.assert_not_called()
        self.assertEqual(host.active_release(DOMAIN), self.sha)
        self.assertEqual((self.home / "current/public/index.html").read_text(), "broken")

    def test_existing_directory_requires_matching_private_record(self):
        target = self.home / "releases" / self.sha
        target.mkdir()
        with self.assertRaisesRegex(ValueError, "no verified GitHub record"):
            self.deploy()
        target.rmdir()
        self.deploy()
        record = self.site / "github-releases" / (self.sha + ".json")
        data = json.loads(record.read_text())
        self.assertEqual(data["sha"], self.sha)
        self.assertEqual(data["repository"], REPOSITORY)
        self.assertEqual(record.stat().st_mode & 0o777, 0o600)
        self.deploy(self.sha)
        for field, value in [("archive_sha256", "0" * 64), ("repository", "other/test")]:
            record.write_text(json.dumps({**data, field: value}))
            with self.assertRaisesRegex(ValueError, "does not match"):
                self.deploy(self.sha)

    def test_automatic_requires_unchanged_health_path_and_credential(self):
        deployments.save(DOMAIN, {**deployments.state(DOMAIN), "path": "/new"})
        for path in ["", "/old", "https://example.org", 1]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.deploy(health_path=path)
        with patch.object(github, "_credential", side_effect=[{}, {"changed": "yes"}]):
            with self.assertRaisesRegex(ValueError, "configuration changed"):
                self.deploy(health_path="/new")
        self.assertEqual(list((self.home / "releases").iterdir()), [])

    def test_scoped_private_credential_never_on_command_line_or_in_local_git(self):
        self.credential.write_text(json.dumps({"repository": REPOSITORY, "token": TOKEN}))
        self.credential.chmod(0o600)
        github.head(DOMAIN, "Test-A/other", BRANCH)
        self.assertNotIn("GIT_CONFIG_VALUE_0", self.calls[-1][1])
        self.calls.clear()
        github.head(DOMAIN, REPOSITORY, BRANCH)
        self.deploy()
        self.trust.assert_any_call(self.credential)
        encoded = base64.b64encode(("x-access-token:" + TOKEN).encode()).decode()
        for cmd, env in self.calls:
            self.assertNotIn(TOKEN, " ".join(cmd))
            self.assertNotIn(encoded, " ".join(cmd))
            if "ls-remote" in cmd or "fetch" in cmd:
                self.assertEqual(env["GIT_CONFIG_KEY_0"], f"http.https://github.com/{REPOSITORY}.git.extraHeader")
                self.assertEqual(env["GIT_CONFIG_VALUE_0"], "Authorization: Basic " + encoded)
            else:
                self.assertNotIn("GIT_CONFIG_VALUE_0", env)

    def test_bad_credentials_or_unprepared_site_refused_before_git(self):
        good = {"repository": REPOSITORY, "token": TOKEN}
        for mode, data in [(0o644, good), (0o600, {**good, "extra": True}), (0o600, {**good, "token": "bad\n"})]:
            self.credential.write_text(json.dumps(data))
            self.credential.chmod(mode)
            with self.assertRaises(ValueError) as error:
                self.deploy()
            self.assertNotIn(TOKEN, str(error.exception))
        self.credential.write_text("{" + TOKEN)
        with self.assertRaises(ValueError) as error:
            self.deploy()
        self.assertNotIn(TOKEN, str(error.exception))
        self.credential.unlink()
        (self.site / "ready").unlink()
        with self.assertRaises(ValueError):
            github.head(DOMAIN, REPOSITORY, BRANCH)
        self.assertFalse(self.calls)

    def test_strict_inputs_before_git(self):
        for repo in ["https://github.com/o/r", "a/b.git", "o/..", "-u/name", "user@x/repo", "a/b/c", {}]:
            with self.subTest(repo=repo), self.assertRaises(ValueError):
                github.head(DOMAIN, repo, BRANCH)
        for branch in ["--upload-pack", ".abc", "a/.abc", "x.lock/y", "a..b", "f:", "a/", "a//b", "a b", []]:
            with self.subTest(branch=branch), self.assertRaises(ValueError):
                github.head(DOMAIN, REPOSITORY, branch)
        for sha, prev in [("a" * 64, "empty"), ("HEAD", "empty"), (self.sha, "foo")]:
            with self.assertRaises(ValueError):
                github.deploy(DOMAIN, REPOSITORY, BRANCH, sha, prev)
        self.assertFalse(self.calls)

    def test_changed_branch_and_concurrent_switch_never_install(self):
        self.commit("moved")
        with self.assertRaisesRegex(ValueError, "branch changed"):
            self.deploy()
        self.sha = self.commit("new")
        with patch.object(host, "active_release", side_effect=[None, "a" * 64]), self.assertRaisesRegex(ValueError, "active release changed"):
            self.deploy()
        self.assertEqual(list((self.home / "releases").iterdir()), [])

    def test_repository_content_and_size_limits(self):
        with patch.object(github, "MAX_MEMBERS", 1), self.assertRaisesRegex(ValueError, "count"):
            self.deploy()
        with patch.object(github, "MAX_BYTES", 8192), self.assertRaises(ValueError):
            self.deploy()
        self.sha = self.commit("version https://git-lfs.github.com/spec/v1\n")
        with self.assertRaisesRegex(ValueError, "LFS"):
            self.deploy()
        (self.repo / "public/link").symlink_to("../index.html")
        self.sha = self.commit("link")
        with self.assertRaisesRegex(ValueError, "links"):
            self.deploy()
        self.assertIsNone(host.active_release(DOMAIN))

    def test_timeout_and_lock_contention_leave_site_unchanged(self):
        with patch.object(github, "MAX_SECONDS", 0), self.assertRaisesRegex(ValueError, "timed out"):
            self.deploy()
        with (host.ROOT / "operations.lock").open("a") as lock, patch.object(github, "LOCK_SECONDS", 0.02):
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaisesRegex(ValueError, "timed out"):
                self.deploy()
        self.assertIsNone(host.active_release(DOMAIN))
