"""Analysis of the SWE-bench Verified v3 evaluation, following the frozen plan in verified_protocol_v3.json.

Reads runs/verified-v3/*/result.json plus the amendment's replacement task
(verified_protocol_v3_replacement.json, runs/verified-v3-replacement) and writes verified_v3_evidence.json
(100 tasks), the report macros in report/verified_v3_results.tex and a readable summary on stdout.
With --original it reproduces the frozen 99-task analysis into verified_v3_evidence_99.json only. Comparisons are paired by task over tasks where both runs completed. Per the
frozen failure policy every completed run counts: empty patches, timeouts and forbidden changes
are unresolved, never excluded.

    uv run --no-project --python 3.12 --with scipy python verified_v3_analysis.py [--original]
"""
import collections
import sys
import json
import math
import random
import re
from pathlib import Path

from scipy import stats

ROOT = Path(__file__).resolve().parent
PROTOCOL = json.loads((ROOT / 'verified_protocol_v3.json').read_text())
RUNS = ROOT / PROTOCOL['runs_dir']
AMENDMENT = json.loads((ROOT / 'verified_protocol_v3_replacement.json').read_text())
ORIGINAL = '--original' in sys.argv[1:]
TASKS = {r['instance_id']: r for cache in (PROTOCOL['cache_dir'], AMENDMENT['cache_dir'])
         for r in json.loads((ROOT / cache / 'tasks.json').read_text())}
SETS = list(PROTOCOL['model_sets'])
BOOT_N, BOOT_SEED = 2000, 'cs329z-v3'


def load():
    runs = {}
    dirs = [RUNS] if ORIGINAL else [RUNS, ROOT / AMENDMENT['runs_dir']]
    for p in sorted(q for d in dirs for q in d.glob(f"{PROTOCOL['run_prefix']}-*/result.json")):
        r = json.loads(p.read_text())
        runs[(r['model_set'], r['writer_mode'], r['condition'], r['task'])] = r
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


def cell_table(runs):
    table = {}
    for s in SETS:
        for mode in PROTOCOL['writer_modes']:
            for c in PROTOCOL['conditions']:
                g = [r for k, r in runs.items() if k[:3] == (s, mode, c)]
                if not g:
                    continue
                ok = [r for r in g if completed(r)]
                hits = [bool(gold_files(r['task']) & set(r.get('selected_files') or [])) for r in ok
                        if r.get('selected_files')]
                table[f'{s}/{mode}/{c}'] = {
                    'runs': len(g), 'graded': sum(r.get('grading_status') == 'graded' for r in g),
                    'empty_patch': sum(r.get('grading_status') == 'empty_patch' for r in g), 'resolved': sum(r['resolved'] for r in ok),
                    'resolved_rate': sum(r['resolved'] for r in ok) / len(ok) if ok else None,
                    'mean_cost_usd': sum(r['accounted_cost_usd'] for r in ok) / len(ok),
                    'mean_agent_s': sum(r['agent_elapsed_s'] for r in ok) / len(ok),
                    'mean_wall_s': sum(r['wall_s'] for r in ok) / len(ok),
                    'gold_hit_rate': sum(hits) / len(hits) if hits else None,
                    'mean_run_tests_calls': sum(r['run_tests_calls'] for r in ok) / len(ok),
                    'fallbacks': sum(r['fallbacks'] for r in g), 'timeouts': sum(r['timed_out'] for r in g),
                    'forbidden_change_runs': sum(bool(r.get('forbidden_changes')) for r in g),
                    'incomplete_costs': sum(not r.get('costs_complete', True) for r in g)}
    return table


def per_repo(runs):
    out = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0]))
    for (s, mode, c, _), r in runs.items():
        if completed(r):
            cell = out[r['repo']][f'{s}/{mode}/{c}']
            cell[0] += r['resolved']
            cell[1] += 1
    return {repo: {k: f'{v[0]}/{v[1]}' for k, v in sorted(cells.items())} for repo, cells in sorted(out.items())}


def pct(x):
    return f'{100 * x:.0f}'


