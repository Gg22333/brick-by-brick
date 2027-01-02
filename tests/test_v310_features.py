#!/usr/bin/env python3
"""Strict unit tests for brick-by-brick v3.1.0 Goal-Weighted Horizon & Loop Engineering."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from legacy_fixture import legacy_record

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_RUNTIME_DIR = os.path.join(_REPO_ROOT, "runtime")
_INTEGRATIONS_DIR = os.path.join(_REPO_ROOT, "integrations")
for _p in (_RUNTIME_DIR, _INTEGRATIONS_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from goal_horizon import (  # noqa: E402
    detect_no_progress,
    evaluate_fast_slow_and_referee,
    evaluate_goal_coverage,
    normalize_goal_weights,
    parse_origin_goal_weights,
)
from ledger_runtime import LedgerRuntime  # noqa: E402
import mcp_server  # noqa: E402
from scheduler import (  # noqa: E402
    audit_goal_horizon,
    extend_horizon,
    plan_next,
    save_plan,
    verify_with_referee,
)


class TestV310GoalHorizonAndLoopEngineering(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        os.makedirs(os.path.join(self.root, ".b2b"), exist_ok=True)
        self.rt = LedgerRuntime(self.root)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_01_goal_weights_parse_and_normalize(self) -> None:
        origin_path = os.path.join(self.root, ".b2b", "B2B_ORIGIN.md")
        with open(origin_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(
                "# B2B_ORIGIN\n\n## GOAL_WEIGHTS\n"
                "- `core_api`: 2\n"
                "- `security`: 1\n"
                "- `docs`: 1\n"
            )
        parsed = parse_origin_goal_weights(origin_path)
        self.assertAlmostEqual(sum(parsed.values()), 1.0, places=5)
        self.assertAlmostEqual(parsed["core_api"], 0.5, places=4)
        self.assertAlmostEqual(parsed["security"], 0.25, places=4)
        with self.assertRaises(ValueError):
            normalize_goal_weights({"bad": -0.5})

    def test_02_premature_victory_blocked_and_gap_ranking(self) -> None:
        plan = {
            "project_name": "demo",
            "goal_weights": {"core_api": 0.50, "security": 0.30, "docs": 0.20},
            "bricks": [
                {
                    "id": "T01",
                    "title": "Build core API",
                    "deps": [],
                    "owned_paths": ["src/api/**"],
                    "goal_dims": {"core_api": 1.0},
                }
            ],
        }
        save_plan(self.root, plan)
        legacy_record(self.rt, "STATE_TRANSITION", brick_id="T01", state_from="READY", state_to="COMMITTED")

        audit = audit_goal_horizon(self.root, threshold=0.80, core_dim_min_weight=0.20)
        self.assertEqual(audit["verdict"], "HORIZON_INSUFFICIENT")
        self.assertTrue(audit["all_bricks_done"])
        self.assertTrue(audit["premature_victory_blocked"])
        self.assertAlmostEqual(audit["coverage"]["weighted_coverage"], 0.5, places=4)
        self.assertEqual(audit["coverage"]["zero_coverage_core_dims"], ["docs", "security"])
        # Gap ranking must put security (0.30) ahead of docs (0.20)
        self.assertEqual(audit["coverage"]["gaps"][0]["dim"], "security")
        self.assertEqual(audit["coverage"]["gaps"][1]["dim"], "docs")

        # plan_next also surfaces premature_victory_blocked
        pn = plan_next(self.root)
        self.assertTrue(pn["goal_horizon"]["premature_victory_blocked"])
        self.assertEqual(pn["goal_horizon"]["status"], "HORIZON_INSUFFICIENT")

    def test_03_extend_horizon_gate_and_anti_scope_creep(self) -> None:
        plan = {
            "project_name": "demo",
            "goal_weights": {"core_api": 0.50, "security": 0.50},
            "bricks": [
                {"id": "T01", "title": "Core", "deps": [], "owned_paths": ["src/core/**"], "goal_dims": {"core_api": 1.0}}
            ],
        }
        save_plan(self.root, plan)
        legacy_record(self.rt, "STATE_TRANSITION", brick_id="T01", state_from="READY", state_to="COMMITTED")

        # 1) Without human approval, EXTEND_HORIZON_GATE pauses and does not mutate plan.json
        paused = extend_horizon(self.root, approved=False, max_extensions=1)
        self.assertFalse(paused["extended"])
        self.assertEqual(paused["gate_status"], "EXTEND_HORIZON_GATE_REQUIRED")
        self.assertEqual(len(paused["proposed_bricks"]), 1)

        # 2) Out-of-scope dimension is rejected by anti-scope-creep guard
        with self.assertRaises(ValueError):
            extend_horizon(
                self.root,
                new_bricks=[
                    {
                        "id": "EXT_BAD",
                        "title": "Unrelated scope creep",
                        "deps": ["T01"],
                        "owned_paths": ["src/creep/**"],
                        "goal_dims": {"unregistered_dim": 1.0},
                    }
                ],
                approved=True,
                max_extensions=1,
            )

        # 3) Approved extension commits new brick & increments extensions_used
        ext = extend_horizon(self.root, approved=True, max_extensions=1)
        self.assertTrue(ext["extended"])
        self.assertEqual(ext["extensions_used"], 1)
        self.assertEqual(len(ext["added_brick_ids"]), 1)

        # 4) Second extension hits max_extensions brake
        exhausted = extend_horizon(self.root, approved=True, max_extensions=1)
        self.assertFalse(exhausted["extended"])
        self.assertEqual(exhausted["gate_status"], "EXTEND_HORIZON_GATE_EXHAUSTED")

    def test_04_no_progress_detector_and_no_adaptive_kill_switch(self) -> None:
        plan = {
            "project_name": "stall_demo",
            "goal_weights": {"core": 1.0},
            "bricks": [
                {"id": "T01", "title": "Core", "deps": [], "owned_paths": ["src/**"], "goal_dims": {"core": 1.0}}
            ],
        }
        save_plan(self.root, plan)
        for i in range(3):
            legacy_record(self.rt, "STATE_TRANSITION", brick_id="T01", state_from="RUNNING", state_to="FAILED")

        audit = audit_goal_horizon(self.root, no_progress_window=3, record_event=False)
        self.assertEqual(audit["verdict"], "NO_PROGRESS_HALT")
        self.assertTrue(audit["no_progress"]["stalled"])

        pn_default = plan_next(self.root)
        self.assertEqual(pn_default["goal_horizon"]["status"], "NO_PROGRESS_HALT")

        # Global kill-switch --no-adaptive bypasses adaptive horizon/no-progress checks
        pn_kill = plan_next(self.root, no_adaptive=True)
        self.assertNotIn("goal_horizon", pn_kill)
        self.assertNotIn("no_progress", pn_kill)

        # Completing a brick resets stalled streak
        legacy_record(self.rt, "STATE_TRANSITION", brick_id="T01", state_from="READY", state_to="COMMITTED")
        audit_after = audit_goal_horizon(self.root, no_progress_window=3, record_event=False)
        self.assertFalse(audit_after["no_progress"]["stalled"])
        self.assertEqual(audit_after["verdict"], "SUFFICIENT")

    def test_05_evaluator_split_fast_slow_and_red_referee(self) -> None:
        good_receipt = {"verdict": "VERIFIED", "commit_allowed": True}

        # Self-grading rejected
        r_self = evaluate_fast_slow_and_referee(
            "T01", generator_id="agent_a", evaluator_id="agent_a", mechanical_receipt=good_receipt
        )
        self.assertFalse(r_self["approved"])
        self.assertTrue(any("SELF_GRADING_REJECTED" in m for m in r_self["reasons"]))

        # Missing mechanical receipt rejected (zero-trust non-self gate)
        r_no_rec = evaluate_fast_slow_and_referee(
            "T01", generator_id="agent_a", evaluator_id="agent_b", mechanical_receipt=None
        )
        self.assertFalse(r_no_rec["approved"])
        self.assertTrue(any("UNVERIFIED_NON_SELF_REJECTED" in m for m in r_no_rec["reasons"]))

        # Unreproduced red-team nitpick gets 0 score and does not block
        r_nit = evaluate_fast_slow_and_referee(
            "T01",
            generator_id="agent_a",
            evaluator_id="agent_b",
            mechanical_receipt=good_receipt,
            red_findings=[{"id": "R1", "reproduced_by_gate": False, "severity": "high"}],
        )
        self.assertTrue(r_nit["approved"])
        self.assertEqual(r_nit["red_team_score"], 0.0)

        # Mechanically reproduced red finding scores 1.0 and blocks
        r_repro = evaluate_fast_slow_and_referee(
            "T01",
            generator_id="agent_a",
            evaluator_id="agent_b",
            mechanical_receipt=good_receipt,
            red_findings=[{"id": "R2", "reproduced_by_gate": True, "severity": "high"}],
        )
        self.assertFalse(r_repro["approved"])
        self.assertEqual(r_repro["red_team_score"], 1.0)

        # Slow loop promotion requires independent approval
        r_slow_block = verify_with_referee(
            self.root,
            "T01",
            generator_id="agent_a",
            evaluator_id="agent_b",
            mechanical_receipt=good_receipt,
            slow_loop_target="lessons.md",
            slow_loop_approved=False,
        )
        self.assertFalse(r_slow_block["approved"])
        self.assertIsNotNone(r_slow_block.get("event_seq"))

        r_slow_ok = verify_with_referee(
            self.root,
            "T01",
            generator_id="agent_a",
            evaluator_id="agent_b",
            mechanical_receipt=good_receipt,
            slow_loop_target="lessons.md",
            slow_loop_approved=True,
        )
        self.assertTrue(r_slow_ok["approved"])

    def test_06_v300_backward_compat_and_mcp_39_tools(self) -> None:
        # Legacy plan without goal_weights must never block
        legacy_plan = {
            "project_name": "legacy_v300",
            "bricks": [{"id": "T01", "title": "Legacy", "deps": [], "owned_paths": ["src/**"]}],
        }
        save_plan(self.root, legacy_plan)
        cov = evaluate_goal_coverage(legacy_plan, {"T01": "COMMITTED"})
        self.assertEqual(cov["status"], "NOT_CONFIGURED")
        self.assertTrue(cov["sufficient"])

        # MCP initialize & tools/list check (39 tools, v3.1.0)
        init_resp = mcp_server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertIn(init_resp["result"]["serverInfo"]["version"], ("3.1.0", "3.2.0", "3.3.0", "3.4.0", "3.5.0", "4.0.0", "5.0.0", "5.1.0", "5.1.1", "5.1.2", "5.1.3", "5.1.4", "5.1.5", "5.1.6", "5.1.7", "5.1.8", "5.2.0", "5.2.1", "5.2.2", "5.3.0"))
        list_resp = mcp_server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        tools = list_resp["result"]["tools"]
        self.assertGreaterEqual(len(tools), 39)
        names = {t["name"] for t in tools}
        self.assertIn("b2b_goal_audit", names)
        self.assertIn("b2b_extend_horizon", names)

        # Call b2b_goal_audit via MCP
        call_resp = mcp_server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "b2b_goal_audit", "arguments": {"project_root": self.root}},
            }
        )
        self.assertFalse(call_resp["result"]["isError"])
        payload = json.loads(call_resp["result"]["content"][0]["text"])
        self.assertEqual(payload["verdict"], "NOT_CONFIGURED")


if __name__ == "__main__":
    unittest.main()
