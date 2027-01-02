#!/usr/bin/env python3
"""Tests for brick-by-brick v5.0.0: Cognitive Horizon & Orthogonal Consolidation."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from legacy_fixture import legacy_record

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME_DIR = os.path.join(REPO_ROOT, "runtime")
for _p in (REPO_ROOT, RUNTIME_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from benchmarks.run_suite import run_all_benchmarks  # noqa: E402
from causal_bisect import (  # noqa: E402
    bisect_causal_root,
    counterfactual_replay,
    promote_causal_antibody,
)
from hypothesis_evoi import HypothesisLedger  # noqa: E402
from ledger_runtime import LedgerRuntime  # noqa: E402
from macro_compiler import compile_macro_brick, instantiate_macro  # noqa: E402
from meta_harness import approve_tuned_profile, distill_tuned_profile  # noqa: E402
from orthogonal_core import (  # noqa: E402
    ContextPipeline,
    DeterministicGate,
    HomeostasisController,
)


class TestV500CognitiveHorizonAndOrthogonalCore(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tempfile.mkdtemp(prefix="b2b_v500_")

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def test_01_hypothesis_ledger_evoi_gating_and_probe_update(self) -> None:
        hl = HypothesisLedger(self.root)
        # High uncertainty + high impact -> EVOI > interruption_cost -> ASK_USER_CLARIFY
        h_high = hl.register_hypothesis(
            "Production database uses PostgreSQL 16 instead of MySQL",
            confidence=0.3,
            impact_cost=20.0,
            falsification_probe="Inspect docker-compose.yml",
            rollback_boundary="ckpt:B1",
        )
        gate_high = hl.evaluate_evoi_gate(h_high["hypothesis_id"], interruption_cost=3.0)
        self.assertEqual(gate_high["decision"], "ASK_USER_CLARIFY")
        self.assertGreater(gate_high["evoi"], 3.0)

        # High confidence + low impact -> EVOI <= interruption_cost -> PROCEED_WITH_DEFAULT
        h_low = hl.register_hypothesis(
            "Use LF line endings for markdown files",
            confidence=0.95,
            impact_cost=2.0,
            rollback_boundary="ckpt:B2",
        )
        gate_low = hl.evaluate_evoi_gate(h_low["hypothesis_id"], interruption_cost=2.0)
        self.assertEqual(gate_low["decision"], "PROCEED_WITH_DEFAULT")
        self.assertEqual(gate_low["rollback_boundary"], "ckpt:B2")

        # Falsification probe updates status & confidence
        updated = hl.record_probe_result(h_high["hypothesis_id"], falsified=True, evidence="Found mysql:8 in compose")
        self.assertEqual(updated["status"], "FALSIFIED")
        self.assertEqual(updated["confidence"], 0.0)

    def test_02_causal_bisect_counterfactual_replay_and_gated_antibody_promotion(self) -> None:
        events = [
            {"seq": i + 1, "brick_id": f"B{i + 1}", "event_type": "BRICK_COMMITTED", "payload": {"bad": (i == 9)}}
            for i in range(16)
        ]

        def is_healthy(prefix: list[dict]) -> bool:
            return not any(ev.get("payload", {}).get("bad") for ev in prefix)

        res = bisect_causal_root(events, is_healthy)
        self.assertTrue(res["found"])
        self.assertEqual(res["suspect_index"], 9)
        self.assertEqual(res["suspect_seq"], 10)
        # O(log2(16)) + 1 evaluations <= 7 (far fewer than linear 16)
        self.assertLessEqual(res["evaluations"], 7)

        cf = counterfactual_replay(events, res["suspect_index"], is_healthy)
        self.assertTrue(cf["causal_confirmed"])
        self.assertEqual(cf["verdict"], "CAUSAL_ROOT_CONFIRMED")

        # Confirmed root cause promotes cleanly to .b2b/antibodies.json
        promo = promote_causal_antibody(self.root, causal_result=cf, pattern=r"DROP\s+TABLE", kind="regex")
        self.assertTrue(promo["promoted"])

        # Unconfirmed correlation MUST be rejected
        rej = promote_causal_antibody(self.root, causal_result={"causal_confirmed": False}, pattern=r"foo")
        self.assertFalse(rej["promoted"])
        self.assertEqual(rej["reason"], "REJECTED_UNCONFIRMED_CAUSALITY")

    def test_03_meta_harness_offline_distillation_and_human_approval_gate(self) -> None:
        rt = LedgerRuntime(self.root)
        legacy_record(rt, "STATE_TRANSITION", brick_id="B1", state_from="RUNNING", state_to="FAILED")
        legacy_record(rt, "STATE_TRANSITION", brick_id="B2", state_from="RUNNING", state_to="FAILED")
        legacy_record(rt, "STATE_TRANSITION", brick_id="B3", state_from="RUNNING", state_to="COMMITTED")

        draft = distill_tuned_profile(self.root, task_archetype="legacy_refactor")
        self.assertEqual(draft["status"], "DRAFT_PENDING_APPROVAL")
        self.assertEqual(draft["recommended_params"]["speculative_k"], 1)  # tightened due to high fail rate

        approved = approve_tuned_profile(self.root, approver="lead_engineer")
        self.assertEqual(approved["status"], "APPROVED_ACTIVE")
        self.assertEqual(approved["approved_by"], "lead_engineer")

    def test_04_macro_brick_compilation_and_parameterized_instantiation(self) -> None:
        bricks = [
            {
                "id": "M1",
                "title": "Add {{module_name}} module",
                "owned_paths": ["src/{{module_name}}.py"],
                "verify_cmd": "pytest tests/test_{{module_name}}.py",
                "verified": True,
            },
            {
                "id": "M_UNVERIFIED",
                "title": "Unverified scratch",
                "verified": False,
            },
        ]
        pb = compile_macro_brick(self.root, macro_name="python_feature_slice", verified_bricks=bricks)
        self.assertEqual(pb["parameters"], ["module_name"])
        self.assertEqual(len(pb["steps"]), 1)
        self.assertTrue(os.path.isfile(pb["output_path"]))

        steps = instantiate_macro(pb["output_path"], {"module_name": "billing"})
        self.assertEqual(steps[0]["owned_paths"], ["src/billing.py"])
        self.assertEqual(steps[0]["verify_cmd"], "pytest tests/test_billing.py")

    def test_05_orthogonal_consolidation_three_unified_facades(self) -> None:
        # 1. HomeostasisController
        hc = HomeostasisController(self.root, initial_k=3, no_adaptive=False)
        out = hc.step(verification_error=0.2, goal_score=0.5, in_merge_wave=True)
        self.assertTrue(out["annealed"])
        self.assertEqual(out["lookahead_k"], 0)

        hc_locked = HomeostasisController(self.root, initial_k=3, no_adaptive=True)
        out_lk = hc_locked.step(verification_error=0.9, goal_score=0.5)
        self.assertEqual(out_lk["temperature"], 0.1)
        self.assertEqual(out_lk["lookahead_k"], 0)

        # 2. ContextPipeline
        cp = ContextPipeline(max_chars=300)
        res_cp = cp.run(
            sink_origin_text="ORIGIN_IMMUTABLE_RULE",
            raw_chunks=[
                "duplicate chunk alpha beta gamma delta epsilon",
                "duplicate chunk alpha beta gamma delta epsilon!",
                "unique fresh chunk zeta eta theta iota",
            ],
        )
        self.assertEqual(res_cp["ingest_dropped_duplicates"], 1)
        self.assertTrue(res_cp["sink_preserved"])
        self.assertIn("ORIGIN_IMMUTABLE_RULE", res_cp["nested_prefix_text"])

        # 3. DeterministicGate
        dg = DeterministicGate(self.root)
        dg.antibodies.compile_antibody(pattern=r"bypass_gate", kind="regex", reason="forbidden")
        dg.antibodies.compile_antibody(pattern="eval", kind="ast_call", reason="no eval")
        verdict = dg.inspect(
            text="Trying to bypass_gate with token ghp_1234567890abcdefghij1234567890",
            python_code="x = eval('1+1')\n",
        )
        self.assertEqual(verdict["verdict"], "BLOCKED")
        self.assertGreaterEqual(len(verdict["text_antibody_hits"]), 1)
        self.assertGreaterEqual(len(verdict["ast_antibody_hits"]), 1)
        self.assertGreaterEqual(verdict["redactions_applied"], 1)
        self.assertIn("[REDACTED:GITHUB_TOKEN]", verdict["sanitized_text"])

    def test_06_benchmark_suite_v500_ablation_admission_gate(self) -> None:
        rep = run_all_benchmarks()
        self.assertIn(rep["suite_version"], ("5.0.0", "5.1.0", "5.1.1", "5.1.2", "5.1.3", "5.1.4", "5.1.5", "5.1.6", "5.1.7", "5.1.8", "5.2.0", "5.2.1", "5.2.2", "5.3.0"))
        v5_rows = [r for r in rep["ablation_matrix"] if "Cognitive Horizon" in r["ablated_component"]]
        self.assertEqual(len(v5_rows), 1)
        self.assertEqual(v5_rows[0]["verdict"], "KEEP_IN_CORE")
        self.assertGreater(v5_rows[0]["delta"], 0.5)


if __name__ == "__main__":
    unittest.main()
