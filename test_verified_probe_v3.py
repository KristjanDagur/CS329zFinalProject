"""Offline checks for verified_probe_v3.py (no Docker, no network, no model calls)."""
import json
import os
import tempfile
import unittest
from pathlib import Path

# Select the smoke protocol only while importing, so verified_probe (v1) tests in the same
# process still load their own default protocol.
_previous = os.environ.get('VERIFIED_PROTOCOL')
os.environ['VERIFIED_PROTOCOL'] = 'verified_protocol_v3_smoke.json'
import verified_probe_v3 as v3  # noqa: E402
if _previous is None:
    os.environ.pop('VERIFIED_PROTOCOL')
else:
    os.environ['VERIFIED_PROTOCOL'] = _previous


GOLD = """diff --git a/src/pkg/core.py b/src/pkg/core.py
--- a/src/pkg/core.py
+++ b/src/pkg/core.py
@@ -1 +1 @@
-x = 1
+x = 2
diff --git a/src/pkg/tests/test_core.py b/src/pkg/tests/test_core.py
diff --git a/docs/conf.py b/docs/conf.py
diff --git a/src/pkg/new_file.py b/src/pkg/new_file.py
"""


class V3Tests(unittest.TestCase):
    def test_v1_limits_and_retrieval_settings_are_unchanged(self):
        for key in v3.SHARED_WITH_V1:
            self.assertEqual(v3.PROTOCOL[key], v3.v1.PROTOCOL[key], key)

    def test_v3_keeps_its_own_directories_and_sol_matches_v1(self):
        pilot = json.loads((v3.ROOT / 'verified_protocol.json').read_text())
        self.assertEqual(v3.PROTOCOL['model_sets']['sol']['writer_model'], pilot['writer_model'])
        self.assertNotEqual(v3.RUNS, v3.ROOT / 'runs' / 'verified')
        self.assertNotEqual(v3.CACHE, v3.ROOT / '.runtime' / 'verified')

    def test_native_is_excluded_from_restricted_mode(self):
        self.assertNotIn('native', v3.conditions_for('restricted'))
        self.assertIn('native', v3.conditions_for('normal'))
        self.assertIn('oracle', v3.conditions_for('restricted'))

    def test_model_sets_use_one_model_for_writer_and_native_explorer(self):
        for name, models in v3.PROTOCOL['model_sets'].items():
            self.assertEqual(models['writer_model'], models['explorer_baseline_model'], name)

    def test_oracle_takes_only_existing_implementation_files_under_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / 'src/pkg/tests').mkdir(parents=True)
            (ws / 'docs').mkdir()
            (ws / 'src/pkg/core.py').write_text('x = 1\n')
            (ws / 'src/pkg/tests/test_core.py').write_text('def test(): pass\n')
            (ws / 'docs/conf.py').write_text('')
            files = v3.oracle_files(ws, {'patch': GOLD}, 'core x', ['src'])
            self.assertEqual([f['path'] for f in files], ['src/pkg/core.py'])
            # Only the path comes from the gold patch; the snippet is the base-commit file content.
            self.assertIn('x = 1', files[0]['snippet'])
            self.assertNotIn('x = 2', files[0]['snippet'])

    def test_run_ids_encode_every_factor(self):
        rid = v3.run_id_for('p', 'django__django-1', 'luna', 'restricted', 'jev', 2)
        self.assertEqual(rid, 'p-luna-restricted-jev-r2-django__django-1')
        self.assertRegex(rid, r'^[A-Za-z0-9_.-]+$')

    def test_run_tests_wrapper_imports_this_runner_and_protocol(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            row = {'repo': 'pytest-dev/pytest', 'eval_script': 'source /opt/miniconda3/bin/activate\nconda activate testbed\ncd /testbed\ngit checkout abc tests\n: Start Test Output\npytest -rA t.py\n: End Test Output\n',
                   'base_commit': 'abc', 'instance_id': 'x'}
            bindir = v3.write_wrapper(out, out / 'ws', 'container', row)
            script = (bindir / 'run_tests').read_text()
            self.assertIn('import verified_probe_v3', script)
            self.assertNotIn('import verified_probe\n', script)
            self.assertIn(v3.PROTOCOL_FILE, script)

    def test_task_plan_is_complete_seeded_and_per_task(self):
        sets, modes, conds = list(v3.PROTOCOL['model_sets']), ['normal', 'restricted'], v3.PROTOCOL['conditions']
        plan = v3.task_plan('django__django-1', sets, modes, conds, 1)
        self.assertEqual(len(plan), len(sets) * (len(v3.conditions_for('normal')) + len(v3.conditions_for('restricted'))))
        self.assertEqual(plan, v3.task_plan('django__django-1', sets, modes, conds, 1))
        self.assertEqual(len(set(plan)), len(plan))

    def test_lanes_partition_the_tasks(self):
        lanes = [set(v3.lane_tasks(i)) for i in range(v3.lane_count())]
        self.assertEqual(set().union(*lanes), set(v3.instance_ids()))
        self.assertEqual(sum(map(len, lanes)), len(v3.instance_ids()))

    def test_eval_sample_contains_the_frozen_50_and_excludes_smoke(self):
        eval100 = {t['instance_id'] for t in json.loads((v3.ROOT / 'verified_sample_v3.json').read_text())['tasks']}
        frozen = {t['instance_id'] for t in json.loads((v3.ROOT / 'verified_sample.json').read_text())['tasks']}
        smoke = {t['instance_id'] for t in json.loads((v3.ROOT / 'verified_sample_v3_smoke.json').read_text())['tasks']}
        self.assertEqual(len(eval100), 100)
        self.assertTrue(frozen <= eval100)
        self.assertFalse(smoke & eval100)

    def test_smoke_tasks_are_disjoint_from_the_evaluation_sample(self):
        frozen = {t['instance_id'] for t in json.loads((v3.ROOT / 'verified_sample.json').read_text())['tasks']}
        self.assertFalse(frozen & set(v3.instance_ids()))


if __name__ == '__main__':
    unittest.main()
