#!/usr/bin/env python3
"""Strict unit tests for brick-by-brick v3.4.0 Heavy Plugins, Elastic Context & Base+Delta."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from legacy_fixture import legacy_record

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_RUNTIME_DIR = os.path.join(_REPO_ROOT, "runtime")
for _p in (_REPO_ROOT, _RUNTIME_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from context_gateway import build_elastic_prefix_package  # noqa: E402
from ledger_runtime import LedgerRuntime  # noqa: E402
from plugins.lease_redis import RedisLeaseBackend  # noqa: E402
from plugins.memory_hybrid import (  # noqa: E402
    HybridMemoryBackend,
    hamming_similarity,
    text_to_binary_fingerprint,
    truncate_binary_prefix,
)
from plugins.routing_telemetry import TelemetryRoutingAdvisor  # noqa: E402
from plugins.verifier_cdp import run_cdp_audit  # noqa: E402
from snapshot_backend import BaseDeltaSnapshotBackend, get_snapshot_backend  # noqa: E402


class TestV340PluginsAndCompression(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        os.makedirs(os.path.join(self.root, ".b2b"), exist_ok=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_01_verifier_cdp_graceful_lite_fallback(self) -> None:
        good_html = os.path.join(self.root, "index.html")
        with open(good_html, "w", encoding="utf-8", newline="\n") as f:
            f.write("<!DOCTYPE html><html><body><script>console.log(1);</script></body></html>\n")
        rec_ok = run_cdp_audit(good_html, force_lite_fallback=True)
        self.assertTrue(rec_ok["passed"])
        self.assertTrue(rec_ok["degraded_to_lite"])
        self.assertEqual(rec_ok["name"], "verifier_cdp")

        bad_html = os.path.join(self.root, "broken.html")
        with open(bad_html, "w", encoding="utf-8", newline="\n") as f:
            f.write("<div><script>unclosed</div>\n")
        rec_bad = run_cdp_audit(bad_html, force_lite_fallback=True)
        self.assertFalse(rec_bad["passed"])
        self.assertTrue(len(rec_bad["issues"]) >= 1)

    def test_02_memory_hybrid_1bit_binary_fingerprint_and_mrl_prefix(self) -> None:
        fp1 = text_to_binary_fingerprint("python3 stdlib scheduler zero dependency", bits=256)
        fp2 = text_to_binary_fingerprint("python3 stdlib scheduler zero dependency", bits=256)
        fp3 = text_to_binary_fingerprint("completely unrelated gardening recipe tomatoes", bits=256)
        self.assertEqual(hamming_similarity(fp1, fp2, bits=64), 1.0)
        self.assertLess(hamming_similarity(fp1, fp3, bits=64), 0.75)

        p64 = truncate_binary_prefix(fp1, target_bits=64)
        self.assertLess(p64, 1 << 64)

        # HybridMemoryBackend works with zero external embedder & auto-degrades cleanly
        mem = HybridMemoryBackend(self.root, prefix_bits=64)
        w = mem.write_fact("b2b", "core", "python3 stdlib zero dep", tier="CONFIRMED", source_turn=1)
        self.assertTrue(w["persisted"])
        self.assertIn("binary_fingerprint_hex", w)
        ret = mem.retrieve(["b2b core python3 stdlib"], current_turn=2)
        self.assertEqual(ret["hybrid_mode"], "stdlib_binary_mrl")
        self.assertTrue(ret["degraded_to_lite"])
        self.assertTrue(len(ret["items"]) >= 1)
        self.assertIn("_binary_hamming_sim", ret["items"][0])

    def test_03_lease_redis_auto_fallback_to_local_file(self) -> None:
        # Unreachable Redis URL must transparently degrade to LocalFileLeaseBackend
        lb = RedisLeaseBackend(self.root, redis_url="redis://127.0.0.1:1/0")
        self.assertTrue(lb.degraded_to_lite)
        granted, meta = lb.acquire("brick:T01", "worker_a", ttl_sec=60)
        self.assertTrue(granted)
        self.assertIsNotNone(meta)
        self.assertEqual(meta["backend"], "local_file_fallback")
        status, _detail = lb.release("brick:T01", owner_id="worker_a", token=meta.get("token"))
        self.assertEqual(status, "RELEASED")

    def test_04_routing_telemetry_and_hysteresis_dwell_time(self) -> None:
        rt = LedgerRuntime(self.root)
        # Seed 50% historical failure rate to trigger telemetry escalation
        legacy_record(rt, "STATE_TRANSITION", brick_id="T01", state_from="RUNNING", state_to="FAILED")
        legacy_record(rt, "STATE_TRANSITION", brick_id="T02", state_from="RUNNING", state_to="COMMITTED")

        adv = TelemetryRoutingAdvisor(self.root, min_dwell_steps=2, failure_escalate_rate=0.35)
        r1 = adv.recommend_tier({"id": "M1", "title": "Complex core", "access": "rw", "risk": "high"})
        self.assertEqual(r1["tier"], "reasoning")
        # Immediate next simple doc brick should be held by Hysteresis (dwell 1 -> 2) instead of chattering down
        r2 = adv.recommend_tier({"id": "D1", "title": "Simple doc", "access": "ro", "owned_paths": ["docs/**"]})
        self.assertTrue(r2["hysteresis_held"])
        self.assertEqual(r2["tier"], "reasoning")
        # After min_dwell_steps reached, de-escalation is permitted
        r3 = adv.recommend_tier({"id": "D2", "title": "Simple doc 2", "access": "ro", "owned_paths": ["docs/**"]})
        self.assertFalse(r3["hysteresis_held"])
        self.assertNotEqual(r3["tier"], "reasoning")

    def test_05_elastic_prefix_context_sink_and_raw_bypass(self) -> None:
        sink = "IMMUTABLE_ANCHOR: Zero-Dep Python 3 stdlib"
        heavy = [{"id": "ERR1", "text": "TypeError in verify_gate line 135: expected int"}]
        active = [{"id": f"A{i}", "text": ("active_payload " * 20)} for i in range(6)]
        older = [{"id": f"O{i}", "text": ("old_log_line " * 40)} for i in range(5)]

        small = build_elastic_prefix_package(sink, active, heavy, older, max_chars=700, sliding_window=2)
        self.assertTrue(small["sink_preserved"])
        self.assertLessEqual(small["total_chars"], 700)
        self.assertGreater(small["compressed_count"], 0)
        self.assertIn(sink, small["nested_prefix_text"])

        raw = build_elastic_prefix_package(sink, active, heavy, older, max_chars=700, raw_context=True)
        self.assertEqual(raw["mode"], "raw_bypass")
        self.assertEqual(raw["compressed_count"], 0)
        self.assertGreater(raw["total_chars"], 700)

    def test_06_base_delta_snapshot_compression_and_exact_restore(self) -> None:
        os.makedirs(os.path.join(self.root, "src"), exist_ok=True)
        f1 = os.path.join(self.root, "src", "big_unchanged.txt")
        f2 = os.path.join(self.root, "src", "evolving.txt")
        with open(f1, "w", encoding="utf-8", newline="\n") as f:
            f.write("UNCHANGED_BLOCK\n" * 500)
        with open(f2, "w", encoding="utf-8", newline="\n") as f:
            f.write("version_1\n")

        sb = get_snapshot_backend(self.root, mode="base_delta")
        self.assertIsInstance(sb, BaseDeltaSnapshotBackend)

        base = sb.create_snapshot("T01")
        self.assertTrue(base["is_base"])
        self.assertGreater(base["new_bytes_written"], 5000)

        # Modify only tiny f2 -> delta snapshot writes ONLY f2 bytes (not f1!)
        with open(f2, "w", encoding="utf-8", newline="\n") as f:
            f.write("version_2\n")
        delta = sb.create_snapshot("T02")
        self.assertFalse(delta["is_base"])
        self.assertEqual(delta["delta_changed_count"], 1)
        self.assertLess(delta["new_bytes_written"], 100)

        # Corrupt f2 to version_3, then restore delta (version_2) and base (version_1)
        with open(f2, "w", encoding="utf-8", newline="\n") as f:
            f.write("version_3_broken\n")
        sb.restore_snapshot(delta["snapshot_id"])
        with open(f2, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "version_2\n")

        sb.restore_snapshot(base["snapshot_id"])
        with open(f2, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "version_1\n")


if __name__ == "__main__":
    unittest.main()
