import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "integrations"))
sys.path.insert(0, os.path.join(REPO_ROOT, "integrations", "hooks"))
sys.path.insert(0, os.path.join(REPO_ROOT, "runtime"))

import mcp_server  # noqa: E402
import b2b_hook_guard  # noqa: E402
from ledger_runtime import LedgerRuntime  # noqa: E402


class TestIntegrationsAndCaseStudy(unittest.TestCase):
    def test_mcp_stdio_handshake_and_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "release"), exist_ok=True)
            with open(os.path.join(tmp, "release", "app.py"), "w", encoding="utf-8") as f:
                f.write("print('ok')\n")

            requests = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "b2b_transition",
                        "arguments": {
                            "project_root": tmp,
                            "brick_id": "T01",
                            "from_state": "READY",
                            "to_state": "RUNNING",
                            "idempotency_key": "mcp-t01-start",
                        },
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "b2b_verify",
                        "arguments": {
                            "project_root": tmp,
                            "brick_id": "T01",
                            "files": ["release/app.py"],
                        },
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {
                        "name": "b2b_checkpoint",
                        "arguments": {"project_root": tmp, "brick_id": "T01"},
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "tools/call",
                    "params": {
                        "name": "b2b_handoff",
                        "arguments": {
                            "project_root": tmp,
                            "next_brick_id": "T02",
                            "dep_bricks": ["T01"],
                        },
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "tools/call",
                    "params": {"name": "b2b_status", "arguments": {"project_root": tmp}},
                },
                {"jsonrpc": "2.0", "id": 8, "method": "unknown/method"},
            ]

            stdin = io.StringIO("\n".join(json.dumps(r) for r in requests) + "\n")
            stdout = io.StringIO()
            rc = mcp_server.serve_stdio(stdin=stdin, stdout=stdout)
            self.assertEqual(rc, 0)

            responses = [json.loads(line) for line in stdout.getvalue().strip().splitlines()]
            # notifications/initialized produces no response -> 8 responses total
            self.assertEqual(len(responses), 8)
            self.assertEqual(responses[0]["result"]["serverInfo"]["name"], "brick-by-brick-mcp")
            tool_names = {t["name"] for t in responses[1]["result"]["tools"]}
            self.assertTrue({"b2b_status", "b2b_transition", "b2b_verify", "b2b_checkpoint", "b2b_recover", "b2b_handoff"}.issubset(tool_names))

            verify_payload = json.loads(responses[3]["result"]["content"][0]["text"])
            self.assertTrue(verify_payload["commit_allowed"])

            status_payload = json.loads(responses[6]["result"]["content"][0]["text"])
            self.assertTrue(status_payload["chain_ok"])
            self.assertTrue(status_payload["projection_consistent"])
            self.assertGreaterEqual(status_payload["event_count"], 2)

            self.assertIn("error", responses[7])
            self.assertEqual(responses[7]["error"]["code"], -32601)

    def test_hook_guard_allows_clean_and_blocks_corrupted_chain(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Non-B2B project -> allow (exit 0)
            code, res = b2b_hook_guard.evaluate_guard(tmp, mode="pre-tool")
            self.assertEqual(code, 0)
            self.assertEqual(res["decision"], "allow")

            # Valid B2B project -> allow (exit 0)
            rt = LedgerRuntime(tmp)
            rt.transition("T01", "READY", "RUNNING")
            code, res = b2b_hook_guard.evaluate_guard(tmp, mode="pre-tool")
            self.assertEqual(code, 0)
            self.assertEqual(res["decision"], "allow")

            # Tamper with events.jsonl -> Fail-Closed block (exit 2)
            events_path = os.path.join(tmp, ".b2b", "events.jsonl")
            with open(events_path, "r", encoding="utf-8") as f:
                data = f.read()
            with open(events_path, "w", encoding="utf-8") as f:
                f.write(data.replace("RUNNING", "TAMPERED"))

            code, res = b2b_hook_guard.evaluate_guard(tmp, mode="pre-tool")
            self.assertEqual(code, 2)
            self.assertEqual(res["decision"], "block")
            self.assertIn("FAIL_CLOSED", res["reason"])

    def test_hook_guard_blocks_unreadable_dirty_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, ".b2b"), exist_ok=True)
            with open(os.path.join(tmp, ".b2b.lock"), "w", encoding="utf-8") as f:
                f.write("{corrupted-lock")
            code, res = b2b_hook_guard.evaluate_guard(tmp, mode="pre-tool")
            self.assertEqual(code, 2)
            self.assertEqual(res["decision"], "block")
            self.assertIn("DIRTY_LOCK", res["reason"])

    def test_demo_crash_vs_b2b_runs_cleanly(self):
        demo_path = os.path.join(REPO_ROOT, "examples", "demo_crash_vs_b2b.py")
        res = subprocess.run(
            [sys.executable, "-B", demo_path],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertIn("T02 drift blocked   : True", res.stdout)
        self.assertIn("TIME_TRAVEL_RECOVERY", res.stdout)
        self.assertIn("T02 rerun cache hit : True", res.stdout)
        self.assertIn("T03 GATE_POLICY     : paused=True", res.stdout)


if __name__ == "__main__":
    unittest.main()
