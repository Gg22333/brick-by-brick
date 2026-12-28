import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME_DIR = os.path.join(REPO_ROOT, "runtime")
INTEGRATIONS_DIR = os.path.join(REPO_ROOT, "integrations")
EXAMPLES_DIR = os.path.join(REPO_ROOT, "examples")
for p in (RUNTIME_DIR, INTEGRATIONS_DIR, EXAMPLES_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

import mcp_server  # noqa: E402
from memory_engine import MEMORY_ENGINE_VERSION, StdlibMemoryBackend  # noqa: E402


class TestV280Features(unittest.TestCase):
    def test_bi_temporal_facts_3tier_write_gate_and_cascade_invalidation(self):
        self.assertEqual(MEMORY_ENGINE_VERSION, "2.8.0")
        with tempfile.TemporaryDirectory() as tmp:
            mem = StdlibMemoryBackend(tmp)

            # Tier 3: HYPOTHETICAL rejected
            h = mem.write_fact("user", "dream", "live on moon", tier="HYPOTHETICAL", source_turn=1)
            self.assertFalse(h["persisted"])
            self.assertEqual(h["reason"], "HYPOTHETICAL_NOT_PERSISTED")

            # Tier 2: INFERRED quarantined until confirm_fact()
            inf = mem.write_fact("user", "editor", "Neovim", tier="INFERRED", source_turn=2, keywords=["editor"])
            self.assertEqual(inf["status"], "PENDING_CONFIRMATION")
            r_before = mem.retrieve(["Which editor do I use?"], current_turn=2)
            self.assertEqual(len(r_before["items"]), 0)

            conf = mem.confirm_fact(inf["fact_id"], source_turn=3)
            self.assertTrue(conf["confirmed"])
            r_after = mem.retrieve(["Which editor do I use?"], current_turn=3)
            self.assertEqual(len(r_after["items"]), 1)
            self.assertEqual(r_after["items"][0]["value"], "Neovim")

            # Bi-temporal update + Cascade Invalidation + Secret redaction
            f1 = mem.write_fact(
                "user", "db", "SQLite with ghp_1234567890abcdefghij123456",
                tier="CONFIRMED", source_turn=4, keywords=["database", "db"], inclusion_group="db_choice",
            )
            self.assertNotIn("ghp_1234567890abcdefghij123456", f1["fact"]["value"])
            self.assertIn("[REDACTED:GITHUB_TOKEN]", f1["fact"]["value"])

            f_dep = mem.write_fact(
                "project", "migration_script", "sqlite_migrate.py",
                tier="CONFIRMED", source_turn=5, keywords=["migration"], derived_from=[f1["fact_id"]],
            )
            f2 = mem.write_fact(
                "user", "db", "PostgreSQL",
                tier="CONFIRMED", source_turn=6, keywords=["database", "db"], inclusion_group="db_choice",
            )
            self.assertIn(f1["fact_id"], f2["superseded_ids"])
            self.assertIn(f_dep["fact_id"], f2["cascade_flagged_ids"])

            r_db = mem.retrieve(["database db choice"], current_turn=7)
            db_vals = [x["value"] for x in r_db["items"] if x["predicate"] == "db"]
            self.assertEqual(db_vals, ["PostgreSQL"])

    def test_alias_bm25_amem_1hop_inclusion_group_and_abstention(self):
        with tempfile.TemporaryDirectory() as tmp:
            mem = StdlibMemoryBackend(tmp)
            mem.register_alias("砖块", "brick-by-brick")

            f_a = mem.write_fact(
                "brick-by-brick", "design", "Zero third-party dependencies",
                tier="CONFIRMED", source_turn=1, keywords=["零依赖", "stdlib"], priority=3,
            )
            f_b = mem.write_fact(
                "brick-by-brick", "test_gate", "Strict ResourceWarning unittest gate",
                tier="CONFIRMED", source_turn=2, keywords=["unittest", "gate"], links=[f_a["fact_id"]],
            )

            # Query using Chinese alias triggers f_a directly and expands f_b via reverse 1-hop link
            res = mem.retrieve(["介绍一下砖块的零依赖原则"], current_turn=5, expand_1hop=True)
            self.assertFalse(res["abstained"])
            ids = {x["fact_id"] for x in res["items"] + res["expanded_1hop"]}
            self.assertIn(f_a["fact_id"], ids)
            self.assertIn(f_b["fact_id"], ids)

            # Abstention on unrelated query
            unk = mem.retrieve(["unicorn_quantum_banana_999"], current_turn=6)
            self.assertTrue(unk["abstained"])
            self.assertEqual(unk["items"], [])

    def test_thread_stack_lessons_and_near_end_reanchor(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, ".b2b"), exist_ok=True)
            with open(os.path.join(tmp, ".b2b", "B2B_ORIGIN.md"), "w", encoding="utf-8", newline="\n") as f:
                f.write("# B2B_ORIGIN\n- Stay concise and grounded.\n")

            mem = StdlibMemoryBackend(tmp)
            mem.update_session_blackboard(mode="debugging", tone_notes="direct", turn_count=4)
            mem.push_thread("main_bug", anchor_summary="Fixing Windows lock", turn_num=4)
            mem.push_thread("coffee_break", anchor_summary="Espresso chat", turn_num=6)
            popped = mem.pop_thread()
            self.assertEqual(popped["closed_thread"]["topic"], "coffee_break")
            self.assertEqual(popped["active_thread"]["topic"], "main_bug")

            l1 = mem.record_lesson("Always use newline='\\n' on Windows", tags=["windows"])
            l2 = mem.record_lesson("Always use newline='\\n' on Windows", tags=["windows"])
            self.assertFalse(l1["deduplicated"])
            self.assertTrue(l2["deduplicated"])
            self.assertTrue(os.path.isfile(l1["lessons_md"]))

            anchor = mem.render_near_end_anchor(["Fixing Windows lock"], turn_num=8, reanchor_interval=8)
            self.assertTrue(anchor["triggered"])
            self.assertIn("interval_8", anchor["reasons"])
            self.assertIn("Stay concise and grounded.", anchor["anchor_text"])
            self.assertIn("Always use newline='\\n' on Windows", anchor["anchor_text"])

    def test_30_turn_memory_benchmark_passes(self):
        proc = subprocess.run(
            [sys.executable, "-B", os.path.join(EXAMPLES_DIR, "demo_memory_benchmark.py")],
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
        self.assertIn('"all_passed": true', proc.stdout)

    def test_mcp_v280_28_tools_and_cli_memory_commands(self):
        self.assertTrue(mcp_server.SERVER_VERSION.startswith(("2.", "3.", "4.", "5.")))
        self.assertGreaterEqual(len(mcp_server.TOOLS), 28)
        names = {t["name"] for t in mcp_server.TOOLS}
        for req in (
            "b2b_mem_write_fact",
            "b2b_mem_retrieve",
            "b2b_mem_thread",
            "b2b_mem_record_lesson",
            "b2b_mem_reanchor",
        ):
            self.assertIn(req, names)

        with tempfile.TemporaryDirectory() as tmp:
            w = mcp_server.dispatch_tool(
                "b2b_mem_write_fact",
                {
                    "project_root": tmp,
                    "subject": "user",
                    "predicate": "lang",
                    "value": "Python 3",
                    "tier": "CONFIRMED",
                    "keywords": ["python", "language"],
                },
            )
            self.assertTrue(w["persisted"])
            r = mcp_server.dispatch_tool(
                "b2b_mem_retrieve",
                {"project_root": tmp, "recent_messages": ["Which python language do I use?"]},
            )
            self.assertEqual(len(r["items"]), 1)
            th = mcp_server.dispatch_tool(
                "b2b_mem_thread",
                {"project_root": tmp, "action": "push", "topic": "v280", "turn_num": 1},
            )
            self.assertEqual(th["active_thread"]["topic"], "v280")
            ls = mcp_server.dispatch_tool(
                "b2b_mem_record_lesson",
                {"project_root": tmp, "rule": "Never skip strict ResourceWarning gate", "tags": ["qa"]},
            )
            self.assertTrue(ls["recorded"])
            an = mcp_server.dispatch_tool(
                "b2b_mem_reanchor",
                {"project_root": tmp, "recent_messages": ["python"], "turn_num": 8},
            )
            self.assertTrue(an["triggered"])

            # CLI smoke test
            cli_proc = subprocess.run(
                [
                    sys.executable, "-B", os.path.join(RUNTIME_DIR, "b2b_runtime.py"),
                    "mem-retrieve", "--root", tmp, "--messages", "python language",
                ],
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(cli_proc.returncode, 0, msg=cli_proc.stderr)
            self.assertEqual(len(json.loads(cli_proc.stdout)["items"]), 1)


if __name__ == "__main__":
    unittest.main()
