"""Figure: cost vs accuracy and time vs accuracy for all three experiments, side by side.

Points (one per dataset x method):
  SWE-bench Verified v3     verified_v3_evidence.json + runs/verified-v3 and runs/verified-v3-replacement (100 tasks; accuracy =
                            tasks resolved; normal writer, native explorer vs Jev; Sol and Luna)
  BANKING77 (Rami)          intent_evidence.json at origin/rami 0ed4ff6, read with `git show`
  BANKING77, Luna agent     intent_luna_evidence.json (same Jev decisions as the Sol run)
  CLINC150                  clinc_evidence_test.json + runs/clinc150 (for median times)
  CLINC150, Luna agent      clinc_evidence_luna_test.json + runs/clinc150-luna (same Jev decisions;
                            Jev alone is the same point as in the Sol run, so it is drawn once)
Cost is mean billed USD per item; time is median wall time per item. Writes
report/figures/cost_speed_accuracy.{pdf,png} and the plotted values as .json.

Second figure, report/figures/jev_coverage.{pdf,png,json}: for each intent run with Jev in the
loop, the share of test cases Jev answered itself (top probability >= 0.96) and the share sent
to the agent, with the accuracy of each part. Same colours: dataset hue, hollow = Luna agent.

Third figure, report/figures/jev_scores.{pdf,png,json}: histogram of Jev's score (top label
probability, the value compared with 0.96) on each intent test set: the fraction of that set's
cases in each 0.04-wide bin, on a linear 0-1 axis shared by both panels. CLINC150's Jev decisions are shared by the Sol and Luna runs, so it has one
histogram. BANKING77 scores are read from Rami's committed intent_runs.tar.xz.

  .runtime/plot-venv/bin/python build_figures.py      (needs matplotlib)
"""
import json
from pathlib import Path
import statistics
import subprocess
import tarfile

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import FuncFormatter, LogLocator, NullFormatter

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'report' / 'figures'
RAMI_COMMIT = '0ed4ff6'

# Colour = dataset: categorical slots 1-3 of the reference palette, validated all-pairs for a
# scatter (worst CVD dE 12.6, normal-vision dE 23.0). Slot 4 fails next to orange (normal-vision
# dE 12.4), and the Luna run is the same dataset anyway, so the agent model is encoded by fill:
# filled = GPT-6.1 Sol agent, hollow = GPT-6 Luna agent. Text stays in text inks.
DATASETS = {'clinc150': ('CLINC150', 'CLINC150 intents (5,500 test cases)', '#f47230'),
            'banking77': ('BANKING77', 'BANKING77 intents (3,080 test cases)', '#257de0'),
            'verified': ('SWE-bench Verified', f"SWE-bench Verified coding ({json.loads((ROOT / 'verified_v3_evidence.json').read_text())['tasks']} tasks)", '#00b894')}
# series -> dataset, agent model, direct label
SERIES = {'clinc150': ('clinc150', 'sol', 'CLINC150\nSol agent'),
          'clinc150_luna': ('clinc150', 'luna', 'CLINC150\nLuna agent'),
          'banking77': ('banking77', 'sol', 'BANKING77\nSol agent'),
          'banking77_luna': ('banking77', 'luna', 'BANKING77\nLuna agent'),
          'verified': ('verified', 'sol', 'SWE-bench\nSol agent'),
          'verified_luna': ('verified', 'luna', 'SWE-bench\nLuna agent')}
AGENTS = {'sol': 'GPT-6.1 Sol agent (filled)', 'luna': 'GPT-6 Luna agent (hollow)'}
METHODS = {'current': ('Agent alone (no Jev)', 'o'),
           'with_jev': ('With Jev', 's'),
           'jev_alone': ('Jev alone (intent tasks only)', '^')}
TEXT, TEXT2, GRID, SURFACE = '#191919', '#666666', '#e6e6e6', '#ffffff'


