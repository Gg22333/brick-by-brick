import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME_DIR = os.path.join(REPO_ROOT, "runtime")
INTEGRATIONS_DIR = os.path.join(REPO_ROOT, "integrations")
EXAMPLES_DIR = os.path.join(REPO_ROOT, "examples")
for p in (RUNTIME_DIR, INTEGRATIONS_DIR, EXAMPLES_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

from host_adapters import generate_host_adapters, list_supported_hosts
from ledger_runtime import LedgerRuntime
from open_archive import (
    MANIFEST_NAME,
    OPEN_ARCHIVE_SCHEMA,
    export_open_archive,
    import_open_archive,
    inspect_open_archive,
)
from recipes import apply_recipe, get_recipe, list_recipes
from replay_engine import compare_replay_with_state, export_replay_report, replay_ledger
import mcp_server
import quickstart_60s


class TestV300Features(unittest.TestCase):
    def test_open_archive_export_redaction_import_and_security(self):
        with tempfile.TemporaryDirectory(prefix="b2b_v300_arch_") as tmp:
            host_a = os.path.join(tmp, "host_a")
            host_b = os.path.join(tmp, "host_b")
            os.makedirs(host_a, exist_ok=True)
            apply_recipe(host_a, "course_study_pack", project_name="Physics101")

            # Add a state file containing a fake secret to verify redaction-on-export
            fake_key = "sk-" + "A1B2C3D4E5F6G7H8I9J0K1L2M3N4O5P6"
            with open(os.path.join(host_a, "B2B_STATE.md"), "w", encoding="utf-8", newline="\n") as f:
                f.write(f"# State\nAPI_KEY={fake_key}\n")
            # Add a .env file that must never be exported
            with open(os.path.join(host_a, ".b2b", ".env"), "w", encoding="utf-8", newline="\n") as f:
                f.write(f"SECRET={fake_key}\n")

            rt = LedgerRuntime(host_a, auto_reconcile=True)
            rt.append_event("BRICK_STARTED", brick_id="T01", state_from="READY", state_to="RUNNING")
            rt.transition("T01", "RUNNING", "VERIFYING")
            rt.transition("T01", "VERIFYING", "COMMIT_ALLOWED")
            rt.transition("T01", "COMMIT_ALLOWED", "COMMITTED")

            out_zip = os.path.join(tmp, "portable.b2b-archive.zip")
            exp = export_open_archive(host_a, out_zip, source_host="cursor", redact=True)
            self.assertEqual(exp["schema_version"], OPEN_ARCHIVE_SCHEMA)
            self.assertGreaterEqual(exp["redacted_file_count"], 1)

            manifest = inspect_open_archive(out_zip)
            self.assertEqual(manifest["source_host"], "cursor")
            self.assertIn("T01", manifest["completed_bricks"])
            archived_paths = {item["path"] for item in manifest["files"]}
            self.assertNotIn(".b2b/.env", archived_paths)

            imp = import_open_archive(out_zip, host_b, target_host="gemini_cli")
            self.assertTrue(imp["ledger_chain_ok"])
            self.assertEqual(imp["origin_sha256"], exp["origin_sha256"])

            with open(os.path.join(host_b, "B2B_STATE.md"), "r", encoding="utf-8") as f:
                restored_state = f.read()
            self.assertNotIn(fake_key, restored_state)
            self.assertIn("[REDACTED", restored_state)

            # Zip-Slip & tamper check must fail closed
            evil_zip = os.path.join(tmp, "evil.zip")
            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr(MANIFEST_NAME, json.dumps({"schema_version": OPEN_ARCHIVE_SCHEMA, "files": []}))
                zf.writestr("../escape.txt", "pwned")
            with self.assertRaises(ValueError):
                import_open_archive(evil_zip, os.path.join(tmp, "host_evil"))

    def test_multi_host_adapters_idempotent_and_preserves_custom_content(self):
        with tempfile.TemporaryDirectory(prefix="b2b_v300_hosts_") as tmp:
            self.assertIn("claude_code", list_supported_hosts())
            claude_md = os.path.join(tmp, "CLAUDE.md")
            with open(claude_md, "w", encoding="utf-8", newline="\n") as f:
                f.write("# My Custom Rules\nKeep my custom note intact.\n")

            res1 = generate_host_adapters(tmp, hosts=("all",), project_name="DemoRepo", profile="pro")
            self.assertGreaterEqual(len(res1["files"]), 7)
            self.assertTrue(os.path.isfile(os.path.join(tmp, "AGENTS.md")))
            self.assertTrue(os.path.isfile(os.path.join(tmp, ".cursor", "rules", "brick-by-brick.mdc")))
            self.assertTrue(os.path.isfile(os.path.join(tmp, ".claude", "settings.json")))
            self.assertTrue(os.path.isfile(os.path.join(tmp, "GEMINI.md")))
            self.assertTrue(os.path.isfile(os.path.join(tmp, ".github", "copilot-instructions.md")))

            # Re-run with different profile: must update in place without duplicating markers or losing user text
            generate_host_adapters(tmp, hosts=("claude_code",), project_name="DemoRepo", profile="lite")
            with open(claude_md, "r", encoding="utf-8") as f:
                content = f.read()
            self.assertIn("Keep my custom note intact.", content)
            self.assertIn("profile=`lite`", content)
            self.assertEqual(content.count("B2B:HOST_ADAPTER:START"), 1)

    def test_offline_deterministic_replay_time_slice_and_parity(self):
        with tempfile.TemporaryDirectory(prefix="b2b_v300_replay_") as tmp:
            apply_recipe(tmp, "large_refactor", project_name="CoreRefactor")
            rt = LedgerRuntime(tmp, auto_reconcile=True)
            e1 = rt.append_event("BRICK_STARTED", brick_id="T01", state_from="READY", state_to="RUNNING")
            rt.transition("T01", "RUNNING", "VERIFYING")
            rt.transition("T01", "VERIFYING", "COMMIT_ALLOWED")
            e2 = rt.transition("T01", "COMMIT_ALLOWED", "COMMITTED")
            rt.append_event("BRICK_STARTED", brick_id="T02", state_from="READY", state_to="RUNNING")

            rep_mid = replay_ledger(tmp, up_to_seq=e1["seq"])
            self.assertTrue(rep_mid["chain_ok"])
            self.assertEqual(rep_mid["brick_states"]["T01"], "RUNNING")
            self.assertNotIn("T02", rep_mid["brick_states"])

            rep_full = replay_ledger(tmp)
            self.assertEqual(rep_full["brick_states"]["T01"], "COMMITTED")
            self.assertEqual(rep_full["brick_states"]["T02"], "RUNNING")
            self.assertGreater(rep_full["replayed_events"], e2["seq"] - 1)

            parity = compare_replay_with_state(tmp)
            self.assertTrue(parity["matches"])
            self.assertEqual(parity["mismatches"], [])

            report = export_replay_report(tmp)
            self.assertTrue(os.path.isfile(report["report_path"]))
            self.assertTrue(report["matches_live"])

    def test_scenario_recipes_library_and_60s_quickstart(self):
        recipes = list_recipes()
        self.assertEqual(len(recipes), 5)
        names = {r["name"] for r in recipes}
        self.assertEqual(
            names,
            {
                "large_refactor",
                "batch_io_etl",
                "long_research_report",
                "fullstack_webapp_release",
                "course_study_pack",
            },
        )
        r = get_recipe("batch_io_etl")
        self.assertEqual(r["profile"], "standard")

        qs = quickstart_60s.run_quickstart()
        self.assertTrue(qs["all_passed"], f"Quickstart failed: {qs}")

    def test_mcp_v300_37_tools_and_cli_commands(self):
        self.assertIn(mcp_server.SERVER_VERSION, ("3.0.0", "3.1.0", "3.2.0", "3.3.0", "3.4.0", "3.5.0", "4.0.0", "5.0.0", "5.1.0", "5.1.1", "5.1.2", "5.1.3", "5.1.4", "5.1.5", "5.1.6", "5.1.7", "5.1.8", "5.2.0", "5.2.1", "5.2.2", "5.3.0"))
        tool_names = {t["name"] for t in mcp_server.TOOLS}
        self.assertGreaterEqual(len(mcp_server.TOOLS), 37)
        for expected in (
            "b2b_archive_export",
            "b2b_archive_import",
            "b2b_emit_hosts",
            "b2b_replay",
            "b2b_recipe",
        ):
            self.assertIn(expected, tool_names)

        with tempfile.TemporaryDirectory(prefix="b2b_v300_cli_") as tmp:
            cli = os.path.join(RUNTIME_DIR, "b2b_runtime.py")
            r_list = subprocess.run(
                [sys.executable, "-B", cli, "recipe-list"],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(len(json.loads(r_list.stdout)), 5)

            r_apply = subprocess.run(
                [sys.executable, "-B", cli, "recipe-apply", "--root", tmp, "--recipe", "course_study_pack"],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(json.loads(r_apply.stdout)["recipe"], "course_study_pack")

            r_hosts = subprocess.run(
                [sys.executable, "-B", cli, "emit-hosts", "--root", tmp, "--hosts", "agents_md,cursor"],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("AGENTS.md", json.loads(r_hosts.stdout)["files"])

            r_replay = subprocess.run(
                [sys.executable, "-B", cli, "replay", "--root", tmp, "--write-report"],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertTrue(json.loads(r_replay.stdout)["chain_ok"])

            # Verify MCP dispatch works for b2b_recipe and b2b_replay
            mcp_res = mcp_server.dispatch_tool("b2b_recipe", {"action": "list"})
            self.assertEqual(len(mcp_res["recipes"]), 5)
            mcp_rep = mcp_server.dispatch_tool("b2b_replay", {"project_root": tmp})
            self.assertTrue(mcp_rep["chain_ok"])


if __name__ == "__main__":
    unittest.main()
