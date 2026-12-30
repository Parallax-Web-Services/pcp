import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))
import transfer_worker as worker


class TransferWorkerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.spool = self.root / "spool"
        self.work = self.root / "jobs"
        self.work.mkdir()
        for sub in ("incoming", "status"):
            (self.spool / sub).mkdir(parents=True)
        self.job = "a" * 64
        self.ready = self.spool / "incoming" / (self.job + ".ready")
        self.ready.touch()
        self.ready.with_suffix(".meta").write_text(json.dumps({"mode": "backup", "destination": "test.example.test"}))
        self.status = self.spool / "status" / (self.job + ".json")
        for attr, value in (("SPOOL", self.spool), ("WORK", self.work)):
            patcher = patch.object(worker, attr, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def process(self):
        worker.process(self.ready, os.getuid(), os.getgid())

    def test_duplicate_delivery_cannot_run_a_completed_job_twice(self):
        with patch.object(worker, "execute", return_value={"domain": "test.example.test"}) as execute:
            self.process()
            self.ready.touch()
            self.process()
            self.assertEqual(execute.call_count, 1)
        self.assertEqual(json.loads(self.status.read_text())["phase"], "succeeded")

    def test_retry_restores_only_the_retained_job_capture(self):
        def fail_after_capture(spec, work, metadata, uid, report):
            (work / "package").mkdir()
            (work / "credential").write_bytes(b"fixture")
            raise ValueError("Preview verification failed")
        with patch.object(worker, "execute", side_effect=fail_after_capture), self.assertLogs(level="ERROR"):
            self.process()
        state = json.loads(self.status.read_text())
        self.assertEqual(state["phase"], "failed")
        self.assertTrue(state["retryable"])
        self.assertFalse((self.work / self.job / "credential").exists())
        self.assertTrue((self.work / self.job / "package").is_dir())
        self.ready.with_suffix(".retry").touch()
        with patch.object(worker, "execute", return_value={"domain": "test.example.test"}):
            worker.process(self.ready.with_suffix(".retry"), os.getuid(), os.getgid())
        self.assertEqual(json.loads(self.status.read_text())["phase"], "succeeded")
        self.assertFalse((self.work / self.job).exists())

    def test_upload_is_never_read_via_a_symlink(self):
        private = self.root / "private"
        private.write_bytes(b"data")
        link = self.ready.with_suffix(".upload")
        link.symlink_to(private)
        with self.assertRaises(OSError):
            worker.claim_file(link, self.work / "backup", os.getuid(), 1024, 4)
        self.assertFalse((self.work / "backup").exists())