def rami(name):
    return json.loads(subprocess.run(['git', 'show', f'{RAMI_COMMIT}:{name}'], cwd=ROOT,
                                     capture_output=True, check=True).stdout)


def banking_luna():
    path = ROOT / 'intent_luna_evidence.json'
    if not path.exists():
        return None
    result = json.loads(path.read_text())
    if result['n'] != 3080 or result['threshold'] != 0.96:
        raise ValueError('BANKING77 Luna figure requires the full paired 0.96 experiment')
    return result


def collect():
    points = []
    # SWE-bench Verified v3, normal writer: native explorer (current) vs Jev file selection. Accuracy and
    # mean cost come from the frozen analysis; median agent time (grading excluded) from the run records.
    v = json.loads((ROOT / 'verified_v3_evidence.json').read_text())
    v3 = ROOT / 'runs' / 'verified-v3'
    if not v3.exists():
        raise SystemExit('runs/verified-v3 missing: unpack verified_runs_v3.tar.xz in the repository root first')
    records = [json.loads(p.read_text()) for d in (v3, ROOT / 'runs' / 'verified-v3-replacement') for p in d.glob('v3-*/result.json')]
    for model, series in (('sol', 'verified'), ('luna', 'verified_luna')):
        for cond, method in (('native', 'current'), ('jev', 'with_jev')):
            g = v['cells'][f'{model}/normal/{cond}']
            times = [r['agent_elapsed_s'] for r in records
                     if (r['model_set'], r['writer_mode'], r['condition']) == (model, 'normal', cond)]
            assert len(times) == g['runs']
            points.append(dict(series=series, dataset='verified', method=method, accuracy=g['resolved_rate'],
                               cost=g['mean_cost_usd'], time=statistics.median(times), n=g['runs']))
    b = rami('intent_evidence.json')['metrics']
    for cond, method in (('agent', 'current'), ('candidate_uncertified', 'with_jev'), ('jev', 'jev_alone')):
        points.append(dict(series='banking77', dataset='banking77', method=method, accuracy=b[cond]['accuracy'], cost=b[cond]['mean_usd'],
                           time=b[cond]['replay_or_load_elapsed_p50_s'], n=b[cond]['n']))
    banking = banking_luna()
    if banking is not None:
        for policy, method in (('luna', 'current'), ('jev_to_luna', 'with_jev')):
            p = banking['metrics'][policy]
            points.append(dict(series='banking77_luna', dataset='banking77', method=method,
                               accuracy=p['accuracy'], cost=p['mean_usd'],
                               time=p['replay_or_load_elapsed_p50_s'], n=p['n']))
    import clinc_probe as cp  # local module; medians need the raw per-case results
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
        points.append(dict(series='clinc150', dataset='clinc150', method=method, accuracy=p['accuracy'], cost=p['mean_cost_usd'],
                           time=statistics.median(times[method]), n=p['n']))
    # Luna amendment: its own run directory; Jev decisions are the v1 ones read above.
    luna_runs = sorted((ROOT / 'runs' / 'clinc150-luna').glob('*/manifest.json'))
    if len(luna_runs) != 1:
        raise SystemExit('runs/clinc150-luna missing: unpack clinc_runs_luna.tar.xz in the repository root first')
    luna_agent = {p.parent.parent.name: json.loads(p.read_text())
                  for p in luna_runs[0].parent.glob('test/*/agent/result.json')}
    assert len(luna_agent) == len(rows), 'incomplete Luna test run'
    c = json.loads((ROOT / 'clinc_evidence_luna_test.json').read_text())
    outcomes = cp.combine(rows, jev, luna_agent, c['threshold'])
    times = {'current': [o['agent_s'] for o in outcomes if o['agent_s'] is not None],
             'with_jev': [o['with_jev_s'] for o in outcomes]}
    for policy, method in (('agent', 'current'), ('with_jev', 'with_jev')):
        p = c['policies'][policy]
        points.append(dict(series='clinc150_luna', dataset='clinc150', method=method, accuracy=p['accuracy'],
                           cost=p['mean_cost_usd'], time=statistics.median(times[method]), n=p['n']))
    return points


