import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "runtime"))
sys.path.insert(0, os.path.join(REPO_ROOT, "scripts"))
sys.path.insert(0, os.path.join(REPO_ROOT, "integrations"))
sys.path.insert(0, os.path.join(REPO_ROOT, "integrations", "hooks"))

import b2b_hook_guard  # noqa: E402
import lock_guard  # noqa: E402
import mcp_server  # noqa: E402
from ledger_runtime import LedgerRuntime  # noqa: E402
from recovery_engine import save_brick_checkpoint  # noqa: E402
from scheduler import (  # noqa: E402
    claim_brick,
    evaluate_schedule,
    merge_wave,
    plan_next,
    save_plan,
)
from verify_gate import verify_brick  # noqa: E402


class TestV250Features(unittest.TestCase):
    # ------------------------------------------------------------------
    # 1. Wave-Level Integration Merge Gate (merge_wave)
    # ------------------------------------------------------------------
    def test_merge_wave_pass_creates_wave_checkpoint_and_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = LedgerRuntime(tmp)
            os.makedirs(os.path.join(tmp, "release"), exist_ok=True)
            with open(os.path.join(tmp, "release", "a.txt"), "w", encoding="utf-8", newline="\n") as f:
                f.write("module a\n")
            with open(os.path.join(tmp, "release", "b.txt"), "w", encoding="utf-8", newline="\n") as f:
                f.write("module b\n")

            for bid in ("T01", "T02"):
                rt.transition(bid, "READY", "RUNNING")
                rt.transition(bid, "RUNNING", "VERIFYING")
                rt.transition(bid, "VERIFYING", "COMMIT_ALLOWED")
                rt.transition(bid, "COMMIT_ALLOWED", "COMMITTED")

            res = merge_wave(
                tmp,
                wave_id="W01",
                brick_ids=["T01", "T02"],
                integration_cmd=[sys.executable, "-c", "import sys; sys.exit(0)"],
                run_pre_end_check=True,
            )
            self.assertTrue(res["merged"])
            self.assertEqual(res["verdict"], "WAVE_MERGED")
            self.assertTrue(os.path.isfile(res["checkpoint_path"]))
            self.assertTrue(res["checkpoint_path"].endswith("ckpt_W01.zip"))
            self.assertFalse(res["rolled_back"])

    def test_merge_wave_fail_triggers_time_travel_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = LedgerRuntime(tmp)
            rel_file = os.path.join(tmp, "release", "app.txt")
            with open(rel_file, "w", encoding="utf-8", newline="\n") as f:
                f.write("clean-baseline-v0\n")
            save_brick_checkpoint(tmp, "T00")

            # Wave modifies release/app.txt and marks T01 committed, then integration check fails
            with open(rel_file, "w", encoding="utf-8", newline="\n") as f:
                f.write("broken-wave-merge\n")
            rt.transition("T01", "READY", "RUNNING")
            rt.transition("T01", "RUNNING", "VERIFYING")
            rt.transition("T01", "VERIFYING", "COMMIT_ALLOWED")
            rt.transition("T01", "COMMIT_ALLOWED", "COMMITTED")

            res = merge_wave(
                tmp,
                wave_id="W02",
                brick_ids=["T01"],
                integration_cmd=[sys.executable, "-c", "import sys; sys.exit(1)"],
                rollback_to_brick="T00",
            )
            self.assertFalse(res["merged"])
            self.assertEqual(res["verdict"], "WAVE_MERGE_FAILED")
            self.assertTrue(res["rolled_back"])
            with open(rel_file, "r", encoding="utf-8") as f:
                self.assertEqual(f.read().strip(), "clean-baseline-v0")

    def test_merge_wave_blocks_shell_by_default_and_mcp_exposes_16_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = LedgerRuntime(tmp)
            rt.transition("T01", "READY", "RUNNING")
            rt.transition("T01", "RUNNING", "VERIFYING")
            rt.transition("T01", "VERIFYING", "COMMIT_ALLOWED")
            rt.transition("T01", "COMMIT_ALLOWED", "COMMITTED")

            res = merge_wave(tmp, "W03", ["T01"], integration_cmd="echo hi", allow_shell=False)
            self.assertFalse(res["merged"])
            self.assertIn("allow_shell=True", res["checks"]["integration_cmd"]["output"])

            # Verify MCP server exposes 16 tools including b2b_merge_wave
            self.assertGreaterEqual(len(mcp_server.TOOLS), 16)
            tool_names = {t["name"] for t in mcp_server.TOOLS}
            self.assertIn("b2b_merge_wave", tool_names)
            mcp_res = mcp_server.dispatch_tool(
                "b2b_merge_wave",
                {"project_root": tmp, "wave_id": "W04", "brick_ids": ["T01"]},
            )
            self.assertTrue(mcp_res["merged"])

    # ------------------------------------------------------------------
    # 2. Real-Time owned_paths & TTL Lease PreToolUse Hook Guard
    # ------------------------------------------------------------------
    def test_hook_guard_enforces_owned_paths_and_foreign_leases(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = {
                "execution_mode": "wave",
                "bricks": [
                    {"id": "T01", "owned_paths": ["src/auth/**"], "access": "rw"},
                    {"id": "T02", "owned_paths": ["src/ui/**"], "access": "rw"},
                ],
            }
            save_plan(tmp, plan)
            c1 = claim_brick(tmp, "T01", worker_id="w-auth", ttl_sec=600, now_ts=1000.0)
            c2 = claim_brick(tmp, "T02", worker_id="w-ui", ttl_sec=600, now_ts=1000.0)
            self.assertTrue(c1["granted"] and c2["granted"])

            # In-scope edit for w-auth -> allow (0)
            code, res = b2b_hook_guard.evaluate_guard(
                tmp, mode="pre-tool", target_file="src/auth/login.py", worker_id="w-auth", now_ts=1050.0
            )
            self.assertEqual(code, 0)
            self.assertEqual(res["decision"], "allow")

            # w-auth tries to edit w-ui's leased path -> LEASE_CONFLICT (exit 2)
            code, res = b2b_hook_guard.evaluate_guard(
                tmp, mode="pre-tool", target_file="src/ui/button.tsx", worker_id="w-auth", now_ts=1050.0
            )
            self.assertEqual(code, 2)
            self.assertIn("LEASE_CONFLICT", res["reason"])

            # w-auth tries to edit unleased path outside owned_paths -> OWNED_PATH_VIOLATION (exit 2)
            code, res = b2b_hook_guard.evaluate_guard(
                tmp, mode="pre-tool", target_file="config/prod.yaml", worker_id="w-auth", now_ts=1050.0
            )
            self.assertEqual(code, 2)
            self.assertIn("OWNED_PATH_VIOLATION", res["reason"])

            # Standard Claude Code / Cursor hook stdin JSON payload without worker_id
            hook_script = os.path.join(REPO_ROOT, "integrations", "hooks", "b2b_hook_guard.py")
            c_live = claim_brick(tmp, "T01", worker_id="w-auth", ttl_sec=3600)
            self.assertTrue(c_live["granted"])
            stdin_bad = json.dumps({"cwd": tmp, "tool_input": {"file_path": os.path.join(tmp, "README.md")}})
            proc = subprocess.run(
                [sys.executable, "-B", hook_script, "--mode", "pre-tool"],
                input=stdin_bad,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("OWNED_PATH_VIOLATION", proc.stdout)

    # ------------------------------------------------------------------
    # 3. Risk-Tiered Automatic GATE_POLICY
    # ------------------------------------------------------------------
    def test_risk_tiered_gate_policy_triggers_and_approves(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = LedgerRuntime(tmp)
            policy = {
                "max_lines_changed": 100,
                "block_deletions": True,
                "protected_prefixes": ["runtime/", "config/prod"],
            }

            # Safe change passes without pause
            ok_ev = rt.transition(
                "T01",
                "READY",
                "RUNNING",
                gate_policy=policy,
                change_stats={"lines_changed": 25, "files_deleted": [], "touched_paths": ["src/app.py"]},
            )
            self.assertFalse(ok_ev.get("gate_paused", False))
            self.assertEqual(ok_ev["event_type"], "STATE_TRANSITION")

            # Risky change (lines + deletion + protected prefix) pauses automatically
            paused = rt.transition(
                "T02",
                "READY",
                "RUNNING",
                gate_policy=policy,
                change_stats={
                    "lines_changed": 320,
                    "files_deleted": ["old.py"],
                    "touched_paths": ["runtime/ledger_runtime.py"],
                },
            )
            self.assertTrue(paused["gate_paused"])
            self.assertEqual(paused["event_type"], "HUMAN_GATE_PAUSED")
            self.assertIn("RISK_LINES_EXCEEDED", paused["gate_reasons"])
            self.assertIn("RISK_FILE_DELETION", paused["gate_reasons"])
            self.assertIn("RISK_PROTECTED_PATH", paused["gate_reasons"])

            # Approved=True overrides risk pause
            approved_ev = rt.transition(
                "T02",
                "READY",
                "RUNNING",
                gate_policy=policy,
                approved=True,
                change_stats={"lines_changed": 320, "files_deleted": ["old.py"]},
            )
            self.assertFalse(approved_ev.get("gate_paused", False))
            self.assertEqual(approved_ev["state_to"], "RUNNING")

    # ------------------------------------------------------------------
    # 4. Scheduler Auto-Linkage: Circuit Breaker -> Fallback & Cache Pruning
    # ------------------------------------------------------------------
    def test_circuit_breaker_auto_activates_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = {
                "execution_mode": "single",
                "bricks": [
                    {"id": "T01", "max_retries": 2, "owned_paths": ["src/api/**"]},
                    {"id": "T01_FB", "fallback_of": "T01", "owned_paths": ["src/api_mock/**"]},
                    {"id": "T02", "deps": ["T01"], "owned_paths": ["src/app/**"]},
                ],
            }
            save_plan(tmp, plan)
            rt = LedgerRuntime(tmp)
            # Fail T01 twice -> hits max_retries=2 -> CIRCUIT_OPEN_BLOCKED
            rt.transition("T01", "READY", "RUNNING")
            rt.transition("T01", "RUNNING", "FAILED")
            rt.transition("T01", "FAILED", "RECOVERY")
            # Two retry-counting transitions (FAILED + RECOVERY = 2)
            sched = evaluate_schedule(tmp)
            self.assertEqual(sched["effective_states"]["T01"], "CIRCUIT_OPEN_BLOCKED")
            self.assertIn("T01", sched["circuit_open"])
            self.assertEqual(sched["effective_states"]["T01_FB"], "READY")
            self.assertEqual(sched["effective_states"]["T02"], "WAITING_DEPS")

    def test_incremental_dag_cache_pruning_skips_verified_bricks(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "release"), exist_ok=True)
            f1 = os.path.join(tmp, "release", "mod1.py")
            with open(f1, "w", encoding="utf-8", newline="\n") as f:
                f.write("VALUE = 1\n")

            plan = {
                "execution_mode": "single",
                "bricks": [
                    {"id": "T01", "target_files": ["release/mod1.py"], "owned_paths": ["release/mod1.py"]},
                    {"id": "T02", "deps": ["T01"], "owned_paths": ["release/mod2.py"]},
                ],
            }
            save_plan(tmp, plan)

            # Before verify cache: T01 is READY, T02 is WAITING_DEPS
            s0 = plan_next(tmp)
            self.assertEqual(s0["selected"][0]["id"], "T01")
            self.assertEqual(s0["effective_states"]["T02"], "WAITING_DEPS")

            # Verify T01 -> writes cache_<hash16>.json (even without COMMITTED event in ledger)
            v = verify_brick(tmp, "T01", ["release/mod1.py"], owned_paths=["release/mod1.py"])
            self.assertTrue(v["commit_allowed"])

            # Now scheduler prunes T01 as SKIPPED_CACHED and immediately unlocks T02!
            s1 = plan_next(tmp, prune_cached=True)
            self.assertEqual(s1["effective_states"]["T01"], "SKIPPED_CACHED")
            self.assertIn("T01", s1["cached_pruned"])
            self.assertEqual(s1["selected"][0]["id"], "T02")

            # Modifying release/mod1.py invalidates cache -> T01 becomes READY again
            with open(f1, "w", encoding="utf-8", newline="\n") as f:
                f.write("VALUE = 2\n")
            s2 = plan_next(tmp, prune_cached=True)
            self.assertEqual(s2["effective_states"]["T01"], "READY")
            self.assertEqual(s2["selected"][0]["id"], "T01")

    # ------------------------------------------------------------------
    # 5. Windows Concurrency Retry Helpers & LF Consistency
    # ------------------------------------------------------------------
    def test_win_safe_replace_and_unlink_retry_on_transient_permission_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "a.tmp")
            dst = os.path.join(tmp, "a.txt")
            with open(src, "w", encoding="utf-8", newline="\n") as f:
                f.write("hello\n")

            real_replace = os.replace
            calls = {"n": 0}

            def flaky_replace(s, d):
                calls["n"] += 1
                if calls["n"] < 3:
                    raise PermissionError("simulated Windows AV lock")
                return real_replace(s, d)

            with mock.patch("os.replace", side_effect=flaky_replace):
                lock_guard.win_safe_replace(src, dst, retries=5, base_delay=0.001)

            self.assertEqual(calls["n"], 3)
            self.assertTrue(os.path.isfile(dst))
            self.assertTrue(lock_guard._pid_alive(os.getpid()))
            self.assertFalse(lock_guard._pid_alive(-1))


if __name__ == "__main__":
    unittest.main()
