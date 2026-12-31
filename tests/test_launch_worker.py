"""Run complete worker cycles with no external network, Apache or ACME account."""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "deploy/launch"), *sys.path]):
    import worker


class WorkerTest(unittest.TestCase):
    def replace(self, obj, attr, **args):
        change = patch.object(obj, attr, **args)
        self.addCleanup(change.stop)
        return change.start()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.pending = Path(temp.name) / "pending.json"
        self.config = dict(guest="10.0.0.2", panel="node.example.org", ca="/test/ca",
                           addresses=["1.1.1.1"], key="f" * 64)
        self.job = dict(domain="studio.example.org", aliases=[], token="e" * 48, release="c" * 40,
                        id=str(uuid.uuid4()), lease=str(uuid.uuid4()), addresses=["1.1.1.1"])
        self.resolved = {self.job["domain"]: self.config["addresses"]}
        self.calls = []
        self.phase = "checking"
        self.lose = None
        self.reject = None
        self.replace(worker.edge, "trusted")
        self.replace(worker, "request", side_effect=self.request)
        self.publish = self.replace(worker.edge, "publish", side_effect=self.promote)
        self.verify = self.replace(worker.dns_verify, "verify", return_value=self.resolved)

    def request(self, config, action, **data):
        self.assertIs(config, self.config)
        self.calls.append(action)
        if action == "claim":
            return self.job.copy()
        self.assertEqual((data["id"], data["lease"]), (self.job["id"], self.job["lease"]))
        if self.reject == action:
            raise worker.Rejected
        if action != "status":
            self.phase = {"stage": "staged", "finish": "live"}.get(action, action)
        if self.lose == action:
            self.lose = None
            raise worker.Unavailable
        return self.phase

    def promote(self, config, job, stage, finish, verify):
        self.assertTrue(self.pending.exists())
        self.assertEqual(self.pending.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(config["key"], self.pending.read_text())
        self.assertEqual(job["resolved"], self.resolved)
        verify()
        stage()
        finish()

    def cycle(self):
        worker.process(self.config, self.pending)

    def test_verified_launch_and_no_pending_journal(self):
        self.cycle()
        self.assertEqual(self.calls, ["claim", "issuing", "stage", "finish"])
        self.assertFalse(self.pending.exists())

    def test_public_proxy_addresses_are_independently_pinned(self):
        self.job["addresses"] = ["8.8.8.8"]
        self.cycle()
        self.assertEqual(self.calls, ["claim", "failed"])
        self.verify.assert_not_called()
        self.publish.assert_not_called()

    def test_wait_for_dns_without_any_routing(self):
        self.verify.side_effect = ValueError("Waiting on TXT.")
        self.cycle()
        self.assertEqual(self.calls, ["claim", "waiting_dns"])
        self.assertFalse(self.pending.exists())
        self.publish.assert_not_called()

    def test_changed_dns_or_rejected_preflight_stops_before_stage(self):
        self.verify.side_effect = [self.resolved, {}]
        self.cycle()
        self.assertEqual(self.calls, ["claim", "issuing", "failed"])
        self.calls.clear()
        self.verify.side_effect = None
        self.reject = "issuing"
        self.cycle()
        self.assertEqual(self.calls, ["claim", "issuing", "failed"])

    def test_lost_finish_recovers_without_reissuing_rechecking_or_reverting(self):
        self.lose = "finish"
        with self.assertRaises(worker.edge.FinishUnconfirmed):
            self.cycle()
        self.assertTrue(self.pending.exists())
        self.cycle()
        self.assertEqual(self.calls, ["claim", "issuing", "stage", "finish", "status"])
        self.assertEqual(self.publish.call_count, 1)
        self.assertFalse(self.pending.exists())

    def test_interrupted_publication_resumes_same_claim(self):
        self.publish.side_effect = worker.edge.FinishUnconfirmed
        with self.assertRaises(worker.edge.FinishUnconfirmed):
            self.cycle()
        self.publish.side_effect = self.promote
        self.cycle()
        self.assertEqual(self.calls, ["claim", "issuing", "status", "stage", "finish"])
        self.assertFalse(self.pending.exists())

    def test_failed_rollback_acknowledgement_retries_only_failure(self):
        self.reject = "stage"
        self.lose = "failed"
        with self.assertRaises(worker.Unavailable):
            self.cycle()
        self.assertIn("failure", json.loads(self.pending.read_text()))
        self.phase = "expired"
        self.cycle()
        self.assertEqual(self.calls, ["claim", "issuing", "stage", "failed", "status"])
        self.assertFalse(self.pending.exists())
