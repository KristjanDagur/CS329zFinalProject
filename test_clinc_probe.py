"""Offline checks for the CLINC150 Jev-in-the-loop study; no network or model calls."""
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

import clinc_probe as cp

LABELS = [f'intent_{i}' for i in range(150)] + ['oos']


def jev_response(choice, top=0.97):
    rest = (1 - top) / (len(LABELS) - 1)
    probs = {l: (top if l == choice else rest) for l in LABELS}
    return {'answers': {'intent': {'choice': choice, 'probabilities': probs}}}


class ClincChecks(unittest.TestCase):
    def test_protocol_fixes_threshold_and_two_conditions(self):
        self.assertEqual(cp.P['threshold'], 0.96)
        self.assertEqual(set(cp.P['conditions']), {'agent', 'jev', 'with_jev'})
        self.assertEqual(set(cp.P['phase_budget_usd']), {'smoke', 'test'})

    def test_jev_parsing_accepts_151_labels_and_rejects_bad_ones(self):
        parsed = cp.parse_jev(jev_response('oos'), LABELS)
        self.assertEqual(parsed['prediction'], 'oos')
        self.assertAlmostEqual(parsed['score'], 0.97)
        bad = jev_response('intent_3')
        bad['answers']['intent']['probabilities'].pop('oos')
        with self.assertRaises(ValueError):
            cp.parse_jev(bad, LABELS)
        wrong_argmax = jev_response('intent_3')
        wrong_argmax['answers']['intent']['choice'] = 'intent_4'
        with self.assertRaises(ValueError):
            cp.parse_jev(wrong_argmax, LABELS)

    def test_with_jev_uses_jev_only_when_confident_and_escalates_failures(self):
        rows = [dict(id=f'r{i}', label=l) for i, l in enumerate(['a', 'b', 'oos', 'c'])]
        jev = {'r0': dict(status='complete', prediction='a', score=0.99, cost_usd=0.0002),
               'r1': dict(status='complete', prediction='x', score=0.80, cost_usd=0.0002),
               'r2': dict(status='failed', prediction=None, cost_usd=0.0002),
               'r3': dict(status='complete', prediction='c', score=0.96, cost_usd=0.0002)}
        agent = {f'r{i}': dict(status='complete', prediction=p, cost_usd=0.01, elapsed_s=5)
                 for i, p in enumerate(['wrong', 'b', 'oos', 'c'])}
        out = {o['id']: o for o in cp.combine(rows, jev, agent, 0.96)}
        self.assertTrue(out['r0']['used_jev'])
        self.assertEqual(out['r0']['with_jev'], 'a')
        self.assertAlmostEqual(out['r0']['with_jev_cost'], 0.0002)
        self.assertFalse(out['r1']['used_jev'])
        self.assertEqual(out['r1']['with_jev'], 'b')
        self.assertAlmostEqual(out['r1']['with_jev_cost'], 0.0102)
        self.assertFalse(out['r2']['used_jev'])
        self.assertEqual(out['r2']['with_jev'], 'oos')
        self.assertTrue(out['r3']['used_jev'])

    def test_failed_agent_counts_as_incorrect(self):
        rows = [dict(id='r0', label='a')]
        out = cp.combine(rows, {}, {'r0': dict(status='failed', prediction=None, cost_usd=0.01)}, 0.96)
        summary = cp.summarize(out, 'agent')
        self.assertEqual(summary['accuracy'], 0.0)
        self.assertEqual(summary['missing'], 1)

    def test_summary_splits_in_scope_and_out_of_scope(self):
        out = [dict(gold='a', oos=False, agent='a', agent_cost=1.0), dict(gold='oos', oos=True, agent='b', agent_cost=1.0)]
        s = cp.summarize(out, 'agent')
        self.assertEqual((s['accuracy'], s['in_scope_accuracy'], s['oos_accuracy']), (0.5, 1.0, 0.0))

    def test_mcnemar_exact_known_values(self):
        self.assertEqual(cp.mcnemar_exact(0, 0), 1.0)
        self.assertAlmostEqual(cp.mcnemar_exact(0, 6), 2 / 64)
        self.assertAlmostEqual(cp.mcnemar_exact(10, 2), 2 * sum(math.comb(12, i) for i in range(3)) / 4096)
        self.assertAlmostEqual(cp.mcnemar_exact(5, 5), 1.0)

    def test_paired_t_and_bootstrap(self):
        r = cp.paired_t([-0.01] * 50 + [-0.012] * 50)
        self.assertLess(r['mean'], 0)
        self.assertLess(r['p_normal_approx'], 1e-6)
        lo, hi = cp.bootstrap_ci([1.0] * 10 + [0.0] * 10, seed=1, reps=500)
        self.assertLessEqual(lo, 0.5)
        self.assertGreaterEqual(hi, 0.5)

    def test_progress_line_reports_eta_and_projected_spend(self):
        class FakeLedger:
            spent = 0.0
            def status(self):
                return {'accounted_usd': self.spent}
        ledger = FakeLedger()
        progress = cp.Progress(10, ledger, 'test')
        progress.tty = False
        progress.started -= 20          # pretend 20 s have passed
        for _ in range(4):
            ledger.spent += 0.5
            progress.update({'status': 'complete'})
        line = progress.line()
        self.assertIn('4/10 (40.0%)', line)
        self.assertIn('ETA 00:30', line)            # 4 jobs in 20 s -> 6 left take 30 s
        self.assertIn('spent $2.00 → ~$5.00', line)
        progress.update({'status': 'complete', 'resumed': True})
        self.assertIn('(1 resumed)', progress.line())
        self.assertEqual(cp.clock(3725), '1:02:05')

    def test_agent_must_cite_retrieved_support(self):
        tools = [dict(tool='search_examples', result=[dict(support_id='train-00001')])]
        ok = cp.validate_agent('{"intent": "oos", "support_ids": ["train-00001"]}', {'oos': {}}, tools)
        self.assertEqual(ok['prediction'], 'oos')
        with self.assertRaises(ValueError):
            cp.validate_agent('{"intent": "oos", "support_ids": ["invented"]}', {'oos': {}}, tools)
        with self.assertRaises(ValueError):
            cp.validate_agent('{"intent": "oos", "support_ids": ["train-00001"]}', {'oos': {}}, [])



