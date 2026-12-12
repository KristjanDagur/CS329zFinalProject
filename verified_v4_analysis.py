"""Analysis of the SWE-bench Verified v4 retrieval-only writer, following the frozen plan in verified_protocol_v4.json.

Reads runs/verified-v4/*/result.json (first attempts 'v4-' and the once-only infrastructure reruns
'v4b-' from verified_v4_rerun.py), the replacement task in runs/verified-v4-replacement
(verified_protocol_v4_replacement.json), each run's localization records, and writes
verified_v4_evidence.json, the report macros in report/verified_v4_results.tex and a summary on stdout. Comparisons are paired by task over tasks where both runs completed. Per the
frozen failure policy every completed run counts: empty patches, timeouts and forbidden changes
are unresolved, never excluded.

    uv run --no-project --python 3.12 --with scipy python verified_v4_analysis.py
"""
import collections
import json
import math
import random
import re
from pathlib import Path

from scipy import stats

ROOT = Path(__file__).resolve().parent
PROTOCOL = json.loads((ROOT / 'verified_protocol_v4.json').read_text())
V3 = ROOT / 'verified_v3_evidence.json'
RUNS = ROOT / PROTOCOL['runs_dir']
AMENDMENT = json.loads((ROOT / 'verified_protocol_v4_replacement.json').read_text())
TASKS = {r['instance_id']: r for cache in (PROTOCOL['cache_dir'], AMENDMENT['cache_dir'])
         for r in json.loads((ROOT / cache / 'tasks.json').read_text())}
SETS = list(PROTOCOL['model_sets'])
BOOT_N, BOOT_SEED = 2000, 'cs329z-v4'


def load():
    runs = {}
    dirs = (RUNS, ROOT / AMENDMENT['runs_dir'])
    for prefix in (PROTOCOL['run_prefix'], PROTOCOL['run_prefix'] + 'b'):
        for p in sorted(q for d in dirs for q in d.glob(f"{prefix}-*/result.json")):
            r = json.loads(p.read_text())
            key = (r['model_set'], r['writer_mode'], r['condition'], r['task'])
            if key in runs:
                raise RuntimeError(f'two completed attempts for {key}')
            runs[key] = r
    # Cost comes from the reconciled spend ledgers, not result.json: first attempts wrote
    # result.json while reservations from calls killed in the 06:50-08:50 outage were still
    # open, so their accounted_cost_usd counts never-billed reservations. Those were later
    # settled at 0 (note 'reconciled'); the ledgers match what the API key was charged.
    spent = {}
    for d in dirs:
        entries = {}
        for line in (d / 'spend_ledger.jsonl').read_text().splitlines():
            e = json.loads(line)
            entries[e['id']] = e
        for e in entries.values():
            spent[e['run_id']] = spent.get(e['run_id'], 0.0) + e['amount']
    for r in runs.values():
        r['result_cost_usd'] = r['accounted_cost_usd']
        r['accounted_cost_usd'] = spent[r['run_id']]
    return runs


def completed(r):
    """A completed run (result.json written). Empty patches count as unresolved."""
    return r is not None


def mcnemar(a, b):
    """Exact two-sided McNemar test on paired booleans."""
    only_a = sum(x and not y for x, y in zip(a, b))
    only_b = sum(y and not x for x, y in zip(a, b))
    n = only_a + only_b
    p = 1.0 if n == 0 else min(1.0, stats.binomtest(only_a, n, 0.5).pvalue)
    return {'n_pairs': len(a), 'a_resolved': sum(a), 'b_resolved': sum(b),
            'a_only': only_a, 'b_only': only_b, 'p_exact': p}


