import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

PKG_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCK_SCRIPT = os.path.join(PKG_ROOT, "scripts", "lock_guard.py")
SCRIPTS_DIR = os.path.join(PKG_ROOT, "scripts")
RUNTIME_DIR = os.path.join(PKG_ROOT, "runtime")


class TestConcurrency(unittest.TestCase):
    def test_lock_owner_token_and_inode_protection(self):
        with tempfile.TemporaryDirectory() as d:
            lf = os.path.join(d, "test.lock")
            r1 = subprocess.run([sys.executable, LOCK_SCRIPT, "acquire", lf, "agent-a"], capture_output=True, text=True)
            self.assertEqual(r1.returncode, 0, r1.stderr)
            token = r1.stdout.strip().split("token=")[1]

            r_bad_owner = subprocess.run([sys.executable, LOCK_SCRIPT, "release", lf, "--owner", "agent-b"], capture_output=True, text=True)
            self.assertEqual(r_bad_owner.returncode, 3)

            r_bad_token = subprocess.run([sys.executable, LOCK_SCRIPT, "release", lf, "--owner", "agent-a", "--token", "wrong"], capture_output=True, text=True)
            self.assertEqual(r_bad_token.returncode, 3)

            r_ok = subprocess.run([sys.executable, LOCK_SCRIPT, "release", lf, "--owner", "agent-a", "--token", token], capture_output=True, text=True)
            self.assertEqual(r_ok.returncode, 0, r_ok.stderr)

            # Verify FileLock inode protection: if lock is replaced externally, __exit__ must not delete the new lock
            if SCRIPTS_DIR not in sys.path:
                sys.path.insert(0, SCRIPTS_DIR)
            import lock_guard
            with lock_guard.FileLock(lf, owner_id="agent-1", timeout_sec=5.0) as lk:
                self.assertIsNotNone(lk.inode)
                os.unlink(lf)
                with open(lf, "w", encoding="utf-8") as f:
                    json.dump({"owner": "agent-2", "token": "other", "pid": os.getpid(), "ts": 0}, f)
            self.assertTrue(os.path.exists(lf))
            os.unlink(lf)

    def test_multiprocess_multi_event_ledger_consistency(self):
        num_workers = 4
        events_per_worker = 5
        expected_total = num_workers * events_per_worker

        # Separate timeout budgets: process startup grace, lock wait, and per-write budget
        startup_grace_sec = 5.0
        lock_timeout_sec = 30.0
        per_write_budget_sec = 1.5
        worker_join_timeout_sec = startup_grace_sec + expected_total * per_write_budget_sec

        with tempfile.TemporaryDirectory() as d:
            worker_code = "\n".join([
                f"import sys",
                f"sys.path.insert(0, {RUNTIME_DIR!r})",
                "from ledger_runtime import LedgerRuntime",
                f"rt = LedgerRuntime({d!r}, auto_reconcile=False, lock_timeout_sec={lock_timeout_sec!r})",
                "wid = sys.argv[1]",
                f"for i in range({events_per_worker}):",
                "    rt.append_event('PING', brick_id=f'W{wid}', payload={'idx': i})",
            ])

            procs = [
                subprocess.Popen(
                    [sys.executable, "-B", "-c", worker_code, str(wid)],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                for wid in range(num_workers)
            ]
            results = []
            try:
                for p in procs:
                    out, err = p.communicate(timeout=worker_join_timeout_sec)
                    results.append((p.returncode, out, err))
            finally:
                for p in procs:
                    if p.poll() is None:
                        p.kill()
                        p.communicate()

            for rc, out, err in results:
                self.assertEqual(rc, 0, f"Worker failed (rc={rc}): {err or out}")

            if RUNTIME_DIR not in sys.path:
                sys.path.insert(0, RUNTIME_DIR)
            from ledger_runtime import LedgerRuntime

            rt = LedgerRuntime(d, auto_reconcile=False)
            ok, count, reason = rt.verify_chain()
            self.assertTrue(ok, reason)
            self.assertEqual(count, expected_total)
            self.assertTrue(rt.projection_consistent())
            # Must not trigger unnecessary rebuild when already consistent
            self.assertEqual(rt.reconcile_projection(), -1)

            with open(rt.events_path, "r", encoding="utf-8") as f:
                ledger_records = [json.loads(line) for line in f if line.strip()]
            self.assertEqual([r["seq"] for r in ledger_records], list(range(1, expected_total + 1)))

            con = sqlite3.connect(rt.db_path)
            try:
                db_rows = con.execute("SELECT seq, event_hash FROM events ORDER BY seq ASC").fetchall()
            finally:
                con.close()
            self.assertEqual(len(db_rows), expected_total)
            self.assertEqual(db_rows, [(r["seq"], r["event_hash"]) for r in ledger_records])

    def test_stale_ledger_lock_and_reconcile(self):
        with tempfile.TemporaryDirectory() as d:
            if RUNTIME_DIR not in sys.path:
                sys.path.insert(0, RUNTIME_DIR)
            from ledger_runtime import LedgerRuntime

            rt = LedgerRuntime(d)
            for i in range(5):
                rt.append_event("STEP", brick_id=f"T{i:02}", state_from="READY", state_to="RUNNING", payload={"step": i})
            # Regression check: multi-event projection must stay consistent (not fooled by lexicographical MAX)
            self.assertTrue(rt.projection_consistent())
            self.assertEqual(rt.reconcile_projection(), -1)

            # Simulate dead PID lock
            with open(rt.ledger_lock, "w", encoding="utf-8") as f:
                json.dump({"owner": "dead-worker", "pid": 99999999, "token": "dead", "ts": 0}, f)
            # Simulate SQLite projection drift
            con = sqlite3.connect(rt.db_path)
            try:
                con.execute("DELETE FROM events WHERE seq > 2")
                con.commit()
            finally:
                con.close()

            self.assertFalse(rt.projection_consistent())
            rt2 = LedgerRuntime(d, auto_reconcile=True)
            self.assertTrue(rt2.projection_consistent())
            ok, count, _ = rt2.verify_chain()
            self.assertTrue(ok)
            self.assertEqual(count, 5)

    def test_corrupt_chain_never_silently_reconciled(self):
        with tempfile.TemporaryDirectory() as d:
            if RUNTIME_DIR not in sys.path:
                sys.path.insert(0, RUNTIME_DIR)
            from ledger_runtime import LedgerRuntime

            rt = LedgerRuntime(d)
            rt.append_event("INIT", brick_id="T01", state_from="READY", state_to="RUNNING")
            with open(rt.events_path, "r", encoding="utf-8") as f:
                lines = f.read().splitlines()
            rec = json.loads(lines[0])
            rec["state_to"] = "COMMITTED"
            lines[0] = json.dumps(rec)
            with open(rt.events_path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")

            with self.assertRaises(RuntimeError):
                LedgerRuntime(d, auto_reconcile=True)

            # Verify DB was not silently overwritten with tampered state
            con = sqlite3.connect(rt.db_path)
            try:
                row = con.execute("SELECT state FROM bricks WHERE brick_id='T01'").fetchone()
            finally:
                con.close()
            self.assertEqual(row[0], "RUNNING")


if __name__ == "__main__":
    unittest.main()
