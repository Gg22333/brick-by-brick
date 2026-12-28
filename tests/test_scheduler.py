import hashlib
import io
import json
import os
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "runtime"))
sys.path.insert(0, os.path.join(REPO_ROOT, "integrations"))

import mcp_server  # noqa: E402
from ledger_runtime import LedgerRuntime  # noqa: E402
from scheduler import (  # noqa: E402
    claim_brick,
    evaluate_schedule,
    plan_next,
    project_state_markdown,
    save_plan,
)
from verify_gate import verify_brick  # noqa: E402


class TestSchedulerAndAntiTamper(unittest.TestCase):
    def test_critical_path_and_unblock_scoring_single_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            # T01 has short chain (len 1); T02 unlocks T03 -> T04 (critical_path_len=3, unblock=2)
            plan = {
                "execution_mode": "single",
                "bricks": [
                    {"id": "T01", "title": "Side doc", "deps": [], "priority": 1, "owned_paths": ["docs/**"]},
                    {"id": "T02", "title": "Core schema", "deps": [], "priority": 1, "owned_paths": ["src/core/**"]},
                    {"id": "T03", "title": "Service", "deps": ["T02"], "priority": 1, "owned_paths": ["src/svc/**"]},
                    {"id": "T04", "title": "API", "deps": ["T03"], "priority": 1, "owned_paths": ["src/api/**"]},
                ],
            }
            save_plan(tmp, plan)
            res = plan_next(tmp, mode="single")
            self.assertEqual(len(res["selected"]), 1)
            self.assertEqual(res["selected"][0]["id"], "T02")
            self.assertEqual(res["selected"][0]["critical_path_len"], 3)
            self.assertEqual(res["selected"][0]["unblock_count"], 2)

    def test_cycle_detection_rejects_cyclic_dag(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = {
                "bricks": [
                    {"id": "T01", "deps": ["T02"]},
                    {"id": "T02", "deps": ["T01"]},
                ]
            }
            save_plan(tmp, plan)
            with self.assertRaises(ValueError) as ctx:
                evaluate_schedule(tmp)
            self.assertIn("Dependency cycle detected", str(ctx.exception))

    def test_non_blocking_cascade_block_preserves_unrelated_ready_bricks(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = {
                "bricks": [
                    {"id": "T01", "deps": [], "owned_paths": ["src/a/**"]},
                    {"id": "T02", "deps": ["T01"], "owned_paths": ["src/b/**"]},
                    {"id": "T03", "deps": ["T02"], "owned_paths": ["src/c/**"]},
                    {"id": "T04", "deps": [], "owned_paths": ["src/independent/**"]},
                ]
            }
            save_plan(tmp, plan)
            rt = LedgerRuntime(tmp)
            rt.transition("T01", "READY", "BLOCKED")

            sched = evaluate_schedule(tmp)
            self.assertEqual(sched["effective_states"]["T01"], "BLOCKED")
            self.assertEqual(sched["effective_states"]["T02"], "CASCADE_BLOCKED")
            self.assertEqual(sched["effective_states"]["T03"], "CASCADE_BLOCKED")
            self.assertEqual(sched["effective_states"]["T04"], "READY")

            nxt = plan_next(tmp, mode="single")
            self.assertEqual([b["id"] for b in nxt["selected"]], ["T04"])

    def test_fallback_brick_rerouting_unlocks_downstream(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = {
                "bricks": [
                    {"id": "T01", "deps": [], "owned_paths": ["src/a.py"]},
                    {"id": "T01_fb", "deps": [], "fallback_of": "T01", "owned_paths": ["src/a.py"]},
                    {"id": "T02", "deps": ["T01"], "owned_paths": ["src/b.py"]},
                ]
            }
            save_plan(tmp, plan)
            # Initially T01_fb is STANDBY_FALLBACK
            s0 = evaluate_schedule(tmp)
            self.assertEqual(s0["effective_states"]["T01_fb"], "STANDBY_FALLBACK")

            # T01 fails -> T01_fb becomes READY; T02 waits for viable fallback instead of dead-blocking
            rt = LedgerRuntime(tmp)
            rt.transition("T01", "READY", "RUNNING")
            rt.transition("T01", "RUNNING", "FAILED")
            s1 = evaluate_schedule(tmp)
            self.assertEqual(s1["effective_states"]["T01_fb"], "READY")
            self.assertEqual(s1["effective_states"]["T02"], "WAITING_DEPS")

            # T01_fb commits -> T02 unlocks as READY
            rt.transition("T01_fb", "READY", "RUNNING")
            rt.transition("T01_fb", "RUNNING", "VERIFYING")
            rt.transition("T01_fb", "VERIFYING", "COMMIT_ALLOWED")
            rt.transition("T01_fb", "COMMIT_ALLOWED", "COMMITTED")
            s2 = evaluate_schedule(tmp)
            self.assertEqual(s2["effective_states"]["T02"], "READY")

    def test_wave_mode_packs_non_overlapping_and_defers_conflicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = {
                "execution_mode": "wave",
                "max_parallel": 3,
                "bricks": [
                    {"id": "T01", "deps": [], "owned_paths": ["src/auth/**"], "access": "rw"},
                    {"id": "T02", "deps": [], "owned_paths": ["src/auth/login.py"], "access": "rw"},
                    {"id": "T03", "deps": [], "owned_paths": ["src/ui/**"], "access": "rw"},
                    {"id": "T04", "deps": [], "owned_paths": ["src/auth/**"], "access": "ro"},
                ],
            }
            save_plan(tmp, plan)
            res = plan_next(tmp, mode="wave", max_parallel=3, auto_handoff=True)
            selected_ids = [b["id"] for b in res["selected"]]
            # T01 + T03 (disjoint rw) + T04 (ro never conflicts); T02 deferred due to conflict with T01
            self.assertEqual(selected_ids, ["T01", "T03", "T04"])
            self.assertEqual(len(res["deferred_conflicts"]), 1)
            self.assertEqual(res["deferred_conflicts"][0]["brick_id"], "T02")
            self.assertEqual(res["deferred_conflicts"][0]["conflict_with"], "T01")
            for item in res["selected"]:
                self.assertTrue(os.path.isfile(item["handoff_path"]))

    def test_ttl_lease_claim_conflict_and_expiry(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = {
                "bricks": [
                    {"id": "T01", "deps": [], "owned_paths": ["src/auth/**"]},
                    {"id": "T02", "deps": [], "owned_paths": ["src/auth/token.py"]},
                ]
            }
            save_plan(tmp, plan)
            c1 = claim_brick(tmp, "T01", "worker-A", ttl_sec=60, now_ts=1000.0)
            self.assertTrue(c1["granted"])

            # Overlapping path claim by worker-B while lease active -> rejected
            c2 = claim_brick(tmp, "T02", "worker-B", ttl_sec=60, now_ts=1020.0)
            self.assertFalse(c2["granted"])
            self.assertEqual(c2["held_by"], "worker-A")

            # After TTL expires -> worker-B succeeds automatically
            c3 = claim_brick(tmp, "T02", "worker-B", ttl_sec=60, now_ts=1065.0)
            self.assertTrue(c3["granted"])

    def test_mechanical_state_projection_and_mcp_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = {
                "execution_mode": "single",
                "bricks": [
                    {"id": "T01", "deps": [], "owned_paths": ["src/a.py"]},
                    {"id": "T02", "deps": ["T01"], "owned_paths": ["src/b.py"]},
                ],
            }
            save_plan(tmp, plan)
            proj = project_state_markdown(tmp)
            self.assertTrue(os.path.isfile(proj["projected_path"]))
            self.assertEqual(proj["next_recommended"], "T01")
            self.assertIn("NEXT_RECOMMENDED: T01", proj["markdown"])

            # Verify MCP stdio exposes and runs b2b_plan_next, b2b_claim, b2b_project_state
            reqs = [
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "b2b_plan_next", "arguments": {"project_root": tmp}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "b2b_claim", "arguments": {"project_root": tmp, "brick_id": "T01", "worker_id": "w1"}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "b2b_project_state", "arguments": {"project_root": tmp}},
                },
            ]
            stdin = io.StringIO("\n".join(json.dumps(r) for r in reqs) + "\n")
            stdout = io.StringIO()
            mcp_server.serve_stdio(stdin=stdin, stdout=stdout)
            resps = [json.loads(line) for line in stdout.getvalue().strip().splitlines()]
            names = {t["name"] for t in resps[0]["result"]["tools"]}
            self.assertTrue({"b2b_plan_next", "b2b_claim", "b2b_project_state"}.issubset(names))
            self.assertGreaterEqual(len(names), 10)
            self.assertEqual(json.loads(resps[1]["result"]["content"][0]["text"])["selected"][0]["id"], "T01")
            self.assertTrue(json.loads(resps[2]["result"]["content"][0]["text"])["granted"])
            self.assertEqual(json.loads(resps[3]["result"]["content"][0]["text"])["next_recommended"], "T01")

    def test_verify_gate_anti_tamper_protected_hashes_and_owned_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "src", "auth"), exist_ok=True)
            os.makedirs(os.path.join(tmp, "tests"), exist_ok=True)
            app_p = os.path.join(tmp, "src", "auth", "login.py")
            test_p = os.path.join(tmp, "tests", "test_auth.py")
            with open(app_p, "w", encoding="utf-8") as f:
                f.write("def login(): return True\n")
            test_content = b"assert True\n"
            with open(test_p, "wb") as f:
                f.write(test_content)
            frozen_test_sha = hashlib.sha256(test_content).hexdigest()[:12]

            # Valid within owned_paths + intact protected test -> PASS
            r_ok = verify_brick(
                tmp,
                "T01",
                ["src/auth/login.py"],
                owned_paths=["src/auth/**"],
                protected_hashes={"tests/test_auth.py": frozen_test_sha},
            )
            self.assertTrue(r_ok["commit_allowed"])

            # Out-of-scope file -> REJECTED
            r_scope = verify_brick(
                tmp,
                "T01",
                ["src/auth/login.py"],
                owned_paths=["src/ui/**"],
                protected_hashes={"tests/test_auth.py": frozen_test_sha},
            )
            self.assertFalse(r_scope["commit_allowed"])
            self.assertFalse(r_scope["checks"]["owned_path_boundary:src/auth/login.py"]["ok"])

            # Agent tampers with protected test file -> REJECTED (anti-reward-hacking)
            with open(test_p, "wb") as f:
                f.write(b"# weakened test\n")
            r_tamper = verify_brick(
                tmp,
                "T01",
                ["src/auth/login.py"],
                owned_paths=["src/auth/**"],
                protected_hashes={"tests/test_auth.py": frozen_test_sha},
            )
            self.assertFalse(r_tamper["commit_allowed"])
            self.assertFalse(r_tamper["checks"]["verifier_tamper:tests/test_auth.py"]["ok"])


if __name__ == "__main__":
    unittest.main()