def write_tex(ev):
    """LaTeX macros for report/final_report.tex; every number comes from the evidence above."""
    cells = ev['cells']
    names = {'sol': 'Sol', 'luna': 'Luna'}
    conds = {'native': 'Native', 'jev': 'Jev', 'search': 'Search', 'oracle': 'Oracle'}
    modes = {'normal': '', 'restricted': 'R'}
    m = {'VtTasks': ev['tasks'], 'VtRuns': f"{ev['runs']:,}", 'VtSpend': f"{ev['total_cost_usd']:.2f}"}
    for key, c in cells.items():
        s, mode, cond = key.split('/')
        stem = f'Vt{names[s]}{modes[mode]}{conds[cond]}'
        m[stem] = c['resolved']
        m[stem + 'Empty'] = c['empty_patch']
        if mode == 'normal':
            m[stem + 'Cost'] = f"{c['mean_cost_usd']:.3f}" if c['mean_cost_usd'] >= 0.01 else f"{c['mean_cost_usd']:.4f}"
            m[stem + 'Time'] = f"{c['mean_agent_s']:.0f}"
        if c['gold_hit_rate'] is not None:
            m[stem + 'Hit'] = pct(c['gold_hit_rate'])

    def fmt_p(p):
        return '<0.001' if p < 0.001 else f'={p:.3f}'.rstrip('0') if p < 0.995 else '=1.00'
    for c in ev['primary']:
        s = names[c['a'].split('/')[0]]
        r = c['resolved']
        m[f'Vt{s}PrimJevOnly'], m[f'Vt{s}PrimSearchOnly'], m[f'Vt{s}PrimP'] = r['a_only'], r['b_only'], fmt_p(r['p_exact'])
    for group, tag in (('jev_vs_native_normal', 'Jev'), ('search_vs_native_normal', 'Search')):
        for c in ev['secondary'][group]:
            s = names[c['a'].split('/')[0]]
            cost, t = c['cost_usd'], c['agent_s']
            m[f'Vt{s}{tag}NativeP'] = fmt_p(c['resolved']['p_exact'])
            m[f'Vt{s}{tag}Saving'] = pct(1 - cost['ratio_a_over_b'])
            m[f'Vt{s}{tag}TimeCut'] = f"{-t['mean_diff_a_minus_b']:.0f}"
            m[f'Vt{s}{tag}CostLow'], m[f'Vt{s}{tag}CostHigh'] = (f'{-x:.3f}' if abs(x) >= 0.01 else f'{-x:.4f}' for x in reversed(cost['boot95']))
    for c in ev['secondary']['oracle']:
        s, mode, _ = c['a'].split('/')
        other = conds[c['b'].split('/')[2]]
        m[f'Vt{names[s]}{modes[mode]}Oracle{other}P'] = fmt_p(c['resolved']['p_exact'])
    m['VtSolLunaMaxP'] = fmt_p(max(c['resolved']['p_exact'] for c in ev['secondary']['sol_vs_luna']))

    def cell(s, mode, cond):
        c = cells.get(f'{s}/{mode}/{cond}')
        if c is None:
            return '---'
        if mode == 'normal':
            cost = f"{c['mean_cost_usd']:.3f}" if c['mean_cost_usd'] >= 0.01 else f"{c['mean_cost_usd']:.4f}"
            return f"{c['resolved']} (\\${cost}, {c['mean_agent_s']:.0f}\\,s)"
        hit = '' if c['gold_hit_rate'] is None else f" [{pct(c['gold_hit_rate'])}\\%]"
        return f"{c['resolved']}{hit}"
    labels = {'native': 'Native explorer', 'jev': 'Jev (top 3 of BM25 12)', 'search': 'BM25 top 3', 'oracle': 'Oracle files'}
    rows = '\n'.join(' & '.join([labels[c]] + [cell(s, mode, c) for s in SETS for mode in PROTOCOL['writer_modes']]) + r' \\'
                     for c in PROTOCOL['conditions'])
    lines = ['% Generated by verified_v3_analysis.py from verified_v3_evidence.json; do not edit by hand.']
    lines += [f'\\newcommand{{\\{k}}}{{{v}}}' for k, v in m.items()]
    lines += ['\\newcommand{\\VerifiedVtRows}{', rows, '}']
    (ROOT / 'report' / 'verified_v3_results.tex').write_text('\n'.join(lines) + '\n')


