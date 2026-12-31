import json
import os
import sys
import tempfile
import unittest
import zipfile

PKG_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PKG_ROOT, "runtime"))
from ledger_runtime import LedgerRuntime
from recovery_engine import recover_project, save_brick_checkpoint


class TestRecovery(unittest.TestCase):
    def test_fail_closed_on_tampered_chain(self):
        with tempfile.TemporaryDirectory() as d:
            rt = LedgerRuntime(d)
            rt.append_event("START", brick_id="T02", state_from="READY", state_to="RUNNING")
            with open(rt.events_path, "r", encoding="utf-8") as f:
                lines = f.read().splitlines()
            rec = json.loads(lines[0])
            rec["state_to"] = "COMMITTED"
            lines[0] = json.dumps(rec)
            with open(rt.events_path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
            res = recover_project(d, apply_rollback=True)
            self.assertFalse(res["chain_ok"])
            self.assertEqual(res["mode"], "FAIL_CLOSED_MANUAL_RECOVERY")
            self.assertFalse(res["rolled_back"])

    def test_staged_rollback_preserves_on_corrupt_ckpt(self):
        with tempfile.TemporaryDirectory() as d:
            rt = LedgerRuntime(d)
            rt.append_event("START", brick_id="T02", state_from="READY", state_to="RUNNING")
            rel_file = os.path.join(d, "release", "keep.txt")
            with open(rel_file, "w", encoding="utf-8") as f:
                f.write("ORIGINAL")
            ckpt_path = os.path.join(d, ".b2b", "checkpoints", "ckpt_latest.zip")
            with zipfile.ZipFile(ckpt_path, "w") as zf:
                zf.writestr("keep.txt", "BAD")
            with open(ckpt_path, "rb") as f:
                buf = bytearray(f.read())
            idx = buf.find(b"BAD")
            if idx != -1:
                buf[idx:idx + 3] = b"XXX"
            with open(ckpt_path, "wb") as f:
                f.write(buf)
            res = recover_project(d, apply_rollback=True)
            self.assertFalse(res["rolled_back"])
            with open(rel_file, "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), "ORIGINAL")

    def test_staged_rollback_rejects_zip_slip_and_preserves_release(self):
        with tempfile.TemporaryDirectory() as d:
            rt = LedgerRuntime(d)
            rt.append_event("START", brick_id="T02", state_from="READY", state_to="RUNNING")
            rel_file = os.path.join(d, "release", "keep.txt")
            with open(rel_file, "w", encoding="utf-8") as f:
                f.write("ORIGINAL")
            ckpt_path = os.path.join(d, ".b2b", "checkpoints", "ckpt_latest.zip")
            with zipfile.ZipFile(ckpt_path, "w") as zf:
                zf.writestr("../escape.txt", "PWNED")
            res = recover_project(d, apply_rollback=True)
            self.assertFalse(res["rolled_back"])
            self.assertIn("Zip Slip", res["rollback_error"] or "")
            with open(rel_file, "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), "ORIGINAL")

    def test_staged_rollback_restores_valid_checkpoint(self):
        with tempfile.TemporaryDirectory() as d:
            rt = LedgerRuntime(d)
            rt.append_event("START", brick_id="T02", state_from="READY", state_to="RUNNING")
            rel_file = os.path.join(d, "release", "keep.txt")
            with open(rel_file, "w", encoding="utf-8") as f:
                f.write("DIRTY")
            ckpt_path = os.path.join(d, ".b2b", "checkpoints", "ckpt_latest.zip")
            with zipfile.ZipFile(ckpt_path, "w") as zf:
                zf.writestr("keep.txt", "CLEAN_COMMITTED")
            res = recover_project(d, apply_rollback=True)
            self.assertEqual(res["mode"], "NORMAL_RECOVERY")
            self.assertTrue(res["rolled_back"])
            with open(rel_file, "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), "CLEAN_COMMITTED")

    def test_fail_closed_on_origin_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            rt = LedgerRuntime(d)
            rt.append_event("START", brick_id="T02", state_from="READY", state_to="RUNNING")
            with open(os.path.join(d, ".b2b", "B2B_ORIGIN.md"), "w", encoding="utf-8") as f:
                f.write("ORIGIN_V1")
            res = recover_project(d, expected_origin_sha256="deadbeef1234", apply_rollback=True)
            self.assertEqual(res["mode"], "FAIL_CLOSED_MANUAL_RECOVERY")
            self.assertFalse(res["rolled_back"])

    def test_time_travel_rollback_to_specific_brick(self):
        with tempfile.TemporaryDirectory() as d:
            rt = LedgerRuntime(d)
            rel_file = os.path.join(d, "release", "app.txt")
            with open(rel_file, "w", encoding="utf-8") as f:
                f.write("VERSION_T01")
            rt.transition("T01", "READY", "RUNNING")
            rt.transition("T01", "RUNNING", "VERIFYING")
            rt.transition("T01", "VERIFYING", "COMMIT_ALLOWED")
            rt.transition("T01", "COMMIT_ALLOWED", "COMMITTED")
            cp1 = save_brick_checkpoint(d, "T01")
            self.assertTrue(cp1["ok"])

            with open(rel_file, "w", encoding="utf-8") as f:
                f.write("VERSION_T02")
            rt.transition("T02", "READY", "RUNNING")
            rt.transition("T02", "RUNNING", "VERIFYING")
            rt.transition("T02", "VERIFYING", "COMMIT_ALLOWED")
            rt.transition("T02", "COMMIT_ALLOWED", "COMMITTED")
            cp2 = save_brick_checkpoint(d, "T02")
            self.assertTrue(cp2["ok"])

            with open(rel_file, "w", encoding="utf-8") as f:
                f.write("VERSION_T03_BROKEN")

            # Time-travel directly back to T01
            res = recover_project(d, apply_rollback=True, target_brick="T01")
            self.assertEqual(res["mode"], "TIME_TRAVEL_RECOVERY")
            self.assertTrue(res["rolled_back"])
            self.assertEqual(res["target_brick"], "T01")
            with open(rel_file, "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), "VERSION_T01")

            ok, _, reason = rt.verify_chain()
            self.assertTrue(ok, reason)

    def test_time_travel_still_fail_closed_on_origin_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            rt = LedgerRuntime(d)
            rel_file = os.path.join(d, "release", "app.txt")
            with open(rel_file, "w", encoding="utf-8") as f:
                f.write("VERSION_T01")
            save_brick_checkpoint(d, "T01")
            with open(rel_file, "w", encoding="utf-8") as f:
                f.write("CURRENT")
            with open(os.path.join(d, ".b2b", "B2B_ORIGIN.md"), "w", encoding="utf-8") as f:
                f.write("REAL_ORIGIN")

            res = recover_project(d, expected_origin_sha256="000000000000", apply_rollback=True, target_brick="T01")
            self.assertEqual(res["mode"], "FAIL_CLOSED_MANUAL_RECOVERY")
            self.assertFalse(res["rolled_back"])
            with open(rel_file, "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), "CURRENT")


if __name__ == "__main__":
    unittest.main()
