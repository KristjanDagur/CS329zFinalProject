"""Reproduce the paired Luna amendment and figure inputs from archived trajectories."""
import argparse
import collections
import io
import json
import math
import re
import tarfile
from unittest.mock import patch

import numpy as np

import intent_analysis as old
import intent_probe as intent
import intent_significance as stats
import intent_luna as experiment


def aggregate(rows, archived, luna):
    ids = [r['id'] for r in rows]
    labels = [r['label'] for r in rows]
    jev = [archived['jev'][k] for k in ids]
    sol = [archived['agent'][k] for k in ids]
    agent = [luna[k] for k in ids]
    used_jev = [intent.accepted(r, experiment.DESIGN['threshold']) for r in jev]

    def fixed(records):
        return dict(pred=[r['prediction'] if r['status']=='complete' else None for r in records],
                    cost=[r['cost_usd'] for r in records], latency=[r['elapsed_s'] for r in records],
                    calls=[r['calls'] for r in records])

    values = {'jev': fixed(jev), 'sol': fixed(sol), 'luna': fixed(agent),
              'jev_to_sol': old.compose(jev, sol, used_jev),
              'jev_to_luna': old.compose(jev, agent, used_jev)}
    metrics = {k: old.metrics(labels, v['pred'], v['cost'], v['latency'], sorted(set(labels)), v['calls'])
               for k, v in values.items()}
    correct = {k: np.equal(v['pred'], labels).astype(int) for k, v in values.items()}
    pairs = [experiment.DESIGN['analysis']['primary'], *experiment.DESIGN['analysis']['secondary']]
    comparisons = {}
    for left, right in pairs:
        lc = np.array(values[left]['cost'])
        rc = np.array(values[right]['cost'])
        comparisons[f'{left}__{right}'] = dict(
            accuracy_difference=float(np.mean(correct[left] - correct[right])),
            cost_reduction=float(1 - lc.mean()/rc.mean()),
            exact_mcnemar=stats.mcnemar(correct[left], correct[right], left, right),
            paired_cost_t=stats.t_test(lc, rc),
            bootstrap=stats.bootstrap(correct[left], correct[right], lc, rc, labels,
                                     experiment.DESIGN['analysis']['bootstrap_replicates'],
                                     experiment.DESIGN['analysis']['seed']))
    accepted = np.array(used_jev, dtype=bool)
    coverage = dict(series='banking77_luna', n=len(ids), jev_answered=int(accepted.sum()),
                    sent_to_agent=int((~accepted).sum()), jev_accuracy=float(correct['jev'][accepted].mean()),
                    agent_accuracy_on_sent=float(correct['luna'][~accepted].mean()))
    fixed = intent.read(experiment.ROOT / 'intent_evidence.json')
    if (metrics['jev_to_sol']['correct'] != fixed['metrics']['candidate_uncertified']['correct']
            or coverage['jev_answered'] != fixed['candidate_acceptance']['n']):
        raise RuntimeError('Replayed Jev/Sol reference disagrees with published evidence')
    rescued = (correct['jev_to_luna']==1) & (correct['luna']==0)
    invalid = np.array([r['status']!='complete' for r in agent])
    return dict(n=len(ids), threshold=experiment.DESIGN['threshold'], metrics=metrics, comparisons=comparisons,
                coverage=coverage, luna_failures=dict(collections.Counter(
                    r.get('error', {}).get('message', 'unspecified') for r in agent if r['status']!='complete')),
                corrected_luna_failures=int(np.sum(rescued & invalid)),
                corrected_valid_luna_errors=int(np.sum(rescued & ~invalid)))


