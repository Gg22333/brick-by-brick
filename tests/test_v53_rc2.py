"""Local RC2 acceptance tests. No external services or downloaded files."""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "runtime"), str(REPO / "integrations")]

import charter_bundle as charter
import control_panel as panel
import field_report as reports
import gate_state
import independent_review as review
import mcp_server as mcp
import profile_config as profiles
import safe_download
import scheduler
import skill_audit
import update_check
import verify_gate
import verify_integrity as integrity
from ledger_runtime import LedgerRuntime
from memory_separation import GlobalMemoryStore, MemoryGateway, TaskMemoryPolicy


class Project(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.project = str(self.root)
        self.base = self.root / ".b2b"
        self.rt = LedgerRuntime(self.project)
        self.app = self.root / "app.py"
        self.app.write_text("x = 1\n", encoding="utf-8")
        self.test = self.root / "test_app.py"
        self.test.write_text("assert 1 == 1\n", encoding="utf-8")

    def start(self):
        self.rt.transition("A", "READY", "RUNNING")
        self.rt.transition("A", "RUNNING", "VERIFYING")

    def verify(self, brick="A", **kwargs):
        return verify_gate.verify_brick(self.project, brick, ["app.py"], **kwargs)

    def cli(self, *args):
        result = subprocess.run([sys.executable, "-B", str(REPO / "runtime/b2b_runtime.py"), *args],
                                text=True, capture_output=True, timeout=20,
                                env=dict(os.environ, B2B_OFFLINE="1"))
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        return json.loads(result.stdout)

    def call(self, name, **kwargs):
        req = {"id": 1, "jsonrpc": "2.0", "method": "tools/call",
               "params": {"name": "b2b_" + name, "arguments": dict(project_root=self.project, **kwargs)}}
        result = mcp.handle_request(req, toolset="full")["result"]
        self.assertFalse(result["isError"], result)
        return json.loads(result["content"][0]["text"])


class Decisions(Project):
    def test_strict_missing_and_self_declared_wait_for_review(self):
        self.start()
        missing = self.verify(strict_review=True)
        with self.assertRaises(ValueError):
            self.rt.transition("A", "VERIFYING", "COMMIT_ALLOWED")
        review.record_independent_review(self.project, "A", missing["artifact_sha256"],
                                         "clean_context_self_declared", "APPROVED")
        result = self.verify(strict_review=True)
        self.assertFalse(result["commit_allowed"])
        self.assertEqual(result["checks"]["review_gate"]["status"], "NEEDS_INDEPENDENT_REVIEW")
        self.assertEqual(self.rt.verify_chain(), (True, 2, "OK"))

    def test_review_is_per_brick_and_rechecked_before_commit(self):
        self.start()
        digest = self.verify()["artifact_sha256"]
        review.record_independent_review(self.project, "A", digest, "external_human", "APPROVED", True)
        self.assertTrue(self.verify(strict_review=True)["commit_allowed"])
        self.assertFalse(self.verify("B", strict_review=True)["commit_allowed"])
        self.rt.transition("A", "VERIFYING", "COMMIT_ALLOWED")
        review.record_independent_review(self.project, "A", digest, "external_human", "NEEDS_CHANGES", True)
        before = Path(self.rt.events_path).read_bytes()
        with self.assertRaises(ValueError):
            self.rt.transition("A", "COMMIT_ALLOWED", "COMMITTED")
        self.assertEqual(before, Path(self.rt.events_path).read_bytes())
        self.assertTrue(self.rt.projection_consistent())

    def test_risk_acceptance_precedes_later_review(self):
        digest = self.verify()["artifact_sha256"]
        review.record_risk_acceptance(self.project, "A", digest, "owner", "accepted")
        review.record_independent_review(self.project, "A", digest, "external_human", "REJECTED", True)
        self.assertFalse(self.verify()["commit_allowed"])

    def test_context_change_marks_review_stale(self):
        sha = self.verify()["artifact_sha256"]
        review.record_independent_review(self.project, "A", sha, "external_human", "APPROVED", True)
        (self.base / "B2B_ORIGIN.md").write_text("New project scope")
        self.assertEqual(self.verify(strict_review=True)["checks"]["review_gate"]["status"], "STALE_REVIEW")

    def test_incomplete_review_log_is_not_a_positive_decision(self):
        (self.base / "independent_reviews.jsonl").write_text("{", encoding="utf-8")
        result = self.verify()
        self.assertFalse(result["commit_allowed"])
        self.assertEqual(result["checks"]["review_gate"]["status"], "INVALID_REVIEW_LOG")

    def test_evidence_and_file_change_require_fresh_decision(self):
        self.start()
        first = self.verify()
        (self.base / "evidence" / (first["evidence_id"] + ".json")).unlink()
        with self.assertRaises(ValueError):
            self.rt.transition("A", "VERIFYING", "COMMIT_ALLOWED")
        self.assertTrue(self.verify()["commit_allowed"])
        self.rt.transition("A", "VERIFYING", "COMMIT_ALLOWED")
        self.app.write_text("x = 2\n")
        with self.assertRaises(ValueError):
            self.rt.transition("A", "COMMIT_ALLOWED", "COMMITTED")
        self.assertTrue(self.verify()["commit_allowed"])
        self.rt.transition("A", "COMMIT_ALLOWED", "COMMITTED")
        self.assertTrue(self.rt.verify_chain()[0])

    def test_strict_observed_checks_and_declared_checks_differ(self):
        self.assertFalse(self.verify(strict_integrity=True)["commit_allowed"])
        integrity.register_acceptance_contract(self.project, ["test_app.py"], ["unit"])
        self.assertTrue(self.verify(completed_checks=["unit"])["commit_allowed"])
        self.assertFalse(self.verify(completed_checks=["unit"], strict_integrity=True)["commit_allowed"])
        spec = [{"name": "unit", "cmd": [sys.executable, "-B", "test_app.py"]}]
        self.assertTrue(self.verify(external_verifiers=spec, strict_integrity=True)["commit_allowed"])

    def test_protected_files_outside_target_invalidate_cache_and_dag(self):
        plan = {"id": "A", "target_files": ["app.py"]}
        self.verify()
        self.assertTrue(scheduler._has_valid_verify_cache(self.project, plan, {}))
        integrity.register_acceptance_contract(self.project, ["test_app.py"])
        self.assertFalse(scheduler._has_valid_verify_cache(self.project, plan, {}))
        self.assertTrue(self.verify()["commit_allowed"])
        self.assertTrue(self.verify()["cache_hit"])
        self.test.write_text("assert True\n")
        result = self.verify()
        self.assertFalse(result["cache_hit"])
        self.assertFalse(result["commit_allowed"])
        self.assertIn("trivial_assert_true_added:test_app.py", result["checks"]["integrity_guard"]["review_signals"])

    def test_required_check_list_bound_to_digest(self):
        integrity.register_acceptance_contract(self.project, ["test_app.py"], ["unit"])
        contract = self.base / "acceptance_contract.json"
        data = json.loads(contract.read_text())
        data["required_checks"] = []
        contract.write_text(json.dumps(data))
        self.assertFalse(self.verify()["commit_allowed"])

    def test_failed_forced_rerun_invalidates_previous_success(self):
        cmd = [sys.executable, "-B", "test_app.py"]
        self.assertTrue(self.verify(check_cmd=cmd)["commit_allowed"])
        self.test.write_text("raise SystemExit(1)\n")
        self.assertFalse(self.verify(check_cmd=cmd, force=True)["commit_allowed"])
        self.assertFalse(self.verify(check_cmd=cmd)["commit_allowed"])

    def test_file_change_during_verification_supersedes_result(self):
        def change(*args, **kwargs):
            self.app.write_text("x = 42\n")
            return subprocess.CompletedProcess([], 0, "", "")
        with patch.object(verify_gate.subprocess, "run", side_effect=change):
            result = self.verify(check_cmd=[sys.executable, "--version"])
        self.assertFalse(result["commit_allowed"])
        self.assertFalse(result["checks"]["input_snapshot"]["ok"])

    def test_pending_latest_attempt_blocks_older_commit(self):
        self.start()
        self.verify()
        gate_state.begin(self.root, "A")
        with self.assertRaises(ValueError):
            self.rt.transition("A", "VERIFYING", "COMMIT_ALLOWED")

    def test_cli_four_turn_charter_and_report(self):
        self.cli("charter-project-plan", self.project, "--id", "S", "--master", "solo", "--title", "Test",
                 "--objective", "finish", "--orchestration-mode", "single_agent_multi_turn", "--turn-id", "1")
        self.cli("charter-exec-plan", self.project, "--id", "S", "--worker", "solo", "--step", "write", "--turn-id", "2")
        self.cli("charter-issue", self.project, "--id", "S", "--master", "solo", "--step", "write",
                 "--gates-json", '{"required_deliverables":["app.py"]}', "--turn-id", "3")
        self.assertFalse(self.verify(charter_turn_id=3)["commit_allowed"])
        self.assertFalse(self.verify(enforce_charter=False)["commit_allowed"])
        self.assertTrue(self.cli("verify", self.project, "--brick", "A", "--files", "app.py",
                                 "--charter-turn-id", "4")["commit_allowed"])
        path = self.cli("export-report", self.project, "--extended")["output_path"]
        self.assertIn("extended_events", Path(path).read_text(encoding="utf-8"))

    def test_mcp_four_turn_charter_and_scope(self):
        self.call("charter_project_plan", charter_id="S", master_id="solo", title="Work", objectives=["finish"],
                  orchestration_mode="single_agent_multi_turn", turn_id=1)
        self.call("charter_exec_plan", charter_id="S", worker_id="solo", steps=["write"], turn_id=2)
        self.call("charter_issue", charter_id="S", master_id="solo", approved_steps=["write"],
                  gates={"allowed_write_paths": ["app.py"]}, turn_id=3)
        self.assertFalse(self.call("verify", brick_id="A", files=["app.py"], charter_turn_id=3)["commit_allowed"])
        self.assertTrue(self.call("verify", brick_id="A", files=["app.py"], charter_turn_id=4)["commit_allowed"])
        self.assertFalse(self.call("charter_enforce", changed_files=["app.py.old"], turn_id=4)["commit_allowed"])

    def test_required_deliverable_and_origin_drift(self):
        charter.submit_project_plan(self.project, "C", "m", "work", ["ship"], [])
        charter.submit_execution_plan(self.project, "C", "w", ["write"], ["app.py"], [])
        charter.issue_implementation_charter(self.project, "C", "m", ["write"],
                                             {"required_deliverables": ["test_app.py"]})
        self.assertTrue(self.verify()["commit_allowed"])
        self.test.unlink()
        self.assertFalse(self.verify()["commit_allowed"])
        self.test.write_text("assert 2 == 2")
        (self.base / "B2B_ORIGIN.md").write_text("Changed")
        self.assertFalse(self.verify()["commit_allowed"])


    def test_plan_strict_policy_survives_ordinary_invocation(self):
        scheduler.save_plan(self.project, {"bricks": [{"id": "A", "strict_review": True}, {"id": "B"}]})
        self.start()
        with self.assertRaises(ValueError):
            self.rt.transition("A", "VERIFYING", "COMMIT_ALLOWED")
        self.assertFalse(self.verify()["commit_allowed"])
        self.assertTrue(self.verify("B")["commit_allowed"])

    def test_review_binds_all_required_deliverables(self):
        charter.submit_project_plan(self.project, "C", "m", "work", ["ship"], [])
        charter.submit_execution_plan(self.project, "C", "w", ["write"], ["app.py"], [])
        charter.issue_implementation_charter(self.project, "C", "m", ["write"],
                                             {"required_deliverables": ["test_app.py"]})
        sha = self.verify()["artifact_sha256"]
        review.record_independent_review(self.project, "A", sha, "external_human", "APPROVED", True)
        self.assertTrue(self.verify(strict_review=True)["commit_allowed"])
        self.test.write_text("assert 2 == 2")
        result = self.verify(strict_review=True)
        self.assertFalse(result["commit_allowed"])
        self.assertEqual(result["checks"]["review_gate"]["status"], "STALE_REVIEW")

    def test_charter_preserves_preexisting_contract(self):
        integrity.register_acceptance_contract(self.project, ["test_app.py"], ["unit"])
        charter.submit_project_plan(self.project, "C", "m", "work", ["ship"], [])
        charter.submit_execution_plan(self.project, "C", "w", ["write"], ["app.py"], [])
        charter.issue_implementation_charter(self.project, "C", "m", ["write"], {"required_checks": ["docs"]})
        self.assertFalse(self.verify(completed_checks=["docs"])["commit_allowed"])
        self.assertTrue(self.verify(completed_checks=["unit", "docs"])["commit_allowed"])
        self.test.unlink()
        self.assertFalse(self.verify(completed_checks=["unit", "docs"])["commit_allowed"])

    def test_project_plan_change_requires_new_execution_plan(self):
        charter.submit_project_plan(self.project, "C", "m", "work", ["ship"], [])
        charter.submit_execution_plan(self.project, "C", "w", ["write"], ["app.py"], [])
        charter.submit_project_plan(self.project, "C", "m", "work", ["amended"], [])
        with self.assertRaises(ValueError):
            charter.issue_implementation_charter(self.project, "C", "m", ["write"], {})

    def test_legacy_contract_without_metrics_and_non_python_coverage(self):
        path = self.root / "notes.txt"
        path.write_text("work")
        data = {"schema_version": integrity.CONTRACT_SCHEMA,
                "protected_files": {"notes.txt": hashlib.sha256(path.read_bytes()).hexdigest()},
                "required_checks": []}
        raw = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        data["contract_sha256"] = hashlib.sha256(raw.encode()).hexdigest()
        (self.base / "acceptance_contract.json").write_text(json.dumps(data))
        result = self.verify()
        self.assertTrue(result["commit_allowed"])
        self.assertEqual(result["checks"]["integrity_guard"]["protected_static_coverage"]["unsupported"], 1)


    def test_late_result_cannot_supersede_a_newer_rejection(self):
        started, resume = threading.Event(), threading.Event()

        def slow(*args, **kwargs):
            started.set()
            self.assertTrue(resume.wait(10))
            return subprocess.CompletedProcess([], 0, "", "")

        self.start()
        with patch.object(verify_gate.subprocess, "run", side_effect=slow), ThreadPoolExecutor(1) as pool:
            prior = pool.submit(self.verify, check_cmd=[sys.executable, "--version"])
            try:
                self.assertTrue(started.wait(10))
                self.assertFalse(self.verify(strict_review=True)["commit_allowed"])
            finally:
                resume.set()
            self.assertFalse(prior.result()["commit_allowed"])
        with self.assertRaises(ValueError):
            self.rt.transition("A", "VERIFYING", "COMMIT_ALLOWED")

    def test_authorized_ast_signal_under_charter_is_advisory_by_default(self):
        charter.submit_project_plan(self.project, "C", "m", "work", ["ship"], [])
        charter.submit_execution_plan(self.project, "C", "w", ["write"], ["app.py"], [])
        charter.issue_implementation_charter(self.project, "C", "m", ["write"],
                                             {"protected_files": ["test_app.py"]})
        self.test.write_text("assert True")
        result = self.verify(authorized_amendment=True)
        self.assertTrue(result["commit_allowed"])
        self.assertIn("trivial_assert_true_added:test_app.py", result["checks"]["charter_gate"]["advisories"])
        self.assertFalse(self.verify(authorized_amendment=True, strict_integrity=True)["commit_allowed"])


class Reporting(Project):
    def test_real_ledger_receipts_immutable_and_redacted(self):
        self.start()
        self.rt.transition("A", "VERIFYING", "COMMIT_ALLOWED", gate_policy=["A"])
        self.verify(strict_review=True)
        self.verify()
        self.verify()
        self.rt.transition("A", "VERIFYING", "COMMIT_ALLOWED")
        self.rt.transition("A", "COMMIT_ALLOWED", "COMMITTED")
        self.rt.append_event("TIME_TRAVEL_ROLLBACK", payload={"detail": "PRIVATE_SAMPLE"})
        events = Path(self.rt.events_path)
        before = events.read_bytes()
        data = reports.build_field_report_data(self.project)
        self.assertEqual(data["ledger"]["bricks_by_state"], {"COMMITTED": 1})
        self.assertEqual(data["verification"]["runs"], 3)
        self.assertEqual(data["verification"]["passed"], 2)
        self.assertEqual(data["verification"]["failed"], 1)
        self.assertEqual(data["verification"]["cache_hits"], 1)
        self.assertEqual(data["verification"]["blocked_by_gate"]["review_gate"], 1)
        self.assertEqual(data["recovery"]["rollbacks"], 1)
        self.assertEqual(data["guard_signals"]["HUMAN_GATE_PAUSED"], 1)
        out = reports.export_field_report(self.project, extended=True)
        md = Path(out["output_path"]).read_text(encoding="utf-8")
        for text in ("PRIVATE_SAMPLE", "app.py", self.project, "EV-"):
            self.assertNotIn(text, md)
        self.assertEqual(before, events.read_bytes())

    def test_mixed_sources_and_unknown_receipts(self):
        self.rt.append_event("VERIFY_PASSED", brick_id="A")
        self.verify()
        (self.base / "evidence/EV-incomplete.json").write_text("{")
        data = reports.build_field_report_data(self.project)
        self.assertEqual(data["verification"]["runs"], 2)
        self.assertEqual(data["verification"]["passed"], 1)
        self.assertEqual(data["verification"]["unknown"], 1)
        self.assertIn("mixed_verification_sources_not_summed", data["missing_data_flags"])

    def test_output_preserves_other_markdown_and_state(self):
        target = self.root / "notes.md"
        target.write_text("Personal notes")
        for path in ("notes.md", ".b2b/B2B_ORIGIN.md", ".b2b/events.jsonl"):
            with self.assertRaises(ValueError):
                reports.export_field_report(self.project, path)
        self.assertEqual(target.read_text(), "Personal notes")
        for _ in range(2):
            self.assertTrue(reports.export_field_report(self.project, "report.md")["ok"])

    def test_window_rotation_limit_and_unknown_usage(self):
        path = self.base / "mcp_usage.jsonl"
        with patch.dict(os.environ, B2B_USAGE_MAX_BYTES=str(reports.USAGE_MIN_BYTES)):
            path.write_bytes(b'{"tool":"b2b_init","ok":true}\n' * 10000)
            reports.record_mcp_usage(self.project, "b2b_verify", None, 22)
            data = reports.build_field_report_data(self.project)
            self.assertLessEqual(path.stat().st_size, reports.USAGE_MIN_BYTES)
            self.assertIn("mcp_usage_rotated", data["missing_data_flags"])
            self.assertEqual(data["mcp_usage"]["unknown_total"], 1)
            self.assertFalse(list(self.base.glob("*.tmp")))

    def test_parallel_usage_and_snapshot_marker(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda i: reports.record_mcp_usage(self.project, "b2b_status", True, i), range(24)))
        with patch.object(reports, "_stamp", side_effect=[(1,), (2,)]):
            data = reports.build_field_report_data(self.project)
        self.assertEqual(data["mcp_usage"]["calls_total"], 24)
        self.assertIn("sources_changed_during_read", data["missing_data_flags"])
        self.assertEqual(data["evidence_level"], "partial_or_missing")

    def test_rejection_and_error_counted_as_unsuccessful(self):
        self.assertFalse(self.call("verify", brick_id="A", files=["unknown.py"])["commit_allowed"])
        req = {"id": 2, "method": "tools/call", "params": {"name": "b2b_transition",
                "arguments": {"project_root": self.project, "brick_id": "A",
                              "from_state": "READY", "to_state": "COMMITTED"}}}
        self.assertTrue(mcp.handle_request(req)["result"]["isError"])
        data = reports.build_field_report_data(self.project)
        self.assertEqual(data["mcp_usage"]["errors_total"], 2)
        self.assertNotIn("unknown.py", (self.base / "mcp_usage.jsonl").read_text())

    def test_protocol_unmeasured_values_are_unknown(self):
        data = reports.build_protocol_only_report_template()
        self.assertEqual(set(data["self_reported_metrics"].values()), {"unknown"})
        self.assertEqual(data["os_family"], "unknown")