def paired_numeric(a, b):
    diffs = [x - y for x, y in zip(a, b)]
    n = len(diffs)
    mean = sum(diffs) / n
    t = stats.ttest_rel(a, b) if n > 1 else None
    rng = random.Random(BOOT_SEED)
    boots = sorted(sum(diffs[rng.randrange(n)] for _ in range(n)) / n for _ in range(BOOT_N))
    return {'n_pairs': n, 'mean_a': sum(a) / n, 'mean_b': sum(b) / n, 'mean_diff_a_minus_b': mean,
            'ratio_a_over_b': (sum(a) / sum(b)) if sum(b) else None,
            't_p': None if t is None or math.isnan(t.pvalue) else float(t.pvalue),
            'boot95': [boots[int(0.025 * BOOT_N)], boots[int(0.975 * BOOT_N) - 1]]}


def pairs(runs, left, right):
    """left/right are (model_set, mode, condition); returns aligned run lists over tasks both completed."""
    ids = sorted({k[3] for k in runs})
    both = [(runs.get((*left, i)), runs.get((*right, i))) for i in ids]
    both = [(x, y) for x, y in both if completed(x) and completed(y)]
    return [x for x, _ in both], [y for _, y in both]


def compare(runs, left, right, numeric=False):
    a, b = pairs(runs, left, right)
    out = {'a': '/'.join(left), 'b': '/'.join(right),
           'resolved': mcnemar([r['resolved'] for r in a], [r['resolved'] for r in b])}
    if numeric:
        out['cost_usd'] = paired_numeric([r['accounted_cost_usd'] for r in a], [r['accounted_cost_usd'] for r in b])
        out['agent_s'] = paired_numeric([r['agent_elapsed_s'] for r in a], [r['agent_elapsed_s'] for r in b])
    return out


def gold_files(iid):
    repo = TASKS[iid]['repo']
    roots = PROTOCOL['source_roots'][repo]
    return {p for p in re.findall(r'^diff --git a/(\S+) b/', TASKS[iid]['patch'], flags=re.M)
            if any(p.startswith(r + '/') for r in roots) and p.endswith('.py') and 'tests' not in Path(p).parts}


def returned_files(r):
    """Every file any explore call returned in this run (BM25/Jev/oracle conditions)."""
    out = set()
    for p in sorted((RUNS / r['run_id']).glob('localization-*.json')):
        out |= set(json.loads(p.read_text()).get('selected') or [])
    return out


def cell_table(runs):
    table = {}
    for s in SETS:
        for c in PROTOCOL['conditions']:
            g = [r for k, r in runs.items() if k[:3] == (s, 'retrieval', c)]
            if not g:
                continue
            returned = [bool(gold_files(r['task']) & returned_files(r)) for r in g] if c != 'native' else []
            read = [r['gold_files_read'] for r in g if r.get('gold_files_read') is not None]
            table[f'{s}/{c}'] = {
                'runs': len(g), 'graded': sum(r.get('grading_status') == 'graded' for r in g),
                'empty_patch': sum(r.get('grading_status') == 'empty_patch' for r in g), 'resolved': sum(r['resolved'] for r in g),
                'resolved_rate': sum(r['resolved'] for r in g) / len(g),
                'mean_cost_usd': sum(r['accounted_cost_usd'] for r in g) / len(g),
                'mean_agent_s': sum(r['agent_elapsed_s'] for r in g) / len(g),
                'mean_wall_s': sum(r['wall_s'] for r in g) / len(g),
                'mean_explore_calls': sum(r['explore_calls'] for r in g) / len(g),
                'gold_returned_rate': sum(returned) / len(returned) if returned else None,
                'gold_read_rate': sum(read) / len(read) if read else None,
                'directory_reads': sum(r['directory_reads'] for r in g),
                'mean_run_tests_calls': sum(r['run_tests_calls'] for r in g) / len(g),
                'fallbacks': sum(r['fallbacks'] for r in g), 'timeouts': sum(r['timed_out'] for r in g),
                'forbidden_change_runs': sum(bool(r.get('forbidden_changes')) for r in g),
                'incomplete_costs': sum(not r.get('costs_complete', True) for r in g)}
    return table


