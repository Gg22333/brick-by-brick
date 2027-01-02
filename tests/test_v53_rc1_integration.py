#!/usr/bin/env python3
"""System-level integration tests for Brick-by-Brick v5.3.0-rc.1 (F01-F09)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "runtime"))
sys.path.insert(0, str(REPO_ROOT / "integrations"))

import charter_bundle  # noqa: E402
import control_panel  # noqa: E402
import field_report  # noqa: E402
import independent_review  # noqa: E402
import mcp_server  # noqa: E402
import safe_download  # noqa: E402
import skill_audit  # noqa: E402
import verify_gate  # noqa: E402
import verify_integrity  # noqa: E402


class TestF01F02F03VerifyGateUnified(unittest.TestCase):
    def test_f01_review_gate_integrated_in_verify_brick(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".b2b").mkdir(parents=True)
            (root / ".b2b" / "B2B_ORIGIN.md").write_text("# Origin\n", encoding="utf-8")
            target = root / "app.py"
            target.write_text("x = 1\n", encoding="utf-8")

            # Normal mode: no review yet -> allowed
            r1 = verify_gate.verify_brick(str(root), "B01", ["app.py"])
            self.assertTrue(r1["commit_allowed"])

            # Strict mode: missing review -> blocked
            r_strict_missing = verify_gate.verify_brick(str(root), "B01", ["app.py"], strict_review=True)
            self.assertFalse(r_strict_missing["commit_allowed"])
            self.assertEqual(r_strict_missing["checks"]["review_gate"]["status"], "MISSING_REVIEW")

            # Compute exact artifact sha used by verify_gate
            art_sha = hashlib.sha256(json.dumps(r1["file_hashes"], sort_keys=True).encode("utf-8")).hexdigest()

            # Record REJECTED -> blocks EVEN in normal mode (and invalidates cache!)
            independent_review.record_independent_review(
                str(root), "B01", art_sha, "cross_model_independent", "REJECTED", independence_verified=True
            )
            r_rej = verify_gate.verify_brick(str(root), "B01", ["app.py"])
            self.assertFalse(r_rej["cache_hit"])
            self.assertFalse(r_rej["commit_allowed"])
            self.assertEqual(r_rej["checks"]["review_gate"]["status"], "REJECTED")

            # Add APPROVED alongside REJECTED -> CONFLICT still blocks
            independent_review.record_independent_review(
                str(root), "B01", art_sha, "external_human", "APPROVED", independence_verified=True
            )
            r_conf = verify_gate.verify_brick(str(root), "B01", ["app.py"])
            self.assertFalse(r_conf["commit_allowed"])
            self.assertEqual(r_conf["checks"]["review_gate"]["status"], "CONFLICT")

            # Explicit risk acceptance: passes when allowed, never forged as APPROVED, blocked when allow_risk_acceptance=False
            independent_review.record_risk_acceptance(str(root), "B01", art_sha, "maintainer", "Known minor issue")
            r_acc = verify_gate.verify_brick(str(root), "B01", ["app.py"], strict_review=True, allow_risk_acceptance=True)
            self.assertTrue(r_acc["commit_allowed"])
            self.assertEqual(r_acc["checks"]["review_gate"]["status"], "RISK_ACCEPTED_NOT_APPROVED")
            self.assertFalse(r_acc["checks"]["review_gate"]["approved"])

            r_acc_blocked = verify_gate.verify_brick(str(root), "B01", ["app.py"], strict_review=True, allow_risk_acceptance=False)
            self.assertFalse(r_acc_blocked["commit_allowed"])
            self.assertEqual(r_acc_blocked["checks"]["review_gate"]["status"], "RISK_ACCEPTED_NOT_APPROVED")

            # Packet finds .b2b/B2B_ORIGIN.md
            pkt = independent_review.build_review_packet(str(root), "B01", art_sha)
            self.assertNotEqual(pkt["origin_sha256"], "missing")

    def test_f02_completed_checks_forwarded_to_integrity_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".b2b").mkdir(parents=True)
            (root / "app.py").write_text("print('ok')\n", encoding="utf-8")
            (root / "test_app.py").write_text("assert 1 == 1\n", encoding="utf-8")
            verify_integrity.register_acceptance_contract(
                str(root), protected_files=["test_app.py"], required_checks=["unit_tests"]
            )

            # Without completed_checks -> blocked by required_check_missing:unit_tests
            r_fail = verify_gate.verify_brick(str(root), "B01", ["app.py"])
            self.assertFalse(r_fail["commit_allowed"])
            self.assertIn("required_check_missing:unit_tests", r_fail["checks"]["integrity_guard"]["hard_blocks"])

            # With explicit completed_checks -> passes!
            r_ok = verify_gate.verify_brick(str(root), "B01", ["app.py"], completed_checks=["unit_tests"])
            self.assertTrue(r_ok["commit_allowed"])
            self.assertEqual(r_ok["checks"]["integrity_guard"]["status"], "PASS")

            # Passing external verifier with matching name also satisfies required_checks
            r_ext = verify_gate.verify_brick(
                str(root),
                "B01",
                ["app.py"],
                external_verifiers=[{"name": "unit_tests", "cmd": [sys.executable, "-c", "print('ok')"]}],
            )
            self.assertTrue(r_ext["commit_allowed"])

    def test_f03_cache_hit_and_invalidation_on_contract_or_policy_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".b2b").mkdir(parents=True)
            (root / "app.py").write_text("val = 42\n", encoding="utf-8")
            (root / "test_app.py").write_text("assert True\n", encoding="utf-8")

            r1 = verify_gate.verify_brick(str(root), "B01", ["app.py"])
            self.assertTrue(r1["commit_allowed"])
            self.assertFalse(r1["cache_hit"])

            # Identical inputs -> cache hit
            r2 = verify_gate.verify_brick(str(root), "B01", ["app.py"])
            self.assertTrue(r2["commit_allowed"])
            self.assertTrue(r2["cache_hit"])

            # Add acceptance contract -> cache MUST invalidate (cannot bypass!)
            verify_integrity.register_acceptance_contract(
                str(root), protected_files=["test_app.py"], required_checks=["must_run"]
            )
            r3 = verify_gate.verify_brick(str(root), "B01", ["app.py"])
            self.assertFalse(r3["cache_hit"])
            self.assertFalse(r3["commit_allowed"])


class TestF04FieldReportHardening(unittest.TestCase):
    def test_strict_task_category_enum_and_mode_b_template(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".b2b").mkdir(parents=True)
            (root / ".b2b" / "events.jsonl").write_text(
                json.dumps({"event_id": "e1", "event_type": "VERIFY_PASSED", "brick_id": "B01"}) + "\n",
                encoding="utf-8",
            )

            # Free-text category MUST be dropped
            data = field_report.build_field_report_data(str(root), task_category="secret_acme_payroll_migration")
            self.assertEqual(data["task_category"], "unspecified")
            self.assertTrue(data["free_text_category_dropped"])
            self.assertNotIn("acme", json.dumps(data).lower())

            # Allowed enum preserved
            data_ok = field_report.build_field_report_data(str(root), task_category="bugfix")
            self.assertEqual(data_ok["task_category"], "bugfix")
            self.assertFalse(data_ok["free_text_category_dropped"])

            # export_field_report forwards extended=True
            res = field_report.export_field_report(str(root), task_category="coding", extended=True)
            md_text = Path(res["output_path"]).read_text(encoding="utf-8")
            self.assertIn("extended_events", md_text)

            # Mode B self-report template
            tpl = field_report.build_protocol_only_report_template("refactor")
            self.assertEqual(tpl["evidence_level"], "protocol_self_report")
            self.assertEqual(tpl["mode"], "Mode B (Protocol-Only)")
            self.assertEqual(tpl["task_category"], "refactor")

    def test_usage_cap_priority_env_over_config_over_dynamic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".b2b").mkdir(parents=True)
            (root / ".b2b" / "config.json").write_text(
                json.dumps({"usage_cap_mode": "custom", "usage_max_bytes": 4 * 1024 * 1024}),
                encoding="utf-8",
            )
            old_env = os.environ.pop("B2B_USAGE_MAX_BYTES", None)
            try:
                cap_cfg, mode_cfg = field_report.resolve_dynamic_usage_cap_bytes(root)
                self.assertEqual(mode_cfg, "config_custom")
                self.assertEqual(cap_cfg, 4 * 1024 * 1024)

                os.environ["B2B_USAGE_MAX_BYTES"] = str(6 * 1024 * 1024)
                cap_env, mode_env = field_report.resolve_dynamic_usage_cap_bytes(root)
                self.assertEqual(mode_env, "env_override")
                self.assertEqual(cap_env, 6 * 1024 * 1024)
            finally:
                os.environ.pop("B2B_USAGE_MAX_BYTES", None)
                if old_env is not None:
                    os.environ["B2B_USAGE_MAX_BYTES"] = old_env


class TestF05CharterAutoEnforcementAndTraversal(unittest.TestCase):
    def test_verify_brick_auto_enforces_active_charter_and_rejects_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".b2b").mkdir(parents=True)
            (root / "src").mkdir()
            (root / "src" / "ok.py").write_text("x = 1\n", encoding="utf-8")
            (root / "other.py").write_text("y = 2\n", encoding="utf-8")

            charter_bundle.submit_project_plan(
                str(root), "CH01", "master-a", "Test Charter", ["Ship src/ok.py"], ["No escapes"]
            )
            # Traversal rejected at Stage 2
            with self.assertRaises(ValueError):
                charter_bundle.submit_execution_plan(
                    str(root), "CH01", "worker-b", ["Step 1"], ["../outside.py"], ["pytest"]
                )

            charter_bundle.submit_execution_plan(
                str(root), "CH01", "worker-b", ["Step 1"], ["src/ok.py"], ["pytest"]
            )
            issued = charter_bundle.issue_implementation_charter(
                str(root),
                "CH01",
                "master-a",
                ["Step 1"],
                {
                    "allowed_write_paths": ["src/"],
                    "required_deliverables": ["src/ok.py"],
                    "required_checks": ["pytest"],
                },
            )
            self.assertIn("isolation_note", issued)

            # Out-of-scope file auto-blocked by verify_brick!
            r_oos = verify_gate.verify_brick(str(root), "B01", ["other.py"], completed_checks=["pytest"])
            self.assertFalse(r_oos["commit_allowed"])
            self.assertFalse(r_oos["checks"]["charter_gate"]["commit_allowed"])

            # In-scope file with completed_checks passes!
            r_ok = verify_gate.verify_brick(str(root), "B01", ["src/ok.py"], completed_checks=["pytest"])
            self.assertTrue(r_ok["commit_allowed"])
            self.assertTrue(r_ok["checks"]["charter_gate"]["commit_allowed"])

            # Stage 4 path traversal flagged as violation
            r_trav = charter_bundle.enforce_charter_gates(str(root), ["../evil.py"], completed_checks=["pytest"])
            self.assertFalse(r_trav["commit_allowed"])
            self.assertTrue(any(v["code"] == "PATH_TRAVERSAL_REJECTED" for v in r_trav["violations"]))


class TestF06F07F08F09EngineeringFixes(unittest.TestCase):
    def test_f06_concurrent_atomic_config_and_toolset_priority(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            errors: list[Exception] = []

            def worker(idx: int):
                try:
                    control_panel._save_project_config(
                        root,
                        {
                            "profile": "pro" if idx % 2 == 0 else "standard",
                            "mcp_default_toolset": "core",
                            "usage_cap_mode": "custom",
                            "usage_max_bytes": 3 * 1024 * 1024,
                        },
                    )
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])

            # Config saved cleanly without mutating process env
            self.assertNotIn("B2B_USAGE_MAX_BYTES", os.environ)
            cfg = json.loads((root / ".b2b" / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(cfg["mcp_default_toolset"], "core")

            # Toolset priority: CLI > env > config.json > full
            old_ts = os.environ.pop("B2B_MCP_TOOLSET", None)
            try:
                self.assertEqual(mcp_server.resolve_toolset(None, project_root=str(root)), "core")
                os.environ["B2B_MCP_TOOLSET"] = "full"
                self.assertEqual(mcp_server.resolve_toolset(None, project_root=str(root)), "full")
                self.assertEqual(mcp_server.resolve_toolset("core", project_root=str(root)), "core")
            finally:
                os.environ.pop("B2B_MCP_TOOLSET", None)
                if old_ts is not None:
                    os.environ["B2B_MCP_TOOLSET"] = old_ts

    def test_f07_skill_audit_doc_false_positive_reduction_and_caps(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills_root = root / "skills"
            doc_skill = skills_root / "doc-helper"
            doc_skill.mkdir(parents=True)
            (doc_skill / "SKILL.md").write_text(
                "# Doc Helper\nNever edit B2B_ORIGIN.md or run shell=True.\n", encoding="utf-8"
            )

            exec_skill = skills_root / "exec-risk"
            exec_skill.mkdir(parents=True)
            (exec_skill / "SKILL.md").write_text("# Exec Risk\n", encoding="utf-8")
            (exec_skill / "run.py").write_text("import subprocess\nsubprocess.run('ls', shell=True)\n", encoding="utf-8")

            huge_skill = skills_root / "huge-skill"
            huge_skill.mkdir(parents=True)
            (huge_skill / "SKILL.md").write_text("# Huge\n", encoding="utf-8")
            for i in range(210):
                (huge_skill / f"f_{i:03d}.md").write_text("clean\n", encoding="utf-8")

            res = skill_audit.audit_environment_and_skills(str(root), skills_dirs=[str(skills_root)])
            by_name = {s["skill_name"]: s for s in res["skills"]}

            # Doc-only mentions are ADVISORY -> status OK (zero HIGH/WARN false positives!)
            self.assertEqual(by_name["doc-helper"]["status"], "OK")
            self.assertGreaterEqual(by_name["doc-helper"]["advisory_count"], 1)

            # Executable script still flagged WARN
            self.assertEqual(by_name["exec-risk"]["status"], "WARN")

            # Cap enforced with explicit truncated flag
            self.assertTrue(by_name["huge-skill"]["truncated"])
            self.assertEqual(by_name["huge-skill"]["files_scanned"], skill_audit.MAX_FILES_PER_SKILL)
            self.assertTrue(res["truncated"])

    def test_f08_concurrent_download_atomic_no_overwrite(self):
        payload = b"brick-by-brick-rc1-verified-archive"
        sha = hashlib.sha256(payload).hexdigest()
        manifest = {
            "releases": [
                {
                    "version": "5.3.0-rc.1",
                    "artifacts": [
                        {
                            "tier": "skill",
                            "url": "https://github.com/Gg22333/brick-by-brick/releases/download/v5.3.0-rc.1/brick-by-brick-v5.3.0-rc.1-skill.zip",
                            "sha256": sha,
                        }
                    ],
                }
            ]
        }

        class _FakeOpener:
            def open(self, req, timeout=15.0):
                return io.BytesIO(payload)

        with tempfile.TemporaryDirectory() as tmp:
            barrier = threading.Barrier(2)
            outcomes: list[str] = []
            lock = threading.Lock()

            def run_dl():
                barrier.wait()
                try:
                    safe_download.download_verified_artifact(
                        manifest, "skill", tmp, version="5.3.0-rc.1", opener=_FakeOpener()
                    )
                    with lock:
                        outcomes.append("ok")
                except FileExistsError:
                    with lock:
                        outcomes.append("exists")

            t1 = threading.Thread(target=run_dl)
            t2 = threading.Thread(target=run_dl)
            t1.start()
            t2.start()
            t1.join()
            t2.join()

            self.assertEqual(sorted(outcomes), ["exists", "ok"])
            # No leftover .tmp files
            leftovers = [p.name for p in Path(tmp).iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])

    def test_f09_core_13_tool_end_to_end_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            # 1. tools/list in core mode has 13 tools
            r_list = mcp_server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, toolset="core")
            names = {t["name"] for t in r_list["result"]["tools"]}
            self.assertEqual(len(names), 13)
            self.assertIn("b2b_init", names)

            # 2. b2b_init -> b2b_status -> b2b_verify -> b2b_export_report all work in core mode
            r_init = mcp_server.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "b2b_init", "arguments": {"project_root": tmp}},
                },
                toolset="core",
            )
            self.assertFalse(r_init["result"]["isError"])

            (Path(tmp) / "hello.py").write_text("print('hi')\n", encoding="utf-8")
            r_ver = mcp_server.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "b2b_verify",
                        "arguments": {"project_root": tmp, "brick_id": "B01", "files": ["hello.py"]},
                    },
                },
                toolset="core",
            )
            self.assertFalse(r_ver["result"]["isError"])
            self.assertTrue(json.loads(r_ver["result"]["content"][0]["text"])["commit_allowed"])

            r_rep = mcp_server.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "b2b_export_report", "arguments": {"project_root": tmp}},
                },
                toolset="core",
            )
            self.assertFalse(r_rep["result"]["isError"])

            # 3. Full-only tool returns clear switch hint
            r_blocked = mcp_server.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {"name": "b2b_audit_env", "arguments": {"project_root": tmp}},
                },
                toolset="core",
            )
            self.assertTrue(r_blocked["result"]["isError"])
            payload = json.loads(r_blocked["result"]["content"][0]["text"])
            self.assertEqual(payload["error"], "TOOL_NOT_IN_ACTIVE_TOOLSET")
            self.assertIn("--toolset full", payload["hint"])




class TestF01F09CompleteLifecycles(unittest.TestCase):
    def test_f01_full_task_lifecycle_init_transition_verify_review_commit(self):
        import ledger_runtime
        import project_init

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project_init.init_project(str(root), project_name="lifecycle_demo")
            rt = ledger_runtime.LedgerRuntime(str(root))
            rt.append_event("BRICK_READY", brick_id="B01", state_from=None, state_to="READY")
            rt.transition("B01", "READY", "RUNNING")
            rt.transition("B01", "RUNNING", "VERIFYING")

            (root / "deliverable.py").write_text("RESULT = 123\n", encoding="utf-8")

            # Strict review blocks verification until independent review exists
            v_missing = verify_gate.verify_brick(str(root), "B01", ["deliverable.py"], strict_review=True)
            self.assertFalse(v_missing["commit_allowed"])
            self.assertEqual(v_missing["checks"]["review_gate"]["status"], "MISSING_REVIEW")

            # Record independent APPROVED review for exact artifact digest
            art_sha = hashlib.sha256(
                json.dumps(v_missing["file_hashes"], sort_keys=True).encode("utf-8")
            ).hexdigest()
            independent_review.record_independent_review(
                str(root), "B01", art_sha, "cross_model_independent", "APPROVED", independence_verified=True
            )

            # Now strict verification passes and allows transition to VERIFIED -> COMMITTED
            v_ok = verify_gate.verify_brick(str(root), "B01", ["deliverable.py"], strict_review=True)
            self.assertTrue(v_ok["commit_allowed"])
            self.assertEqual(v_ok["checks"]["review_gate"]["status"], "APPROVED")

            rt.transition("B01", "VERIFYING", "COMMIT_ALLOWED")
            rt.transition("B01", "COMMIT_ALLOWED", "COMMITTED")
            ok, count, reason = rt.verify_chain()
            self.assertTrue(ok, reason)
            self.assertGreaterEqual(count, 5)

    def test_f09_core_13_covers_all_lifecycle_stages(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "release").mkdir(parents=True)
            (root / "release" / "app.py").write_text("print('v1')\n", encoding="utf-8")

            def call_core(req_id: int, tool: str, arguments: dict):
                resp = mcp_server.handle_request(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "method": "tools/call",
                        "params": {"name": tool, "arguments": arguments},
                    },
                    toolset="core",
                )
                self.assertFalse(resp["result"]["isError"], f"{tool} failed: {resp}")
                return json.loads(resp["result"]["content"][0]["text"])

            # 1. Init + Status
            call_core(1, "b2b_init", {"project_root": tmp})
            st = call_core(2, "b2b_status", {"project_root": tmp})
            self.assertTrue(st.get("integrity_ok", True))

            # 2. Event + Transition
            call_core(3, "b2b_event", {"project_root": tmp, "event_type": "BRICK_READY", "brick_id": "B01", "state_to": "READY", "payload": {"msg": "start"}})
            call_core(4, "b2b_transition", {"project_root": tmp, "brick_id": "B01", "from_state": "READY", "to_state": "RUNNING"})

            # 3. Verify + Verify Integrity + Review Gate
            v = call_core(5, "b2b_verify", {"project_root": tmp, "brick_id": "B01", "files": ["release/app.py"]})
            self.assertTrue(v["commit_allowed"])
            vi = call_core(6, "b2b_verify_integrity", {"project_root": tmp, "action": "evaluate", "completed_checks": []})
            self.assertIn("status", vi)
            rg = call_core(7, "b2b_review_gate", {"project_root": tmp, "brick_id": "B01", "current_artifact_sha256": "abc123"})
            self.assertEqual(rg["status"], "MISSING_REVIEW")

            # 4. Checkpoint + Recover (read-only audit)
            cp = call_core(8, "b2b_checkpoint", {"project_root": tmp, "brick_id": "B01"})
            self.assertTrue(cp.get("checkpoint") or cp.get("ok") or cp.get("brick_id") == "B01")
            rec = call_core(9, "b2b_recover", {"project_root": tmp, "apply_rollback": False})
            self.assertTrue(rec["chain_ok"])
            self.assertTrue(rec["origin_ok"])

            # 5. Handoff + Field Report + Update Check (offline)
            ho = call_core(10, "b2b_handoff", {"project_root": tmp, "next_brick_id": "B02"})
            self.assertEqual(ho.get("next_brick_id"), "B02")
            rep = call_core(11, "b2b_export_report", {"project_root": tmp, "task_category": "coding"})
            self.assertTrue(rep["ok"])
            old_off = os.environ.get("B2B_OFFLINE")
            os.environ["B2B_OFFLINE"] = "1"
            try:
                upd = call_core(12, "b2b_check_update", {"offline": True, "use_cache": False})
                self.assertEqual(upd["source"], "offline_skipped")
            finally:
                if old_off is None:
                    os.environ.pop("B2B_OFFLINE", None)
                else:
                    os.environ["B2B_OFFLINE"] = old_off


if __name__ == "__main__":
    unittest.main()
