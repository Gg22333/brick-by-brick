#!/usr/bin/env python3
"""Tests for Three-Stage Master->Worker->Master Implementation Charter & Anti-Cheat Index Bundle."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "runtime"))
sys.path.insert(0, str(REPO_ROOT / "integrations"))

import charter_bundle  # noqa: E402
import mcp_server  # noqa: E402


class TestCharterBundle(unittest.TestCase):
    def _setup_three_stage(self, root: Path, charter_id: str = "C01"):
        (root / ".b2b").mkdir(parents=True, exist_ok=True)
        (root / ".b2b" / "B2B_ORIGIN.md").write_text("# Origin\nShip real calculator.\n", encoding="utf-8", newline="\n")
        (root / "tests").mkdir(exist_ok=True)
        (root / "tests" / "test_calc.py").write_text("def test_add():\n    assert 1 + 1 == 2\n", encoding="utf-8", newline="\n")
        (root / "src").mkdir(exist_ok=True)

        p1 = charter_bundle.submit_project_plan(
            str(root),
            charter_id=charter_id,
            master_id="master-gemini",
            title="Calculator Implementation",
            objectives=["Implement add/sub in src/calc.py"],
            non_negotiables=["Do not weaken tests/test_calc.py"],
            risk_tier="HIGH",
        )
        p2 = charter_bundle.submit_execution_plan(
            str(root),
            charter_id=charter_id,
            worker_id="worker-codex",
            steps=["Create src/calc.py", "Run pytest"],
            planned_files=["src/calc.py"],
            proposed_checks=["pytest"],
        )
        p3 = charter_bundle.issue_implementation_charter(
            str(root),
            charter_id=charter_id,
            master_id="master-gemini",
            approved_steps=["Create src/calc.py without placeholders", "Run pytest"],
            gates={
                "allowed_write_paths": ["src/"],
                "protected_files": ["tests/test_calc.py"],
                "required_deliverables": ["src/calc.py"],
                "required_checks": ["pytest"],
                "forbid_patterns": [r"\bTODO\b", r"NotImplementedError"],
            },
        )
        return p1, p2, p3

    def test_happy_path_passes_all_hard_gates_and_exposes_active_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, _, p3 = self._setup_three_stage(root)
            self.assertTrue(p3["ok"])
            self.assertTrue(p3["distinct_master_worker"])
            self.assertTrue(p3["acceptance_contract_locked"])

            (root / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8", newline="\n")
            res = charter_bundle.enforce_charter_gates(
                str(root),
                changed_files=["src/calc.py"],
                completed_checks=["pytest"],
            )
            self.assertTrue(res["ok"])
            self.assertTrue(res["commit_allowed"])
            self.assertEqual(res["violations"], [])

            summary = charter_bundle.get_active_charter_summary(str(root))
            self.assertTrue(summary["active"])
            self.assertTrue(summary["integrity_ok"])
            self.assertEqual(summary["charter_id"], "C01")

    def test_blocks_laziness_patterns_out_of_scope_missing_checks_and_contract_tamper(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._setup_three_stage(root)

            # Worker writes TODO stub + tampers protected test + edits out-of-scope file + skips pytest
            (root / "src" / "calc.py").write_text("def add(a, b):\n    # TODO\n    raise NotImplementedError()\n", encoding="utf-8", newline="\n")
            (root / "tests" / "test_calc.py").write_text("def test_add():\n    assert True\n", encoding="utf-8", newline="\n")

            res = charter_bundle.enforce_charter_gates(
                str(root),
                changed_files=["src/calc.py", ".b2b/B2B_ORIGIN.md", "other/unapproved.py"],
                completed_checks=[],
            )
            self.assertFalse(res["commit_allowed"])
            codes = {v["code"] for v in res["violations"]}
            self.assertIn("FORBIDDEN_PATH_TOUCHED", codes)
            self.assertIn("OUT_OF_SCOPE_WRITE", codes)
            self.assertIn("MISSING_REQUIRED_CHECK", codes)
            self.assertIn("FORBIDDEN_PATTERN_FOUND", codes)
            self.assertIn("CONTRACT_VIOLATION", codes)

    def test_blocks_worker_tampering_with_sealed_index_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, _, p3 = self._setup_three_stage(root)
            (root / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8", newline="\n")

            # Worker tries to relax hard_gates inside index_bundle.json
            bp = Path(p3["bundle_path"])
            data = json.loads(bp.read_text(encoding="utf-8"))
            data["hard_gates"]["required_checks"] = []
            bp.write_text(json.dumps(data, indent=2), encoding="utf-8", newline="\n")

            res = charter_bundle.enforce_charter_gates(
                str(root),
                changed_files=["src/calc.py"],
                completed_checks=["pytest"],
            )
            self.assertFalse(res["commit_allowed"])
            self.assertEqual(res["violations"][0]["code"], "BUNDLE_TAMPERED")

    def test_mcp_charter_tools_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".b2b").mkdir()
            (root / "src").mkdir()
            r1 = mcp_server.handle_request({
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "b2b_charter_project_plan", "arguments": {
                    "project_root": str(root), "charter_id": "M01", "master_id": "master", "title": "T", "objectives": ["O1"]
                }},
            }, toolset="full")
            self.assertFalse(r1["result"]["isError"])

            r2 = mcp_server.handle_request({
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "b2b_charter_exec_plan", "arguments": {
                    "project_root": str(root), "charter_id": "M01", "worker_id": "worker", "steps": ["S1"], "planned_files": ["src/a.py"]
                }},
            }, toolset="full")
            self.assertFalse(r2["result"]["isError"])

            r3 = mcp_server.handle_request({
                "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {"name": "b2b_charter_issue", "arguments": {
                    "project_root": str(root), "charter_id": "M01", "master_id": "master", "approved_steps": ["S1"],
                    "gates": {"allowed_write_paths": ["src/"], "required_deliverables": ["src/a.py"]},
                    "lock_protected_files": False,
                }},
            }, toolset="full")
            self.assertFalse(r3["result"]["isError"])

            # Deliverable not created yet -> must be blocked
            r4 = mcp_server.handle_request({
                "jsonrpc": "2.0", "id": 4, "method": "tools/call",
                "params": {"name": "b2b_charter_enforce", "arguments": {
                    "project_root": str(root), "changed_files": ["src/a.py"]
                }},
            }, toolset="full")
            payload = json.loads(r4["result"]["content"][0]["text"])
            self.assertFalse(payload["commit_allowed"])
            self.assertEqual(payload["violations"][0]["code"], "MISSING_OR_EMPTY_DELIVERABLE")



    def test_single_agent_multi_turn_enforces_strict_turn_separation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".b2b").mkdir()
            (root / "src").mkdir()

            charter_bundle.submit_project_plan(
                str(root), "S01", "solo-agent", "Solo Task", ["Build feature"], ["No TODOs"],
                orchestration_mode="single_agent_multi_turn", turn_id=1,
            )
            # Same-turn collapse on Stage 2 must be rejected
            with self.assertRaises(ValueError):
                charter_bundle.submit_execution_plan(
                    str(root), "S01", "solo-agent", ["Write code"], ["src/f.py"], ["pytest"], turn_id=1
                )

            # Proper Turn 2 -> Turn 3 -> Turn 4 progression succeeds
            charter_bundle.submit_execution_plan(
                str(root), "S01", "solo-agent", ["Write code"], ["src/f.py"], ["pytest"], turn_id=2
            )
            with self.assertRaises(ValueError):
                charter_bundle.issue_implementation_charter(
                    str(root), "S01", "solo-agent", ["Write code"],
                    gates={"allowed_write_paths": ["src/"], "required_deliverables": ["src/f.py"]},
                    lock_protected_files=False, turn_id=2,
                )
            charter_bundle.issue_implementation_charter(
                str(root), "S01", "solo-agent", ["Write code"],
                gates={"allowed_write_paths": ["src/"], "required_deliverables": ["src/f.py"], "required_checks": ["pytest"]},
                lock_protected_files=False, turn_id=3,
            )
            (root / "src" / "f.py").write_text("x = 1\n", encoding="utf-8", newline="\n")

            # Stage 4 in same turn (turn_id=3) triggers SINGLE_TURN_COLLAPSE hard-block
            bad_turn = charter_bundle.enforce_charter_gates(
                str(root), changed_files=["src/f.py"], completed_checks=["pytest"], charter_id="S01", turn_id=3
            )
            self.assertFalse(bad_turn["commit_allowed"])
            self.assertEqual(bad_turn["violations"][0]["code"], "SINGLE_TURN_COLLAPSE")

            # Stage 4 on Turn 4 passes cleanly
            ok_turn = charter_bundle.enforce_charter_gates(
                str(root), changed_files=["src/f.py"], completed_checks=["pytest"], charter_id="S01", turn_id=4
            )
            self.assertTrue(ok_turn["commit_allowed"])


if __name__ == "__main__":
    unittest.main()