def main():
    runs = load()
    ev = {'protocol': PROTOCOL['protocol'] if ORIGINAL else AMENDMENT['protocol'], 'runs': len(runs),
          'graded': sum(r.get('grading_status') == 'graded' for r in runs.values()),
          'tasks': len({k[3] for k in runs}), 'total_cost_usd': sum(r['accounted_cost_usd'] for r in runs.values()),
          'cells': cell_table(runs), 'primary': [], 'secondary': {'jev_vs_native_normal': [], 'oracle': [],
                                                                    'search_vs_native_normal': [], 'sol_vs_luna': []},
          'per_repo': per_repo(runs)}
    for s in SETS:
        ev['primary'].append(compare(runs, (s, 'restricted', 'jev'), (s, 'restricted', 'search')))
        ev['secondary']['jev_vs_native_normal'].append(compare(runs, (s, 'normal', 'jev'), (s, 'normal', 'native'), numeric=True))
        ev['secondary']['search_vs_native_normal'].append(compare(runs, (s, 'normal', 'search'), (s, 'normal', 'native'), numeric=True))
        for mode in PROTOCOL['writer_modes']:
            for other in ('jev', 'search'):
                ev['secondary']['oracle'].append(compare(runs, (s, mode, 'oracle'), (s, mode, other)))
    for mode in PROTOCOL['writer_modes']:
        for c in PROTOCOL['conditions']:
            if c in ('native',) and mode == 'restricted':
                continue
            ev['secondary']['sol_vs_luna'].append(compare(runs, ('sol', mode, c), ('luna', mode, c), numeric=True))
    if ORIGINAL:
        (ROOT / 'verified_v3_evidence_99.json').write_text(json.dumps(ev, indent=1) + '\n')
    else:
        ev['amendment'] = {'replaces': 'psf__requests-2317', 'replacement_task': 'psf__requests-5414',
                           'reason': AMENDMENT['amendment_reason'], 'original_evidence': 'verified_v3_evidence_99.json'}
        (ROOT / 'verified_v3_evidence.json').write_text(json.dumps(ev, indent=1) + '\n')
        write_tex(ev)

    print(f"{ev['runs']} runs, {ev['graded']} graded, {ev['tasks']} tasks, ${ev['total_cost_usd']:.2f}\n")
    print(f"{'cell':28} {'resolved':>9} {'rate':>6} {'empty':>5} {'cost$':>7} {'agent_s':>8} {'gold@sel':>8} {'tests':>6}")
    for k, v in ev['cells'].items():
        hit = '' if v['gold_hit_rate'] is None else f"{v['gold_hit_rate']:.2f}"
        print(f"{k:28} {v['resolved']:>4}/{v['runs']:<4} {v['resolved_rate']:>6.3f} {v['empty_patch']:>5} {v['mean_cost_usd']:>7.4f} "
              f"{v['mean_agent_s']:>8.1f} {hit:>8} {v['mean_run_tests_calls']:>6.2f}")

    def line(c):
        m = c['resolved']
        s = f"{c['a']} vs {c['b']}: {m['a_resolved']} vs {m['b_resolved']} of {m['n_pairs']} (a-only {m['a_only']}, b-only {m['b_only']}) p={m['p_exact']:.3f}"
        for f in ('cost_usd', 'agent_s'):
            if f in c:
                x = c[f]
                s += f"\n    {f}: {x['mean_a']:.4g} vs {x['mean_b']:.4g}, diff {x['mean_diff_a_minus_b']:.4g} CI [{x['boot95'][0]:.4g}, {x['boot95'][1]:.4g}] t p={x['t_p']:.3g}"
        return s
    print('\nPRIMARY (restricted, jev vs search)')
    for c in ev['primary']:
        print(' ', line(c))
    for name, group in ev['secondary'].items():
        print(f'\n{name}')
        for c in group:
            print(' ', line(c))


if __name__ == '__main__':
    main()
