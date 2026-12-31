"""Recovery evidence must survive an absent or shortened source ledger."""
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'runtime'), str(ROOT / 'integrations')]
from ledger_runtime import LedgerRuntime
from recovery_engine import recover_project, save_brick_checkpoint
from mcp_server import dispatch_tool


class PreservationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rt = LedgerRuntime(self.root)
        self.rt.transition('A', 'READY', 'RUNNING')
        self.rt.transition('A', 'RUNNING', 'VERIFYING')
        self.path = Path(self.rt.events_path)
        self.original = self.path.read_bytes()

    def assert_preserved(self):
        with self.assertRaisesRegex(RuntimeError, 'LEDGER_BEHIND_PROJECTION'):
            LedgerRuntime(self.root)
        with self.assertRaisesRegex(RuntimeError, 'LEDGER_BEHIND_PROJECTION'):
            self.rt.append_event('NEW')
        with self.assertRaisesRegex(RuntimeError, 'LEDGER_BEHIND_PROJECTION'):
            self.rt.rebuild_projection()
        self.assertFalse(dispatch_tool('b2b_status', {'project_root':str(self.root)})['projection_consistent'])
        self.assertEqual(recover_project(self.root)['mode'], 'FAIL_CLOSED_MANUAL_RECOVERY')
        con = sqlite3.connect(self.rt.db_path)
        try:
            self.assertEqual(con.execute('SELECT seq FROM events ORDER BY seq').fetchall(), [(1,), (2,)])
            self.assertEqual(con.execute('SELECT state FROM bricks').fetchone()[0], 'VERIFYING')
        finally:
            con.close()
        self.path.write_bytes(self.original)
        self.assertTrue(LedgerRuntime(self.root).projection_consistent())

    def test_absent_source(self):
        self.path.unlink()
        self.assert_preserved()

    def test_valid_prefix_only(self):
        self.path.write_bytes(self.original.splitlines(keepends=True)[0])
        self.assert_preserved()

    def test_empty_source(self):
        self.path.write_bytes(b'')
        self.assert_preserved()

    def test_unfinished_file_recovery_blocks_checkpoint(self):
        pending = self.root/'.b2b/snapshot.pending'
        pending.mkdir()
        (pending/'manifest.json').write_text(json.dumps([]))
        with self.assertRaises(RuntimeError):
            save_brick_checkpoint(self.root, 'A')
        self.assertEqual(recover_project(self.root, apply_rollback=True)['mode'], 'FAIL_CLOSED_MANUAL_RECOVERY')
        self.assertTrue((pending/'manifest.json').exists())
