"""Regression tests for task-independent shared-memory lifecycle."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
import memory_separation as memory
from memory_separation import GlobalMemoryStore, MemoryGateway, TaskMemoryPolicy, TaskWorkspace
from memory_engine import StdlibMemoryBackend


class SharedMemoryLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = GlobalMemoryStore(str(self.root / "memory"))
        self.gateway = MemoryGateway(self.store)
        self.a = self.task("task_a")
        self.b = self.task("task_b")

    def task(self, name):
        self.gateway.register_policy(TaskMemoryPolicy(
            task_id=name, read_namespaces=("global",),
            write_namespaces=("global",), can_promote=True,
        ))
        return TaskWorkspace(str(self.root / "tasks"), name)

    def stage(self, task, value):
        candidate = task.stage_candidate(
            subject="service", predicate="port", value=value,
            keywords=["service", "port"],
        )
        evidence = Path(task.task_dir) / f"evidence-{value}.json"
        evidence.write_text(json.dumps({
            "subject": "service", "predicate": "port", "value": value,
        }), encoding="utf-8")
        result = self.gateway.authority.verify_and_attest(
            task, candidate["candidate_id"], evidence_files=[evidence.name],
        )
        self.assertTrue(result["attested"], result)
        return candidate

    def promote(self, task):
        result = self.gateway.promote_verified_candidates(task)
        self.assertEqual(len(result["promoted"]), 1, result)
        return result["promoted"][0]

    def read(self, task, gateway=None, **kwargs):
        return (gateway or self.gateway).read_for_task(
            task.task_id, recent_messages=["service port"], **kwargs)

    def facts_path(self):
        return Path(self.store._facts_path_for_namespace("global"))

    def test_cross_task_verified_update_keeps_history_and_isolated_ledgers(self):
        self.stage(self.a, "8080")
        # Existing signed 5.1.4 entries have no temporal delta. The
        # upgraded reader must accept that history without re-signing it.
        with patch.object(memory, "MEMORY_SEPARATION_SCHEMA", "5.1.4"):
            first = self.promote(self.a)
        original_a = Path(self.a.ledger.events_path).read_bytes()
        original_a_candidates = Path(self.a.candidates_path).read_bytes()
        old_audit = Path(self.store.audit_path).read_bytes()

        self.stage(self.b, "9090")
        # Verified candidate is still isolated until explicitly promoted.
        self.assertEqual(self.read(self.a)["items"][0]["value"], "8080")
        second = self.promote(self.b)

        self.assertTrue(Path(self.store.audit_path).read_bytes().startswith(old_audit))
        self.assertEqual(Path(self.a.ledger.events_path).read_bytes(), original_a)
        self.assertEqual(Path(self.a.candidates_path).read_bytes(), original_a_candidates)
        records = [json.loads(line) for line in self.facts_path().read_text().splitlines()]
        self.assertEqual([r["status"] for r in records], ["SUPERSEDED", "ACTIVE"])
        self.assertEqual(records[0]["fact_id"], first["fact_id"])
        self.assertEqual(records[0]["superseded_by"], second["fact_id"])
        self.assertEqual(self.store.verify_namespace_integrity("global"), (True, "ok"))
        self.assertTrue(self.store.audit_status()["ok"])
        reopened = MemoryGateway(GlobalMemoryStore(str(self.root / "memory")))
        for task in (self.a, self.b):
            self.assertEqual([i["value"] for i in self.read(task, reopened)["items"]], ["9090"])

    def test_shared_reads_do_not_change_fact_projection_or_other_task(self):
        self.stage(self.a, "8080")
        self.promote(self.a)
        before = self.facts_path().read_bytes()
        before_ledger = Path(self.a.ledger.events_path).read_bytes()
        for _ in range(5):
            self.assertTrue(self.read(self.b)["items"])
        self.assertEqual(self.facts_path().read_bytes(), before)
        self.assertEqual(Path(self.a.ledger.events_path).read_bytes(), before_ledger)

    def test_rollback_restores_previous_revision_if_audit_cannot_commit(self):
        self.stage(self.a, "8080")
        self.promote(self.a)
        before = self.facts_path().read_bytes()
        before_audit = Path(self.store.audit_path).read_bytes()
        self.stage(self.b, "9090")
        with patch.object(self.store, "_append_audit", side_effect=OSError("simulated write failure")):
            with self.assertRaises(OSError):
                self.gateway.promote_verified_candidates(self.b)
        self.assertEqual(self.facts_path().read_bytes(), before)
        self.assertEqual(Path(self.store.audit_path).read_bytes(), before_audit)
        self.assertEqual(self.store.verify_namespace_integrity("global"), (True, "ok"))
        self.promote(self.b)
        self.assertEqual(self.read(self.a)["items"][0]["value"], "9090")

    def test_post_commit_marker_failure_recovers_without_rewriting_revision(self):
        self.stage(self.a, "8080")
        self.promote(self.a)
        self.stage(self.b, "9090")
        append = memory._fsync_append_jsonl

        def fail_marker(path, record):
            if path == self.store.wal_path and record.get("stage") == "AUDIT_COMMITTED":
                raise OSError("simulated marker failure")
            return append(path, record)

        with patch.object(memory, "_fsync_append_jsonl", side_effect=fail_marker):
            with self.assertRaises(OSError):
                self.gateway.promote_verified_candidates(self.b)

        after_commit = self.facts_path().read_bytes()
        self.assertNotEqual(after_commit, b"")
        reopened = GlobalMemoryStore(str(self.root / "memory"))
        self.assertEqual(self.facts_path().read_bytes(), after_commit)
        self.assertEqual(reopened.verify_audit_chain()[1], 2)
        gateway = MemoryGateway(reopened)
        self.assertEqual(self.read(self.a, gateway)["items"][0]["value"], "9090")
        retry = gateway.promote_verified_candidates(self.b)
        self.assertEqual(len(retry["skipped"]), 1)
        self.assertEqual(retry["promoted"], [])

    def test_task_memory_survives_independent_task_removal(self):
        self.stage(self.a, "8080")
        self.promote(self.a)
        before = self.facts_path().read_bytes()
        # Simulate archive/move, without deleting the task or modifying memory.
        archive = self.root / "archived_task_a"
        Path(self.a.task_dir).rename(archive)
        reopened = MemoryGateway(GlobalMemoryStore(str(self.root / "memory")))
        self.assertEqual(self.read(self.b, reopened)["items"][0]["value"], "8080")
        self.assertEqual(self.facts_path().read_bytes(), before)
        self.assertTrue(archive.is_dir())

    def test_audit_reflects_missing_projection(self):
        self.stage(self.a, "8080")
        self.promote(self.a)
        self.assertTrue(self.store.audit_status()["ok"])
        saved = self.facts_path().with_suffix(".saved")
        self.facts_path().rename(saved)
        status = self.store.audit_status()
        self.assertTrue(status["chain_ok"])
        self.assertFalse(status["ok"])
        self.assertFalse(status["namespace_checks"]["global"]["ok"])
        self.assertTrue(saved.is_file())

    def test_fact_text_budget_includes_separator_and_local_reads_keep_telemetry(self):
        self.stage(self.a, "8080")
        self.promote(self.a)
        item = self.read(self.b)["items"][0]
        cost = len(f"[{item['fact_id']}] {item['subject']}.{item['predicate']} = {item['value']}") + 1
        self.assertEqual(self.read(self.b, max_chars=cost - 1)["items"], [])
        at_limit = self.read(self.b, max_chars=cost)
        self.assertEqual(at_limit["total_chars"], cost)
        self.assertEqual(len(at_limit["items"]), 1)
        local = StdlibMemoryBackend(str(self.root / "local"))
        local.write_fact("service", "port", "8080")
        self.assertTrue(local.retrieve(["service port"])["items"])
        saved = json.loads(Path(local.facts_path).read_text())
        self.assertEqual(saved["access_count"], 1)


if __name__ == "__main__":
    unittest.main()
