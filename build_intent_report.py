"""Write report/intent_results.tex: BANKING77 (Rami) and CLINC150 (Kristjan) side by side.

BANKING77 numbers are read with `git show` from branch rami at the pinned commit below
(intent_evidence.json, intent_significance.json); nothing on that branch is modified.
The final-report tables also read the saved Luna amendments and fixed-retrieval
results. No model calls.
"""
import json
import math
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent
RAMI_COMMIT = '0ed4ff6'  # origin/rami: "Document evidence-matched retrieval design and evaluation limits"


def rami(name):
    return json.loads(subprocess.run(['git', 'show', f'{RAMI_COMMIT}:{name}'], cwd=ROOT,
                                     capture_output=True, check=True).stdout)


def evidence(name):
    return json.loads((ROOT / f'{name}.json').read_text())


def mean_cost(metrics):
    return metrics['mean_usd'] if 'mean_usd' in metrics else metrics['mean_cost_usd']


def policy_row(label, metrics, last_column, digits=6):
    return f"{label} & {100 * metrics['accuracy']:.2f} & {mean_cost(metrics):.{digits}f} & {last_column} \\\\"


def final_intent_rows(be, ce, banking_luna, clinc_luna):
    rows = []
    for name, original, luna, sol_keys, luna_keys, share in (
        (f"BANKING77 ({be['n']:,} queries)", be['metrics'], banking_luna['metrics'],
         ('agent', 'candidate_uncertified'), ('luna', 'jev_to_luna'), be['candidate_acceptance']['coverage']),
        (f"CLINC150 ({ce['n']:,} queries)", ce['policies'], clinc_luna['policies'],
         ('agent', 'with_jev'), ('agent', 'with_jev'), ce['jev_coverage']['share']),
    ):
        if rows:
            rows.append(r'\midrule')
        rows.append(rf"\multicolumn{{4}}{{l}}{{\emph{{{name}}}}} \\")
        routed = f'{100 * share:.1f}'
        rows.extend((policy_row('Sol retrieval agent', original[sol_keys[0]], '0'),
                     policy_row(r'Jev $\to$ Sol', original[sol_keys[1]], routed),
                     policy_row('Luna retrieval agent', luna[luna_keys[0]], '0'),
                     policy_row(r'Jev $\to$ Luna', luna[luna_keys[1]], routed),
                     policy_row('Jev alone', original['jev'], '100')))
    return rows


def fixed_retrieval_rows(retrieval):
    rows = []
    for key, label in (
        ('jev_static', 'Jev, static catalog'), ('jev_retrieved', 'Jev with fixed retrieval'),
        ('sol_static', 'One-call Sol, static catalog'), ('sol_retrieved', 'One-call Sol with fixed retrieval'),
        ('agent', 'Adaptive Sol retrieval agent'), ('tfidf_svm', 'TF-IDF linear SVM'),
    ):
        timing = retrieval['serial_live_latency'].get(key)
        median = f"{timing['p50_s']:.2f}" if timing else '--'
        rows.append(policy_row(label, retrieval['metrics'][key], median))
    return rows


def paired_ci(b, c, n):
    """Approximate 95% interval for a paired accuracy difference from discordant counts."""
    diff = (b - c) / n
    se = math.sqrt(b + c - (b - c) ** 2 / n) / n
    return diff - 1.96 * se, diff + 1.96 * se


def pvalue(p):
    if p < 1e-4:
        mantissa, exponent = f'{p:.1e}'.split('e')
        return rf'{mantissa}\times 10^{{{int(exponent)}}}'
    return f'{p:.2f}'


