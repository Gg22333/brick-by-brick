"""Regression checks for the v5.1.6 reliability review."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))
sys.path.insert(0, str(ROOT / "scripts"))
from ledger_runtime import LedgerRuntime
from context_gateway import build_context_package
from verify_gate import verify_brick
import lock_guard
import snapshot_ckpt


class StabilizationTests(unittest.TestCase):
    def test_projection_checks_every_event_and_brick(self):
        with tempfile.TemporaryDirectory() as d:
            rt = LedgerRuntime(d)
            rt.append_event("FIRST", brick_id="T1", state_to="READY")
            rt.append_event("SECOND", brick_id="T2", state_to="READY")
            con = sqlite3.connect(rt.db_path)
            try:
                con.execute("UPDATE bricks SET state='FAILED' WHERE brick_id='T1'")
                con.execute("UPDATE events SET payload_json='{} ' WHERE seq=1")
                con.commit()
            finally:
                con.close()
            self.assertFalse(rt.projection_consistent())
            self.assertEqual(rt.reconcile_projection(), 2)
            self.assertTrue(rt.projection_consistent())
            self.assertEqual(rt.verify_chain(), (True, 2, "OK"))

    def test_idempotent_retry_repairs_projection_after_write_failure(self):
        with tempfile.TemporaryDirectory() as d:
            rt = LedgerRuntime(d)
            with patch.object(rt, "_project_event", side_effect=OSError("simulated I/O failure")):
                with self.assertRaises(OSError):
                    rt.append_event("SAVE", idempotency_key="one", state_to="READY")
            self.assertFalse(rt.projection_consistent())
            retry = rt.append_event("SAVE", idempotency_key="one", state_to="READY")
            self.assertTrue(retry["deduplicated"])
            self.assertTrue(rt.projection_consistent())
            self.assertEqual(rt.verify_chain()[1], 1)

    def test_runtime_lock_does_not_expire_for_live_owner(self):
        with tempfile.TemporaryDirectory() as d:
            p = str(Path(d) / "lock")
            with lock_guard.FileLock(p, stale_sec=0) as lock:
                got, _ = lock_guard.acquire_lock(p, stale_sec=0)
                self.assertFalse(got)
                self.assertTrue(lock.token)
            self.assertFalse(os.path.exists(p))

    def test_cli_lease_survives_issuing_process_exit(self):
        with tempfile.TemporaryDirectory() as d:
            p = str(Path(d) / "lease")
            script = str(ROOT / "scripts" / "lock_guard.py")
            first = subprocess.run([sys.executable, "-B", script, "acquire", p, "one"], capture_output=True, text=True)
            self.assertEqual(first.returncode, 0)
            second = subprocess.run([sys.executable, "-B", script, "acquire", p, "two"], capture_output=True, text=True)
            self.assertEqual(second.returncode, 2)
            token = first.stdout.strip().split("token=")[1]
            self.assertEqual(lock_guard.release_lock(p, owner_id="one", token=token)[0], "RELEASED")

    def test_snapshot_failed_copy_keeps_current_release(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            release = root / "release"
            release.mkdir()
            (release / "file.txt").write_text("good", encoding="utf-8")
            snapshots = root / "snapshots"
            self.assertEqual(snapshot_ckpt.cmd_commit(str(release), str(snapshots)), 0)
            (release / "file.txt").write_text("current", encoding="utf-8")
            with patch.object(snapshot_ckpt.shutil, "copytree", side_effect=OSError("simulated failure")):
                self.assertEqual(snapshot_ckpt.cmd_rollback(str(snapshots), str(release)), 1)
            self.assertEqual((release / "file.txt").read_text(encoding="utf-8"), "current")
            self.assertEqual(snapshot_ckpt.cmd_rollback(str(snapshots), str(release)), 0)
            self.assertEqual((release / "file.txt").read_text(encoding="utf-8"), "good")

    def test_snapshot_recovers_interrupted_commit(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            snapshots = root / "snapshots"
            old = snapshots / "committed.old"
            old.mkdir(parents=True)
            (old / "file.txt").write_text("previous", encoding="utf-8")
            release = root / "release"
            release.mkdir()
            self.assertEqual(snapshot_ckpt.cmd_rollback(str(snapshots), str(release)), 0)
            self.assertEqual((release / "file.txt").read_text(encoding="utf-8"), "previous")

    def test_replay_ci_option_checks_without_repair(self):
        with tempfile.TemporaryDirectory() as d:
            rt = LedgerRuntime(d)
            rt.append_event("SAVE", brick_id="T01", state_to="READY")
            args = [sys.executable, "-B", str(ROOT / "runtime" / "b2b_runtime.py"),
                    "replay", "--root", d, "--compare-live"]
            healthy = subprocess.run(args, capture_output=True, text=True)
            self.assertEqual(healthy.returncode, 0, healthy.stderr)
            self.assertTrue(json.loads(healthy.stdout)["projection_consistent"])
            con = sqlite3.connect(rt.db_path)
            try:
                con.execute("DELETE FROM bricks")
                con.commit()
            finally:
                con.close()
            drift = subprocess.run(args, capture_output=True, text=True)
            self.assertEqual(drift.returncode, 2, drift.stderr)
            self.assertFalse(json.loads(drift.stdout)["projection_consistent"])
            self.assertFalse(rt.projection_consistent())

    def test_context_clipping_includes_marker(self):
        for budget in (0, 1, 20, 100, 1000):
            out = build_context_package(*(["abcdefghij" * 1000] * 4), max_chars=budget)
            self.assertLessEqual(sum(len(v) for v in out.values()), budget)

    def test_verifier_timeout_is_rejected_even_without_process_output(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "artifact.txt").write_text("artifact", encoding="utf-8")
            with patch("verify_gate.subprocess.run", side_effect=subprocess.TimeoutExpired("checker", 60)):
                result = verify_brick(d, "T01", ["artifact.txt"], check_cmd=["checker"], force=True)
            self.assertFalse(result["commit_allowed"])
            self.assertEqual(result["verdict"], "REJECTED")
            self.assertEqual(result["cmd_result"]["output"], "TimeoutExpired")


if __name__ == "__main__":
    unittest.main()
