#!/usr/bin/env python3
"""Strict unit tests for R01 Field-Test Report Exporter & MCP Usage Logger."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "runtime"))
sys.path.insert(0, str(ROOT / "integrations"))

import field_report  # noqa: E402
import mcp_server  # noqa: E402


class TestFieldReport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.b2b = self.root / ".b2b"
        self.b2b.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_unknown_fields_are_not_exported_or_counted_as_success(self):
        events = [{"event_type": "BRICK_VERIFIED", "brick_id": "T01", "to_state": "unregistered_state"}]
        usage = [{"tool": "unregistered_tool", "ok": "unknown"}]
        for name, rows in (("events.jsonl", events), ("mcp_usage.jsonl", usage)):
            (self.b2b / name).write_text("\n".join(map(json.dumps, rows)) + "\n", encoding="utf-8")
        report = field_report.build_field_report_data(str(self.root))
        self.assertEqual(report["verification"]["unknown"], 1)
        self.assertEqual(report["verification"]["passed"], 0)
        self.assertEqual(report["ledger"]["bricks_by_state"], {"UNKNOWN": 1})
        self.assertEqual(report["mcp_usage"]["unknown_total"], 1)
        self.assertEqual(set(report["mcp_usage"]["by_tool"]), {"unknown"})
        self.assertNotIn("unregistered_", json.dumps(report))
        self.assertEqual(field_report.ALLOWED_TOOL_IDS, {t["name"] for t in mcp_server.TOOLS})

    def test_exact_counts_dedup_and_secret_zero_leak(self):
        secret_openai = "sk-1234567890abcdef1234567890abcdef123456"
        secret_gh = "ghp_abcdefghijklmnopqrstuvwxyz1234567890"
        private_path = "/home/alice/top_secret_repo/billing.py"

        events = [
            {
                "event_id": "e1",
                "event_type": "BRICK_TRANSITION",
                "brick_id": "T01",
                "to_state": "COMMITTED",
                "payload": {"code": "print(1)", "secret": secret_openai, "path": private_path},
            },
            # Duplicate event_id must be deduplicated
            {
                "event_id": "e1",
                "event_type": "BRICK_TRANSITION",
                "brick_id": "T01",
                "to_state": "COMMITTED",
            },
            {
                "event_id": "e2",
                "event_type": "VERIFY_PASSED",
                "brick_id": "T01",
                "payload": {"token": secret_gh},
            },
            {
                "event_id": "e3",
                "event_type": "DRIFT_DETECTED",
                "brick_id": "T02",
                "to_state": "RUNNING",
            },
            {
                "event_id": "e4",
                "event_type": "VERIFY_FAILED",
                "brick_id": "T02",
            },
            {
                "event_id": "e5",
                "event_type": "ROLLBACK_APPLIED",
                "brick_id": "T02",
            },
        ]
        ev_file = self.b2b / "events.jsonl"
        ev_file.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
        ev_before = ev_file.read_bytes()

        # Also log MCP usage
        field_report.record_mcp_usage(str(self.root), "b2b_status", True, 4.2)
        field_report.record_mcp_usage(str(self.root), "b2b_verify", False, 150.0)

        res = field_report.export_field_report(str(self.root), task_category=f"refactor {secret_openai}")
        self.assertTrue(res["ok"])
        self.assertEqual(res["summary"]["unique_events"], 5)
        self.assertEqual(res["summary"]["bricks_total"], 2)
        self.assertEqual(res["summary"]["mcp_calls_total"], 2)
        self.assertEqual(res["summary"]["unique_tools_used"], 2)
        self.assertEqual(res["missing_data_flags"], [])

        # Ledger strictly untouched
        self.assertEqual(ev_file.read_bytes(), ev_before)

        md = Path(res["output_path"]).read_text(encoding="utf-8")
        self.assertNotIn(secret_openai, md)
        self.assertNotIn(secret_gh, md)
        self.assertNotIn(private_path, md)
        self.assertNotIn("top_secret_repo", md)
        self.assertNotIn("print(1)", md)
        self.assertIn("`DRIFT_DETECTED`: `1`", md)
        self.assertIn("`ROLLBACK_APPLIED`: `1`", md)

    def test_missing_and_corrupt_logs_flagged_cleanly(self):
        # Write 1 corrupt line to events.jsonl, omit mcp_usage.jsonl
        (self.b2b / "events.jsonl").write_text("{not-valid-json\n", encoding="utf-8")
        res = field_report.export_field_report(str(self.root))
        self.assertTrue(res["ok"])
        self.assertEqual(res["evidence_level"], "partial_or_missing")
        self.assertIn("events_jsonl_corrupt_lines:1", res["missing_data_flags"])
        self.assertIn("mcp_usage_jsonl_missing", res["missing_data_flags"])

    def test_mcp_export_report_path_escape_blocked_and_usage_logged(self):
        # Path escape must fail closed
        resp_bad = mcp_server.handle_request({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "b2b_export_report",
                "arguments": {
                    "project_root": str(self.root),
                    "output_path": "../outside_escape.md",
                },
            },
        })
        self.assertTrue(resp_bad["result"]["isError"])
        self.assertFalse((self.root.parent / "outside_escape.md").exists())

        # Valid call succeeds and logs usage without args
        resp_ok = mcp_server.handle_request({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "b2b_export_report",
                "arguments": {
                    "project_root": str(self.root),
                    "task_category": "secret_arg_should_not_appear_in_usage",
                },
            },
        })
        self.assertFalse(resp_ok["result"]["isError"])
        usage_path = self.b2b / "mcp_usage.jsonl"
        self.assertTrue(usage_path.is_file())
        usage_txt = usage_path.read_text(encoding="utf-8")
        self.assertIn("b2b_export_report", usage_txt)
        self.assertNotIn("secret_arg_should_not_appear_in_usage", usage_txt)

    def test_cli_export_report(self):
        proc = subprocess.run(
            [sys.executable, "-B", str(ROOT / "runtime/b2b_runtime.py"), "export-report", str(self.root)],
            capture_output=True,
            text=True,
            check=True,
        )
        out = json.loads(proc.stdout.strip())
        self.assertTrue(out["ok"])
        self.assertTrue(Path(out["output_path"]).is_file())


if __name__ == "__main__":
    unittest.main()