def main():
    be, bs = rami('intent_evidence.json'), rami('intent_significance.json')
    ce = evidence('clinc_evidence_test')
    banking_luna = evidence('intent_luna_evidence')
    clinc_luna = evidence('clinc_evidence_luna_test')
    retrieval = evidence('retrieval_evidence')
    bm, cm = be['metrics'], ce['policies']
    bmc = bs['exact_accuracy_mcnemar']
    b_lo, b_hi = paired_ci(bmc['candidate_only_correct'], bmc['agent_only_correct'], be['n'])
    ct = ce['accuracy_test']
    c_lo, c_hi = paired_ci(ct['with_jev_right_agent_wrong'], ct['with_jev_wrong_agent_right'], ce['n'])
    bk_luna_test = banking_luna['comparisons']['jev_to_luna__luna']
    cl_luna_test = clinc_luna['accuracy_test']
    banking_spend = (be['research_spending']['billed_usd'] + banking_luna['spend']['billed_usd']
                     + retrieval['spend']['billed_usd'])
    clinc_spend = ce['spend']['billed_usd'] + clinc_luna['spend']['billed_usd']
    pct = lambda x: f'{100 * x:.2f}'
    macros = {
        'BkN': f"{be['n']:,}".replace(',', '{,}'), 'ClN': f"{ce['n']:,}".replace(',', '{,}'),
        'BkAgentAcc': pct(bm['agent']['accuracy']), 'BkJevLoopAcc': pct(bm['candidate_uncertified']['accuracy']),
        'BkJevAcc': pct(bm['jev']['accuracy']),
        'BkCostCut': f"{100 * be['candidate_targets']['cost_reduction']:.0f}",
        'BkCoverage': f"{100 * be['candidate_acceptance']['coverage']:.1f}",
        'BkUsedAcc': f"{100 * (1 - be['candidate_acceptance']['risk']):.1f}",
        'BkDiff': f"{100 * be['candidate_targets']['accuracy_difference']:.2f}",
        'BkLow': f'{100 * b_lo:.2f}', 'BkHigh': f'{100 * b_hi:.2f}',
        'BkOnlyJev': str(bmc['candidate_only_correct']), 'BkOnlyAgent': str(bmc['agent_only_correct']),
        'BkP': pvalue(bmc['pvalue']), 'BkCertUpper': f"{100 * be['certification']['one_sided_95_upper']:.2f}",
        'BkSpend': f"{be['research_spending']['accounted_usd']:.0f}",
        'ClAgentAcc': pct(cm['agent']['accuracy']), 'ClJevLoopAcc': pct(cm['with_jev']['accuracy']), 'ClJevAcc': pct(cm['jev']['accuracy']),
        'ClAgentOos': f"{100 * cm['agent']['oos_accuracy']:.1f}", 'ClJevLoopOos': f"{100 * cm['with_jev']['oos_accuracy']:.1f}",
        'ClJevOos': f"{100 * cm['jev']['oos_accuracy']:.1f}",
        'ClCostCut': f"{-100 * ce['cost_test']['relative_change']:.0f}",
        'ClCostLow': f"{-ce['cost_test']['bootstrap_95'][1]:.4f}", 'ClCostHigh': f"{-ce['cost_test']['bootstrap_95'][0]:.4f}",
        'ClCostT': f"{ce['cost_test']['t']:.0f}",
        'ClCoverage': f"{100 * ce['jev_coverage']['share']:.1f}", 'ClUsedAcc': f"{100 * ce['jev_coverage']['accuracy_when_used']:.1f}",
        'ClUsedOos': str(ce['jev_coverage']['oos_answered_by_jev']),
        'ClDiff': f"{100 * ct['accuracy_difference']:.2f}", 'ClLow': f'{100 * c_lo:.2f}', 'ClHigh': f'{100 * c_hi:.2f}',
        'ClOnlyJev': str(ct['with_jev_right_agent_wrong']), 'ClOnlyAgent': str(ct['with_jev_wrong_agent_right']),
        'ClP': pvalue(ct['p_value']), 'ClAgentFail': str(ce['failures']['agent']),
        'ClLatAgent': f"{ce['latency']['agent_p50_s']:.1f}", 'ClLatLoop': f"{ce['latency']['with_jev_p50_s']:.1f}",
        'ClSpend': f"{ce['spend']['accounted_usd']:.0f}",
        'BkLunaCostCut': f"{100 * bk_luna_test['cost_reduction']:.1f}",
        'BkLunaDiff': pct(bk_luna_test['accuracy_difference']),
        'BkLunaP': f"{bk_luna_test['exact_mcnemar']['pvalue']:.3f}",
        'ClLunaCostCut': f"{-100 * clinc_luna['cost_test']['relative_change']:.1f}",
        'ClLunaDiff': pct(cl_luna_test['accuracy_difference']),
        'ClLunaP': pvalue(cl_luna_test['p_value']),
        'BkBilledTotal': f'{banking_spend:.2f}',
        'ClBilledTotal': f'{clinc_spend:.2f}',
    }
    rows = []
    for name, ev, m, keys, share in (
            (f"BANKING77 (77 intents, {be['n']:,} test; Rami)", be, bm, ('agent', 'candidate_uncertified', 'jev'), be['candidate_acceptance']['coverage']),
            (f"CLINC150 (150 intents + out-of-scope, {ce['n']:,} test)", ce, cm, ('agent', 'with_jev', 'jev'), ce['jev_coverage']['share'])):
        rows.append(rf"\multicolumn{{4}}{{l}}{{\emph{{{name.replace(',', '{,}')}}}}} \\")
        for key, label, sh in zip(keys, ('Agent alone (current)', 'Jev in the loop ($\\geq 0.96$)', 'Jev alone'), ('--', f'{100 * share:.1f}', '100')):
            rows.append(policy_row(label, m[key], sh, digits=5))
        rows.append(r'\midrule')
    rows.pop()
    out = ['% Generated by build_intent_report.py; do not edit by hand.',
           f'% Original BANKING77 evidence at {RAMI_COMMIT}. Other inputs are the saved evidence JSON files.']
    out += [rf'\newcommand{{\{k}}}{{{v}}}' for k, v in macros.items()]
    out.append('\\newcommand{\\IntentRows}{\n' + '\n'.join(rows) + '\n}')
    out.append('\\newcommand{\\FinalIntentRows}{\n' + '\n'.join(final_intent_rows(be, ce, banking_luna, clinc_luna)) + '\n}')
    out.append('\\newcommand{\\FixedRetrievalRows}{\n' + '\n'.join(fixed_retrieval_rows(retrieval)) + '\n}')
    (ROOT / 'report' / 'intent_results.tex').write_text('\n'.join(out) + '\n')
    print('\n'.join(f'{k} = {v}' for k, v in macros.items()))


if __name__ == '__main__':
    main()