class LunaAmendmentChecks(unittest.TestCase):
    """The Luna amendment changes only the agent model and reuses v1's Jev decisions."""
    root = Path(cp.__file__).resolve().parent

    def protocols(self):
        return (json.loads((self.root / 'clinc_protocol.json').read_text()),
                json.loads((self.root / 'clinc_protocol_luna.json').read_text()))

    def test_only_the_agent_model_and_bookkeeping_change(self):
        v1, luna = self.protocols()
        self.assertEqual(v1['strong_model'], 'openai/gpt-6.1-sol')
        self.assertEqual(luna['strong_model'], 'openai/gpt-6-luna')
        for key in cp.JEV_FIELDS + ('threshold', 'agent_prompt', 'opencode_version', 'max_output_tokens',
                                    'max_model_requests_per_agent', 'max_retrieval_calls', 'retrieval_limit',
                                    'timeout_s', 'max_input_bytes', 'task_budget_usd', 'failure_policy'):
            self.assertEqual(v1.get(key), luna.get(key), key)
        self.assertNotEqual(luna['runs_dir'], v1.get('runs_dir', 'runs/clinc150'))
        self.assertEqual(luna['reuse_jev']['from_protocol'], 'clinc_protocol.json')

    def test_environment_selects_protocol_runs_dir_and_sources(self):
        code = 'import clinc_probe as cp; print(cp.P["name"], cp.RUNS.name, repr(cp.SUFFIX), cp.SOURCES[-1])'
        env = dict(os.environ, CLINC_PROTOCOL='clinc_protocol_luna.json')
        out = subprocess.run([sys.executable, '-c', code], cwd=self.root, env=env, capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.split(), ['clinc150-jev-cascade-luna-v1', 'clinc150-luna', "'_luna'", 'clinc_protocol_luna.json'])
        env['CLINC_PROTOCOL'] = '../elsewhere.json'
        bad = subprocess.run([sys.executable, '-c', code], cwd=self.root, env=env, capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0)

    def test_jev_reuse_refuses_a_different_jev_request(self):
        v1, luna = self.protocols()
        changed = dict(v1, decision_instructions='something else')
        with mock.patch.object(cp, 'P', luna), mock.patch.object(cp, 'foreign_results', return_value=(changed, {})):
            with self.assertRaisesRegex(RuntimeError, 'decision_instructions'):
                cp.results('smoke', 'jev')
        with mock.patch.object(cp, 'P', luna), mock.patch.object(cp, 'foreign_results', return_value=(v1, {'r0': {}})):
            self.assertEqual(cp.results('smoke', 'jev'), {'r0': {}})

    def test_collect_never_buys_reused_jev_decisions(self):
        _, luna = self.protocols()
        with mock.patch.object(cp, 'P', luna):
            with self.assertRaisesRegex(RuntimeError, 'reuses Jev'):
                cp.Collector.collect(None, 'smoke', ['jev', 'agent'], 0, 1)

    def test_paired_comparison_with_reference_agent(self):
        _, luna = self.protocols()
        rows = [dict(id=f'r{i}', label=l) for i, l in enumerate(['a', 'b', 'c', 'd'])]
        jev = {r['id']: dict(status='complete', prediction=r['label'], score=0.5, cost_usd=0.0) for r in rows}
        mine = {f'r{i}': dict(status='complete', prediction=p, cost_usd=0.001, elapsed_s=1)
                for i, p in enumerate(['a', 'b', 'x', 'd'])}           # wrong on r2
        ref = {f'r{i}': dict(status='complete', prediction=p, cost_usd=0.01, elapsed_s=3)
               for i, p in enumerate(['a', 'y', 'c', 'z'])}           # wrong on r1, r3
        outcomes = cp.combine(rows, jev, mine, luna['threshold'])
        with mock.patch.object(cp, 'P', luna), mock.patch.object(cp, 'foreign_results', return_value=({}, ref)), \
                mock.patch.object(cp, 'signature_for', return_value='0' * 64):
            out = cp.compare_with_reference(rows, outcomes, 'smoke')
        self.assertEqual(out['reference']['accuracy'], 0.5)
        agent = out['agent']
        self.assertEqual((agent['policy_right_reference_wrong'], agent['policy_wrong_reference_right']), (2, 1))
        self.assertAlmostEqual(agent['accuracy_difference'], 0.25)
        self.assertAlmostEqual(agent['p_value'], 1.0)
        self.assertAlmostEqual(agent['relative_cost_change'], -0.9)

    def test_smoke_gate_refuses_unless_explicitly_waived(self):
        smoke = [dict(id=f's{i}') for i in range(50)]
        rs = {r['id']: dict(status='failed' if i < 3 else 'complete') for i, r in enumerate(smoke)}

        class PastTheGate(Exception):
            pass
        with mock.patch.object(cp, 'read', return_value=smoke), mock.patch.object(cp, 'results', return_value=rs), \
                mock.patch.object(cp, 'protocol_signature', side_effect=PastTheGate):
            with self.assertRaisesRegex(RuntimeError, 'More than 5%'):
                cp.freeze()
            with self.assertRaises(PastTheGate):
                cp.freeze(waive_smoke_gate=True)
        self.assertIn('no claim', cp.SMOKE_GATE_WAIVER)


if __name__ == '__main__':
    unittest.main()
