"""Offline checks for rerank_study.py (no network, no models, no API calls)."""
import collections
import json
import unittest

import localization_study as loc
import rerank_study as r


class RerankTests(unittest.TestCase):
    def test_bm25_matches_the_localization_study(self):
        files = {'pkg/a.py': 'def parse_header(x):\n    return x\n', 'pkg/b.py': 'class Writer:\n    pass\n',
                 'pkg/header_utils.py': 'HEADER = 1\n# parse header values\n', 'pkg/c.py': ''}
        query = 'Header parsing fails in parse_header for Writer'
        expected = loc.candidates(files, query, 4)
        docs = [(p, collections.Counter(r.words(p)) + collections.Counter(r.words(files[p])), 0) for p in sorted(files)]
        docs = [(p, c, sum(c.values())) for p, c, _ in docs]
        got = r.bm25_rank(docs, query, 4)
        self.assertEqual([p for p, _ in got], [c['path'] for c in expected])
        for (_, s), c in zip(got, expected):
            self.assertAlmostEqual(s, c['retrieval_score'], places=9)

    def test_implementation_file_rule(self):
        self.assertTrue(r.is_implementation('src/pkg/core.py'))
        for p in ('pkg/tests/x.py', 'testing/x.py', 'pkg/test_x.py', 'pkg/x_test.py', 'conftest.py', 'docs/conf.py',
                  'examples/a.py', 'pkg/core.pyx', 'asv_bench/b.py'):
            self.assertFalse(r.is_implementation(p), p)

    def test_metrics(self):
        order = ['a', 'g1', 'b', 'c', 'd', 'e', 'f', 'h', 'i', 'j', 'g2']
        m = r.metrics(order, ['g1', 'g2'])
        self.assertEqual(m['hit@5'], 1.0)
        self.assertEqual(m['all@10'], 0.0)
        self.assertEqual(m['recall@10'], 0.5)
        self.assertAlmostEqual(m['mrr'], 0.5)
        self.assertAlmostEqual(m['ndcg@10'], (1 / 1.5849625007211562) / (1 + 1 / 1.5849625007211562))
        self.assertEqual(r.metrics(['x'], ['g'])['ndcg@10'], 0.0)

    def test_ranking_breaks_ties_in_retriever_order(self):
        self.assertEqual(r.ranking(['a', 'b', 'c'], [0.5, 0.9, 0.5]), ['b', 'a', 'c'])

    def test_scores_must_cover_every_candidate(self):
        self.assertEqual(r.valid_scores({'file_0': 0.2, 'file_1': {'noul': 0.7}}, 2), [0.2, 0.7])
        for bad in ({'file_0': 0.2}, {'file_0': 1.5, 'file_1': 0}, {'file_0': True, 'file_1': 0}):
            with self.assertRaises((KeyError, ValueError)):
                r.valid_scores(bad, 2)

    def test_requests_never_contain_gold(self):
        task = {'id': 'x', 'dataset': 'swebench', 'query': 'q', 'patch': 'diff --git a/secret.py b/secret.py'}
        rec = {'bm25': [['a.py', 1.0], ['b.py', 0.5]], 'snippets': {'a.py': '1: a', 'b.py': '1: b'}, 'gold': ['secret.py']}
        state, questions = r.state_and_questions(task, rec, 'bm25', 50)
        text = json.dumps({'state': state, 'questions': questions})
        self.assertNotIn('secret', text)
        self.assertEqual(len(questions), 2)
        self.assertIn('implementation location', questions['file_0']['instructions'])
        bright = dict(task, dataset='bright_pony')
        self.assertIn('help answer the query', r.state_and_questions(bright, rec, 'bm25', 50)[1]['file_1']['instructions'])

    def test_protocol_pins_every_dataset_revision(self):
        d = r.PROTOCOL['datasets']
        for ds in (d['swebench'], d['swebench']['subsets']['lite'], d['swebench']['subsets']['verified'], d['locbench'], d['bright']):
            self.assertRegex(ds['revision'], r'^[0-9a-f]{40}$')


if __name__ == '__main__':
    unittest.main()