def per_repo(runs):
    out = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0]))
    for (s, mode, c, _), r in runs.items():
        cell = out[r['repo']][f'{s}/{c}']
        cell[0] += r['resolved']
        cell[1] += 1
    return {repo: {k: f'{v[0]}/{v[1]}' for k, v in sorted(cells.items())} for repo, cells in sorted(out.items())}

def pct(x):
    return f'{100 * x:.0f}'


def write_tex(ev):
    """LaTeX macros for report/final_report.tex; every number comes from the evidence above."""
    names = {'sol': 'Sol', 'luna': 'Luna'}
    conds = {'native': 'Native', 'jev': 'Jev', 'search': 'Search', 'oracle': 'Oracle'}
    m = {'VfTasks': ev['tasks'], 'VfRuns': f"{ev['runs']:,}", 'VfSpend': f"{ev['total_cost_usd']:.2f}"}

    def money(x):
        return f'{x:.3f}' if x >= 0.01 else f'{x:.4f}'

    def fmt_p(p):
        return '<0.001' if p < 0.001 else f'={p:.3f}'.rstrip('0') if p < 0.995 else '=1.00'
    for key, c in ev['cells'].items():
        s, cond = key.split('/')
        stem = f'Vf{names[s]}{conds[cond]}'
        m[stem], m[stem + 'Empty'] = c['resolved'], c['empty_patch']
        m[stem + 'Cost'], m[stem + 'Time'] = money(c['mean_cost_usd']), f"{c['mean_agent_s']:.0f}"
        m[stem + 'Explore'] = f"{c['mean_explore_calls']:.1f}"
        if c['gold_returned_rate'] is not None:
            m[stem + 'Returned'] = pct(c['gold_returned_rate'])
        if c['gold_read_rate'] is not None:
            m[stem + 'Read'] = pct(c['gold_read_rate'])
    for c in ev['primary']:
        s = names[c['a'].split('/')[0]]
        r = c['resolved']
        m[f'Vf{s}PrimJevOnly'], m[f'Vf{s}PrimSearchOnly'], m[f'Vf{s}PrimP'] = r['a_only'], r['b_only'], fmt_p(r['p_exact'])
    for group in ('jev_vs_native', 'search_vs_native', 'oracle'):
        for c in ev['secondary'][group]:
            s = names[c['a'].split('/')[0]]
            a, b = conds[c['a'].split('/')[2]], conds[c['b'].split('/')[2]]
            m[f'Vf{s}{a}{b}P'] = fmt_p(c['resolved']['p_exact'])
            if 'cost_usd' in c:
                m[f'Vf{s}{a}Saving'] = pct(1 - c['cost_usd']['ratio_a_over_b'])
                m[f'Vf{s}{a}TimeCut'] = f"{-c['agent_s']['mean_diff_a_minus_b']:.0f}"
    m['VfSolLunaMaxP'] = fmt_p(max(c['resolved']['p_exact'] for c in ev['secondary']['sol_vs_luna']))

    def cell(s, cond):
        c = ev['cells'].get(f'{s}/{cond}')
        return '---' if c is None else f"{c['resolved']} (\\${money(c['mean_cost_usd'])}, {c['mean_explore_calls']:.1f})"
    labels = {'native': 'Native explorer', 'jev': 'Jev (top 3 of BM25 12)', 'search': 'BM25 top 3', 'oracle': 'Oracle files'}
    rows = '\n'.join(' & '.join([labels[c]] + [cell(s, c) for s in SETS]) + r' \\' for c in PROTOCOL['conditions'])
    lines = ['% Generated by verified_v4_analysis.py from verified_v4_evidence.json; do not edit by hand.']
    lines += [f'\\newcommand{{\\{k}}}{{{v}}}' for k, v in m.items()]
    lines += ['\\newcommand{\\VerifiedVfRows}{', rows, '}']
    (ROOT / 'report' / 'verified_v4_results.tex').write_text('\n'.join(lines) + '\n')