def coverage():
    """Who answered each query under the 0.96 rule, and how often each part was right."""
    import clinc_probe as cp
    rows = cp.read(cp.CACHE / 'test.json')
    jev = cp.results('test', 'jev')
    luna_dir = sorted((ROOT / 'runs' / 'clinc150-luna').glob('*/manifest.json'))[0].parent
    agents = {'clinc150': cp.results('test', 'agent'),
              'clinc150_luna': {p.parent.parent.name: json.loads(p.read_text())
                                for p in luna_dir.glob('test/*/agent/result.json')}}
    bars = []
    for series, agent in agents.items():
        out = cp.combine(rows, jev, agent, 0.96)
        used, sent = [o for o in out if o['used_jev']], [o for o in out if not o['used_jev']]
        bars.append(dict(series=series, n=len(out), jev_answered=len(used), sent_to_agent=len(sent),
                         jev_accuracy=sum(o['jev'] == o['gold'] for o in used) / len(used),
                         agent_accuracy_on_sent=sum(o['agent'] == o['gold'] for o in sent) / len(sent)))
    # BANKING77 (Rami): accepted-by-Jev counts and errors are in his evidence; the agent's correct
    # answers on escalated queries = all correct with Jev in the loop - Jev's correct accepted answers.
    e = rami('intent_evidence.json')
    acc, loop = e['candidate_acceptance'], e['metrics']['candidate_uncertified']
    sent = loop['n'] - acc['n']
    assert sent == e['fallback']['escalated']
    bars.append(dict(series='banking77', n=loop['n'], jev_answered=acc['n'], sent_to_agent=sent,
                     jev_accuracy=1 - acc['errors'] / acc['n'],
                     agent_accuracy_on_sent=(loop['correct'] - (acc['n'] - acc['errors'])) / sent))
    banking = banking_luna()
    if banking is not None:
        new_bar = banking['coverage']
        if new_bar['jev_answered'] != acc['n'] or new_bar['sent_to_agent'] != sent:
            raise ValueError('Changing the fallback must preserve BANKING77 Jev coverage')
        bars.append(new_bar)
    return bars


SCORE_EDGES = [round(0.04 * i, 2) for i in range(26)]   # 0.00 ... 1.00 in 0.04 bins; 0.96 is an edge


def jev_scores():
    import clinc_probe as cp
    clinc = [r['score'] for r in cp.results('test', 'jev').values() if r['status'] == 'complete']
    signature = rami('intent_evidence.json')['signature'][:16]
    banking = []
    with tarfile.open(ROOT / 'intent_runs.tar.xz') as archive:   # Rami's committed raw results
        for member in archive:
            if member.name.startswith(f'runs/intent/{signature}/test/') and member.name.endswith('/jev/result.json'):
                result = json.load(archive.extractfile(member))
                if result['status'] == 'complete':
                    banking.append(result['score'])
    assert (len(clinc), len(banking)) == (5500, 3080), (len(clinc), len(banking))
    out = {}
    for ds, scores in (('clinc150', clinc), ('banking77', banking)):
        assert min(scores) >= SCORE_EDGES[0]
        counts = [sum(lo <= x < hi or (hi == 1.0 and x == 1.0) for x in scores)
                  for lo, hi in zip(SCORE_EDGES, SCORE_EDGES[1:])]
        out[ds] = dict(n=len(scores), edges=SCORE_EDGES, counts=counts,
                       share_at_or_above_threshold=sum(x >= 0.96 for x in scores) / len(scores),
                       share_exactly_1=sum(x == 1.0 for x in scores) / len(scores),
                       median=statistics.median(scores))
    return out


