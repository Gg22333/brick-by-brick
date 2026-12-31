"""Local concurrency and restart acceptance tests."""
from concurrent.futures import ThreadPoolExecutor
import os
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "runtime"), str(ROOT / "scripts")]
from ledger_runtime import LedgerRuntime
import lock_guard
from recovery_engine import save_brick_checkpoint, recover_project
from scheduler import claim_brick


class LocalRecoveryTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.rt = LedgerRuntime(self.root)
        self.file = self.root / "release" / "doc"
        self.file.write_text("original")
        self.backup = self.root / ".b2b" / "rollback.previous"

    def test_concurrent_overlapping_claims(self):
        plan = {"bricks": [{"id": k, "deps": [], "owned_paths": ["data/a"]} for k in "AB"]}
        barrier = threading.Barrier(8)
        def worker(i):
            barrier.wait(timeout=20)
            return claim_brick(self.root, "AB"[i % 2], str(i), plan=plan)
        with ThreadPoolExecutor(8) as pool:
            result = list(pool.map(worker, range(8)))
        winners = [r["worker_id"] for r in result if r["granted"]]
        self.assertEqual(len(winners), 1)
        self.assertTrue(all(r["granted"] or r["held_by"] == winners[0] for r in result))
        self.assertEqual(self.rt.verify_chain()[1], 1)

    def test_claim_after_completion_rejected(self):
        for a, b in (("READY","RUNNING"), ("RUNNING","VERIFYING"),
                     ("VERIFYING","COMMIT_ALLOWED"), ("COMMIT_ALLOWED","COMMITTED")):
            self.rt.transition("A", a, b)
        result = claim_brick(self.root, "A", "worker", plan={"bricks":[{"id":"A", "deps":[]}]})
        self.assertFalse(result["granted"])
        self.assertEqual(self.rt.verify_chain()[1], 4)

    def test_caller_cannot_shorten_existing_lease(self):
        path = str(self.root / "test.lock")
        granted, info = lock_guard.acquire_lock(path, "holder", 30, process_bound=False)
        self.assertTrue(granted)
        self.assertFalse(lock_guard.acquire_lock(path, "other", 0, process_bound=False)[0])
        self.assertEqual(lock_guard.release_lock(path)[0], "TOKEN_MISMATCH")
        self.assertEqual(lock_guard.release_lock(path, "holder", info["token"])[0], "RELEASED")

    def test_stale_holder_cannot_release_new_lease(self):
        path = str(self.root / "test.lock")
        _, old = lock_guard.acquire_lock(path, "holder", 0, process_bound=False)
        acquired, new = lock_guard.acquire_lock(path, "holder", 30, process_bound=False)
        self.assertTrue(acquired)
        self.assertEqual(lock_guard.release_lock(path, "holder", old["token"])[0], "TOKEN_MISMATCH")
        self.assertEqual(lock_guard.release_lock(path, "holder", new["token"])[0], "RELEASED")

    def test_interrupted_swap_restores_before_new_work(self):
        os.replace(self.file.parent, self.backup)
        LedgerRuntime(self.root)
        self.assertFalse(self.file.parent.exists())
        self.assertFalse(recover_project(self.root)["rolled_back"])
        self.assertTrue(recover_project(self.root, apply_rollback=True)["restored_previous_release"])
        self.assertEqual(self.file.read_text(), "original")

    def test_ambiguous_backup_is_preserved(self):
        self.backup.mkdir()
        (self.backup / "doc").write_text("previous")
        res = recover_project(self.root, apply_rollback=True)
        self.assertEqual(res["mode"], "FAIL_CLOSED_MANUAL_RECOVERY")
        self.assertEqual(self.file.read_text(), "original")
        self.assertEqual((self.backup / "doc").read_text(), "previous")

    def test_unexpected_valid_archive_preserves_release(self):
        snap = save_brick_checkpoint(self.root, "A")
        with zipfile.ZipFile(snap["checkpoint_path"], "w") as out:
            out.writestr("doc", "different")
        res = recover_project(self.root, apply_rollback=True, target_brick="A")
        self.assertFalse(res["rolled_back"])
        self.assertIn("digest", res["rollback_error"])
        self.assertEqual(self.file.read_text(), "original")

    def test_swap_failure_restores_previous(self):
        save_brick_checkpoint(self.root, "A")
        self.file.write_text("current")
        replace = os.replace
        def crash(src, dst):
            if Path(src).name.startswith(".rb_stage_"):
                raise OSError("simulated swap failure")
            return replace(src, dst)
        with patch("recovery_engine.os.replace", side_effect=crash):
            res = recover_project(self.root, apply_rollback=True, target_brick="A")
        self.assertFalse(res["rolled_back"])
        self.assertEqual(self.file.read_text(), "current")
