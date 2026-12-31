#!/usr/bin/env python3
"""One-command self-test for all 5 brick-by-brick v2.6.0 Heavy Armor scripts.

Runs in an isolated OS temp directory and cleans up automatically.
Exit 0 if all pass/fail assertions succeed, Exit 1 otherwise.
"""

import os
import subprocess
import sys
import tempfile

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))


def run_script(name: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", os.path.join(SCRIPTS_DIR, name), *args],
        capture_output=True,
        text=True,
    )


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="b2b_selftest_") as tmp:
        lock_f = os.path.join(tmp, ".b2b.lock")
        rel_dir = os.path.join(tmp, "release")
        snap_dir = os.path.join(tmp, "snapshots")
        os.makedirs(rel_dir)

        # 1. lock_guard.py
        assert run_script("lock_guard.py", "check", lock_f).returncode == 0
        result = run_script("lock_guard.py", "acquire", lock_f, "T01")
        assert result.returncode == 0
        token = result.stdout.strip().split("token=")[1]
        assert run_script("lock_guard.py", "check", lock_f).returncode == 1
        assert run_script("lock_guard.py", "release", lock_f, "--owner", "T01", "--token", token).returncode == 0

        # 2. pre_end_check.py (pass + leak/HTML fail)
        with open(os.path.join(rel_dir, "index.html"), "w", encoding="utf-8", newline="\n") as f:
            f.write("<html><body><h1>OK</h1></body></html>")
        assert run_script("pre_end_check.py", rel_dir).returncode == 0

        dirty = os.path.join(tmp, "dirty")
        os.makedirs(dirty)
        with open(os.path.join(dirty, "B2B_ORIGIN.md"), "w", encoding="utf-8", newline="\n") as f:
            f.write("leak")
        with open(os.path.join(dirty, "bad.html"), "w", encoding="utf-8", newline="\n") as f:
            f.write("<html><body><script>var a=1;</body></html>")
        assert run_script("pre_end_check.py", dirty).returncode == 1

        # 3. fingerprint_sign.py (dir + --file)
        r_dir = run_script("fingerprint_sign.py", rel_dir)
        assert r_dir.returncode == 0
        dir_sha = r_dir.stdout.strip().split("sha256=")[1]
        assert run_script("fingerprint_sign.py", rel_dir, "--verify", dir_sha).returncode == 0
        assert run_script("fingerprint_sign.py", rel_dir, "--verify", "000000000000").returncode == 1

        origin_f = os.path.join(tmp, "B2B_ORIGIN.md")
        with open(origin_f, "w", encoding="utf-8", newline="\n") as f:
            f.write(r"# B2B_ORIGIN" + "\n\n## IMMUTABLE_ANCHORS\n\n- FORBID_REGEX: " + r"fetch\(" + "\n")
        r_orig = run_script("fingerprint_sign.py", "--file", origin_f)
        assert r_orig.returncode == 0
        orig_sha = r_orig.stdout.strip().split(": ")[1]

        # 4. drift_diff.py (match + tamper + --scan-release ban)
        state_f = os.path.join(tmp, "B2B_STATE.md")
        with open(state_f, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"# B2B_STATE\n\n- ORIGIN_SHA256: {orig_sha}\n")
        assert run_script("drift_diff.py", origin_f, state_f, "--scan-release", rel_dir).returncode == 0

        with open(os.path.join(rel_dir, "bad_fetch.js"), "w", encoding="utf-8", newline="\n") as f:
            f.write("fetch('/api/data');\n")
        assert run_script("drift_diff.py", origin_f, state_f, "--scan-release", rel_dir).returncode == 1
        os.remove(os.path.join(rel_dir, "bad_fetch.js"))

        # 5. snapshot_ckpt.py (commit + rollback + pack)
        assert run_script("snapshot_ckpt.py", "commit", rel_dir, snap_dir).returncode == 0
        with open(os.path.join(rel_dir, "index.html"), "w", encoding="utf-8", newline="\n") as f:
            f.write("CORRUPTED")
        assert run_script("snapshot_ckpt.py", "rollback", snap_dir, rel_dir).returncode == 0
        with open(os.path.join(rel_dir, "index.html"), "r", encoding="utf-8") as f:
            assert "<h1>OK</h1>" in f.read()
        out_zip = os.path.join(tmp, "ckpt_latest.zip")
        assert run_script("snapshot_ckpt.py", "pack", rel_dir, out_zip).returncode == 0

    print("SELF_TEST: PASS (5/5 Heavy Armor scripts verified)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