def plot_scores(hist):
    fig, axes = plt.subplots(1, 2, figsize=(5.5, 2.5), sharey=True)
    titles = {'clinc150': 'CLINC150 (5,500 cases)', 'banking77': 'BANKING77 (3,080 cases)'}
    for ax, ds in zip(axes, ('clinc150', 'banking77')):
        h, color = hist[ds], DATASETS[ds][2]
        fractions = [k / h['n'] for k in h['counts']]
        ax.bar(h['edges'][:-1], fractions, width=0.04, align='edge', color=color, edgecolor=SURFACE,
               linewidth=0.8, zorder=2)
        ax.set_ylim(0, 1)
        ax.set_yticks([0, 0.25, 0.5, 0.75, 1])
        ax.yaxis.set_major_formatter(FuncFormatter(lambda y, _: f'{y:g}'))
        ax.set_xlim(0, 1)
        ax.set_xticks([0, 0.2, 0.4, 0.6, 0.8, 0.96])
        ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: f'{x:g}'))
        ax.axvline(0.96, color=TEXT, linewidth=0.9, linestyle=(0, (3, 2)), zorder=3)
        above = h['share_at_or_above_threshold']
        ax.text(0.94, fractions[-1], f'Jev answers\n{above:.3f}', ha='right', va='top', fontsize=6.8,
                color=TEXT, linespacing=1.05)
        ax.text(0.5, 0.3, f'Sent to the agent: {1 - above:.3f}', ha='center', va='center', fontsize=6.8, color=TEXT2)
        ax.set_title(titles[ds], loc='left', fontsize=7.5, fontweight='bold')
        ax.set_xlabel('Jev score (top label probability)')
        ax.grid(True, axis='y', which='major', color=GRID, linewidth=0.6, zorder=0)
        ax.tick_params(which='both', length=0)
        for side in ('top', 'right'):
            ax.spines[side].set_visible(False)
    axes[0].set_ylabel('Fraction of test cases')
    fig.tight_layout(w_pad=1.0)
    fig.savefig(OUT / 'jev_scores.pdf', bbox_inches='tight')
    fig.savefig(OUT / 'jev_scores.png', dpi=200, bbox_inches='tight')


def plot_coverage(bars):
    agent_grey = '#dcdcdc'
    fig, ax = plt.subplots(figsize=(5.5, 2.0 + 0.35 * (len(bars) - 3)))
    agent_name = {'sol': 'GPT-6.1 Sol agent', 'luna': 'GPT-6 Luna agent'}
    for y, b in enumerate(reversed(bars)):
        ds, model, _ = SERIES[b['series']]
        color, hollow = DATASETS[ds][2], model == 'luna'
        share = 100 * b['jev_answered'] / b['n']
        ax.barh(y, share, height=0.62, color=SURFACE if hollow else color, edgecolor=color if hollow else SURFACE,
                linewidth=1.6 if hollow else 1.5, zorder=2)
        ax.barh(y, 100 - share, left=share, height=0.62, color=agent_grey, edgecolor=SURFACE, linewidth=1.5, zorder=2)
        ax.text(2, y, f"Jev answers {share:.1f}%  ·  {100 * b['jev_accuracy']:.1f}% correct", ha='left', va='center',
                fontsize=7, color=TEXT, zorder=3)
        ax.text(share + 2, y, f"Agent {100 - share:.1f}%\n{100 * b['agent_accuracy_on_sent']:.1f}% correct", ha='left',
                va='center', fontsize=6.6, color=TEXT, linespacing=1.05, zorder=3)
    ax.set_yticks(range(len(bars)))
    ax.set_yticklabels([f"{DATASETS[SERIES[b['series']][0]][0]}\n{agent_name[SERIES[b['series']][1]]}" for b in reversed(bars)],
                       fontsize=7.5, color=TEXT, linespacing=1.1)
    ax.set_xlim(0, 100)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: f'{x:g}%'))
    ax.set_xlabel('Share of test cases')
    ax.grid(True, axis='x', color=GRID, linewidth=0.6, zorder=0)
    ax.tick_params(length=0)
    for side in ('top', 'right', 'left'):
        ax.spines[side].set_visible(False)
    legend = [Patch(facecolor='#8c8c8c', edgecolor=SURFACE, label='Answered by Jev (top probability ≥ 0.96)'),
              Patch(facecolor=agent_grey, edgecolor=SURFACE, label='Below 0.96: sent to the agent')]
    fig.legend(handles=legend, loc='lower center', ncol=2, bbox_to_anchor=(0.55, -0.01), frameon=False, fontsize=7,
               handlelength=1.2, columnspacing=1.6, labelcolor=TEXT)
    fig.tight_layout(rect=(0, 0.1, 1, 1))
    fig.savefig(OUT / 'jev_coverage.pdf', bbox_inches='tight')
    fig.savefig(OUT / 'jev_coverage.png', dpi=200, bbox_inches='tight')


