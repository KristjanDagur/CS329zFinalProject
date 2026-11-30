"""Figure: cost vs accuracy and time vs accuracy for all three experiments, side by side.

Points (one per dataset x method):
  SWE-bench Verified pilot  verified_evidence.json (10 tasks; accuracy = tasks resolved)
  BANKING77 (Rami)          intent_evidence.json at origin/rami 0ed4ff6, read with `git show`
  CLINC150                  clinc_evidence_test.json + runs/clinc150 (for median times)
Cost is mean billed USD per item; time is median wall time per item. Writes
report/figures/cost_speed_accuracy.{pdf,png} and the plotted values as .json.

  .runtime/plot-venv/bin/python build_figures.py      (needs matplotlib)
"""
import json
from pathlib import Path
import statistics
import subprocess

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import FuncFormatter, LogLocator, NullFormatter

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'report' / 'figures'
RAMI_COMMIT = '0ed4ff6'

# Categorical slots 1-3 of the reference palette: validated all-pairs for a scatter
# (worst CVD dE 12.6, normal-vision dE 23.0). Text stays in text inks.
DATASETS = {'verified': ('SWE-bench Verified (10 tasks)', '#00b894'),
            'banking77': ('BANKING77 (3,080 utterances)', '#257de0'),
            'clinc150': ('CLINC150 (5,500 utterances)', '#f47230')}
METHODS = {'current': ('Current setup (GPT-6.1 Sol, no Jev)', 'o'),
           'with_jev': ('With Jev', 's'),
           'jev_alone': ('Jev alone', '^'),
           'search': ('Search only (no Jev)', 'D')}
TEXT, TEXT2, GRID, SURFACE = '#191919', '#666666', '#e6e6e6', '#ffffff'


def rami(name):
    return json.loads(subprocess.run(['git', 'show', f'{RAMI_COMMIT}:{name}'], cwd=ROOT,
                                     capture_output=True, check=True).stdout)


def collect():
    points = []
    v = json.loads((ROOT / 'verified_evidence.json').read_text())
    for cond, method in (('native', 'current'), ('jev', 'with_jev'), ('search', 'search')):
        g = v['conditions'][cond]
        times = [r['agent_elapsed_s'] for r in v['runs'] if r['condition'] == cond]
        points.append(dict(dataset='verified', method=method, accuracy=g['passed'] / g['tasks'],
                           cost=g['mean_cost_usd'], time=statistics.median(times), n=g['tasks']))
    b = rami('intent_evidence.json')['metrics']
    for cond, method in (('agent', 'current'), ('candidate_uncertified', 'with_jev'), ('jev', 'jev_alone')):
        points.append(dict(dataset='banking77', method=method, accuracy=b[cond]['accuracy'], cost=b[cond]['mean_usd'],
                           time=b[cond]['replay_or_load_elapsed_p50_s'], n=b[cond]['n']))
    import clinc_probe as cp  # local module; medians need the raw per-utterance results
    if not (cp.RUNS).exists():
        raise SystemExit('runs/clinc150 missing: unpack clinc_runs.tar.xz in the repository root first')
    c = json.loads((ROOT / 'clinc_evidence_test.json').read_text())
    rows = cp.read(cp.CACHE / 'test.json')
    jev, agent = cp.results('test', 'jev'), cp.results('test', 'agent')
    outcomes = cp.combine(rows, jev, agent, c['threshold'])
    times = {'current': [o['agent_s'] for o in outcomes if o['agent_s'] is not None],
             'with_jev': [o['with_jev_s'] for o in outcomes],
             'jev_alone': [r['elapsed_s'] for r in jev.values()]}
    for policy, method in (('agent', 'current'), ('with_jev', 'with_jev'), ('jev', 'jev_alone')):
        p = c['policies'][policy]
        points.append(dict(dataset='clinc150', method=method, accuracy=p['accuracy'], cost=p['mean_cost_usd'],
                           time=statistics.median(times[method]), n=p['n']))
    return points


def usd(x, _):
    return f'${x:g}' if x >= 0.001 else f'${x:.4f}'.rstrip('0')


