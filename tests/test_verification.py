import hashlib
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
from verify_gate import verify_brick


class TestVerification(unittest.TestCase):
    def test_verify_pass_reject_and_traversal(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "ok.txt")
            with open(p, "w", encoding="utf-8") as f:
                f.write("SAFE")
            rec = verify_brick(d, "T01", ["ok.txt"], forbid_regex=r"FORBIDDEN")
            self.assertTrue(rec["commit_allowed"])
            rec_esc = verify_brick(d, "T01", ["../etc/passwd"])
            self.assertFalse(rec_esc["commit_allowed"])
            rec_sh = verify_brick(d, "T01", ["ok.txt"], check_cmd="echo hi", allow_shell=False)
            self.assertFalse(rec_sh["commit_allowed"])

    def test_cli_verify_origin_sha256_does_not_enable_shell(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, ".b2b"), exist_ok=True)
            origin_path = os.path.join(d, ".b2b", "B2B_ORIGIN.md")
            with open(origin_path, "wb") as f:
                f.write(b"ORIGIN_V210")
            origin_sha = hashlib.sha256(b"ORIGIN_V210").hexdigest()[:12]
            with open(os.path.join(d, "ok.txt"), "w", encoding="utf-8") as f:
                f.write("SAFE")

            proc = subprocess.run(
                [
                    sys.executable, "-B", CLI_SCRIPT, "verify", d,
                    "--brick", "T01",
                    "--files", "ok.txt",
                    "--check-cmd", "echo hi",
                    "--origin-sha256", origin_sha,
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 2)
            rec = json.loads(proc.stdout)
            self.assertFalse(rec["commit_allowed"])
            self.assertTrue(rec["checks"]["origin_sha256"]["ok"])
            self.assertFalse(rec["cmd_result"]["ok"])

    def test_content_addressed_cache_hit_invalidation_and_force(self):
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "app.py")
            counter = os.path.join(d, "runs.txt")
            with open(target, "w", encoding="utf-8") as f:
                f.write("x = 1\n")

            cmd = [
                sys.executable, "-B", "-c",
                f"p={counter!r}; n=int(open(p).read()) if __import__('os').path.exists(p) else 0; open(p,'w').write(str(n+1))",
            ]

            r1 = verify_brick(d, "T01", ["app.py"], check_cmd=cmd)
            self.assertTrue(r1["commit_allowed"])
            self.assertFalse(r1["cache_hit"])
            self.assertTrue(len(r1["input_hash"]) == 64)
            with open(counter, "r", encoding="utf-8") as f:
                self.assertEqual(int(f.read()), 1)

            # Identical inputs -> cache hit, check_cmd skipped
            r2 = verify_brick(d, "T01", ["app.py"], check_cmd=cmd)
            self.assertTrue(r2["commit_allowed"])
            self.assertTrue(r2["cache_hit"])
            self.assertEqual(r2["input_hash"], r1["input_hash"])
            with open(counter, "r", encoding="utf-8") as f:
                self.assertEqual(int(f.read()), 1)

            # force=True -> bypasses cache and re-runs check_cmd
            r3 = verify_brick(d, "T01", ["app.py"], check_cmd=cmd, force=True)
            self.assertTrue(r3["commit_allowed"])
            self.assertFalse(r3["cache_hit"])
            with open(counter, "r", encoding="utf-8") as f:
                self.assertEqual(int(f.read()), 2)

            # Mutating file content changes input_hash and invalidates cache
            with open(target, "w", encoding="utf-8") as f:
                f.write("x = 2\n")
            r4 = verify_brick(d, "T01", ["app.py"], check_cmd=cmd)
            self.assertTrue(r4["commit_allowed"])
            self.assertFalse(r4["cache_hit"])
            self.assertNotEqual(r4["input_hash"], r1["input_hash"])
            with open(counter, "r", encoding="utf-8") as f:
                self.assertEqual(int(f.read()), 3)


if __name__ == "__main__":
    unittest.main()
