"""Figure: cost vs accuracy and time vs accuracy for all three experiments, side by side.

Points (one per dataset x method):
  SWE-bench Verified pilot  verified_evidence.json (10 tasks; accuracy = tasks resolved;
                            current setup and with Jev only - search-only was dropped)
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
DATASETS = {'clinc150': ('CLINC150', 'CLINC150 intents (5,500 test utterances)', '#f47230'),
            'banking77': ('BANKING77', 'BANKING77 intents (3,080 test utterances)', '#257de0'),
            'verified': ('SWE-bench Verified', 'SWE-bench Verified coding (10 tasks)', '#00b894')}
METHODS = {'current': ('Current setup: GPT-6.1 Sol agent, no Jev', 'o'),
           'with_jev': ('With Jev', 's'),
           'jev_alone': ('Jev alone (intent tasks only)', '^')}
TEXT, TEXT2, GRID, SURFACE = '#191919', '#666666', '#e6e6e6', '#ffffff'


def rami(name):
    return json.loads(subprocess.run(['git', 'show', f'{RAMI_COMMIT}:{name}'], cwd=ROOT,
                                     capture_output=True, check=True).stdout)


def collect():
    points = []
    v = json.loads((ROOT / 'verified_evidence.json').read_text())
    for cond, method in (('native', 'current'), ('jev', 'with_jev')):  # search-only dropped by team decision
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
    return f'{x:g} s'


def point(points, ds, method):
    return next((p for p in points if p['dataset'] == ds and p['method'] == method), None)


def plot(points):
    plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 8, 'axes.edgecolor': GRID,
                         'axes.labelcolor': TEXT, 'xtick.color': TEXT2, 'ytick.color': TEXT2,
                         'axes.titlecolor': TEXT, 'axes.titlesize': 9, 'axes.titleweight': 'bold'})
    fig, axes = plt.subplots(1, 2, figsize=(5.5, 3.3), sharey=True)
    panels = (('cost', 'Cost per item (USD, log scale)', '(a) Accuracy vs cost', usd, (6e-5, 0.3), '← cheaper'),
              ('time', 'Median time per item (log scale)', '(b) Accuracy vs speed', seconds, (0.1, 100), '← faster'))
    # Where each dataset's name and saving label go (in points from the arrow / marker).
    name_at = {'clinc150': ('right', 0), 'banking77': ('right', 0), 'verified': ('below', 0)}
    saving_dy = {'clinc150': 7, 'banking77': -10, 'verified': 7}
    for ax, (key, xlabel, title, fmt, xlim, hint) in zip(axes, panels):
        ax.set_xscale('log')
        ax.set_xlim(*xlim)
        ax.set_ylim(82, 100.5)
        ax.set_yticks([85, 90, 95, 100])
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
        ax.text(0.01, 0.015, hint, transform=ax.transAxes, fontsize=7, color=TEXT2, ha='left', va='bottom')
        for ds, (short, _, color) in DATASETS.items():
            base, moved = point(points, ds, 'current'), point(points, ds, 'with_jev')
            x0, y0, x1, y1 = base[key], 100 * base['accuracy'], moved[key], 100 * moved['accuracy']
            ax.annotate('', xy=(x1, y1), xytext=(x0, y0), zorder=2,
                        arrowprops=dict(arrowstyle='-|>', color=color, lw=1.5, shrinkA=3.5, shrinkB=4, mutation_scale=10))
            if key == 'cost':
                saving = f'−{100 * (1 - x1 / x0):.0f}% cost'
            else:
                saving = f'{x0 / x1:.0f}× faster' if x0 / x1 >= 3 else f'{x0 / x1:.1f}× faster'
            mid = (x0 * x1) ** 0.5
            ax.annotate(saving, (mid, (y0 + y1) / 2), xytext=(0, saving_dy[ds]), textcoords='offset points',
                        ha='center', va='center', fontsize=6.8, color=TEXT2)
            where, _ = name_at[ds]
            if where == 'right':
                ax.annotate(short, (x0, y0), xytext=(7, 0), textcoords='offset points', ha='left', va='center',
                            fontsize=7, color=TEXT, fontweight='bold')
            else:
                ax.annotate(short, (mid, (y0 + y1) / 2), xytext=(0, -9), textcoords='offset points', ha='center',
                            va='center', fontsize=7, color=TEXT, fontweight='bold')
        if key == 'cost':
            for p in points:
                if p['method'] == 'jev_alone':
                    ax.annotate('Jev alone', (p[key], 100 * p['accuracy']), xytext=(6, 0), textcoords='offset points',
                                ha='left', va='center', fontsize=6.8, color=TEXT2)
        for p in points:
            ax.scatter(p[key], 100 * p['accuracy'], s=50, marker=METHODS[p['method']][1],
                       color=DATASETS[p['dataset']][2], edgecolors=SURFACE, linewidths=1.3, zorder=3)
    axes[0].set_ylabel('Accuracy (%)  ↑ better')
    methods = [Line2D([], [], linestyle='none', marker=m, markersize=6.5, markerfacecolor='#8c8c8c',
                      markeredgecolor=SURFACE, label=label) for label, m in METHODS.values()]
    # Datasets are named next to their points (colour repeats the name); the legend explains the shapes.
    fig.legend(handles=methods, loc='lower center', ncol=3, bbox_to_anchor=(0.5, -0.005), frameon=False,
               fontsize=7, handletextpad=0.3, columnspacing=1.4, labelcolor=TEXT)
    fig.tight_layout(rect=(0, 0.07, 1, 1), w_pad=1.2)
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
