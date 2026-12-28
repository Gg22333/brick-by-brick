import hashlib
import json
import os
import sys
import tempfile
import unittest

PKG_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PKG_ROOT, "runtime"))
from ledger_runtime import GENESIS_HASH, LedgerRuntime


class TestRuntime(unittest.TestCase):
    def test_chain_and_projection(self):
        with tempfile.TemporaryDirectory() as d:
            rt = LedgerRuntime(d)
            rt.transition("T01", "PROJECT_CREATED", "PLANNING")
            rt.transition("T01", "PLANNING", "ORIGIN_FROZEN")
            rt.transition("T01", "ORIGIN_FROZEN", "READY")
            ok, n, reason = rt.verify_chain()
            self.assertTrue(ok)
            self.assertEqual(n, 3)
            self.assertEqual(reason, "OK")
            self.assertTrue(rt.projection_consistent())
            self.assertEqual(rt.reconcile_projection(), -1)
            self.assertEqual(rt.rebuild_projection(), 3)
            self.assertTrue(rt.projection_consistent())

    def test_idempotency_key_dedup_and_conflict(self):
        with tempfile.TemporaryDirectory() as d:
            rt = LedgerRuntime(d)
            r1 = rt.transition("T01", "READY", "RUNNING", payload={"step": 1}, idempotency_key="T01:start:1")
            self.assertFalse(r1.get("deduplicated", False))
            self.assertEqual(r1["seq"], 1)

            # Same idempotency_key + identical payload -> deduplicated without appending
            r2 = rt.transition("T01", "READY", "RUNNING", payload={"step": 1}, idempotency_key="T01:start:1")
            self.assertTrue(r2["deduplicated"])
            self.assertEqual(r2["seq"], 1)
            self.assertEqual(r2["event_hash"], r1["event_hash"])

            ok, n, reason = rt.verify_chain()
            self.assertTrue(ok, reason)
            self.assertEqual(n, 1)

            # Same idempotency_key + different payload -> conflict error
            with self.assertRaises(ValueError):
                rt.transition("T01", "READY", "RUNNING", payload={"step": 2}, idempotency_key="T01:start:1")

    def test_human_gate_interrupt_before_and_approve(self):
        with tempfile.TemporaryDirectory() as d:
            rt = LedgerRuntime(d)
            rt.transition("T01", "READY", "RUNNING")
            rt.transition("T01", "RUNNING", "VERIFYING")
            rt.transition("T01", "VERIFYING", "COMMIT_ALLOWED")

            policy = {"interrupt_before": ["COMMITTED"]}
            paused = rt.transition("T01", "COMMIT_ALLOWED", "COMMITTED", gate_policy=policy, approved=False)
            self.assertTrue(paused["gate_paused"])
            self.assertTrue(paused["approval_required"])
            self.assertEqual(paused["event_type"], "HUMAN_GATE_PAUSED")
            self.assertEqual(paused["target_state"], "COMMITTED")

            # After explicit human approval, transition succeeds
            done = rt.transition("T01", "COMMIT_ALLOWED", "COMMITTED", gate_policy=policy, approved=True)
            self.assertFalse(done.get("gate_paused", False))
            self.assertEqual(done["state_to"], "COMMITTED")
            ok, n, reason = rt.verify_chain()
            self.assertTrue(ok, reason)
            self.assertEqual(n, 5)
            self.assertTrue(rt.projection_consistent())

    def test_backward_compatible_v20x_ledger_without_idempotency_key(self):
        with tempfile.TemporaryDirectory() as d:
            rt = LedgerRuntime(d)
            # Simulate a legacy v2.0.5 event line lacking the idempotency_key field
            legacy = {
                "seq": 1,
                "ts": 1700000000.0,
                "event_type": "STATE_TRANSITION",
                "brick_id": "T01",
                "state_from": "READY",
                "state_to": "RUNNING",
                "prev_hash": GENESIS_HASH,
                "payload": {},
            }
            canonical = json.dumps(legacy, sort_keys=True, ensure_ascii=False)
            legacy["event_hash"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            with open(rt.events_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(legacy) + "\n")

            rt2 = LedgerRuntime(d, auto_reconcile=True)
            rt2.transition("T01", "RUNNING", "VERIFYING", idempotency_key="T01:verify:1")
            ok, n, reason = rt2.verify_chain()
            self.assertTrue(ok, reason)
            self.assertEqual(n, 2)
            self.assertTrue(rt2.projection_consistent())


if __name__ == "__main__":
    unittest.main()