def main():
    runs = load()
    ev = {'protocol': PROTOCOL['protocol'], 'runs': len(runs),
          'graded': sum(r.get('grading_status') == 'graded' for r in runs.values()),
          'tasks': len({k[3] for k in runs}), 'total_cost_usd': sum(r['accounted_cost_usd'] for r in runs.values()),
          'batch_errors': len(list(RUNS.glob('*.batch-error.json'))),
          'cells': cell_table(runs), 'primary': [],
          'secondary': {'jev_vs_native': [], 'search_vs_native': [], 'oracle': [], 'sol_vs_luna': []},
          'per_repo': per_repo(runs)}
    for s in SETS:
        ev['primary'].append(compare(runs, (s, 'retrieval', 'jev'), (s, 'retrieval', 'search'), numeric=True))
        ev['secondary']['jev_vs_native'].append(compare(runs, (s, 'retrieval', 'jev'), (s, 'retrieval', 'native'), numeric=True))
        ev['secondary']['search_vs_native'].append(compare(runs, (s, 'retrieval', 'search'), (s, 'retrieval', 'native'), numeric=True))
        for other in ('jev', 'search'):
            ev['secondary']['oracle'].append(compare(runs, (s, 'retrieval', 'oracle'), (s, 'retrieval', other)))
    for c in PROTOCOL['conditions']:
        ev['secondary']['sol_vs_luna'].append(compare(runs, ('sol', 'retrieval', c), ('luna', 'retrieval', c), numeric=True))
    if V3.exists():
        v3 = json.loads(V3.read_text())['cells']
        ev['v3_reference'] = {f'{s}/{c}': {mode: v3.get(f'{s}/{mode}/{c}', {}).get('resolved') for mode in ('normal', 'restricted')}
                              for s in SETS for c in PROTOCOL['conditions']}
    (ROOT / 'verified_v4_evidence.json').write_text(json.dumps(ev, indent=1) + '\n')
    write_tex(ev)

    print(f"{ev['runs']} runs, {ev['graded']} graded, {ev['tasks']} tasks, ${ev['total_cost_usd']:.2f}, batch errors {ev['batch_errors']}\n")
    print(f"{'cell':14} {'resolved':>9} {'empty':>5} {'cost$':>7} {'agent_s':>8} {'explore':>7} {'goldret':>7} {'goldread':>8}")
    for k, v in ev['cells'].items():
        f = lambda x: '' if x is None else f'{x:.2f}'
        print(f"{k:14} {v['resolved']:>4}/{v['runs']:<4} {v['empty_patch']:>5} {v['mean_cost_usd']:>7.4f} {v['mean_agent_s']:>8.1f} "
              f"{v['mean_explore_calls']:>7.2f} {f(v['gold_returned_rate']):>7} {f(v['gold_read_rate']):>8}")

    def line(c):
        m = c['resolved']
        s = f"{c['a']} vs {c['b']}: {m['a_resolved']} vs {m['b_resolved']} of {m['n_pairs']} (a-only {m['a_only']}, b-only {m['b_only']}) p={m['p_exact']:.3f}"
        for f in ('cost_usd', 'agent_s'):
            if f in c:
                x = c[f]
                s += f"\n    {f}: {x['mean_a']:.4g} vs {x['mean_b']:.4g}, diff {x['mean_diff_a_minus_b']:.4g} CI [{x['boot95'][0]:.4g}, {x['boot95'][1]:.4g}] t p={x['t_p']:.3g}"
        return s
    print('\nPRIMARY (retrieval writer, jev vs search)')
    for c in ev['primary']:
        print(' ', line(c))
    for name, group in ev['secondary'].items():
        print(f'\n{name}')
        for c in group:
            print(' ', line(c))


if __name__ == '__main__':
    main()
