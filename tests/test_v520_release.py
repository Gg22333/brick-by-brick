"""5.2 ledger, restore and cross-process restart checks."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))
from ledger_runtime import LedgerRuntime
import snapshot_backend as snapshots
from recovery_engine import recover_project, save_brick_checkpoint


class Release52Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rt = LedgerRuntime(tmp.name)

    def test_single_pass_without_full_read(self):
        self.rt.transition("A", "READY", "RUNNING")
        with patch.object(self.rt, "read_events", side_effect=AssertionError("unexpected full allocation")):
            self.rt.transition("A", "RUNNING", "VERIFYING", idempotency_key="A2")
        self.assertEqual(self.rt.verify_chain(), (True, 2, "OK"))

    def test_valid_final_record_without_newline(self):
        self.rt.append_event("one")
        log = Path(self.rt.events_path)
        log.write_bytes(log.read_bytes().rstrip())
        self.rt.append_event("two")
        self.assertEqual(self.rt.verify_chain(), (True, 2, "OK"))
        self.assertTrue(self.rt.projection_consistent())

    def test_torn_record_stops_writes(self):
        self.rt.append_event("one")
        log = Path(self.rt.events_path)
        prior = log.read_bytes() + b'{"seq":2,'
        log.write_bytes(prior)
        with self.assertRaises(RuntimeError):
            self.rt.append_event("three")
        self.assertEqual(prior, log.read_bytes())

    def test_different_next_write_repairs_missing_projection(self):
        with patch.object(self.rt, "_project_event", side_effect=OSError("missing projection")):
            with self.assertRaises(OSError):
                self.rt.transition("A", "READY", "RUNNING")
        self.rt.transition("A", "RUNNING", "VERIFYING")
        self.assertTrue(self.rt.projection_consistent())

    def test_stale_read_is_not_a_match(self):
        rec = self.rt.append_event("one")
        self.rt.append_event("two")
        self.assertFalse(self.rt.inspect_projection((1, rec["event_hash"]))[0])
        self.assertTrue(self.rt.inspect_projection()[0])

    def check_batch(self, backend):
        a, b = self.root/"a", self.root/"b"
        a.write_text("old a")
        b.write_text("old b")
        obj = backend(str(self.root))
        meta = obj.create_snapshot("batch")
        a.write_text("current a")
        b.write_text("current b")
        replace = snapshots.win_safe_replace
        def fail_second(src, dst):
            if Path(dst).resolve() == b.resolve() and Path(src).name.startswith("new-"):
                raise OSError("simulated second write failure")
            return replace(src, dst)
        with patch.object(snapshots, "win_safe_replace", side_effect=fail_second):
            with self.assertRaises(OSError):
                obj.restore_snapshot(meta["snapshot_id"])
        self.assertEqual([a.read_text(), b.read_text()], ["current a", "current b"])
        self.assertFalse((self.root/".b2b/snapshot.pending").exists())
        obj.restore_snapshot(meta["snapshot_id"])
        self.assertEqual([a.read_text(), b.read_text()], ["old a", "old b"])

    def test_zip_partial_failure(self):
        self.check_batch(snapshots.ZipSnapshotBackend)

    def test_delta_partial_failure(self):
        self.check_batch(snapshots.BaseDeltaSnapshotBackend)

    def test_real_exit_during_directory_swap(self):
        doc = self.root / "release" / "result"
        doc.write_text("committed")
        save_brick_checkpoint(self.root, "A")
        doc.write_text("current")
        code = """import sys,os
sys.path.insert(0,sys.argv[1])
import recovery_engine as rec
original=os.replace
def interrupt(src,dst):
    original(src,dst)
    if os.path.basename(dst)=='rollback.previous':
        os._exit(41)
os.replace=interrupt
rec.recover_project(sys.argv[2],apply_rollback=True,target_brick='A')
"""
        p = subprocess.run([sys.executable, "-B", "-c", code, str(ROOT/"runtime"), str(self.root)],timeout=30)
        self.assertEqual(p.returncode, 41)
        self.assertFalse(doc.exists())
        self.assertTrue(recover_project(self.root, apply_rollback=True)["restored_previous_release"])
        self.assertEqual(doc.read_text(), "current")
        self.assertTrue(recover_project(self.root, apply_rollback=True, target_brick="A")["rolled_back"])
        self.assertEqual(doc.read_text(), "committed")
