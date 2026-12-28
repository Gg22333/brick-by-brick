import json
import os
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "runtime"))
sys.path.insert(0, os.path.join(REPO_ROOT, "integrations"))

import mcp_server  # noqa: E402
from dashboard_export import export_dashboard  # noqa: E402
from io_chunker import check_budget_admission, slice_input  # noqa: E402
from lease_backend import LocalFileLeaseBackend  # noqa: E402
from ledger_runtime import LedgerRuntime  # noqa: E402
from project_init import init_project  # noqa: E402
from scheduler import (  # noqa: E402
    evaluate_meta_lineage,
    load_plan,
    plan_next,
    replan_split_brick,
    save_plan,
)
from verify_gate import verify_brick  # noqa: E402


class TestV260Features(unittest.TestCase):
    def test_project_init_detects_stack_and_installs_hooks(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "pyproject.toml"), "w", encoding="utf-8", newline="\n") as f:
                f.write("[project]\nname='demo'\n")
            res = init_project(tmp, project_name="demo-py", execution_mode="wave", install_hooks=True)
            self.assertTrue(res["initialized"])
            self.assertEqual(res["project_type"], "python")
            self.assertEqual(res["execution_mode"], "wave")
            self.assertEqual(len(res["origin_sha256"]), 12)
            self.assertTrue(os.path.isfile(res["origin_path"]))
            self.assertTrue(os.path.isfile(res["plan_path"]))
            self.assertEqual(len(res["installed_hooks"]), 1)
            self.assertTrue(os.path.isfile(res["installed_hooks"][0]))

            # Guard against accidental overwrite without force=True
            with self.assertRaises(FileExistsError):
                init_project(tmp, project_name="demo-py")

    def test_offline_html_dashboard_export_with_cost_and_xss_escaping(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_project(tmp, project_name="<script>alert(1)</script>")
            rt = LedgerRuntime(tmp)
            rt.append_event(
                "LLM_STEP",
                brick_id="T01",
                payload={"cost_meta": {"input_tokens": 1200, "output_tokens": 300, "cost_usd": 0.0125}},
            )
            dash = export_dashboard(tmp)
            self.assertTrue(dash["chain_ok"])
            self.assertEqual(dash["total_tokens"], 1500)
            self.assertAlmostEqual(dash["total_cost_usd"], 0.0125, places=4)
            with open(dash["dashboard_path"], "r", encoding="utf-8") as f:
                html_txt = f.read()
            self.assertIn("prefers-color-scheme: dark", html_txt)
            self.assertNotIn("<script>alert(1)</script>", html_txt)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html_txt)
            self.assertNotIn("https://cdn.", html_txt)

    def test_external_verifier_standardized_json_receipt_and_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "release"), exist_ok=True)
            with open(os.path.join(tmp, "release", "index.html"), "w", encoding="utf-8", newline="\n") as f:
                f.write("<!doctype html><html><body>OK</body></html>\n")

            pass_cmd = [
                sys.executable,
                "-c",
                'import json; print(json.dumps({"verdict":"PASS","evidence_hash":"abc123","artifacts":["shot.png"],"summary_tail":"0 errors"}))',
            ]
            v1 = verify_brick(
                tmp,
                "T01",
                ["release/index.html"],
                external_verifiers=[{"name": "browser-check", "cmd": pass_cmd}],
            )
            self.assertTrue(v1["commit_allowed"])
            self.assertFalse(v1["cache_hit"])
            self.assertEqual(v1["external_verifiers"]["browser-check"]["receipt"]["verdict"], "PASS")

            # Second identical run hits cache
            v2 = verify_brick(
                tmp,
                "T01",
                ["release/index.html"],
                external_verifiers=[{"name": "browser-check", "cmd": pass_cmd}],
            )
            self.assertTrue(v2["commit_allowed"])
            self.assertTrue(v2["cache_hit"])

            # FAIL verdict in JSON receipt blocks commit even if exit code is 0
            fail_cmd = [
                sys.executable,
                "-c",
                'import json; print(json.dumps({"verdict":"FAIL","evidence_hash":"bad999","summary_tail":"overflow detected"}))',
            ]
            v_fail = verify_brick(
                tmp,
                "T02",
                ["release/index.html"],
                external_verifiers=[{"name": "browser-check", "cmd": fail_cmd}],
            )
            self.assertFalse(v_fail["commit_allowed"])
            self.assertEqual(v_fail["verdict"], "REJECTED")

    def test_multi_format_io_slicing_csv_and_jsonl_plus_token_cost_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "data.csv")
            rows = ["id,name,score\n"] + [f"{i},user_{i},{i * 10}\n" for i in range(1, 20)]
            with open(csv_path, "w", encoding="utf-8", newline="\n") as f:
                f.writelines(rows)

            res_csv = slice_input(tmp, "data.csv", "m_csv", max_chars=80, mode="auto")
            self.assertEqual(res_csv["slice_mode"], "csv")
            self.assertGreater(res_csv["total_chunks"], 2)
            # Every CSV chunk must start with the header row
            chunks_dir = os.path.join(tmp, ".b2b", "io", "m_csv", "chunks")
            for fn in sorted(os.listdir(chunks_dir)):
                with open(os.path.join(chunks_dir, fn), "r", encoding="utf-8") as f:
                    first_line = f.readline().strip()
                self.assertEqual(first_line, "id,name,score")

            # JSONL slicing keeps every line a valid JSON object
            jsonl_path = os.path.join(tmp, "events.jsonl")
            with open(jsonl_path, "w", encoding="utf-8", newline="\n") as f:
                for i in range(12):
                    f.write(json.dumps({"seq": i, "msg": "payload-" + str(i)}) + "\n")
            res_jl = slice_input(tmp, "events.jsonl", "m_jl", max_chars=90, mode="auto")
            self.assertEqual(res_jl["slice_mode"], "jsonl")
            self.assertGreater(res_jl["total_chunks"], 1)

            # Token & cost_usd budget admission
            rt = LedgerRuntime(tmp)
            rt.append_event(
                "LLM_CALL",
                brick_id="T01",
                payload={"cost_meta": {"input_tokens": 8000, "output_tokens": 500, "cost_usd": 0.42}},
            )
            warn = check_budget_admission(tmp, max_tokens=10000, max_cost_usd=0.50)
            self.assertEqual(warn["decision"], "BACKPRESSURE_WARN")
            self.assertTrue(warn["admitted"])

            rej = check_budget_admission(tmp, planned_tokens=2000, max_tokens=10000, planned_cost_usd=0.10, max_cost_usd=0.50)
            self.assertEqual(rej["decision"], "REJECT_OVER_BUDGET")
            self.assertFalse(rej["admitted"])

    def test_dynamic_replan_split_and_cross_repo_meta_lineage(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = {
                "execution_mode": "single",
                "bricks": [
                    {"id": "T01", "owned_paths": ["src/base/**"], "upstream_deps": {"shared_schema": "aaa111"}},
                    {"id": "T02", "deps": ["T01"], "owned_paths": ["src/big/**"]},
                    {"id": "T03", "deps": ["T02"], "owned_paths": ["src/final/**"]},
                ],
            }
            save_plan(tmp, plan)

            # Split oversized T02 into T02a -> T02b
            rp = replan_split_brick(
                tmp,
                "T02",
                [
                    {"id": "T02a", "title": "Part A", "owned_paths": ["src/big/a.py"]},
                    {"id": "T02b", "title": "Part B", "owned_paths": ["src/big/b.py"]},
                ],
            )
            self.assertTrue(rp["replanned"])
            self.assertEqual(rp["tail_brick_id"], "T02b")

            updated = load_plan(tmp)
            by_id = {b["id"]: b for b in updated["bricks"]}
            self.assertNotIn("T02", by_id)
            self.assertEqual(by_id["T02a"]["deps"], ["T01"])
            self.assertEqual(by_id["T02b"]["deps"], ["T02a"])
            self.assertEqual(by_id["T03"]["deps"], ["T02b"])

            # Cross-repo asset lineage: upstream schema hash changed -> invalidates T01, T02a, T02b, T03
            lin = evaluate_meta_lineage(tmp, {"shared_schema": "bbb222"})
            self.assertFalse(lin["in_sync"])
            self.assertEqual(lin["invalidated_bricks"], ["T01", "T02a", "T02b", "T03"])

            lin_ok = evaluate_meta_lineage(tmp, {"shared_schema": "aaa111999"})
            self.assertTrue(lin_ok["in_sync"])

    def test_pluggable_local_lease_backend_and_mcp_19_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend = LocalFileLeaseBackend(os.path.join(tmp, ".b2b"))
            ok1, meta1 = backend.acquire("brick-T01", owner_id="w1", ttl_sec=60)
            self.assertTrue(ok1)
            ok2, _ = backend.acquire("brick-T01", owner_id="w2", ttl_sec=60)
            self.assertFalse(ok2)
            st, _ = backend.release("brick-T01", owner_id="w1", token=meta1["token"])
            self.assertEqual(st, "RELEASED")

            # Verify MCP exposes 19 tools and new tools dispatch cleanly
            self.assertGreaterEqual(len(mcp_server.TOOLS), 19)
            init_res = mcp_server.dispatch_tool("b2b_init", {"project_root": tmp, "project_name": "mcp-demo"})
            self.assertTrue(init_res["initialized"])
            dash_res = mcp_server.dispatch_tool("b2b_export_dashboard", {"project_root": tmp})
            self.assertTrue(os.path.isfile(dash_res["dashboard_path"]))
            # plan_next works right after init
            pn = plan_next(tmp)
            self.assertEqual(pn["selected"][0]["id"], "T01")


if __name__ == "__main__":
    unittest.main()
