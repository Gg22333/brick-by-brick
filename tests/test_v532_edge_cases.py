#!/usr/bin/env python3
"""Boundary & acceptance edge-case tests for Brick-by-Brick v5.3 (R01–R04 + passive updates + dynamic cap)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "runtime"))
sys.path.insert(0, str(REPO_ROOT / "integrations"))

import field_report  # noqa: E402
import verify_integrity  # noqa: E402
import independent_review  # noqa: E402
import update_check  # noqa: E402
import mcp_server  # noqa: E402


class TestR01EdgeCases(unittest.TestCase):
    def test_sensitive_injection_zero_leak_and_byte_immutability(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            b2b = root / ".b2b"
            b2b.mkdir()
            events_path = b2b / "events.jsonl"
            secret_token = "sk-proj-SUPERSECRET1234567890ABCDEF"
            secret_path = "/Users/alice/top_secret_client/payroll.py"
            raw_events = [
                json.dumps({
                    "seq": 1,
                    "event_type": "VERIFY_FAILED",
                    "brick_id": "T01",
                    "state_to": "FAILED",
                    "payload": {
                        "secret": secret_token,
                        "file": secret_path,
                        "prompt": "do not leak my private prompt text",
                    },
                }),
                "{corrupt truncated json line",
            ]
            events_path.write_text("\n".join(raw_events) + "\n", encoding="utf-8", newline="\n")
            before_sha = hashlib.sha256(events_path.read_bytes()).hexdigest()

            # Create a dummy memory directory to confirm it is never touched
            mem_dir = root / "memory_store"
            mem_dir.mkdir()
            mem_file = mem_dir / "facts.jsonl"
            mem_file.write_text('{"fact":"PRIVATE_MEMORY_BODY_NEVER_READ"}\n', encoding="utf-8", newline="\n")
            mem_before = hashlib.sha256(mem_file.read_bytes()).hexdigest()

            res = field_report.export_field_report(
                str(root),
                task_category=f"api_fix {secret_token}",
            )
            md_text = Path(res["output_path"]).read_text(encoding="utf-8")

            # Zero leakage of secrets, paths, prompts, or memory bodies
            self.assertNotIn(secret_token, md_text)
            self.assertNotIn(secret_path, md_text)
            self.assertNotIn("private prompt text", md_text)
            self.assertNotIn("PRIVATE_MEMORY_BODY_NEVER_READ", md_text)

            # Corrupt/truncated line explicitly flagged
            self.assertEqual(res["evidence_level"], "partial_or_missing")
            self.assertTrue(any("corrupt" in f or "malformed" in f for f in res["missing_data_flags"]))

            # Byte-for-byte immutability of authoritative ledger and memory
            self.assertEqual(hashlib.sha256(events_path.read_bytes()).hexdigest(), before_sha)
            self.assertEqual(hashlib.sha256(mem_file.read_bytes()).hexdigest(), mem_before)

    def test_dynamic_usage_cap_and_env_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            cap, mode = field_report.resolve_dynamic_usage_cap_bytes(tmp)
            self.assertGreaterEqual(cap, field_report.USAGE_MIN_BYTES)
            self.assertIn(mode, ("dynamic_adaptive", "dynamic_default", "dynamic_low_disk"))

            old = os.environ.get("B2B_USAGE_MAX_BYTES")
            try:
                # Below min gets clamped to USAGE_MIN_BYTES
                os.environ["B2B_USAGE_MAX_BYTES"] = "1024"
                cap_low, mode_low = field_report.resolve_dynamic_usage_cap_bytes(tmp)
                self.assertEqual(cap_low, field_report.USAGE_MIN_BYTES)
                self.assertEqual(mode_low, "env_override")

                # Valid override within range
                os.environ["B2B_USAGE_MAX_BYTES"] = str(4 * 1024 * 1024)
                cap_mid, mode_mid = field_report.resolve_dynamic_usage_cap_bytes(tmp)
                self.assertEqual(cap_mid, 4 * 1024 * 1024)
                self.assertEqual(mode_mid, "env_override")
            finally:
                if old is None:
                    os.environ.pop("B2B_USAGE_MAX_BYTES", None)
                else:
                    os.environ["B2B_USAGE_MAX_BYTES"] = old

    def test_r01_six_state_outcomes_and_extended_ephemeral_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            b2b = root / ".b2b"
            b2b.mkdir()
            rows = [
                {"seq": 1, "event_id": "e1", "event_type": "DRIFT_DETECTED", "brick_id": "T01"},
                {"seq": 2, "event_id": "e1", "event_type": "DRIFT_DETECTED", "brick_id": "T01"},  # duplicate attempt
                {"seq": 3, "event_id": "e2", "event_type": "VERIFY_FAILED", "brick_id": "T01"},
                {"seq": 4, "event_id": "e3", "event_type": "SECURITY_BLOCKED", "brick_id": "T01", "payload": {"false_positive": True}},
                {"seq": 5, "event_id": "e4", "event_type": "VERIFY_PASSED", "brick_id": "T01"},
            ]
            (b2b / "events.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8", newline="\n")
            data = field_report.build_field_report_data(str(root), extended=True)
            self.assertEqual(data["ledger"]["attempts_total"], 5)
            self.assertEqual(data["ledger"]["unique_events"], 4)
            self.assertEqual(data["event_outcomes"]["detected"], 1)
            self.assertEqual(data["event_outcomes"]["blocked"], 1)
            self.assertEqual(data["event_outcomes"]["false_positive"], 1)
            self.assertEqual(data["event_outcomes"]["resolved"], 1)
            self.assertEqual(data["extended_events"][0]["report_event_id"], "RPT-001")

    def test_r02_verify_gate_auto_blocks_tampered_acceptance_contract(self):
        import verify_gate
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".b2b").mkdir()
            src = root / "app.py"
            src.write_text("x = 1\n", encoding="utf-8", newline="\n")
            test_f = root / "test_app.py"
            test_f.write_text("assert True\n", encoding="utf-8", newline="\n")
            verify_integrity.register_acceptance_contract(str(root), [str(test_f)], required_checks=[])
            # Tamper protected test file without authorization
            test_f.write_text("# tampered\n", encoding="utf-8", newline="\n")
            res = verify_gate.verify_brick(str(root), "T01", [str(src)], use_cache=False)
            self.assertFalse(res["commit_allowed"])
            self.assertIn("integrity_guard", res["checks"])


class TestR02EdgeCases(unittest.TestCase):
    def test_legitimate_parametrize_and_non_python_not_hard_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            py_test = root / "test_math.py"
            py_test.write_text(
                "import unittest\n"
                "def test_add():\n"
                "    assert 1 + 1 == 2\n"
                "    assert 2 + 2 == 4\n",
                encoding="utf-8",
                newline="\n",
            )
            js_file = root / "app.js"
            js_file.write_text("console.log('ok');\n", encoding="utf-8", newline="\n")

            verify_integrity.register_acceptance_contract(
                str(root),
                [str(py_test), str(js_file)],
                required_checks=["pytest"],
            )
            # Refactor Python test into @pytest.mark.parametrize with authorized amendment
            py_test.write_text(
                "import pytest\n"
                "@pytest.mark.parametrize('a,b,c', [(1,1,2),(2,2,4)])\n"
                "def test_add(a, b, c):\n"
                "    assert a + b == c\n",
                encoding="utf-8",
                newline="\n",
            )
            ev = verify_integrity.evaluate_verification_integrity(
                str(root),
                completed_checks=["pytest"],
                authorized_amendment=True,
                strict=False,
            )
            self.assertTrue(ev["ok"])
            self.assertEqual(ev["hard_blocks"], [])

    def test_legacy_project_without_contract_remains_compatible(self):
        with tempfile.TemporaryDirectory() as tmp:
            ev = verify_integrity.evaluate_verification_integrity(tmp, completed_checks=[], strict=False)
            self.assertTrue(ev["ok"])
            self.assertEqual(ev["hard_blocks"], [])


class TestR03EdgeCases(unittest.TestCase):
    def test_review_packet_excludes_self_eval_and_risk_acceptance_never_forges_approved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".b2b").mkdir()
            packet = independent_review.build_review_packet(
                str(root),
                brick_id="T02",
                artifact_sha256="abc123def456",
                objective_evidence={"tests_passed": True},
            )
            self.assertEqual(packet["reviewer_permissions"], "read_only")
            self.assertFalse(packet["executor_self_eval_included"])

            # Explicit risk acceptance must NOT become APPROVED
            independent_review.record_risk_acceptance(
                str(root),
                brick_id="T02",
                artifact_sha256="abc123def456",
                authorized_by="maintainer",
                reason="Low-risk docs hotfix accepted by maintainer",
            )
            gate = independent_review.evaluate_review_gate(
                str(root),
                "T02",
                "abc123def456",
                strict=False,
            )
            self.assertEqual(gate["status"], "RISK_ACCEPTED_NOT_APPROVED")
            self.assertNotEqual(gate["status"], "APPROVED")


class TestR04PassiveUpdateAndStdioSafety(unittest.TestCase):
    def test_passive_update_cache_hit_and_persistent_disable_enable(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Seed a fresh 24h cache with a newer version
            manifest = {
                "schema_version": "b2b-version-manifest-1.0",
                "releases": [
                    {"version": "5.4.0", "date": "2027-02-01", "channel": "stable", "breaking": False, "changes": {"en": ["New feature"]}},
                    {"version": "5.3.0-rc.1", "date": "2027-01-15", "channel": "prerelease", "breaking": False, "changes": {"en": ["RC"]}},
                    {"version": "5.2.2", "date": "2027-01-01", "channel": "stable", "breaking": False, "changes": {"en": ["Baseline"]}},
                ],
            }
            cpath = update_check._cache_path(tmp)
            update_check._save_cache(cpath, manifest, time.time())

            old_off = os.environ.pop("B2B_OFFLINE", None)
            old_no = os.environ.pop("B2B_NO_UPDATE_CHECK", None)
            try:
                # Default enabled -> reads cache immediately without network
                notice = update_check.get_passive_update_notice(
                    local_version="5.2.2",
                    cache_dir=tmp,
                    spawn_background=False,
                )
                self.assertTrue(notice["auto_check_enabled"])
                self.assertEqual(notice["source"], "cache")
                self.assertTrue(notice["update_available"])
                self.assertEqual(notice["latest_version"], "5.4.0")
                self.assertEqual(notice["releases_ahead"], 1)  # prerelease excluded by default
                self.assertIn("hint", notice)

                # Persistent disable -> immediately disabled, zero network
                set_res = update_check.set_auto_update_enabled(False, cache_dir=tmp)
                self.assertTrue(set_res["ok"])
                self.assertFalse(update_check.is_auto_update_enabled(cache_dir=tmp))
                notice_off = update_check.get_passive_update_notice(
                    local_version="5.2.2",
                    cache_dir=tmp,
                    spawn_background=True,
                )
                self.assertFalse(notice_off["auto_check_enabled"])
                self.assertEqual(notice_off["source"], "disabled")

                # Re-enable -> works again
                update_check.set_auto_update_enabled(True, cache_dir=tmp)
                self.assertTrue(update_check.is_auto_update_enabled(cache_dir=tmp))
            finally:
                if old_off is not None:
                    os.environ["B2B_OFFLINE"] = old_off
                if old_no is not None:
                    os.environ["B2B_NO_UPDATE_CHECK"] = old_no

    def test_missing_intermediate_history_and_prerelease_inclusion(self):
        manifest = {
            "releases": [
                {"version": "5.5.0-beta.1", "channel": "prerelease", "changes": {}},
                {"version": "5.4.0", "channel": "stable", "changes": {}},
            ]
        }
        diff_stable = update_check.compute_incremental_diff(manifest, local_version="5.1.0", include_prerelease=False)
        self.assertFalse(diff_stable["history_complete"])
        self.assertEqual(diff_stable["latest_version"], "5.4.0")

        diff_pre = update_check.compute_incremental_diff(manifest, local_version="5.1.0", include_prerelease=True)
        self.assertEqual(diff_pre["latest_version"], "5.5.0-beta.1")

    def test_mcp_stdio_zero_stdout_pollution_with_passive_update(self):
        old_off = os.environ.get("B2B_OFFLINE")
        os.environ["B2B_OFFLINE"] = "1"
        try:
            with tempfile.TemporaryDirectory() as tmp:
                in_lines = "\n".join([
                    json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize"}),
                    json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "b2b_status", "arguments": {"project_root": tmp}}}),
                    json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "b2b_check_update", "arguments": {"use_cache": False}}}),
                ]) + "\n"
                out_buf = io.StringIO()
                rc = mcp_server.serve_stdio(stdin=io.StringIO(in_lines), stdout=out_buf, toolset="core")
                self.assertEqual(rc, 0)
                frames = [json.loads(line) for line in out_buf.getvalue().splitlines() if line.strip()]
                self.assertEqual(len(frames), 3)
                status_payload = json.loads(frames[1]["result"]["content"][0]["text"])
                self.assertIn("update_notice", status_payload)
        finally:
            if old_off is None:
                os.environ.pop("B2B_OFFLINE", None)
            else:
                os.environ["B2B_OFFLINE"] = old_off


if __name__ == "__main__":
    unittest.main()
