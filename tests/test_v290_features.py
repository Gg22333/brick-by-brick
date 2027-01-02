import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME_DIR = os.path.join(REPO_ROOT, "runtime")
INTEGRATIONS_DIR = os.path.join(REPO_ROOT, "integrations")
for p in (RUNTIME_DIR, INTEGRATIONS_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

import mcp_server  # noqa: E402
from ledger_runtime import LedgerRuntime  # noqa: E402
from recovery_engine import save_brick_checkpoint  # noqa: E402
from routing_advisor import recommend_brick_model_tier  # noqa: E402
from scheduler import build_partial_delivery_report, merge_wave, plan_next, save_plan  # noqa: E402
from semantic_contract import capture_contract_baseline, detect_semantic_conflicts  # noqa: E402
from snapshot_backend import (  # noqa: E402
    GitWorktreeSnapshotBackend,
    ZipSnapshotBackend,
    evaluate_optimistic_policy,
)


class TestV290Features(unittest.TestCase):
    def test_optimistic_policy_and_snapshot_rollback_backends(self):
        opt = evaluate_optimistic_policy("local_edit", changed_lines=45, irreversible=False)
        self.assertTrue(opt["allow_optimistic"])
        self.assertEqual(opt["decision"], "OPTIMISTIC_WITH_SNAPSHOT")

        gate = evaluate_optimistic_policy("publish", changed_lines=10, irreversible=False)
        self.assertFalse(gate["allow_optimistic"])
        self.assertEqual(gate["decision"], "REQUIRE_HUMAN_GATE")

        big = evaluate_optimistic_policy("local_edit", changed_lines=600, max_optimistic_lines=400)
        self.assertEqual(big["decision"], "REQUIRE_HUMAN_GATE")

        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "src"), exist_ok=True)
            app_py = os.path.join(tmp, "src", "app.py")
            with open(app_py, "w", encoding="utf-8", newline="\n") as f:
                f.write("VERSION = 1\n")

            zb = ZipSnapshotBackend(tmp)
            snap = zb.create_snapshot("T01")
            self.assertEqual(snap["file_count"], 1)

            # Mutate file then roll back via snapshot capsule
            with open(app_py, "w", encoding="utf-8", newline="\n") as f:
                f.write("VERSION = 999_BROKEN\n")
            restored = zb.restore_snapshot(snap["snapshot_id"])
            self.assertTrue(restored["restored"])
            with open(app_py, "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), "VERSION = 1\n")

            # Heavy GitWorktreeSnapshotBackend gracefully falls back outside git repo
            gb = GitWorktreeSnapshotBackend(tmp)
            self.assertFalse(gb.git_available)
            s2 = gb.create_snapshot("T02")
            self.assertEqual(s2["backend"], "zip_checkpoint")

    def test_semantic_contract_conflict_detection_and_merge_wave_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "release"), exist_ok=True)
            api_py = os.path.join(tmp, "release", "api.py")
            with open(api_py, "w", encoding="utf-8", newline="\n") as f:
                f.write("def fetch_user(user_id, timeout=5):\n    return user_id\n")

            baseline = capture_contract_baseline(tmp, ["release/api.py"])

            # Compatible change (adding optional arg) -> OK
            with open(api_py, "w", encoding="utf-8", newline="\n") as f:
                f.write("def fetch_user(user_id, timeout=5, retries=2):\n    return user_id\n")
            ok_res = detect_semantic_conflicts(tmp, baseline)
            self.assertTrue(ok_res["ok"])

            # Save clean checkpoint T00 before breaking change
            rt = LedgerRuntime(tmp)
            save_brick_checkpoint(tmp, "T00")
            rt.transition("T01", "READY", "RUNNING")
            rt.transition("T01", "RUNNING", "VERIFYING")
            rt.transition("T01", "VERIFYING", "COMMIT_ALLOWED")
            rt.transition("T01", "COMMIT_ALLOWED", "COMMITTED")

            # Breaking change: rename/add new required arg
            with open(api_py, "w", encoding="utf-8", newline="\n") as f:
                f.write("def fetch_user(user_id, tenant_id, timeout=5):\n    return (user_id, tenant_id)\n")
            bad_res = detect_semantic_conflicts(tmp, baseline)
            self.assertFalse(bad_res["ok"])
            self.assertEqual(bad_res["conflicts"][0]["kind"], "BREAKING_SIGNATURE_CHANGE")

            # Wire into merge_wave -> must Fail-Closed and roll back release/api.py!
            mw = merge_wave(
                tmp,
                "W09",
                ["T01"],
                rollback_to_brick="T00",
                contract_baseline=baseline,
            )
            self.assertFalse(mw["merged"])
            self.assertTrue(mw["rolled_back"])
            self.assertFalse(mw["checks"]["semantic_contracts"]["ok"])
            with open(api_py, "r", encoding="utf-8") as f:
                self.assertNotIn("tenant_id", f.read())

    def test_routing_advisor_and_plan_next_integration(self):
        fast = recommend_brick_model_tier({"id": "T1", "task_type": "slice", "access": "ro"})
        self.assertEqual(fast["tier"], "fast")

        retry_up = recommend_brick_model_tier({"id": "T2", "task_type": "slice"}, retry_count=1)
        self.assertEqual(retry_up["tier"], "reasoning")

        down = recommend_brick_model_tier({"id": "T3", "priority": 1}, budget_ratio=0.90)
        self.assertEqual(down["tier"], "fast")
        self.assertTrue(down["budget_downgraded"])

        with tempfile.TemporaryDirectory() as tmp:
            save_plan(
                tmp,
                {
                    "project_name": "route-demo",
                    "bricks": [
                        {"id": "T01", "title": "Architect core", "task_type": "architecture", "priority": 3, "deps": []},
                    ],
                },
            )
            LedgerRuntime(tmp)
            pn = plan_next(tmp)
            self.assertEqual(pn["selected"][0]["routing_hint"]["tier"], "reasoning")

    def test_graceful_degradation_partial_delivery_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            save_plan(
                tmp,
                {
                    "project_name": "partial-demo",
                    "bricks": [
                        {"id": "T01", "title": "Core API", "deps": []},
                        {"id": "T02", "title": "Broken External Sync", "deps": ["T01"]},
                        {"id": "T03", "title": "Downstream UI", "deps": ["T02"]},
                    ],
                },
            )
            rt = LedgerRuntime(tmp)
            rt.transition("T01", "READY", "RUNNING")
            rt.transition("T01", "RUNNING", "VERIFYING")
            rt.transition("T01", "VERIFYING", "COMMIT_ALLOWED")
            rt.transition("T01", "COMMIT_ALLOWED", "COMMITTED")
            rt.transition("T02", "READY", "RUNNING")
            rt.transition("T02", "RUNNING", "BLOCKED")

            rep = build_partial_delivery_report(tmp, reason="BUDGET_EXHAUSTED")
            self.assertTrue(rep["chain_ok"])
            self.assertEqual(rep["verified_deliverable_bricks"], ["T01"])
            self.assertIn("T02", rep["isolated_incomplete_bricks"])
            self.assertTrue(os.path.isfile(rep["report_path"]))
            with open(rep["report_path"], "r", encoding="utf-8") as f:
                md = f.read()
            self.assertIn("BUDGET_EXHAUSTED", md)
            self.assertIn("T01", md)

    def test_mcp_v290_32_tools_and_cli_commands(self):
        self.assertIn(mcp_server.SERVER_VERSION, ("2.9.0", "3.0.0", "3.1.0", "3.2.0", "3.3.0", "3.4.0", "3.5.0", "4.0.0", "5.0.0", "5.1.0", "5.1.1", "5.1.2", "5.1.3", "5.1.4", "5.1.5", "5.1.6", "5.1.7", "5.1.8", "5.2.0", "5.2.1", "5.2.2", "5.3.0"))
        self.assertGreaterEqual(len(mcp_server.TOOLS), 32)
        names = {t["name"] for t in mcp_server.TOOLS}
        for req in ("b2b_snapshot", "b2b_semantic_check", "b2b_route_brick", "b2b_partial_delivery"):
            self.assertIn(req, names)

        with tempfile.TemporaryDirectory() as tmp:
            save_plan(tmp, {"project_name": "cli-demo", "bricks": [{"id": "T01", "title": "Task", "deps": []}]})
            LedgerRuntime(tmp)
            rt_hint = mcp_server.dispatch_tool("b2b_route_brick", {"brick": {"id": "T01", "task_type": "security"}})
            self.assertEqual(rt_hint["tier"], "reasoning")

            pd = mcp_server.dispatch_tool("b2b_partial_delivery", {"project_root": tmp, "reason": "EXTERNAL_OUTAGE"})
            self.assertTrue(os.path.isfile(pd["report_path"]))

            cli_proc = subprocess.run(
                [
                    sys.executable, "-B", os.path.join(RUNTIME_DIR, "b2b_runtime.py"),
                    "partial-delivery", "--root", tmp, "--reason", "CLI_TEST",
                ],
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(cli_proc.returncode, 0, msg=cli_proc.stderr)
            self.assertEqual(json.loads(cli_proc.stdout)["reason"], "CLI_TEST")


if __name__ == "__main__":
    unittest.main()
