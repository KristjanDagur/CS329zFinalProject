"""Matched BANKING77 Luna amendment. Use the original native runner and evaluator."""
import argparse
import collections
import datetime as dt
import fcntl
import json
import math
from unittest.mock import patch

import intent_probe as intent
import intent_native
from retrieval_live import WarmNativePool


ROOT = intent.ROOT
RUNS = ROOT / 'runs/intent-luna'
DESIGN = intent.read(ROOT / 'intent_luna_protocol.json')
REFERENCE = intent.read(ROOT / DESIGN['reference'])
PROTOCOL = dict(intent.P, name=DESIGN['name'], strong_model=DESIGN['agent_model'],
                total_budget_usd=DESIGN['total_budget_usd'], phase_budget_usd=DESIGN['phase_budget_usd'])
FROZEN = ROOT / 'intent_luna_frozen.json'
LUNA = DESIGN['agent_model']


def hashes():
    files = ('intent_probe.py', 'intent_native.py', 'intent_tools.js', 'intent_protocol.json',
             'intent_frozen.json', 'intent_luna.py', 'intent_luna_protocol.json',
             'intent_luna_analysis.py', 'retrieval_live.py')
    return {path: intent.digest((ROOT / path).read_bytes()) for path in files}


def data_hashes():
    return {name: intent.digest((intent.CACHE/name).read_bytes()) for name in
            ('support.json', 'development.json', 'test.json', 'catalog.json', 'data_receipt.json')}


def source_check():
    if intent.protocol_signature() != REFERENCE['signature']:
        raise RuntimeError('Original data, catalog, or protocol differs from the frozen baseline')
    source = hashes()
    if source['intent_probe.py'] != REFERENCE['source_sha256'] or source['intent_native.py'] != REFERENCE['native_sha256']:
        raise RuntimeError('Original implementation differs from the frozen baseline')
    if DESIGN['threshold'] != REFERENCE['selected_threshold']:
        raise RuntimeError('The gate must match the original candidate threshold')
    for split in ('support', 'development', 'test'):
        data = intent.CACHE / (split + '.json')
        if not data.is_file():
            raise RuntimeError('Prepare the original dataset before continuing')
    return source


def snapshot(key):
    path = RUNS / 'model_snapshot.json'
    models = {m['id']: m for m in intent.api(key, '/v1/models?output_modalities=all')['data'] if m['id'] == LUNA}
    luna = models[LUNA]
    if luna.get('canonical_slug') != DESIGN['canonical_slug'] or 'tools' not in luna['supported_parameters']:
        raise RuntimeError('Kristjan’s Luna revision is unavailable for tool calls')
    meta = intent.api(key, '/v1/key')['data']
    allowance = meta.get('limit_remaining')
    if allowance is not None and allowance < DESIGN['total_budget_usd']:
        raise RuntimeError('Course key allowance is below the experiment cap')
    if path.exists():
        old = intent.read(path)
        for field in ('canonical_slug', 'pricing'):
            if old['models'][LUNA][field] != luna[field]:
                raise RuntimeError('Luna revision or pricing changed after the snapshot')
        return old
    value = dict(at=dt.datetime.now(dt.timezone.utc).isoformat(), models=models)
    intent.dump(path, value)
    print(json.dumps(dict(model=luna['canonical_slug'], pricing=luna['pricing'], allowance=allowance)), flush=True)
    return value


def load_reference():
    rows = {r['id']: r for r in intent.read(intent.CACHE / 'test.json')}
    ids = REFERENCE['test_ids']
    if len(ids) != DESIGN['sample_count'] or set(ids) != rows.keys() or len(set(ids)) != len(ids):
        raise RuntimeError('The original full paired test set is required')
    records = {condition: intent.results('test', condition) for condition in ('jev', 'agent')}
    for condition, results in records.items():
        if results.keys() != rows.keys():
            raise RuntimeError('Unpack intent_runs.tar.xz for the archived ' + condition + ' results')
        for key, value in results.items():
            if value['signature'] != REFERENCE['signature'] or value['input_hash'] != intent.digest(rows[key]['text']):
                raise RuntimeError(f'Archived {condition} result does not match {key}')
    return [rows[key] for key in ids], records