def seconds(x, _):
    return f'{x:g}'


def plot(points):
    plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 8, 'axes.edgecolor': GRID,
                         'axes.labelcolor': TEXT, 'xtick.color': TEXT2, 'ytick.color': TEXT2,
                         'axes.titlecolor': TEXT, 'axes.titlesize': 9, 'axes.titleweight': 'bold'})
    fig, axes = plt.subplots(1, 2, figsize=(5.5, 3.45), sharey=True)
    panels = (('cost', 'Token cost per item (USD, log scale)', '(a) Cost vs accuracy', usd, (8e-5, 0.25)),
              ('time', 'Median time per item (s, log scale)', '(b) Speed vs accuracy', seconds, (0.1, 100)))
    for ax, (key, xlabel, title, fmt, xlim) in zip(axes, panels):
        ax.set_xscale('log')
        ax.set_xlim(*xlim)
        ax.set_ylim(77, 100)
        ax.grid(True, which='major', color=GRID, linewidth=0.6, linestyle='-')
        ax.set_axisbelow(True)
        ax.xaxis.set_major_locator(LogLocator(base=10))
        ax.xaxis.set_major_formatter(FuncFormatter(fmt))
        ax.xaxis.set_minor_formatter(NullFormatter())
        ax.tick_params(length=0)
        for side in ('top', 'right'):
            ax.spines[side].set_visible(False)
        ax.set_xlabel(xlabel)
        ax.set_title(title, loc='left')
        # A thin link from the current setup to "with Jev" shows the shift each dataset makes.
        for ds, (_, color) in DATASETS.items():
            base = next(p for p in points if p['dataset'] == ds and p['method'] == 'current')
            moved = next(p for p in points if p['dataset'] == ds and p['method'] == 'with_jev')
            ax.plot([base[key], moved[key]], [100 * base['accuracy'], 100 * moved['accuracy']],
                    color=color, linewidth=1.0, alpha=0.45, zorder=1)
        for p in points:
            ax.scatter(p[key], 100 * p['accuracy'], s=58, marker=METHODS[p['method']][1],
                       color=DATASETS[p['dataset']][1], edgecolors=SURFACE, linewidths=1.4, zorder=3)
    axes[0].set_ylabel('Accuracy / tasks resolved (%)')
    dataset_handles = [Line2D([], [], linestyle='none', marker='o', markersize=7, markerfacecolor=color,
                              markeredgecolor=SURFACE, label=label) for label, color in DATASETS.values()]
    method_handles = [Line2D([], [], linestyle='none', marker=marker, markersize=7, markerfacecolor='#8c8c8c',
                             markeredgecolor=SURFACE, label=label) for label, marker in METHODS.values()]
    common = dict(frameon=False, fontsize=7.5, handletextpad=0.3, columnspacing=1.2, labelcolor=TEXT)
    fig.legend(handles=dataset_handles, loc='lower center', ncol=3, bbox_to_anchor=(0.5, 0.1),
               title='Colour = dataset', title_fontsize=7.5, **common)
    fig.legend(handles=method_handles, loc='lower center', ncol=2, bbox_to_anchor=(0.5, -0.04),
               title='Shape = method', title_fontsize=7.5, **common)
    fig.tight_layout(rect=(0, 0.27, 1, 1), w_pad=1.2)
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / 'cost_speed_accuracy.pdf', bbox_inches='tight')
    fig.savefig(OUT / 'cost_speed_accuracy.png', dpi=200, bbox_inches='tight')


def main():
    points = collect()
    (OUT).mkdir(parents=True, exist_ok=True)
    (OUT / 'cost_speed_accuracy.json').write_text(json.dumps(points, indent=1) + '\n')
    plot(points)
    for p in points:
        print(f"{p['dataset']:10} {p['method']:9} accuracy {100 * p['accuracy']:6.2f}%  cost ${p['cost']:.5f}  median {p['time']:6.2f}s  n={p['n']}")
    print('wrote', OUT / 'cost_speed_accuracy.pdf')


if __name__ == '__main__':
    main()