def usd(x, _):
    return f'${x:g}' if x >= 0.001 else f'${x:.4f}'.rstrip('0')


def seconds(x, _):
    return f'{x:g} s'


def point(points, series, method):
    return next((p for p in points if p['series'] == series and p['method'] == method), None)


# Label placement per panel, in points from an anchor: 'base' (the agent-alone marker), 'moved'
# (with Jev) or 'mid' (arrow midpoint). name: (anchor, dx, dy, ha); saving: (anchor, dx, dy).
LAYOUT = {
    'cost': {'clinc150': dict(name=('base', 7, 0, 'left'), saving=('mid', 0, 7)),
             'clinc150_luna': dict(name=('moved', -7, 0, 'right'), saving=('base', 16, 9)),
             'banking77': dict(name=('base', 7, 0, 'left'), saving=('base', 7, -10)),
             'banking77_luna': dict(name=('base', 7, -5, 'left'), saving=('mid', -8, -13)),
             'verified': dict(name=('mid', 0, -14, 'center'), saving=('mid', 0, 10)),
             'verified_luna': dict(name=('moved', 0, -11, 'center'), saving=('base', 0, 9))},
    'time': {'clinc150': dict(name=('base', 7, 0, 'left'), saving=('mid', 0, 7)),
             'clinc150_luna': dict(name=('base', 7, -11, 'left'), saving=('mid', 0, 7)),
             'banking77': dict(name=('base', 7, 0, 'left'), saving=('mid', -9, -10)),
             'banking77_luna': dict(name=('base', 7, -13, 'left'), saving=('mid', -8, -10)),
             'verified': dict(name=('mid', 0, -14, 'center'), saving=('mid', 0, 10)),
             'verified_luna': dict(name=('moved', 0, -11, 'center'), saving=('base', 0, 9))}}
# 'Jev alone' label offsets in panel (a), per dataset.
JEV_ALONE_LABEL = {'clinc150': (-6, -6, 'right'), 'banking77': (6, 0, 'left')}


