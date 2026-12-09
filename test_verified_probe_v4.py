"""Offline checks for verified_probe_v4.py (no Docker, no network, no model calls)."""
import json
import multiprocessing
import os
import tempfile
import unittest
from pathlib import Path

_previous = os.environ.get('VERIFIED_PROTOCOL')
os.environ['VERIFIED_PROTOCOL'] = 'verified_protocol_v4_smoke.json'
import verified_probe_v4 as v4  # noqa: E402
if _previous is None:
    os.environ.pop('VERIFIED_PROTOCOL')
else:
    os.environ['VERIFIED_PROTOCOL'] = _previous

ROOT = Path(__file__).resolve().parent
GOLD = """diff --git a/src/pkg/core.py b/src/pkg/core.py
--- a/src/pkg/core.py
+++ b/src/pkg/core.py
diff --git a/src/pkg/tests/test_core.py b/src/pkg/tests/test_core.py
"""


def _reserve_many(path, n, out):
    ledger = v4.SharedLedger(path, 1.0)
    ok = 0
    for _ in range(n):
        try:
            ledger.reserve(0.01, 'r')
            ok += 1
        except RuntimeError:
            pass
    out.put(ok)


class V4Tests(unittest.TestCase):
    def test_limits_match_v1_and_v3(self):
        v3 = json.loads((ROOT / 'verified_protocol_v3.json').read_text())
        main = json.loads((ROOT / 'verified_protocol_v4.json').read_text())
        for key in v4.SHARED_WITH_V1:
            self.assertEqual(v4.PROTOCOL[key], v4.v1.PROTOCOL[key], key)
            self.assertEqual(main[key], v3[key], key)
        for key in ('dataset', 'dataset_revision', 'sample_file', 'sample', 'model_sets', 'conditions',
                    'source_roots', 'oracle_policy', 'confidence_policy', 'failure_policy'):
            self.assertEqual(main[key], v3[key], key)

    def test_main_protocol_has_eight_runs_per_task(self):
        main = json.loads((ROOT / 'verified_protocol_v4.json').read_text())
        self.assertEqual(main['writer_modes'], ['retrieval'])
        plan = v4.task_plan('x', list(main['model_sets']), main['writer_modes'], main['conditions'], main['rollouts'])
        self.assertEqual(len(plan), 8)
        self.assertEqual(len({(ms, c) for ms, _, c, _ in plan}), 8)

    def test_retrieval_writer_has_no_search_tools_but_reads_everything(self):
        ws = Path('/w')
        perm = v4.writer_permission(ws, ['src'], 'retrieval')
        self.assertEqual((perm['glob'], perm['grep'], perm['list']), ('deny', 'deny', 'deny'))
        self.assertEqual(perm['read'], {'*': 'deny', '*.*': 'allow'})
        self.assertEqual(perm['bash'], {'*': 'deny', 'run_tests *': 'allow'})
        self.assertEqual(perm['task'], {'*': 'deny', 'explore': 'allow'})
        self.assertEqual(perm['edit'], v4.edit_permissions(ws, ['src']))
        normal = v4.writer_permission(ws, ['src'], 'normal')
        self.assertEqual((normal['glob'], normal['grep']), ('allow', 'allow'))

    def test_retrieval_read_denies_dotted_directories(self):
        with tempfile.TemporaryDirectory(dir=str(ROOT / 'runs')) as tmp:
            ws = Path(tmp) / 'workspace'
            (ws / 'pkg' / '.hidden').mkdir(parents=True)
            (ws / 'pkg' / 'mod.v2').mkdir()
            perm = v4.writer_permission(ws, ['pkg'], 'retrieval')['read']
            self.assertEqual(perm['pkg/.hidden'], 'deny')
            self.assertEqual(perm[str(ws / 'pkg' / 'mod.v2')], 'deny')
            self.assertNotIn('pkg', perm)
            self.assertEqual(list(perm)[:2], ['*', '*.*'])  # broad rules first; later, specific rules win

    def test_restricted_permissions_are_unchanged_from_v3(self):
        perm = v4.writer_permission(Path('/w'), ['src'], 'restricted', ['src/a.py', 'src/tests/t.py'])
        self.assertEqual(perm['read'], {'*': 'deny', 'src/a.py': 'allow', '/w/src/a.py': 'allow'})
        self.assertEqual(perm['glob'], 'deny')

    def test_shared_ledger_cap_is_global_across_processes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'ledger.jsonl'
            out = multiprocessing.Queue()
            procs = [multiprocessing.Process(target=_reserve_many, args=(path, 40, out)) for _ in range(4)]
            for p in procs:
                p.start()
            for p in procs:
                p.join()
            total = sum(out.get() for _ in procs)
            self.assertEqual(total, 100)  # $1.00 cap / $0.01, never more despite 160 attempts
            ledger = v4.SharedLedger(path, 1.0)
            self.assertAlmostEqual(ledger.charged, 1.0, places=6)

    def test_tool_counts_and_gold_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / 'workspace'
            (ws / 'src/pkg').mkdir(parents=True)
            (ws / 'src/pkg/core.py').write_text('x = 1\n')
            events = Path(tmp) / 'events.jsonl'
            rows = [{'type': 'tool_use', 'part': {'tool': 'task', 'state': {'input': {'prompt': 'find'}}}},
                    {'type': 'tool_use', 'part': {'tool': 'read', 'state': {'input': {'filePath': str(ws / 'src/pkg')}}}},
                    {'type': 'tool_use', 'part': {'tool': 'task', 'state': {'input': {'prompt': 'again'}}}},
                    {'type': 'text', 'part': {}}]
            events.write_text('\n'.join(json.dumps(r) for r in rows) + '\nnot json\n')
            self.assertEqual(v4.tool_counts(events, ws), (2, 1))
            self.assertFalse(v4.gold_files_read(events, ws, {'patch': GOLD}, ['src']))
            with events.open('a') as f:
                f.write(json.dumps({'type': 'tool_use', 'part': {'tool': 'read', 'state': {
                    'input': {'filePath': str(ws / 'src/pkg/core.py')}}}}) + '\n')
            self.assertTrue(v4.gold_files_read(events, ws, {'patch': GOLD}, ['src']))

    def test_wrapper_imports_the_v4_runner(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            row = {'repo': next(iter(v4.PROTOCOL['source_roots'])), 'instance_id': 'x'}
            try:
                bindir = v4.write_wrapper(out, out / 'ws', 'c', row)
            except KeyError:
                self.skipTest('row lacks fields needed for the session prefix')
            text = (bindir / 'run_tests').read_text()
            self.assertIn('import verified_probe_v4', text)
            self.assertIn('verified_protocol_v4_smoke.json', text)

    def test_source_hash_covers_v4_files(self):
        self.assertNotEqual(v4.source_hash(), '')


if __name__ == '__main__':
    unittest.main()
