"""Acceptance checks for the release candidate. All fixtures are isolated."""
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
for directory in ('runtime', 'integrations', 'scripts'):
    sys.path.insert(0, str(ROOT / directory))
import mcp_server
import snapshot_ckpt
from ledger_runtime import LedgerRuntime
from memory_separation import GlobalMemoryStore, MemoryGateway, TaskMemoryPolicy, TaskWorkspace
from replay_engine import compare_replay_with_state
from recovery_engine import save_brick_checkpoint
from verify_gate import verifier_environment


def inventory(root):
    return {str(p.relative_to(root)): (p.stat().st_mtime_ns,
            hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None)
            for p in root.rglob('*')}


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.d = str(self.root)
        self.env = patch.dict(os.environ, {k: v for k, v in os.environ.items() if not k.startswith("B2B_")}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)

    def cli(self, *options):
        return subprocess.run([sys.executable, '-B', str(ROOT/'runtime/b2b_runtime.py'),
                               'replay', '--root', self.d, *options], capture_output=True, text=True)

    def test_no_skip_or_duplicate(self):
        rt = LedgerRuntime(self.d)
        rt.transition('A', 'READY', 'RUNNING')
        before = Path(rt.events_path).read_bytes()
        for bid, src, dst in [('A', 'READY', 'RUNNING'), ('A', 'COMMIT_ALLOWED', 'COMMITTED'),
                              ('B', 'COMMIT_ALLOWED', 'COMMITTED')]:
            with self.assertRaises(ValueError):
                rt.transition(bid, src, dst)
        with self.assertRaises(ValueError):
            rt.append_event('STEP', 'A', 'READY', 'RUNNING')
        self.assertEqual(Path(rt.events_path).read_bytes(), before)
        self.assertTrue(rt.projection_consistent())

    def test_gate_and_idempotent_replay(self):
        rt = LedgerRuntime(self.d)
        a = rt.transition('A', 'READY', 'RUNNING', idempotency_key='same')
        rt.transition('A', 'RUNNING', 'VERIFYING')
        retry = rt.transition('A', 'READY', 'RUNNING', idempotency_key='same')
        self.assertEqual(a['seq'], retry['seq'])
        with self.assertRaises(ValueError):
            rt.transition('A', 'READY', 'RUNNING', gate_policy=['RUNNING'])
        self.assertEqual(rt.verify_chain()[1], 2)

    def test_projection_failure_does_not_reset_actual_state(self):
        rt = LedgerRuntime(self.d)
        with patch.object(rt, '_project_event', side_effect=OSError('simulated')):
            with self.assertRaises(OSError):
                rt.transition('A', 'READY', 'RUNNING', idempotency_key='k')
        with self.assertRaises(ValueError):
            rt.transition('A', 'READY', 'RUNNING')
        self.assertTrue(rt.transition('A', 'READY', 'RUNNING', idempotency_key='k')['deduplicated'])
        self.assertTrue(rt.projection_consistent())

    def test_competing_processes(self):
        rt = LedgerRuntime(self.d)
        source = """import sys
sys.path.insert(0,sys.argv[1])
from ledger_runtime import LedgerRuntime
try:
    LedgerRuntime(sys.argv[2]).transition("A","READY","RUNNING")
except ValueError:
    sys.exit(3)
"""
        def worker(_):
            return subprocess.run([sys.executable, '-B', '-c', source, str(ROOT/'runtime'), self.d],
                                  capture_output=True, timeout=25).returncode
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            self.assertEqual(sorted(pool.map(worker, range(8))), [0]+[3]*7)
        self.assertEqual(rt.verify_chain(), (True, 1, 'OK'))
        self.assertTrue(rt.projection_consistent())

    def test_empty_root_and_missing_projection_read_only(self):
        for initialized in (False, True):
            if initialized:
                rt = LedgerRuntime(self.d)
                rt.transition('A', 'READY', 'RUNNING')
                Path(rt.db_path).unlink()
            before = inventory(self.root)
            result = self.cli('--compare-live')
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertFalse(json.loads(result.stdout)['projection_consistent'])
            self.assertFalse(compare_replay_with_state(self.d)['matches'])
            self.assertEqual(inventory(self.root), before)

    def test_healthy_projection_and_status_read_only(self):
        rt = LedgerRuntime(self.d)
        rt.transition('A', 'READY', 'RUNNING')
        before = inventory(self.root)
        self.assertEqual(self.cli('--compare-live').returncode, 0)
        self.assertTrue(mcp_server._tool_status({'project_root': self.d})['projection_consistent'])
        self.assertTrue(compare_replay_with_state(self.d)['matches'])
        self.assertEqual(inventory(self.root), before)

    def test_live_wal_snapshot(self):
        rt = LedgerRuntime(self.d)
        con = sqlite3.connect(rt.db_path)
        try:
            con.execute("PRAGMA journal_mode=WAL")
            rt.transition('A', 'READY', 'RUNNING')
            self.assertTrue(Path(rt.db_path+'-wal').exists())
            before = inventory(self.root)
            self.assertTrue(compare_replay_with_state(self.d)['matches'])
            self.assertEqual(inventory(self.root), before)
        finally:
            con.close()

    def test_invalid_combinations_never_write(self):
        self.assertEqual(self.cli('--write-report', '--compare-live').returncode, 2)
        self.assertFalse(list(self.root.iterdir()))

    def test_malformed_ledger_is_reported(self):
        rt = LedgerRuntime(self.d)
        Path(rt.events_path).write_bytes(b'{"seq":1}\n')
        before = inventory(self.root)
        result = self.cli('--compare-live')
        self.assertEqual(result.returncode, 2)
        self.assertFalse(json.loads(result.stdout)['chain_ok'])
        self.assertEqual(inventory(self.root), before)

    def test_server_policy_rejects_client_commands_without_dispatch(self):
        base = dict(project_root=self.d, brick_id='A', files=[], wave_id='W', brick_ids=[])
        with patch.object(mcp_server, 'verify_brick') as verify, patch.object(mcp_server, 'merge_wave') as merge:
            for tool, supplied in [('b2b_verify', {'external_verifiers':[{'name':'unregistered'}]}),
                                   ('b2b_verify', {'check_cmd':['placeholder']}),
                                   ('b2b_merge_wave', {'integration_cmd':['placeholder']}),
                                   ('b2b_verify', {'allow_shell':True}),
                                   ('b2b_verify', {'verifier_id':'missing'})]:
                result = mcp_server.dispatch_tool(tool, dict(base, **supplied))
                self.assertTrue(result['reason'].startswith('ACCESS_DENIED'))
            verify.assert_not_called()
            merge.assert_not_called()

    def test_registered_only_and_pinned(self):
        argv = [sys.executable, '--version']
        os.environ.update(B2B_PROJECT_ROOT=self.d, B2B_MCP_VERIFIERS_JSON=json.dumps({'version':argv}))
        base = dict(project_root=self.d, brick_id='A', files=[], verifier_id='version', external_verifiers=['version'])
        with patch.object(mcp_server,'verify_brick') as verify:
            mcp_server.dispatch_tool('b2b_verify', base)
            self.assertEqual(verify.call_args.kwargs['check_cmd'], argv)
            self.assertFalse(verify.call_args.kwargs['allow_shell'])
            self.assertEqual(verify.call_args.kwargs['external_verifiers'][0]['cmd'], argv)
            resp = mcp_server.dispatch_tool('b2b_verify', dict(base, project_root=str(self.root/'other')))
            self.assertFalse(resp['commit_allowed'])
            self.assertEqual(verify.call_count, 1)
        with patch.object(mcp_server,'merge_wave') as merge:
            mcp_server.dispatch_tool('b2b_merge_wave', dict(project_root=self.d, wave_id='W',
                                                           brick_ids=[], integration_id='version'))
            self.assertEqual(merge.call_args.kwargs['integration_cmd'], argv)

    def test_verifier_env(self):
        os.environ.update(B2B_AUTHORITY_KEY_HEX='1'*64, B2B_AUTHORITY_KEY_PATH='sample')
        self.assertNotIn('B2B_AUTHORITY_KEY_HEX', verifier_environment())
        self.assertNotIn('B2B_AUTHORITY_KEY_PATH', verifier_environment())

    def test_snapshot_rejects_links_preserves_prior_output(self):
        release, snaps, out = self.root/'release', self.root/'snapshots', self.root/'roll.zip'
        release.mkdir()
        (release/'a').write_text('before')
        self.assertEqual(snapshot_ckpt.cmd_commit(str(release), str(snaps)), 0)
        self.assertEqual(snapshot_ckpt.cmd_pack(str(release), str(out)), 0)
        prior = out.read_bytes()
        for target in (release/'a', release/'absent'):
            link = release/'link'
            try:
                link.symlink_to(target)
            except OSError as exc:
                self.skipTest(str(exc))
            self.assertEqual(snapshot_ckpt.cmd_commit(str(release), str(snaps)), 1)
            self.assertEqual(snapshot_ckpt.cmd_pack(str(release), str(out)), 1)
            with self.assertRaises(ValueError):
                save_brick_checkpoint(self.d, 'A')
            self.assertEqual(out.read_bytes(), prior)
            self.assertEqual((snaps/'committed/a').read_text(),'before')
            link.unlink()

    def test_rollback_rejects_link_in_snapshot(self):
        release, snaps = self.root/'release', self.root/'snapshots'
        release.mkdir()
        (release/'a').write_text('current')
        (snaps/'committed').mkdir(parents=True)
        try:
            (snaps/'committed/link').symlink_to(snaps/'committed/missing')
        except OSError as exc:
            self.skipTest(str(exc))
        self.assertEqual(snapshot_ckpt.cmd_rollback(str(snaps), str(release)), 1)
        self.assertEqual((release/'a').read_text(), 'current')

    def test_strict_key_preflight(self):
        mem = self.root/'memory'
        os.environ.update(B2B_MCP_STRICT_ROOTS='1', B2B_MEMORY_ROOT=str(mem))
        with self.assertRaises(ValueError):
            mcp_server.serve_stdio(stdin=[])
        self.assertFalse(mem.exists())
        key = self.root/'provisioned'
        key.write_text('a'*64)
        os.environ['B2B_AUTHORITY_KEY_PATH'] = str(key)
        self.assertEqual(mcp_server.serve_stdio(stdin=[]), 0)
        GlobalMemoryStore(str(mem))
        self.assertFalse((mem/'.authority_key').exists())
        local = mem/'bad-key'
        local.write_text('b'*64)
        with self.assertRaises(ValueError):
            GlobalMemoryStore(str(mem), authority_key_path=str(local))

    def memory_setup(self):
        gateway = MemoryGateway(GlobalMemoryStore(str(self.root/'memory')))
        gateway.register_policy(TaskMemoryPolicy(task_id='A', read_namespaces=('global',),
                                               write_namespaces=('global',), can_promote=True))
        task = TaskWorkspace(str(self.root/'tasks'), 'A')
        candidate = task.stage_candidate(subject='service',predicate='port',value='8000')
        return gateway, task, candidate['candidate_id']

    def test_ambiguous_local_assertions(self):
        gateway, task, cid = self.memory_setup()
        evidence = Path(task.task_dir)/'record.txt'
        for text in ['仅为样例，未确认\nservice.port = 8000','service.port = 80001',
                     'service.port = 8000\nservice.port = 8001']:
            evidence.write_text(text,encoding='utf-8')
            self.assertFalse(gateway.authority.verify_and_attest(task,cid,evidence_files=[evidence.name])['attested'])

    def test_promotion_rechecks_trust_policy(self):
        gateway, task, cid = self.memory_setup()
        evidence = Path(task.task_dir)/'record.txt'
        evidence.write_text('service.port = 8000')
        result = gateway.authority.verify_and_attest(task,cid,evidence_files=[evidence.name])
        self.assertEqual(result['receipt']['evidence_class'],'local_assertion')
        os.environ['B2B_TRUSTED_NAMESPACES']='global'
        self.assertFalse(gateway.promote_verified_candidates(task)['promoted'])
        self.assertFalse(gateway.authority.verify_and_attest(task,cid,evidence_files=[evidence.name])['attested'])
        result = gateway.authority.verify_and_attest(task,cid,verifier_id='service_check',
                                                      verifier_fn=lambda *_: (True, {'checked':True}))
        self.assertEqual(result['receipt']['evidence_class'],'trusted_callback')
        self.assertEqual(len(gateway.promote_verified_candidates(task)['promoted']),1)

    def test_missing_original_key_does_not_rotate(self):
        self.memory_setup()
        key = self.root/'memory/.authority_key'
        key.unlink()
        with self.assertRaises(ValueError):
            GlobalMemoryStore(str(self.root/'memory'))
        self.assertFalse(key.exists())

    def test_snapshot_collectors_and_archive_reject_links(self):
        from snapshot_backend import ZipSnapshotBackend, BaseDeltaSnapshotBackend
        from open_archive import export_open_archive
        release = self.root/'release'
        release.mkdir()
        regular = release/'regular'
        regular.write_text('sample')
        try:
            (release/'linked').symlink_to(regular)
        except OSError as exc:
            self.skipTest(str(exc))
        for backend in (ZipSnapshotBackend, BaseDeltaSnapshotBackend):
            with self.assertRaises(ValueError):
                backend(self.d).create_snapshot('sample')
        (self.root/'.b2b/plan.json').write_text(json.dumps({"bricks": [{"id":"A", "deps":[]}]}))
        with self.assertRaisesRegex(ValueError, "Links and reparse points"):
            export_open_archive(self.d, include_release=True)

    def test_delta_preflight_preserves_current_files(self):
        from snapshot_backend import BaseDeltaSnapshotBackend
        backend = BaseDeltaSnapshotBackend(self.d)
        a, b = self.root/'a', self.root/'b'
        a.write_text('first')
        b.write_text('second')
        entry = backend.create_snapshot('initial')
        a.write_text('current')
        (Path(backend.blobs_dir)/entry['manifest']['b']).write_text('damaged')
        with self.assertRaises(ValueError):
            backend.restore_snapshot(entry['snapshot_id'])
        self.assertEqual(a.read_text(),'current')