def plot(points):
    plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 8, 'axes.edgecolor': GRID,
                         'axes.labelcolor': TEXT, 'xtick.color': TEXT2, 'ytick.color': TEXT2,
                         'axes.titlecolor': TEXT, 'axes.titlesize': 9, 'axes.titleweight': 'bold'})
    # Broken y axis: the upper band keeps the original 82-100% scale for the intent tasks and the Sol
    # coding agent; the lower band holds the Luna coding agent (65-69% of tasks resolved).
    fig, grid = plt.subplots(2, 2, figsize=(5.5, 4.75), sharex='col', sharey='row',
                             gridspec_kw=dict(height_ratios=[3.3, 1.15], hspace=0.08))
    bands = ((80, 100.5, [80, 85, 90, 95, 100]), (62, 72, [65, 70]))
    panels = (('cost', 'Cost per item (USD, log scale)', '(a) Accuracy vs cost', usd, (3e-5, 0.3), '← cheaper'),
              ('time', 'Median time per item (log scale)', '(b) Accuracy vs speed', seconds, (0.1, 100), '← faster'))

    def band(y):
        return 0 if y >= bands[0][0] else 1

    for col, (key, xlabel, title, fmt, xlim, hint) in enumerate(panels):
        top, bottom = grid[0][col], grid[1][col]
        for row, ax in enumerate((top, bottom)):
            ax.set_xscale('log')
            ax.set_xlim(*xlim)
            ax.set_ylim(*bands[row][:2])
            ax.set_yticks(bands[row][2])
            ax.grid(True, which='major', color=GRID, linewidth=0.6, linestyle='-')
            ax.set_axisbelow(True)
            ax.xaxis.set_major_locator(LogLocator(base=10))
            ax.xaxis.set_major_formatter(FuncFormatter(fmt))
            ax.xaxis.set_minor_formatter(NullFormatter())
            ax.tick_params(which='both', length=0)
            for side in ('top', 'right'):
                ax.spines[side].set_visible(False)
        top.spines['bottom'].set_visible(False)
        top.tick_params(labelbottom=False)
        # Break marks on the y axis between the two bands.
        for ax, y in ((top, 0), (bottom, 1)):
            ax.plot([-0.012, 0.012], [y - 0.012 * (1 if y else -1), y + 0.012 * (1 if y else -1)],
                    transform=ax.transAxes, color=TEXT2, linewidth=0.8, clip_on=False)
        bottom.set_xlabel(xlabel)
        top.set_title(title, loc='left')
        bottom.text(0.01, 0.04, hint, transform=bottom.transAxes, fontsize=7, color=TEXT2, ha='left', va='bottom')
        for series, (ds, _, label) in SERIES.items():
            color = DATASETS[ds][2]
            base, moved = point(points, series, 'current'), point(points, series, 'with_jev')
            if base is None and moved is None:
                continue
            if base is None or moved is None:
                raise ValueError(f'Missing comparison point for {series}')
            x0, y0, x1, y1 = base[key], 100 * base['accuracy'], moved[key], 100 * moved['accuracy']
            if band(y0) != band(y1):
                raise ValueError(f'{series} crosses the axis break')
            ax = (top, bottom)[band(y0)]
            ax.annotate('', xy=(x1, y1), xytext=(x0, y0), zorder=2,
                        arrowprops=dict(arrowstyle='-|>', color=color, lw=1.5, shrinkA=3.5, shrinkB=4, mutation_scale=10))
            if key == 'cost':
                saving = f'{100 * (x1 / x0 - 1):+.0f}% cost'.replace('-', '−')
            else:
                ratio = max(x0, x1) / min(x0, x1)
                multiplier = f'{ratio:.0f}' if ratio >= 3 else f'{ratio:.1f}'
                saving = f"{multiplier}× {'faster' if x1 <= x0 else 'slower'}"
            mid = (x0 * x1) ** 0.5
            place = LAYOUT[key][series]
            anchors = {'base': (x0, y0), 'moved': (x1, y1), 'mid': (mid, (y0 + y1) / 2)}
            anchor, dx, dy = place['saving']
            ax.annotate(saving, anchors[anchor], xytext=(dx, dy), textcoords='offset points',
                        ha='center', va='center', fontsize=6.8, color=TEXT2)
            anchor, dx, dy, ha = place['name']
            at = anchors[anchor]
            ax.annotate(label, at, xytext=(dx, dy), textcoords='offset points', ha=ha, va='center',
                        fontsize=7, color=TEXT, fontweight='bold', linespacing=1.0)
        if key == 'cost':
            for p in points:
                if p['method'] == 'jev_alone':
                    dx, dy, ha = JEV_ALONE_LABEL[p['dataset']]
                    top.annotate('Jev alone', (p[key], 100 * p['accuracy']), xytext=(dx, dy), textcoords='offset points',
                                 ha=ha, va='center', fontsize=6.8, color=TEXT2)
        for p in points:
            color = DATASETS[p['dataset']][2]
            hollow = SERIES[p['series']][1] == 'luna'
            (top, bottom)[band(100 * p['accuracy'])].scatter(
                p[key], 100 * p['accuracy'], s=50 if not hollow else 40, marker=METHODS[p['method']][1],
                facecolors=SURFACE if hollow else color, edgecolors=color if hollow else SURFACE,
                linewidths=1.6 if hollow else 1.3, zorder=3)
    fig.supylabel('Accuracy (%)  ↑ better', fontsize=8, color=TEXT, x=0.02)
    grey = '#8c8c8c'
    methods = [Line2D([], [], linestyle='none', marker=m, markersize=6.5, markerfacecolor=grey,
                      markeredgecolor=SURFACE, label=label) for label, m in METHODS.values()]
    agents = [Line2D([], [], linestyle='none', marker='o', markersize=6, markerfacecolor=grey,
                     markeredgecolor=SURFACE, label=AGENTS['sol']),
              Line2D([], [], linestyle='none', marker='o', markersize=5.5, markerfacecolor=SURFACE,
                     markeredgecolor=grey, markeredgewidth=1.4, label=AGENTS['luna'])]
    # Datasets are named next to their points (colour repeats the name); the legends explain
    # shape (method) and fill (agent model).
    style = dict(loc='lower center', frameon=False, fontsize=7, handletextpad=0.3, columnspacing=1.4, labelcolor=TEXT)
    fig.legend(handles=methods, ncol=3, bbox_to_anchor=(0.5, 0.035), **style)
    fig.legend(handles=agents, ncol=2, bbox_to_anchor=(0.5, -0.005), **style)
    fig.subplots_adjust(left=0.1, right=0.98, top=0.95, bottom=0.2, wspace=0.12, hspace=0.08)
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / 'cost_speed_accuracy.pdf', bbox_inches='tight')
    fig.savefig(OUT / 'cost_speed_accuracy.png', dpi=200, bbox_inches='tight')


