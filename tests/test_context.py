import json
import os
import subprocess
import sys
import tempfile
import unittest

PKG_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME_DIR = os.path.join(PKG_ROOT, "runtime")
CLI_SCRIPT = os.path.join(RUNTIME_DIR, "b2b_runtime.py")
sys.path.insert(0, RUNTIME_DIR)
from context_gateway import build_context_package, build_handoff_package
from ledger_runtime import LedgerRuntime
from verify_gate import verify_brick


class TestContext(unittest.TestCase):
    def test_budget_clipping(self):
        eph = "\n".join([f"line{i}" for i in range(60)])
        pkg = build_context_package("CORE", "ACTIVE", "DEP", eph, max_chars=2000)
        self.assertIn("line59", pkg["EPHEMERAL"])
        self.assertNotIn("line0", pkg["EPHEMERAL"])

    def test_handoff_package_scoped_deps_and_budget_clipping(self):
        with tempfile.TemporaryDirectory() as d:
            rt = LedgerRuntime(d)
            with open(os.path.join(d, ".b2b", "B2B_ORIGIN.md"), "w", encoding="utf-8") as f:
                f.write(
                    "# B2B_ORIGIN\n\n"
                    "## IMMUTABLE_ANCHORS\n- Zero third-party deps\n- " + ("A" * 200) + "\n\n"
                    "## STOP_CONDITIONS\n- Halt on chain mismatch\n\n"
                    "## GATE_POLICY\n- interrupt_before: [COMMITTED]\n"
                )
            with open(os.path.join(d, ".b2b", "B2B_STATE.md"), "w", encoding="utf-8") as f:
                f.write("# B2B_STATE\n\n## DEAD_ENDS\n- bad_flag -> exit 2 -> avoid\n")

            f1 = os.path.join(d, "mod1.py")
            with open(f1, "w", encoding="utf-8") as f:
                f.write("OK = True\n")
            ev1 = verify_brick(d, "T01", ["mod1.py"])
            rt.transition("T01", "READY", "RUNNING")
            rt.transition("T01", "RUNNING", "VERIFYING")
            rt.transition("T01", "VERIFYING", "COMMIT_ALLOWED")
            rt.transition("T01", "COMMIT_ALLOWED", "COMMITTED", payload={"evidence_id": ev1["evidence_id"]})
            rt.transition("T99", "READY", "RUNNING")
            rt.transition("T99", "RUNNING", "VERIFYING")
            rt.transition("T99", "VERIFYING", "COMMIT_ALLOWED")
            rt.transition("T99", "COMMIT_ALLOWED", "COMMITTED")

            ho = build_handoff_package(d, "T02", dep_bricks=["T01"], max_chars=300)
            self.assertEqual(ho["next_brick_id"], "T02")
            self.assertEqual(ho["dep_bricks"], ["T01"])
            self.assertEqual(len(ho["DEP_FACTS"]), 1)
            self.assertEqual(ho["DEP_FACTS"][0]["brick_id"], "T01")
            self.assertEqual(ho["DEP_FACTS"][0]["files"], ["mod1.py"])
            self.assertIn("TRUNCATED_BY_GATEWAY", ho["ORIGIN_ANCHORS"])
            self.assertIn("bad_flag", ho["DEAD_ENDS"])
            self.assertTrue(os.path.isfile(ho["handoff_path"]))

            # CLI handoff smoke test
            proc = subprocess.run(
                [sys.executable, "-B", CLI_SCRIPT, "handoff", d, "--next-brick", "T02", "--deps", "T01", "--max-chars", "400"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            cli_ho = json.loads(proc.stdout)
            self.assertEqual(cli_ho["dep_bricks"], ["T01"])


if __name__ == "__main__":
    unittest.main()
