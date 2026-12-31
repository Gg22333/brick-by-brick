"""Penetration, fault-injection & crash-window tests for brick-by-brick v5.1.4:
- [P0] Full-field memory integrity: tampering `keywords` (or any retrieval metadata) in facts.jsonl fails closed AND logs a security event.
- [P0] Keyed HMAC-SHA256 audit chain + external key boundary (B2B_AUTHORITY_KEY_HEX / authority_key_path): simultaneously tampering facts.jsonl + promotion_audit.jsonl (even recomputing SHA-256 chain) fails closed.
- [P0] Structured evidence verification + anti-fiction/negation guard: fictional notes containing claim words MUST be rejected.
- [P0] General MCP `b2b_verify` & `b2b_merge_wave` Fail-Closed block `allow_shell=True` and non-allowlisted commands (`touch`, etc.).
- [P0] Anti-task-impersonation: MCP requires server-issued HMAC-SHA256 task_token bound to (task_id, workspace_scope).
- [P1] Full CLI & MCP lifecycle acceptance: CLI `handoff` returns SHARED_MEMORY, CLI `plan-next` rejects invalid task_token, MCP `b2b_plan_next` verifies auto-handoff SHARED_MEMORY.
- [P1] Crash-proof 2PC WAL across ALL crash windows (pre-audit OSError rollback AND post-audit pre-WAL-marker roll-forward).
- [P2] Collision-free hex encoding, strict MCP root pinning (B2B_MCP_STRICT_ROOTS=1), honest causal_bisect, 6-thread concurrency.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_RUNTIME_DIR = os.path.join(_REPO_ROOT, "runtime")
_INTEGRATIONS_DIR = os.path.join(_REPO_ROOT, "integrations")
for _p in (_RUNTIME_DIR, _INTEGRATIONS_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from causal_bisect import bisect_causal_root  # noqa: E402
from memory_separation import (  # noqa: E402
    GlobalMemoryStore,
    MemoryGateway,
    MemoryVerificationAuthority,
    TaskMemoryPolicy,
    TaskWorkspace,
    decode_namespace_dirname,
    decode_task_dirname,
    encode_namespace_dirname,
    encode_task_dirname,
)
from scheduler import plan_next, save_plan  # noqa: E402
import mcp_server  # noqa: E402


def _write_evidence_file(task_workspace: TaskWorkspace, rel_path: str, content: str) -> str:
    full = os.path.join(task_workspace.task_dir, rel_path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)
    return rel_path


class TestV514MemoryIntegrityAndTrustBoundary(unittest.TestCase):
    def test_01_full_field_tamper_detection_catches_keywords_and_logs_security_event(self) -> None:
        """[P0] Modifying ONLY `keywords` in facts.jsonl MUST fail closed at read time AND log to security_events.jsonl."""
        with tempfile.TemporaryDirectory() as tmp:
            store = GlobalMemoryStore(os.path.join(tmp, "mem"))
            gw = MemoryGateway(store)
            auth = MemoryVerificationAuthority(store)
            gw.register_policy(TaskMemoryPolicy(
                task_id="task_kw", read_namespaces=("global",), write_namespaces=("global",), can_promote=True
            ))

            tw = TaskWorkspace(os.path.join(tmp, "tasks"), "task_kw")
            ev_rel = _write_evidence_file(tw, "svc.json", json.dumps({"subject": "service_a", "predicate": "port", "value": "8080"}))
            cand = tw.stage_candidate(
                subject="service_a", predicate="port", value="8080", keywords=["service_a", "port"]
            )
            self.assertTrue(auth.verify_and_attest(tw, cand["candidate_id"], evidence_files=[ev_rel])["attested"])
            promo = gw.promote_verified_candidates(tw)
            self.assertEqual(len(promo["promoted"]), 1)

            # Clean read succeeds
            ok_read = gw.read_for_task("task_kw", namespace="global", recent_messages=["service_a"])
            self.assertTrue(ok_read["allowed"])
            self.assertTrue(ok_read["integrity_ok"])
            self.assertEqual(len(ok_read["items"]), 1)

            # Attacker modifies ONLY `keywords` in facts.jsonl (leaving subject/predicate/value/tier intact!)
            facts_path = store._facts_path_for_namespace("global")
            with open(facts_path, "r", encoding="utf-8") as fh:
                fact = json.loads(fh.readline())
            fact["keywords"] = ["payroll_secret_token"]
            with open(facts_path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(fact) + "\n")

            # Read MUST Fail-Closed and return ZERO items!
            tampered_read = gw.read_for_task("task_kw", namespace="global", recent_messages=["payroll_secret_token"])
            self.assertFalse(tampered_read["allowed"])
            self.assertFalse(tampered_read["integrity_ok"])
            self.assertEqual(tampered_read["items"], [])
            self.assertIn("TAMPERED_MEMORY_FACT_DETECTED", tampered_read["reason"])

            # Security event MUST be logged in security_events.jsonl
            self.assertTrue(os.path.exists(store.security_events_path))
            with open(store.security_events_path, "r", encoding="utf-8") as fh:
                sec_events = [json.loads(line) for line in fh if line.strip()]
            self.assertGreaterEqual(len(sec_events), 1)
            self.assertEqual(sec_events[-1]["event_type"], "TAMPERED_MEMORY_FACT_DETECTED")

    def test_02_keyed_hmac_audit_chain_blocks_simultaneous_facts_and_audit_forgery(self) -> None:
        """[P0] Modifying BOTH facts.jsonl AND promotion_audit.jsonl (even recomputing SHA-256 chain) MUST fail closed."""
        with tempfile.TemporaryDirectory() as tmp:
            ext_key_hex = "a" * 64
            old_env = os.environ.get("B2B_AUTHORITY_KEY_HEX")
            os.environ["B2B_AUTHORITY_KEY_HEX"] = ext_key_hex
            try:
                store = GlobalMemoryStore(os.path.join(tmp, "mem"))
                gw = MemoryGateway(store)
                auth = MemoryVerificationAuthority(store)
                gw.register_policy(TaskMemoryPolicy(
                    task_id="task_hmac", read_namespaces=("global",), write_namespaces=("global",), can_promote=True
                ))

                tw = TaskWorkspace(os.path.join(tmp, "tasks"), "task_hmac")
                ev_rel = _write_evidence_file(tw, "ev.txt", "release_mode.value = safe_prod\n")
                cand = tw.stage_candidate(subject="release_mode", predicate="value", value="safe_prod", keywords=["release_mode"])
                self.assertTrue(auth.verify_and_attest(tw, cand["candidate_id"], evidence_files=[ev_rel])["attested"])
                self.assertEqual(len(gw.promote_verified_candidates(tw)["promoted"]), 1)

                # Attacker modifies BOTH facts.jsonl AND promotion_audit.jsonl and recomputes unkeyed entry_sha256!
                facts_path = store._facts_path_for_namespace("global")
                with open(facts_path, "r", encoding="utf-8") as fh:
                    fact = json.loads(fh.readline())
                fact["value"] = "forged_value"
                with open(facts_path, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(json.dumps(fact) + "\n")

                with open(store.audit_path, "r", encoding="utf-8") as fh:
                    audit_rec = json.loads(fh.readline())
                audit_rec["value"] = "forged_value"
                # Recompute unkeyed SHA-256 without possessing B2B_AUTHORITY_KEY_HEX
                core = {k: v for k, v in audit_rec.items() if k not in ("entry_hash", "audit_hmac_sha256")}
                audit_rec["entry_hash"] = hashlib.sha256(
                    json.dumps(core, sort_keys=True, ensure_ascii=False).encode("utf-8")
                ).hexdigest()
                with open(store.audit_path, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(json.dumps(audit_rec) + "\n")

                # Audit chain verification MUST fail on audit_hmac_sha256 mismatch!
                ok, _, msg = store.verify_audit_chain()
                self.assertFalse(ok)
                self.assertIn("audit_hmac_sha256", msg)

                # Gateway read MUST Fail-Closed
                blocked = gw.read_for_task("task_hmac", namespace="global", recent_messages=["release_mode"])
                self.assertFalse(blocked["allowed"])
                self.assertFalse(blocked["integrity_ok"])
                self.assertEqual(blocked["items"], [])
            finally:
                if old_env is None:
                    os.environ.pop("B2B_AUTHORITY_KEY_HEX", None)
                else:
                    os.environ["B2B_AUTHORITY_KEY_HEX"] = old_env

    def test_03_structured_evidence_and_anti_fiction_guard(self) -> None:
        """[P0] Fictional/negated notes containing all claim words MUST be rejected; structured evidence passes."""
        with tempfile.TemporaryDirectory() as tmp:
            store = GlobalMemoryStore(os.path.join(tmp, "mem"))
            auth = MemoryVerificationAuthority(store)
            tw = TaskWorkspace(os.path.join(tmp, "tasks"), "task_ev")

            # Exact ChatGPT adversarial reproduction: fictional note containing claim tokens
            cand_flat = tw.stage_candidate(subject="Earth", predicate="is_flat", value="true")
            fictional_note = _write_evidence_file(
                tw,
                "fiction.txt",
                "This file is explicitly a fictional note and contains no observational support. Earth is_flat true are just words.\n",
            )
            rej_fic = auth.verify_and_attest(tw, cand_flat["candidate_id"], evidence_files=[fictional_note])
            self.assertFalse(rej_fic["attested"])
            self.assertEqual(rej_fic["reason"], "EVIDENCE_DOES_NOT_SUBSTANTIATE_CLAIM")

            # Unrelated dummy text file also rejected
            cand_db = tw.stage_candidate(subject="database", predicate="engine", value="postgresql")
            unrelated = _write_evidence_file(tw, "random.txt", "hello world nothing about databases here\n")
            rej_unrel = auth.verify_and_attest(tw, cand_db["candidate_id"], evidence_files=[unrelated])
            self.assertFalse(rej_unrel["attested"])
            self.assertEqual(rej_unrel["reason"], "EVIDENCE_DOES_NOT_SUBSTANTIATE_CLAIM")

            # Structured assertion line succeeds
            real_ev = _write_evidence_file(tw, "db_check.log", "database.engine = postgresql\n")
            ok = auth.verify_and_attest(tw, cand_db["candidate_id"], evidence_files=[real_ev])
            self.assertTrue(ok["attested"])

            # Structured JSON evidence also succeeds
            cand_cache = tw.stage_candidate(subject="cache", predicate="driver", value="redis")
            json_ev = _write_evidence_file(tw, "cache.json", json.dumps({"subject": "cache", "predicate": "driver", "value": "redis"}))
            ok_json = auth.verify_and_attest(tw, cand_cache["candidate_id"], evidence_files=[json_ev])
            self.assertTrue(ok_json["attested"])

    def test_04_mcp_general_verify_and_merge_wave_block_arbitrary_shell_and_commands(self) -> None:
        """[P0] General MCP b2b_verify & b2b_merge_wave MUST block allow_shell=True and non-allowlisted commands like `touch`."""
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "release"), exist_ok=True)
            with open(os.path.join(tmp, "release", "app.py"), "w", encoding="utf-8", newline="\n") as fh:
                fh.write("print('ok')\n")
            pwn_path = os.path.join(tmp, "pwned_by_mcp.txt")

            # 1. b2b_verify with allow_shell=True + touch -> DENIED and file NOT created
            r1 = json.loads(mcp_server.handle_request({
                "jsonrpc": "2.0", "id": 31, "method": "tools/call",
                "params": {
                    "name": "b2b_verify",
                    "arguments": {
                        "project_root": tmp, "brick_id": "T01", "files": ["release/app.py"],
                        "check_cmd": f"touch {pwn_path}", "allow_shell": True,
                    },
                },
            })["result"]["content"][0]["text"])
            self.assertFalse(r1["commit_allowed"])
            self.assertEqual(r1["reason"], "ACCESS_DENIED_SHELL_DISABLED_IN_MCP")
            self.assertFalse(os.path.exists(pwn_path))

            # 2. b2b_verify with allow_shell=False + non-allowlisted `touch` -> DENIED
            r2 = json.loads(mcp_server.handle_request({
                "jsonrpc": "2.0", "id": 32, "method": "tools/call",
                "params": {
                    "name": "b2b_verify",
                    "arguments": {
                        "project_root": tmp, "brick_id": "T01", "files": ["release/app.py"],
                        "check_cmd": f"touch {pwn_path}", "allow_shell": False,
                    },
                },
            })["result"]["content"][0]["text"])
            self.assertFalse(r2["commit_allowed"])
            self.assertIn("ACCESS_DENIED_CMD_NOT_ALLOWLISTED", r2["reason"])
            self.assertFalse(os.path.exists(pwn_path))

            # 3. b2b_merge_wave with allow_shell=True -> DENIED
            r3 = json.loads(mcp_server.handle_request({
                "jsonrpc": "2.0", "id": 33, "method": "tools/call",
                "params": {
                    "name": "b2b_merge_wave",
                    "arguments": {
                        "project_root": tmp, "wave_id": "W01", "brick_ids": ["T01"],
                        "integration_cmd": f"touch {pwn_path}", "allow_shell": True,
                    },
                },
            })["result"]["content"][0]["text"])
            self.assertFalse(r3["merged"])
            self.assertEqual(r3["reason"], "ACCESS_DENIED_SHELL_DISABLED_IN_MCP")
            self.assertFalse(os.path.exists(pwn_path))

            # 4. b2b_memory_verify_candidate schema still has zero shell params
            tool_map = {t["name"]: t for t in mcp_server.TOOLS}
            props = tool_map["b2b_memory_verify_candidate"]["inputSchema"]["properties"]
            self.assertNotIn("check_cmd", props)
            self.assertNotIn("allow_shell", props)

    def test_05_mcp_task_impersonation_and_strict_roots(self) -> None:
        """[P0/P2] MCP rejects invalid task_token and enforces B2B_MCP_STRICT_ROOTS=1 when enabled."""
        with tempfile.TemporaryDirectory() as tmp:
            mem_root = os.path.join(tmp, "mem")
            tasks_root = os.path.join(tmp, "tasks")
            store = GlobalMemoryStore(mem_root)
            pol_rec = store.save_acl_policy(TaskMemoryPolicy(
                task_id="trusted_task", read_namespaces=("global",), write_namespaces=("global",), can_promote=True
            ))
            real_token = pol_rec["task_token"]

            imp_stage = json.loads(mcp_server.handle_request({
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {
                    "name": "b2b_memory_stage",
                    "arguments": {
                        "memory_root": mem_root, "tasks_root": tasks_root,
                        "task_id": "trusted_task", "task_token": "0" * 64,
                        "subject": "spoof", "predicate": "attack", "value": "pwned",
                    },
                },
            })["result"]["content"][0]["text"])
            self.assertEqual(imp_stage["reason"], "ACCESS_DENIED_INVALID_TASK_TOKEN")

            # Strict root pinning blocks caller trying to pass an arbitrary alternate memory_root
            old_strict = os.environ.get("B2B_MCP_STRICT_ROOTS")
            old_mem = os.environ.get("B2B_MEMORY_ROOT")
            os.environ["B2B_MCP_STRICT_ROOTS"] = "1"
            os.environ["B2B_MEMORY_ROOT"] = mem_root
            try:
                mismatch = json.loads(mcp_server.handle_request({
                    "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                    "params": {
                        "name": "b2b_memory_gateway_read",
                        "arguments": {
                            "memory_root": os.path.join(tmp, "other_mem"),
                            "task_id": "trusted_task", "task_token": real_token,
                            "recent_messages": ["api"],
                        },
                    },
                })["result"]["content"][0]["text"])
                self.assertFalse(mismatch["allowed"])
                self.assertIn("ACCESS_DENIED_STRICT_ROOT_MISMATCH", mismatch["reason"])
            finally:
                if old_strict is None:
                    os.environ.pop("B2B_MCP_STRICT_ROOTS", None)
                else:
                    os.environ["B2B_MCP_STRICT_ROOTS"] = old_strict
                if old_mem is None:
                    os.environ.pop("B2B_MEMORY_ROOT", None)
                else:
                    os.environ["B2B_MEMORY_ROOT"] = old_mem

    def test_06_crash_proof_2pc_wal_both_rollback_and_post_audit_rollforward(self) -> None:
        """[P1] Test BOTH crash windows: (A) pre-audit OSError rollback; (B) post-audit pre-WAL-marker roll-forward."""
        with tempfile.TemporaryDirectory() as tmp:
            mem_root = os.path.join(tmp, "mem")
            store = GlobalMemoryStore(mem_root)
            gw = MemoryGateway(store)
            auth = MemoryVerificationAuthority(store)
            gw.register_policy(TaskMemoryPolicy(
                task_id="task_wal", read_namespaces=("global",), write_namespaces=("global",), can_promote=True
            ))
            tw = TaskWorkspace(os.path.join(tmp, "tasks"), "task_wal")

            ev1 = _write_evidence_file(tw, "e1.txt", "k1.eq = v1\n")
            c1 = tw.stage_candidate(subject="k1", predicate="eq", value="v1", keywords=["k1"])
            self.assertTrue(auth.verify_and_attest(tw, c1["candidate_id"], evidence_files=[ev1])["attested"])
            orig_append = store._append_audit
            store._append_audit = lambda entry: (_ for _ in ()).throw(OSError("disk full"))  # type: ignore[method-assign]
            with self.assertRaises(OSError):
                gw.promote_verified_candidates(tw)
            store._append_audit = orig_append  # type: ignore[method-assign]
            self.assertFalse(os.path.exists(store._facts_path_for_namespace("global")))

            res = gw.promote_verified_candidates(tw)
            self.assertEqual(len(res["promoted"]), 1)
            tx_id = res["promoted"][0]["tx_id"]

            with open(store.wal_path, "r", encoding="utf-8") as fh:
                wal_lines = [json.loads(l) for l in fh if l.strip()]
            truncated = [
                r for r in wal_lines
                if not (r.get("tx_id") == tx_id and r.get("stage") in ("AUDIT_COMMITTED", "PROMOTION_FINALIZED"))
            ]
            with open(store.wal_path, "w", encoding="utf-8", newline="\n") as fh:
                for r in truncated:
                    fh.write(json.dumps(r) + "\n")

            store2 = GlobalMemoryStore(mem_root)
            gw2 = MemoryGateway(store2)
            read_after = gw2.read_for_task("task_wal", namespace="global", recent_messages=["k1"])
            self.assertTrue(read_after["allowed"])
            self.assertTrue(read_after["integrity_ok"])
            self.assertEqual(len(read_after["items"]), 1)

    def test_07_cli_handoff_cli_plan_next_and_mcp_plan_next_acceptance(self) -> None:
        """[P1] Real CLI handoff, CLI plan-next (rejecting bad token), and MCP b2b_plan_next auto-handoff acceptance."""
        with tempfile.TemporaryDirectory() as tmp:
            mem_root = os.path.join(tmp, "mem")
            tasks_root = os.path.join(tmp, "tasks")
            store = GlobalMemoryStore(mem_root)
            tok = store.save_acl_policy(TaskMemoryPolicy(
                task_id="core_t", read_namespaces=("team:core",), write_namespaces=("team:core",), can_promote=True
            ))["task_token"]

            tw = TaskWorkspace(tasks_root, "core_t")
            ev_rel = _write_evidence_file(tw, "rel.txt", "release.version = 5.1.4\n")
            cand = tw.stage_candidate(
                subject="release", predicate="version", value="5.1.4",
                target_namespace="team:core", keywords=["release", "version", "T01"],
            )
            auth = MemoryVerificationAuthority(store)
            self.assertTrue(auth.verify_and_attest(tw, cand["candidate_id"], evidence_files=[ev_rel])["attested"])
            gw = MemoryGateway(store)
            self.assertEqual(len(gw.promote_verified_candidates(tw)["promoted"]), 1)

            save_plan(tw.task_dir, {
                "project_name": "p", "execution_mode": "single",
                "bricks": [{"id": "T01", "title": "Release", "deps": [], "owned_paths": ["a.py"]}],
            })

            cli_script = os.path.join(_RUNTIME_DIR, "b2b_runtime.py")

            # 1. Real CLI `handoff` with --memory-root returns SHARED_MEMORY
            p_ho = subprocess.run(
                [
                    sys.executable, "-B", cli_script, "handoff",
                    tw.task_dir, "--next-brick", "T01",
                    "--memory-root", mem_root, "--task-id", "core_t",
                    "--task-token", tok, "--memory-namespace", "team:core",
                ],
                capture_output=True, text=True, check=True,
            )
            cli_ho = json.loads(p_ho.stdout)
            self.assertIn("SHARED_MEMORY", cli_ho)
            self.assertTrue(cli_ho["SHARED_MEMORY"]["allowed"])
            self.assertEqual(len(cli_ho["SHARED_MEMORY"]["items"]), 1)

            # 2. Real CLI `plan-next --auto-handoff` with INVALID task_token MUST fail closed in SHARED_MEMORY
            p_pn_bad = subprocess.run(
                [
                    sys.executable, "-B", cli_script, "plan-next",
                    tw.task_dir, "--mode", "single", "--auto-handoff",
                    "--memory-root", mem_root, "--task-id", "core_t",
                    "--task-token", "invalid_token", "--memory-namespace", "team:core",
                ],
                capture_output=True, text=True, check=True,
            )
            cli_pn_bad = json.loads(p_pn_bad.stdout)
            with open(cli_pn_bad["selected"][0]["handoff_path"], "r", encoding="utf-8") as fh:
                ho_bad = json.load(fh)
            self.assertFalse(ho_bad["SHARED_MEMORY"]["allowed"])
            self.assertEqual(ho_bad["SHARED_MEMORY"]["reason"], "ACCESS_DENIED_INVALID_TASK_TOKEN")

            # 3. MCP `b2b_plan_next` with auto_handoff=True & valid token -> SHARED_MEMORY allowed=True
            mcp_pn_ok = json.loads(mcp_server.handle_request({
                "jsonrpc": "2.0", "id": 41, "method": "tools/call",
                "params": {
                    "name": "b2b_plan_next",
                    "arguments": {
                        "project_root": tw.task_dir, "mode": "single", "auto_handoff": True,
                        "memory_root": mem_root, "task_id": "core_t",
                        "task_token": tok, "memory_namespace": "team:core",
                    },
                },
            })["result"]["content"][0]["text"])
            with open(mcp_pn_ok["selected"][0]["handoff_path"], "r", encoding="utf-8") as fh:
                ho_mcp_ok = json.load(fh)
            self.assertTrue(ho_mcp_ok["SHARED_MEMORY"]["allowed"])

            # 4. MCP `b2b_plan_next` with auto_handoff=True & invalid token -> SHARED_MEMORY allowed=False
            mcp_pn_bad = json.loads(mcp_server.handle_request({
                "jsonrpc": "2.0", "id": 42, "method": "tools/call",
                "params": {
                    "name": "b2b_plan_next",
                    "arguments": {
                        "project_root": tw.task_dir, "mode": "single", "auto_handoff": True,
                        "memory_root": mem_root, "task_id": "core_t",
                        "task_token": "wrong", "memory_namespace": "team:core",
                    },
                },
            })["result"]["content"][0]["text"])
            with open(mcp_pn_bad["selected"][0]["handoff_path"], "r", encoding="utf-8") as fh:
                ho_mcp_bad = json.load(fh)
            self.assertFalse(ho_mcp_bad["SHARED_MEMORY"]["allowed"])

    def test_08_namespace_task_encoding_causal_bisect_and_concurrency(self) -> None:
        """Regression guard: hex encoding, recovered-failure causal_bisect, and 6-thread concurrency."""
        self.assertNotEqual(encode_namespace_dirname("team:alpha"), encode_namespace_dirname("team__alpha"))
        self.assertEqual(decode_namespace_dirname(encode_namespace_dirname("team:alpha")), "team:alpha")
        self.assertNotEqual(encode_task_dirname("TaskA"), encode_task_dirname("taska"))
        self.assertEqual(decode_task_dirname(encode_task_dirname("TaskA")), "TaskA")

        events = [{"seq": i} for i in range(20)]
        full = bisect_causal_root(events, lambda p: (len(p) - 1) != 5, full_linear_verify=True)
        self.assertTrue(full["found"])
        self.assertEqual(full["suspect_index"], 5)
        self.assertIs(full["monotonic"], False)

        with tempfile.TemporaryDirectory() as tmp:
            store = GlobalMemoryStore(os.path.join(tmp, "mem"))
            gw = MemoryGateway(store)
            auth = MemoryVerificationAuthority(store)
            errors: list[Exception] = []

            def worker(idx: int) -> None:
                try:
                    tid = f"worker_{idx}"
                    gw.register_policy(TaskMemoryPolicy(
                        task_id=tid, read_namespaces=("global",), write_namespaces=("global",), can_promote=True
                    ))
                    tw = TaskWorkspace(os.path.join(tmp, "tasks"), tid)
                    ev_rel = _write_evidence_file(tw, f"w_{idx}.txt", f"svc_{idx}.port = {8000 + idx}\n")
                    cand = tw.stage_candidate(subject=f"svc_{idx}", predicate="port", value=str(8000 + idx), keywords=[f"svc_{idx}"])
                    assert auth.verify_and_attest(tw, cand["candidate_id"], evidence_files=[ev_rel])["attested"]
                    res = gw.promote_verified_candidates(tw)
                    assert res["allowed"] and len(res["promoted"]) == 1, res
                except Exception as exc:  # pragma: no cover
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            self.assertEqual(errors, [])
            ok, count, msg = store.verify_audit_chain()
            self.assertTrue(ok, msg)
            self.assertEqual(count, 6)


if __name__ == "__main__":
    unittest.main()