def main():
    points = collect()
    (OUT).mkdir(parents=True, exist_ok=True)
    (OUT / 'cost_speed_accuracy.json').write_text(json.dumps(points, indent=1) + '\n')
    plot(points)
    for p in points:
        print(f"{p['series']:13} {p['method']:9} accuracy {100 * p['accuracy']:6.2f}%  cost ${p['cost']:.5f}  median {p['time']:6.2f}s  n={p['n']}")
    print('wrote', OUT / 'cost_speed_accuracy.pdf')
    bars = coverage()
    (OUT / 'jev_coverage.json').write_text(json.dumps(bars, indent=1) + '\n')
    plot_coverage(bars)
    for b in bars:
        print(f"{b['series']:13} Jev answered {b['jev_answered']}/{b['n']} ({100 * b['jev_answered'] / b['n']:.1f}%) at "
              f"{100 * b['jev_accuracy']:.1f}%; agent got {b['sent_to_agent']} at {100 * b['agent_accuracy_on_sent']:.1f}%")
    print('wrote', OUT / 'jev_coverage.pdf')
    hist = jev_scores()
    (OUT / 'jev_scores.json').write_text(json.dumps(hist, indent=1) + '\n')
    plot_scores(hist)
    for ds, h in hist.items():
        print(f"{ds:10} Jev score: median {h['median']:.2f}, >= 0.96 {100 * h['share_at_or_above_threshold']:.1f}%, "
              f"exactly 1.00 {100 * h['share_exactly_1']:.1f}%")
    print('wrote', OUT / 'jev_scores.pdf')


if __name__ == '__main__':
    main()