def freeze():
    source = source_check()
    rows, records = load_reference()
    expected = {x['id'] for x in intent.read(intent.CACHE / 'development.json')[:DESIGN['development_count']]}
    with patch.multiple(intent, P=PROTOCOL, RUNS=RUNS):
        smoke = intent.results('development', 'agent')
        signature = intent.protocol_signature()
    if smoke.keys() != expected:
        raise RuntimeError('Complete the declared smoke panel first')
    failures = collections.Counter(r.get('error', {}).get('type', 'unknown') for r in smoke.values()
                                   if r['status'] != 'complete')
    if any(kind != 'ValueError' for kind in failures):
        raise RuntimeError(f'Investigate smoke infrastructure failures: {dict(failures)}')
    # A model that omits required citations counts as wrong, as in CLINC150.
    # Any other validation failure must be inspected before paid test collection.
    for r in smoke.values():
        if r['status'] != 'complete' and (r['calls'] == 0 or r['error']['message'] not in
                ('Missing real retrieval or invalid support citations', 'Invalid canonical intent')):
            raise RuntimeError(f'Inspect {r["id"]}: {r["error"]["message"]}')
    projected = math.fsum(r['cost_usd'] for r in smoke.values()) / len(smoke) * len(rows)
    if projected * 1.25 >= DESIGN['phase_budget_usd']['test']:
        raise RuntimeError('Full test projection with 25% headroom exceeds the test budget')
    ledger = intent.Ledger(RUNS / 'ledger.sqlite3', total=DESIGN['total_budget_usd'], phases=DESIGN['phase_budget_usd'])
    providers = {c['receipt'].get('provider') for c in ledger.records() if c['state'] == 'complete'}
    if providers != {DESIGN['provider']}:
        raise RuntimeError(f'Unexpected smoke providers: {providers}')
    value = dict(signature=signature, source_sha256=source['intent_probe.py'], native_sha256=source['intent_native.py'],
                 source_hashes=source, test_ids=[r['id'] for r in rows], smoke=dict(n=len(smoke), failures=dict(failures),
                 source='first 50 archived development IDs', projected_test_usd=projected, ledger=ledger.status()),
                 at=dt.datetime.now(dt.timezone.utc).isoformat(), models=intent.read(RUNS/'model_snapshot.json')['models'],
                 reference_signature=REFERENCE['signature'], reused_jev_sha256=intent.digest(records['jev']),
                 reused_sol_sha256=intent.digest(records['agent']),
                 harness_sha256=intent.digest((ROOT/'.runtime/opencode').read_bytes()),
                 data_hashes=data_hashes(), data=intent.read(intent.CACHE/'data_receipt.json'), design=DESIGN)
    if value['harness_sha256'] != REFERENCE['harness_binary_sha256']:
        raise RuntimeError('Native OpenCode binary differs from the original BANKING77 experiment')
    if FROZEN.exists():
        raise RuntimeError('Freeze already exists; preserve it')
    intent.dump(FROZEN, value)
    intent.dump(RUNS/'frozen_protocol.json', value)
    print(json.dumps(value['smoke']), flush=True)


def collect(split):
    source = source_check()
    key = intent.key_from_environment()
    models = snapshot(key)['models']
    if split == 'test':
        lock = intent.read(FROZEN)
        rows, records = load_reference()
        if (lock['source_hashes'] != source or lock['test_ids'] != [r['id'] for r in rows]
                or lock['reused_jev_sha256'] != intent.digest(records['jev'])
                or lock['reused_sol_sha256'] != intent.digest(records['agent'])
                or lock['data_hashes'] != data_hashes()
                or lock['models'] != models
                or lock['harness_sha256'] != intent.digest((ROOT/'.runtime/opencode').read_bytes())):
            raise RuntimeError('The frozen experiment inputs changed')
        intent.dump(RUNS/'frozen_protocol.json', lock)
    workers = DESIGN['workers']
    with (RUNS/'collector.lock').open('w') as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with patch.multiple(intent, P=PROTOCOL, RUNS=RUNS), patch.object(intent_native, 'NativePool', WarmNativePool):
            collector = intent.Collector(key, workers)
            try:
                collector.native_pool.start()
                limit = DESIGN['development_count'] if split == 'development' else 0
                collector.collect(split, ['agent'], limit, workers)
            finally:
                intent.dump(RUNS/'ledger_export.json', collector.ledger.records())
                collector.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('snapshot', 'smoke', 'freeze', 'test', 'status'))
    args = parser.parse_args()
    RUNS.mkdir(parents=True, exist_ok=True)
    if args.action == 'snapshot':
        snapshot(intent.key_from_environment())
    elif args.action == 'freeze':
        freeze()
    elif args.action == 'status':
        with patch.multiple(intent, P=PROTOCOL, RUNS=RUNS):
            for split in ('development', 'test'):
                results = intent.results(split, 'agent')
                print(split, len(results), 'recorded', sum(v['status'] != 'complete' for v in results.values()), 'failed')
            print(intent.Ledger(RUNS/'ledger.sqlite3').status())
    else:
        collect('development' if args.action == 'smoke' else 'test')


if __name__ == '__main__':
    main()