def analyze():
    experiment.source_check()
    frozen = intent.read(experiment.FROZEN)
    rows, archived = experiment.load_reference()
    if (frozen['source_hashes'] != experiment.hashes()
            or frozen['data_hashes'] != experiment.data_hashes()
            or frozen['reused_jev_sha256'] != intent.digest(archived['jev'])
            or frozen['reused_sol_sha256'] != intent.digest(archived['agent'])):
        raise RuntimeError('Frozen analysis inputs differ')
    with patch.multiple(intent, P=experiment.PROTOCOL, RUNS=experiment.RUNS):
        luna = intent.results('test', 'agent')
    if luna.keys() != set(frozen['test_ids']):
        raise RuntimeError('All frozen Luna outcomes are required, including failures')
    ledger = intent.read(experiment.RUNS / 'ledger_export.json')
    charges = collections.defaultdict(list)
    for call in ledger:
        if call['model'] != experiment.LUNA:
            raise RuntimeError('Unexpected billed model in the Luna ledger')
        charges[call['job']].append(call)
    for row in rows:
        r = luna[row['id']]
        job = f"{frozen['signature'][:16]}/test/{row['id']}/agent"
        recorded = math.fsum(c['amount'] for c in charges[job])
        if (r['signature'] != frozen['signature'] or r['input_hash'] != intent.digest(row['text'])
                or not math.isclose(recorded, r['cost_usd'], abs_tol=1e-12)):
            raise RuntimeError(f"Result or receipt mismatch for {row['id']}")
    observed = {c['receipt'].get('provider') for c in ledger if c['state']=='complete'}
    if observed != {experiment.DESIGN['provider']}:
        raise RuntimeError(f'Unexpected Luna providers: {observed}')
    result = aggregate(rows, archived, luna)
    result['signature'] = frozen['signature']
    result['spend'] = dict(billed_usd=math.fsum(c['amount'] for c in ledger if c['state']=='complete'),
                           reserved_usd=math.fsum(c['amount'] for c in ledger if c['state'] in ('reserved', 'unresolved')),
                           calls=len(ledger))
    result['collection'] = {intent.read(p)['split']: intent.read(p) for p in sorted(
        (experiment.RUNS/frozen['signature'][:16]).glob('collection-*.json'))}
    intent.dump(experiment.ROOT/'intent_luna_evidence.json', result)
    print(json.dumps(dict(n=result['n'], metrics={k:(v['accuracy'], v['mean_usd']) for k,v in result['metrics'].items()},
                          failures=result['luna_failures'], spend=result['spend']), indent=2))


def package():
    root = experiment.ROOT
    archive = root/'intent_runs_luna.tar.xz'
    evidence = root/'intent_luna_evidence.json'
    if not evidence.is_file():
        raise RuntimeError('Analyze the full test panel first')
    paths = {p.relative_to(root).as_posix():p for p in sorted(experiment.RUNS.rglob('*.json'))}
    if not archive.exists():
        temp = archive.with_suffix('.tmp')
        with tarfile.open(temp, 'w:xz', preset=3) as handle:
            for name,p in paths.items():
                raw = p.read_bytes()
                if re.search(rb'sk-or-v1-[a-zA-Z0-9]{32,}', raw):
                    raise RuntimeError(f'Credential pattern in {name}')
                item = tarfile.TarInfo(name)
                item.size = len(raw)
                item.mode = 0o644
                handle.addfile(item, io.BytesIO(raw))
        temp.rename(archive)
    seen = set()
    with tarfile.open(archive, 'r:xz') as handle:
        for item in handle:
            if not item.isfile() or item.name not in paths or item.name in seen:
                raise RuntimeError('Unexpected or duplicate archive member')
            if paths[item.name].read_bytes() != handle.extractfile(item).read():
                raise RuntimeError(f'Archive differs from the source file {item.name}')
            seen.add(item.name)
    if seen != set(paths):
        raise RuntimeError('Archive is missing run records')
    manifest = dict(file=archive.name, count=len(seen), bytes=archive.stat().st_size,
                    sha256=intent.digest(archive.read_bytes()), evidence_sha256=intent.digest(evidence.read_bytes()))
    intent.dump(root/'intent_luna_archive.json', manifest)
    print(json.dumps(manifest))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('analyze', 'pack'))
    args = parser.parse_args()
    analyze() if args.action == 'analyze' else package()
