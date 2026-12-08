"""Exploratory, NOT pre-registered: how much of Jev's gain over the Luna agent comes from Luna's
citation failures? Decided 2026-12-04, after the Luna test outcomes were seen; report it as exploratory.

The frozen analysis (clinc_evidence_luna_test.json) counts every invalid agent answer as incorrect.
Most Luna failures were valid canonical labels with no cited support example. Here those labels are
recovered from the saved raw responses and scored as answers ("lenient" scoring); every other rule is
unchanged. No model calls; reads runs/clinc150-luna and runs/clinc150 only.

  CLINC_PROTOCOL=clinc_protocol_luna.json python3 clinc_luna_posthoc.py
"""
import collections
import os
from pathlib import Path

if os.environ.get('CLINC_PROTOCOL') != 'clinc_protocol_luna.json':
    raise SystemExit('Run with CLINC_PROTOCOL=clinc_protocol_luna.json')
import clinc_probe as cp

ROOT = Path(__file__).resolve().parent


def recovered_label(job_dir, labels):
    """The agent's last parseable canonical label, ignoring the citation rule."""
    for path in sorted(job_dir.glob('response-*.json'), key=lambda p: p.stat().st_mtime, reverse=True):
        message = cp.read(path).get('choices', [{}])[0].get('message', {})
        try:
            return cp.parse_prediction(message.get('content') or '', labels)['intent']
        except (ValueError, TypeError):
            continue
    return None


def score(outcomes):
    n = len(outcomes)
    b = sum(o['with_jev'] == o['gold'] and o['agent'] != o['gold'] for o in outcomes)
    c = sum(o['with_jev'] != o['gold'] and o['agent'] == o['gold'] for o in outcomes)
    acc = {p: sum(o[p] == o['gold'] for o in outcomes) / n for p in ('agent', 'with_jev')}
    oos = [o for o in outcomes if o['oos']]
    return dict(agent_accuracy=acc['agent'], with_jev_accuracy=acc['with_jev'],
                agent_oos_accuracy=sum(o['agent'] == o['gold'] for o in oos) / len(oos),
                with_jev_oos_accuracy=sum(o['with_jev'] == o['gold'] for o in oos) / len(oos),
                with_jev_right_agent_wrong=b, with_jev_wrong_agent_right=c, mcnemar_p=cp.mcnemar_exact(b, c))


def main():
    rows = cp.read(cp.CACHE / 'test.json')
    labels = set(cp.read(cp.CACHE / 'catalog.json'))
    jev, agent = cp.results('test', 'jev'), cp.results('test', 'agent')
    strict = cp.combine(rows, jev, agent, cp.P['threshold'])
    base = cp.RUNS / cp.protocol_signature()[:16] / 'test'
    failed = [o for o in strict if agent[o['id']]['status'] != 'complete']
    kinds = collections.Counter((agent[o['id']].get('error') or {}).get('message', '') for o in failed)
    gain = [o for o in strict if o['with_jev'] == o['gold'] and o['agent'] != o['gold']]
    lenient = [dict(o) for o in strict]
    recovered = {}
    for o in lenient:
        if agent[o['id']]['status'] == 'complete':
            continue
        label = recovered_label(base / o['id'] / 'agent', labels)
        if label is not None:
            recovered[o['id']] = label
            o['agent'] = label
            if not o['used_jev']:
                o['with_jev'] = label
    gold = {o['id']: o['gold'] for o in strict}
    result = dict(
        status='exploratory, not pre-registered (decided after test outcomes were seen)',
        protocol=cp.P['name'], n=len(rows),
        agent_failures=len(failed), failure_types=dict(kinds),
        failures_out_of_scope=sum(o['oos'] for o in failed),
        jev_gain_decomposition=dict(with_jev_right_agent_wrong=len(gain),
                                    agent_failed=sum(o['agent'] is None for o in gain),
                                    agent_answered_wrong=sum(o['agent'] is not None for o in gain)),
        recovered_labels=len(recovered), recovered_correct=sum(recovered[i] == gold[i] for i in recovered),
        strict=score(strict), lenient=score(lenient))
    cp.dump(ROOT / 'clinc_luna_posthoc.json', result)
    s, l = result['strict'], result['lenient']
    print(f"Luna agent failures: {len(failed)} ({result['failures_out_of_scope']} out of scope): {dict(kinds)}")
    d = result['jev_gain_decomposition']
    print(f"With Jev right, Luna wrong: {d['with_jev_right_agent_wrong']} = {d['agent_failed']} Luna failures + {d['agent_answered_wrong']} wrong Luna answers")
    print(f"Recovered {len(recovered)} uncited labels, {result['recovered_correct']} correct")
    for name, x in (('strict (frozen rule)', s), ('lenient (exploratory)', l)):
        print(f"  {name:22} Luna {100 * x['agent_accuracy']:.2f}%  with Jev {100 * x['with_jev_accuracy']:.2f}%  "
              f"oos {100 * x['agent_oos_accuracy']:.1f}% -> {100 * x['with_jev_oos_accuracy']:.1f}%  "
              f"McNemar b={x['with_jev_right_agent_wrong']} c={x['with_jev_wrong_agent_right']} p={x['mcnemar_p']:.2g}")
    print('wrote clinc_luna_posthoc.json')


if __name__ == '__main__':
    main()