class Operations(Project):
    def test_panel_profile_recomputes_modules_preserves_preferences(self):
        profiles.save_profile_config(self.project, "lite")
        panel._save_project_config(self.root, {"profile": "pro", "mcp_default_toolset": "core"})
        self.assertEqual(profiles.load_profile_config(self.project)["requested_modules"], profiles.PROFILES["pro"])
        profiles.save_profile_config(self.project, "standard")
        self.assertEqual(profiles.load_profile_config(self.project)["mcp_default_toolset"], "core")

    def test_invalid_configuration_is_never_replaced(self):
        path = self.base / "config.json"
        path.write_bytes(b"{")
        with self.assertRaises(ValueError):
            panel._save_project_config(self.root, {"profile": "pro"})
        self.assertEqual(path.read_bytes(), b"{")

    def test_processes_preserve_disjoint_config_updates(self):
        code = ("import sys,json; from pathlib import Path; sys.path.insert(0,sys.argv[1]);"
                "from control_panel import _save_project_config;"
                "_save_project_config(Path(sys.argv[2]),json.loads(sys.argv[3]))")
        def run(data):
            subprocess.run([sys.executable, "-B", "-c", code, str(REPO / "runtime"), self.project,
                            json.dumps(data)], check=True, timeout=25)
        updates = [{"profile": "pro"}, {"usage_cap_mode": "custom", "usage_max_bytes": 524288},
                   {"mcp_default_toolset": "core"}]
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(run, updates))
        data = profiles.load_profile_config(self.project)
        for update in updates:
            self.assertEqual({key: data[key] for key in update}, update)

    def test_stdio_pinned_toolset_and_cli_precedence(self):
        panel._save_project_config(self.root, {"mcp_default_toolset": "core"})
        for flags, size in (([], 13), (["--toolset", "full"], 55)):
            proc = subprocess.run([sys.executable, "-B", str(REPO / "integrations/mcp_server.py"), *flags],
                                  input='{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n', text=True,
                                  env=dict(os.environ, B2B_OFFLINE="1", B2B_PROJECT_ROOT=self.project,
                                           B2B_MCP_TOOLSET=""), check=True, capture_output=True, timeout=20)
            self.assertEqual(len(json.loads(proc.stdout)["result"]["tools"]), size)

    def test_core_memory_gateway_read_with_registered_policy_is_read_only(self):
        with tempfile.TemporaryDirectory() as mem:
            store = GlobalMemoryStore(mem)
            gateway = MemoryGateway(store)
            gateway.register_policy(TaskMemoryPolicy(task_id="a", read_namespaces=("global",)))
            token = store.issue_task_token("a")
            before = {p: p.read_bytes() for p in Path(mem).rglob("*") if p.is_file()}
            req = {"id": 1, "method": "tools/call", "params": {"name": "b2b_memory_gateway_read",
                   "arguments": {"task_id": "a", "memory_root": mem, "task_token": token,
                                 "recent_messages": ["example"]}}}
            result = mcp.handle_request(req, toolset="core")["result"]
            self.assertFalse(result["isError"], result)
            self.assertTrue(json.loads(result["content"][0]["text"])["allowed"])
            self.assertEqual(before, {p: p.read_bytes() for p in Path(mem).rglob("*") if p.is_file()})

    def test_oversized_skill_file_and_global_budget_are_explicit(self):
        directory = self.root / "skills"
        skill = directory / "one"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("doc")
        (skill / "large.md").write_bytes(b"x" * (skill_audit.MAX_SCAN_FILE_BYTES + 1))
        result = skill_audit.audit_environment_and_skills(self.project, [str(directory)])
        self.assertEqual(result["summary"]["total_files_scanned"], 1)
        self.assertTrue(result["truncated"])
        (directory / "two").mkdir()
        with patch.object(skill_audit, "MAX_TOTAL_SCAN_FILES", 1):
            result = skill_audit.audit_environment_and_skills(self.project, [str(directory)])
        self.assertEqual(result["skills_scanned_count"], 1)
        self.assertTrue(result["truncated"])

    def test_numeric_prereleases_and_patch_gap(self):
        manifest = {"releases": [{"version": v} for v in ["5.3.1", "5.3.3", "5.4.0-rc.2", "5.4.0-rc.10"]]}
        data = update_check.compute_incremental_diff(manifest, "5.3.1", True)
        self.assertEqual(data["latest_version"], "5.4.0-rc.10")
        self.assertFalse(data["history_complete"])
        self.assertTrue(data["compare_url"].endswith("v5.3.1...v5.4.0-rc.10"))

    def test_offline_flags_and_persistent_opt_out_no_fetch(self):
        with patch.dict(os.environ, B2B_OFFLINE="", B2B_NO_UPDATE_CHECK=""), \
                patch.object(update_check, "_fetch_manifest_url") as fetch:
            for key in ("B2B_OFFLINE", "B2B_NO_UPDATE_CHECK"):
                with patch.dict(os.environ, {key: "1"}):
                    self.assertFalse(update_check.get_passive_update_notice(cache_dir=self.project)["auto_check_enabled"])
                    self.assertEqual(update_check.check_for_updates(cache_dir=self.project)["source"], "offline_skipped")
            update_check.set_auto_update_enabled(False, self.project)
            self.assertEqual(update_check.check_for_updates(cache_dir=self.project)["source"], "offline_skipped")
            self.assertEqual(self.call("check_update", offline=True, use_cache=False)["source"], "offline_skipped")
            fetch.assert_not_called()

    def test_stale_cache_not_silently_used(self):
        manifest = {"releases": [{"version": "5.4.0"}]}
        cache = update_check._cache_path(self.project)
        for age in (86401, -300):
            update_check._save_cache(cache, manifest, time.time() - age)
            self.assertIsNone(update_check._load_cache(cache, time.time()))

    def artifact(self):
        data = b"sample"
        url = "https://github.com/Gg22333/brick-by-brick/releases/download/v5.3.1/example.zip"
        item = {"tier": "runtime", "url": url, "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        manifest = {"releases": [{"version": "5.3.1", "artifacts": [item]}]}
        class Open:
            def open(self, req, timeout):
                return io.BytesIO(data)
        return manifest, Open()

    def test_download_interrupted_copy_cleans_owned_file(self):
        manifest, opener = self.artifact()
        out = self.root / "downloads"
        with patch.object(safe_download.os, "link", side_effect=OSError), \
                patch.object(safe_download.shutil, "copyfileobj", side_effect=OSError("simulated full disk")):
            with self.assertRaises(OSError):
                safe_download.download_verified_artifact(manifest, "runtime", out, opener=opener)
        self.assertEqual(list(out.iterdir()), [])

    def test_download_declared_size_and_offline_no_network(self):
        manifest, opener = self.artifact()
        out = self.root / "downloads"
        with patch.dict(os.environ, B2B_OFFLINE="1"), patch.object(safe_download.urllib.request, "build_opener") as create:
            with self.assertRaises(PermissionError):
                safe_download.download_verified_artifact(manifest, "runtime", out)
            create.assert_not_called()
        manifest["releases"][0]["artifacts"][0]["size_bytes"] += 1
        with self.assertRaises(ValueError):
            safe_download.download_verified_artifact(manifest, "runtime", out, opener=opener)
        self.assertEqual(list(out.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
