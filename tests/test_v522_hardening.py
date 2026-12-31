"""Regression & hardening tests for brick-by-brick v5.2.2:
- [P1] MCP b2b_export_dashboard & b2b_archive_export enforce project_root path boundaries.
- [P1] GlobalMemoryStore read-only audit & retrieval work on chmod 555 memory_root with zero writes / zero lock creation.
- [P1] Read-only memory audit/read Fail-Closed on pending uncommitted WAL without mutating disk.
- [P2] Cross-platform (Windows/macOS/Linux, Python 3.10-3.13) lock_guard & CI matrix guards.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_RUNTIME_DIR = os.path.join(_REPO_ROOT, "runtime")
_INTEGRATIONS_DIR = os.path.join(_REPO_ROOT, "integrations")
for _p in (_RUNTIME_DIR, _INTEGRATIONS_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import mcp_server  # noqa: E402
from memory_separation import (  # noqa: E402
    GlobalMemoryStore,
    MemoryGateway,
    MemoryVerificationAuthority,
    TaskMemoryPolicy,
    TaskWorkspace,
)
from scheduler import save_plan  # noqa: E402


class TestV522HardeningAndCrossPlatform(unittest.TestCase):
    def test_01_mcp_export_dashboard_and_archive_block_path_escape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = os.path.join(tmp, "proj")
            os.makedirs(proj, exist_ok=True)
            save_plan(proj, {
                "project_name": "p", "execution_mode": "single",
                "bricks": [{"id": "T01", "title": "A", "deps": [], "owned_paths": ["a.py"]}],
            })

            escaped_html = os.path.join(tmp, "escaped_dashboard.html")
            with self.assertRaisesRegex(ValueError, "Path escapes project root"):
                mcp_server.dispatch_tool("b2b_export_dashboard", {
                    "project_root": proj, "output_path": escaped_html,
                })
            self.assertFalse(os.path.exists(escaped_html))

            escaped_zip = os.path.join(tmp, "escaped_archive.zip")
            with self.assertRaisesRegex(ValueError, "Path escapes project root"):
                mcp_server.dispatch_tool("b2b_archive_export", {
                    "project_root": proj, "output_zip_path": escaped_zip,
                })
            self.assertFalse(os.path.exists(escaped_zip))

            # In-root exports still succeed cleanly
            ok_dash = mcp_server.dispatch_tool("b2b_export_dashboard", {
                "project_root": proj, "output_path": ".b2b/custom_dash.html",
            })
            self.assertTrue(os.path.isfile(ok_dash["dashboard_path"]))

            ok_arch = mcp_server.dispatch_tool("b2b_archive_export", {
                "project_root": proj, "output_zip_path": ".b2b/custom_archive.zip",
            })
            self.assertTrue(os.path.isfile(ok_arch["archive_path"]))

    def test_02_memory_audit_and_gateway_read_succeed_on_readonly_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mem_root = os.path.join(tmp, "mem")
            tasks_root = os.path.join(tmp, "tasks")
            store = GlobalMemoryStore(mem_root)
            auth = MemoryVerificationAuthority(store)
            gw = MemoryGateway(store)
            tok = store.save_acl_policy(TaskMemoryPolicy(
                task_id="reader_t", read_namespaces=("global",), write_namespaces=("global",), can_promote=True
            ))["task_token"]

            tw = TaskWorkspace(tasks_root, "reader_t")
            ev_path = os.path.join(tw.task_dir, "ev.txt")
            with open(ev_path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("service.port = 9090\n")
            cand = tw.stage_candidate(subject="service", predicate="port", value="9090", keywords=["service", "port"])
            self.assertTrue(auth.verify_and_attest(tw, cand["candidate_id"], evidence_files=["ev.txt"])["attested"])
            self.assertEqual(len(gw.promote_verified_candidates(tw)["promoted"]), 1)

            # Remove any lock file before testing read-only access
            if os.path.exists(store.lock_path):
                os.unlink(store.lock_path)

            if os.name != "nt":
                os.chmod(mem_root, 0o555)
            try:
                audit_res = mcp_server.dispatch_tool("b2b_memory_audit", {"memory_root": mem_root})
                self.assertTrue(audit_res["ok"], audit_res)
                self.assertTrue(audit_res["read_only"])
                self.assertFalse(os.path.exists(store.lock_path))

                read_res = mcp_server.dispatch_tool("b2b_memory_gateway_read", {
                    "memory_root": mem_root,
                    "task_id": "reader_t",
                    "task_token": tok,
                    "namespace": "global",
                    "recent_messages": ["service port"],
                })
                self.assertTrue(read_res["allowed"], read_res)
                self.assertTrue(read_res["integrity_ok"])
                self.assertEqual(len(read_res["items"]), 1)
                self.assertFalse(os.path.exists(store.lock_path))
            finally:
                if os.name != "nt":
                    os.chmod(mem_root, 0o755)

    def test_03_memory_readonly_fails_closed_on_pending_wal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mem_root = os.path.join(tmp, "mem")
            store = GlobalMemoryStore(mem_root)
            tok = store.save_acl_policy(TaskMemoryPolicy(
                task_id="reader_w", read_namespaces=("global",), write_namespaces=("global",), can_promote=True
            ))["task_token"]
            # Simulate an uncommitted pending WAL entry
            with open(store.wal_path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps({"tx_id": "tx_pending_1", "stage": "PROMOTION_PREPARED", "namespace": "global"}) + "\n")

            ro_store = GlobalMemoryStore(mem_root, read_only=True)
            aud = ro_store.audit_status(apply_recovery=False)
            self.assertFalse(aud["ok"])
            self.assertEqual(aud["status"], "PENDING_WAL_REQUIRES_WRITABLE_RECOVERY")

            ro_gw = MemoryGateway(ro_store)
            rd = ro_gw.read_for_task("reader_w", namespace="global", recent_messages=["x"], task_token=tok, require_task_token=True)
            self.assertFalse(rd["allowed"])
            self.assertEqual(rd["reason"], "PENDING_WAL_REQUIRES_WRITABLE_RECOVERY")

    def test_04_cross_platform_ci_and_lock_guard_windows_branch(self) -> None:
        with open(os.path.join(_REPO_ROOT, ".github", "workflows", "ci.yml"), encoding="utf-8") as fh:
            ci_txt = fh.read()
        for plat in ("ubuntu-latest", "macos-latest", "windows-latest"):
            self.assertIn(plat, ci_txt)
        for pyver in ("3.10", "3.11", "3.12", "3.13"):
            self.assertIn(pyver, ci_txt)

        with open(os.path.join(_REPO_ROOT, "scripts", "lock_guard.py"), encoding="utf-8") as fh:
            lg_txt = fh.read()
        self.assertIn("msvcrt.LK_UNLCK", lg_txt)
        self.assertIn("os.lseek", lg_txt)


    def test_05_macos_var_private_var_symlink_hook_guard_and_core_paths(self) -> None:
        """[macOS] Simulated /var -> /private/var parent symlink MUST NOT trigger false OWNED_PATH_VIOLATION."""
        hooks_dir = os.path.join(_REPO_ROOT, "integrations", "hooks")
        if hooks_dir not in sys.path:
            sys.path.insert(0, hooks_dir)
        import b2b_hook_guard
        from scheduler import claim_brick

        with tempfile.TemporaryDirectory() as tmp:
            priv = os.path.join(tmp, "private_var")
            var_link = os.path.join(tmp, "var")
            os.makedirs(priv)
            try:
                os.symlink(priv, var_link)
            except OSError as exc:
                self.skipTest(str(exc))

            proj = os.path.join(var_link, "proj")
            os.makedirs(os.path.join(proj, "release"), exist_ok=True)
            save_plan(proj, {"execution_mode": "wave", "bricks": [{"id": "T01", "owned_paths": ["release/**"], "access": "rw"}]})
            claim_brick(proj, "T01", worker_id="w1", ttl_sec=600)

            real_target = os.path.realpath(os.path.join(proj, "release", "app.py"))
            code, res = b2b_hook_guard.evaluate_guard(proj, mode="pre-tool", target_file=real_target, worker_id="w1")
            self.assertEqual(code, 0, res)
            self.assertEqual(res["decision"], "allow")

if __name__ == "__main__":
    unittest.main()
