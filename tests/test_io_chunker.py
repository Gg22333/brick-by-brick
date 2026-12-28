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
from io_chunker import (  # noqa: E402
    check_budget_admission,
    commit_chunk_output,
    next_chunk,
    reduce_outputs,
    slice_input,
)
from ledger_runtime import LedgerRuntime  # noqa: E402


class TestIOChunkerAndBudget(unittest.TestCase):
    def test_slice_resumable_cursor_and_reduce_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = "\n\n".join(f"Section {i}: " + ("alpha " * 30) for i in range(1, 7))
            src = os.path.join(tmp, "large_doc.md")
            with open(src, "w", encoding="utf-8") as f:
                f.write(doc)

            meta = slice_input(tmp, "large_doc.md", "doc_batch", max_chars=300, overlap_chars=40)
            self.assertGreaterEqual(meta["total_chunks"], 3)
            self.assertTrue(os.path.isfile(meta["manifest_path"]))

            # Incomplete reduce must Fail-Closed
            with self.assertRaises(ValueError) as ctx:
                reduce_outputs(tmp, "doc_batch", "release/final.md")
            self.assertIn("incomplete manifest", str(ctx.exception))

            # Process chunks one by one via resumable cursor
            seen = []
            while True:
                cur = next_chunk(tmp, "doc_batch")
                if cur["done"]:
                    break
                ch = cur["chunk"]
                seen.append(ch["chunk_id"])
                commit_chunk_output(
                    tmp,
                    "doc_batch",
                    ch["chunk_id"],
                    output_content=f"[PROCESSED {ch['chunk_id']}] len={ch['char_len']}",
                    idempotency_key=f"doc_batch:{ch['chunk_id']}",
                )
            self.assertEqual(len(seen), meta["total_chunks"])

            # Reduce succeeds and writes exact target artifact
            red = reduce_outputs(tmp, "doc_batch", "release/final.md", separator="\n")
            self.assertEqual(red["chunks_assembled"], meta["total_chunks"])
            out_path = os.path.join(tmp, "release", "final.md")
            self.assertTrue(os.path.isfile(out_path))
            with open(out_path, "r", encoding="utf-8") as f:
                assembled = f.read()
            self.assertIn("[PROCESSED chunk_0001]", assembled)
            self.assertIn(f"[PROCESSED chunk_{meta['total_chunks']:04d}]", assembled)

    def test_reduce_fails_closed_on_tampered_chunk_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "in.txt")
            with open(src, "w", encoding="utf-8") as f:
                f.write("line1\nline2\nline3\n")
            slice_input(tmp, "in.txt", "m1", max_chars=100, overlap_chars=0)
            cur = next_chunk(tmp, "m1")
            c_res = commit_chunk_output(tmp, "m1", cur["chunk"]["chunk_id"], output_content="clean output")

            # Tamper with committed chunk output on disk
            with open(os.path.join(tmp, c_res["output_path"]), "w", encoding="utf-8") as f:
                f.write("TAMPERED OUTPUT")

            with self.assertRaises(ValueError) as ctx:
                reduce_outputs(tmp, "m1", "release/out.txt")
            self.assertIn("FAIL_CLOSED", str(ctx.exception))

    def test_slice_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                slice_input(tmp, "../etc/passwd", "bad_m")

    def test_budget_admission_admit_warn_and_reject(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "in.txt")
            with open(src, "w", encoding="utf-8") as f:
                f.write("hello world\n")
            slice_input(tmp, "in.txt", "b1", max_chars=100, overlap_chars=0)

            # Under 80% -> ADMIT
            r1 = check_budget_admission(tmp, planned_bytes=500, max_bytes=1000, max_retries=5)
            self.assertEqual(r1["decision"], "ADMIT")
            self.assertTrue(r1["admitted"])

            # Commit 850 bytes -> >= 80% -> BACKPRESSURE_WARN
            commit_chunk_output(tmp, "b1", "chunk_0001", output_content="x" * 850)
            r2 = check_budget_admission(tmp, planned_bytes=0, max_bytes=1000, max_retries=5)
            self.assertEqual(r2["decision"], "BACKPRESSURE_WARN")
            self.assertTrue(r2["admitted"])

            # Planned + used > max_bytes -> REJECT_OVER_BUDGET
            r3 = check_budget_admission(tmp, planned_bytes=200, max_bytes=1000, max_retries=5)
            self.assertEqual(r3["decision"], "REJECT_OVER_BUDGET")
            self.assertFalse(r3["admitted"])

            # Retry budget exhaustion also rejects
            rt = LedgerRuntime(tmp)
            rt.transition("T01", "READY", "RUNNING")
            rt.transition("T01", "RUNNING", "FAILED")
            r4 = check_budget_admission(tmp, planned_retries=1, max_bytes=100_000, max_retries=1)
            self.assertEqual(r4["decision"], "REJECT_OVER_BUDGET")
            self.assertFalse(r4["admitted"])

    def test_mcp_exposes_and_executes_io_and_budget_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "big.txt"), "w", encoding="utf-8") as f:
                f.write("Part A\n\nPart B\n")
            reqs = [
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "b2b_io_slice",
                        "arguments": {"project_root": tmp, "source_path": "big.txt", "manifest_id": "mcp_io", "max_chars": 100, "overlap_chars": 0},
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "b2b_io_next", "arguments": {"project_root": tmp, "manifest_id": "mcp_io"}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "b2b_io_commit",
                        "arguments": {"project_root": tmp, "manifest_id": "mcp_io", "chunk_id": "chunk_0001", "output_content": "done A+B"},
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {
                        "name": "b2b_io_reduce",
                        "arguments": {"project_root": tmp, "manifest_id": "mcp_io", "target_output_path": "release/merged.txt"},
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "tools/call",
                    "params": {"name": "b2b_budget_check", "arguments": {"project_root": tmp, "max_bytes": 10000}},
                },
            ]
            stdin = io.StringIO("\n".join(json.dumps(r) for r in reqs) + "\n")
            stdout = io.StringIO()
            mcp_server.serve_stdio(stdin=stdin, stdout=stdout)
            resps = [json.loads(line) for line in stdout.getvalue().strip().splitlines()]
            names = {t["name"] for t in resps[0]["result"]["tools"]}
            self.assertGreaterEqual(len(names), 16)
            self.assertTrue({"b2b_io_slice", "b2b_io_next", "b2b_io_commit", "b2b_io_reduce", "b2b_budget_check"}.issubset(names))
            self.assertEqual(json.loads(resps[4]["result"]["content"][0]["text"])["chunks_assembled"], 1)
            self.assertEqual(json.loads(resps[5]["result"]["content"][0]["text"])["decision"], "ADMIT")


if __name__ == "__main__":
    unittest.main()
