"""CLINC150: Jev in the loop vs the agent alone (protocol clinc150-jev-cascade-v1 and amendments).

Adapted from Rami's BANKING77 pipeline (origin/rami @ 0ed4ff6, intent_probe.py). The
ledger, metering proxy, OpenCode tool server, resumable runs and validation are his code,
carried over verbatim; the dataset adapter, catalog, fixed 0.96 threshold (no selection or
certification) and the paired analysis are new. Python 3.11+, standard library only.
Gold labels stay in the evaluator. No model calls on import, prepare, freeze, status or analyze.

  python3 clinc_probe.py prepare                       # download + split, free
  python3 clinc_probe.py snapshot                      # prices + key allowance, free
  python3 clinc_probe.py collect --split smoke --limit 0
  python3 clinc_probe.py analyze --split smoke         # check the pipeline end to end
  python3 clinc_probe.py freeze                        # locks code before the test run
  python3 clinc_probe.py collect --split test --limit 0 --workers 8
  python3 clinc_probe.py analyze --split test

Amendments select another protocol file with CLINC_PROTOCOL (default clinc_protocol.json);
each has its own runs directory, ledger, freeze and evidence file. The Luna amendment
(clinc_protocol_luna.json) swaps the agent model, reuses v1's Jev decisions and only collects
the agent condition:

  CLINC_PROTOCOL=clinc_protocol_luna.json python3 clinc_probe.py snapshot
  CLINC_PROTOCOL=clinc_protocol_luna.json python3 clinc_probe.py collect --split smoke
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import contextlib
import datetime as dt
import fcntl
import hashlib
import http.server
import json
import math
import os
from pathlib import Path
import random
import re
import secrets
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.request
import tarfile

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / '.runtime/clinc150'
API = 'https://openrouter.ai/api'
PROTOCOL_FILE = os.environ.get('CLINC_PROTOCOL', 'clinc_protocol.json')
if not re.fullmatch(r'clinc_protocol[a-z0-9_]*\.json', PROTOCOL_FILE):
    raise SystemExit('CLINC_PROTOCOL must name a clinc_protocol*.json file in the repository root')
P = json.loads((ROOT / PROTOCOL_FILE).read_text())
RUNS = ROOT / P.get('runs_dir', 'runs/clinc150')
SUFFIX = PROTOCOL_FILE[len('clinc_protocol'):-len('.json')]   # '' for v1, '_luna' for the Luna amendment
SOURCES = ('clinc_probe.py', 'clinc_native.py', 'clinc_tools.js', PROTOCOL_FILE)


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else encoded(value)).hexdigest()


def dump(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.' + secrets.token_hex(4) + '.tmp')
    tmp.write_bytes(encoded(value) + b'\n')
    os.replace(tmp, path)


def read(path):
    return json.loads(Path(path).read_text())


def normalize(text):
    return ' '.join(re.findall(r'\w+', unicodedata.normalize('NFKC', text).casefold()))


def ordered(rows, seed):
    return sorted(rows, key=lambda r: digest([seed, r['id']]))


def describe(label):
    return 'out of scope: the request matches none of the in-scope intents' if label == 'oos' else label.replace('_', ' ')


def prepare():
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / 'data_full.json'
    if not path.exists():
        req = urllib.request.Request(P['dataset_source'], headers={'User-Agent': 'cs329z-experiment'})
        with urllib.request.urlopen(req, timeout=60) as response:
            path.write_bytes(response.read())
    if digest(path.read_bytes()) != P['dataset_sha256']:
        raise RuntimeError('Pinned dataset checksum mismatch')
    raw = read(path)
    expected = dict(train=15000, oos_train=100, val=3000, oos_val=100, test=4500, oos_test=1000)
    assert {k: len(raw[k]) for k in expected} == expected
    rows = {k: [dict(id=f'{k}-{i:05d}', text=t, label=l) for i, (t, l) in enumerate(raw[k])] for k in expected}
    labels = sorted({r['label'] for r in rows['train']}) + ['oos']
    assert len(labels) == 151 and all(r['label'] == 'oos' for k in expected if k.startswith('oos') for r in rows[k])
    support = rows['train'] + rows['oos_train']
    smoke = (ordered(rows['val'], P['seed'])[:41] + ordered(rows['oos_val'], P['seed'])[:9])
    test = rows['test'] + rows['oos_test']
    catalog = {}
    for label in labels:
        exemplar = ordered([r for r in support if r['label'] == label], P['seed'])[0]
        catalog[label] = dict(description=describe(label), example=exemplar['text'], support_id=exemplar['id'])
    norms = {name: {normalize(r['text']) for r in rs} for name, rs in (('support', support), ('smoke', smoke), ('test', test))}
    report = dict(dataset_commit=P['dataset_commit'], dataset_sha256=P['dataset_sha256'], seed=P['seed'],
                  counts=dict(support=len(support), smoke=len(smoke), test=len(test), labels=len(labels),
                              smoke_oos=sum(r['label'] == 'oos' for r in smoke), test_oos=sum(r['label'] == 'oos' for r in test)),
                  support_test_overlap=len(norms['support'] & norms['test']),
                  support_smoke_overlap=len(norms['support'] & norms['smoke']),
                  overlap_policy='Keep every official test row; report normalized support overlap only descriptively.',
                  split_hash=digest({'smoke': sorted(r['id'] for r in smoke), 'test': sorted(r['id'] for r in test)}),
                  catalog_hash=digest(catalog))
    dump(CACHE / 'support.json', ordered(support, P['seed']))
    dump(CACHE / 'smoke.json', smoke)
    dump(CACHE / 'test.json', ordered(test, P['seed']))
    dump(CACHE / 'catalog.json', catalog)
    dump(CACHE / 'data_receipt.json', report)
    print(json.dumps(report, indent=2))


class Retriever:
    """Deterministic BM25, with only official support rows in the index."""
    def __init__(self, rows):
        self.rows = rows
        self.tf = [collections.Counter(normalize(r['text']).split()) for r in rows]
        self.lengths = [sum(c.values()) for c in self.tf]
        self.avg = sum(self.lengths) / len(rows)
        self.postings = collections.defaultdict(list)
        for i, c in enumerate(self.tf):
            for word in c:
                self.postings[word].append(i)

    def search(self, query, limit=8):
        scores = collections.defaultdict(float)
        for word in set(normalize(query).split()):
            ids = self.postings.get(word, [])
            idf = math.log(1 + (len(self.rows)-len(ids)+.5)/(len(ids)+.5))
            for i in ids:
                tf = self.tf[i][word]
                scores[i] += idf * tf * 2.5/(tf+1.5*(.25+.75*self.lengths[i]/self.avg))
        ranked = sorted(scores, key=lambda i: (-scores[i], self.rows[i]['id']))[:limit]
        return [dict(support_id=self.rows[i]['id'], text=self.rows[i]['text'],
                     intent=self.rows[i]['label'], score=round(scores[i], 6)) for i in ranked]


class Ledger:
    """Atomic reservations shared by all parallel workers; unresolved calls stay charged."""
    def __init__(self, path, total=None, phases=None):
        self.path, self.total = str(path), P['total_budget_usd'] if total is None else total
        self.phases = P['phase_budget_usd'] if phases is None else phases
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as con:
            con.execute('PRAGMA journal_mode=WAL')
            con.execute('CREATE TABLE IF NOT EXISTS calls (id TEXT PRIMARY KEY, job TEXT, phase TEXT, model TEXT, '
                        'reserved REAL, amount REAL, state TEXT, receipt TEXT)')
            con.execute('CREATE INDEX IF NOT EXISTS calls_job ON calls(job)')

    def connection(self):
        return sqlite3.connect(self.path, timeout=60)

    def reserve(self, job, phase, model, amount, max_calls):
        with self.connection() as con:
            con.execute('BEGIN IMMEDIATE')
            total, = con.execute('SELECT COALESCE(SUM(amount),0) FROM calls').fetchone()
            local, count = con.execute('SELECT COALESCE(SUM(amount),0),COUNT(*) FROM calls WHERE job=? AND state!=?', (job, 'rate_limited')).fetchone()
            phased, = con.execute('SELECT COALESCE(SUM(amount),0) FROM calls WHERE phase=?', (phase,)).fetchone()
            if total + amount > self.total or phased + amount > self.phases[phase]:
                raise RuntimeError('Global or phase budget exhausted')
            if local + amount > P['task_budget_usd'] or count >= max_calls:
                raise RuntimeError('Job budget or call limit exhausted')
            rid = secrets.token_hex(12)
            con.execute('INSERT INTO calls VALUES (?,?,?,?,?,?,?,?)',
                        (rid, job, phase, model, amount, amount, 'reserved', '{}'))
            return rid

    def settle(self, rid, receipt, state='complete'):
        cost = receipt.get('cost_usd')
        if cost is not None and (not math.isfinite(float(cost)) or float(cost) < 0):
            raise ValueError('Invalid cost')
        with self.connection() as con:
            if cost is None:
                con.execute('UPDATE calls SET state=?,receipt=? WHERE id=?', ('unresolved', json.dumps(receipt), rid))
            else:
                con.execute('UPDATE calls SET amount=?,state=?,receipt=? WHERE id=?',
                            (float(cost), state, json.dumps(receipt), rid))

    def records(self, job=None):
        with self.connection() as con:
            con.row_factory = sqlite3.Row
            rows = con.execute('SELECT * FROM calls' + (' WHERE job=?' if job else ''), (job,) if job else ()).fetchall()
        return [dict(r, receipt=json.loads(r['receipt'])) for r in rows]

    def status(self):
        with self.connection() as con:
            states=list(con.execute('SELECT state,COUNT(*),SUM(amount) FROM calls GROUP BY state'))
            phases=dict(con.execute('SELECT phase,SUM(amount) FROM calls GROUP BY phase'))
        return dict(accounted_usd=sum(r[2] for r in states),
                    billed_usd=sum(r[2] for r in states if r[0]=='complete'),
                    reserved_usd=sum(r[2] for r in states if r[0] in ('reserved','unresolved')),
                    calls=sum(r[1] for r in states),states={r[0]:r[1] for r in states},
                    phases={p:phases.get(p,0) for p in self.phases})


def api(key, path, body=None):
    req = urllib.request.Request(API + path, data=None if body is None else encoded(body),
                                 headers={'Authorization': 'Bearer '+key, 'Content-Type': 'application/json',
                                          'X-Title': 'CS329Z CLINC150 controlled experiment'})
    with urllib.request.urlopen(req, timeout=90) as response:
        return json.load(response)


def snapshot(key):
    models = api(key, '/v1/models?output_modalities=all')['data']
    selected = {m['id']: m for m in models if m['id'] in (P['jev_model'], P['strong_model'])}
    assert set(selected) == {P['jev_model'], P['strong_model']}
    allowance = api(key, '/v1/key')['data']
    safe = {k: allowance.get(k) for k in ('limit', 'limit_remaining', 'usage', 'usage_daily', 'is_free_tier')}
    dump(RUNS / 'model_snapshot.json', dict(at=dt.datetime.now(dt.timezone.utc).isoformat(), models=selected, allowance=safe))
    print(json.dumps(dict(allowance=safe, models={k: dict(pricing=v['pricing'], canonical_slug=v.get('canonical_slug')) for k,v in selected.items()}), indent=2))


def parse_jev(response, labels):
    answer = response['answers']['intent']
    probabilities = answer['probabilities']
    if set(probabilities) != set(labels) or answer['choice'] not in labels:
        raise ValueError(f'Jev label set differs from the {len(labels)}-way catalog')
    values = list(probabilities.values())
    if any(isinstance(x, bool) or not isinstance(x, (int,float)) or not math.isfinite(x) or not 0 <= x <= 1 for x in values):
        raise ValueError('Invalid Jev probabilities')
    if abs(sum(values)-1) > .005 or probabilities[answer['choice']] < max(values)-1e-8:
        raise ValueError('Invalid probability normalization or argmax')
    return dict(prediction=answer['choice'], score=max(values), probabilities=probabilities,
                vendor_confidence=answer.get('confidence'))


def parse_prediction(text, labels):
    text = text.strip()
    if text.startswith('```'):
        text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text)
    value = json.loads(text)
    if not isinstance(value, dict) or value.get('intent') not in labels:
        raise ValueError('Invalid canonical intent')
    return value


def validate_agent(text, catalog, tools):
    result = parse_prediction(text,catalog)
    searches = [t for t in tools if t['tool']=='search_examples']
    ids = {r['support_id'] for t in searches for r in t['result']}
    ids.update(t['result']['support_id'] for t in tools if t['tool']=='lookup_intent')
    cited = result.get('support_ids')
    if not searches or not isinstance(cited,list) or not cited or not set(cited) <= ids:
        raise ValueError('Missing real retrieval or invalid support citations')
    return dict(prediction=result['intent'],support_ids=cited)


class Collector:
    def __init__(self, key, workers):
        self.key = key
        self.protocol, self.save = P, dump
        self.catalog = read(CACHE / 'catalog.json')
        if digest(self.catalog) != read(CACHE/'data_receipt.json')['catalog_hash']:
            raise RuntimeError('Frozen catalog checksum mismatch')
        if digest((CACHE/'data_full.json').read_bytes()) != P['dataset_sha256']:
            raise RuntimeError('Pinned data changed')
        self.retriever = Retriever(read(CACHE / 'support.json'))
        self.snapshot = read(RUNS / 'model_snapshot.json')
        self.signature = protocol_signature()
        self.base = RUNS / self.signature[:16]
        self.base.mkdir(parents=True, exist_ok=True)
        dump(self.base / 'manifest.json', dict(signature=self.signature, protocol=P,
            data=read(CACHE / 'data_receipt.json'), models=self.snapshot['models'],
            source_sha256=digest(Path(__file__).read_bytes())))
        self.ledger = Ledger(RUNS / 'ledger.sqlite3')
        self.semaphore = threading.BoundedSemaphore(workers)
        self.jobs, self.sessions, self.lock = {}, {}, threading.Lock()
        self.native_token = secrets.token_urlsafe(24)
        self.server = self.start_server()
        from clinc_native import NativePool
        self.native_pool = NativePool(self,count=2)

    def call(self, job, model, body, path):
        pricing = self.snapshot['models'][model]['pricing']
        raw = encoded(body)
        if len(raw) > P['max_input_bytes']:
            raise ValueError('Input limit exceeded')
        # UTF-8 bytes + chat/tool envelope allowance conservatively bound tokens.
        reserve = max(.001, (len(raw)+512*(1+len(body.get('messages', []))+len(body.get('tools', [])))) * float(pricing['prompt'])
                      + P['max_output_tokens']*float(pricing['completion']))
        max_calls = P['max_model_requests_per_agent'] if job['condition']=='agent' else 1
        for attempt in range(3):
            with self.semaphore:
                rid = self.ledger.reserve(job['id'], job['phase'], model, reserve, max_calls)
                dump(job['out'] / ('request-'+rid+'.json'), body)
                start = time.monotonic()
                try:
                    response = api(self.key, path, body)
                    dump(job['out'] / ('response-'+rid+'.json'), response)
                    usage = response.get('usage', {})
                    cost, provider = usage.get('cost'), response.get('provider')
                    if cost is None and response.get('id'):
                        with contextlib.suppress(Exception):
                            info = api(self.key, '/v1/generation?id='+response['id'])['data']
                            cost, provider = info.get('total_cost'), info.get('provider_name')
                    receipt = dict(cost_usd=cost, elapsed_s=time.monotonic()-start, usage=usage,
                                   generation_id=response.get('id'), provider=provider,
                                   served_model=response.get('model'), input_bytes=len(raw))
                    self.ledger.settle(rid, receipt)
                    dump(job['out'] / ('receipt-'+rid+'.json'), receipt)
                    if 'error' in response:
                        raise RuntimeError('Upstream error in response')
                    return response
                except urllib.error.HTTPError as error:
                    # Error payloads may be useful but must never include the upstream key.
                    detail = error.read().decode(errors='replace')[:3000].replace(self.key, '[REDACTED]')
                    receipt = dict(error_type='HTTPError', status=error.code, detail=detail,
                                   elapsed_s=time.monotonic()-start,
                                   cost_usd=0 if error.code==429 else None)
                    self.ledger.settle(rid, receipt, 'rate_limited' if error.code==429 else 'unresolved')
                    dump(job['out'] / ('receipt-'+rid+'.json'), receipt)
                    if error.code != 429 or attempt==2:
                        raise
                except Exception as error:
                    self.ledger.settle(rid, dict(error_type=type(error).__name__, cost_usd=None,
                                                elapsed_s=time.monotonic()-start))
                    raise
            time.sleep(2**attempt + random.Random(rid).random())

    def strong(self, job, body):
        body = dict(body, model=P['strong_model'], stream=False,
                    max_tokens=P['max_output_tokens'], usage={'include':True},
                    provider={'allow_fallbacks':False,'require_parameters':True})
        body.pop('stream_options', None)
        body.pop('max_completion_tokens', None)
        return self.call(job, P['strong_model'], body, '/v1/chat/completions')

    def start_server(self):
        collector = self
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                parts = self.path.strip('/').split('/')
                size = int(self.headers.get('Content-Length',0))
                if not 0 < size <= P['max_input_bytes']:
                    self.send_error(413)
                    return
                try:
                    body = json.loads(self.rfile.read(size))
                    if parts[0]=='native':
                        job = collector.sessions.get(self.headers.get('x-intent-session') or body.get('session_id'))
                        token = collector.native_token
                    else:
                        job = collector.jobs.get(parts[0])
                        token = job['token'] if job else None
                    if job is None or self.headers.get('Authorization') != 'Bearer '+str(token):
                        self.send_error(403)
                        return
                    route = '/'.join(parts[1:])
                    if route.startswith('tools/'):
                        with job['lock']:
                            if len(job['tools']) >= P['max_retrieval_calls']:
                                raise RuntimeError('Retrieval call cap exceeded')
                            started = time.monotonic()
                            if route == 'tools/search':
                                query = str(body['query'])[:2000]
                                output = collector.retriever.search(query, P['retrieval_limit'])
                                record = dict(tool='search_examples', query=query, result=output)
                            elif route == 'tools/lookup' and body['intent'] in collector.catalog:
                                label = body['intent']
                                output = dict(intent=label, **collector.catalog[label])
                                record = dict(tool='lookup_intent', intent=label, result=output)
                            else:
                                raise ValueError('Unknown tool or intent')
                            record['elapsed_s'] = time.monotonic()-started
                            job['tools'].append(record)
                            dump(job['out']/'tools.json', job['tools'])
                        raw, content_type = encoded(output), 'application/json'
                    elif route == 'v1/chat/completions':
                        streaming = body.get('stream', False)
                        response = collector.strong(job, body)
                        if streaming:
                            choice = response['choices'][0]
                            msg = choice['message']
                            delta = dict(role='assistant', content=msg.get('content') or '')
                            if msg.get('reasoning'):
                                delta['reasoning'] = msg['reasoning']
                            if msg.get('tool_calls'):
                                delta['tool_calls'] = [dict(call,index=i) for i,call in enumerate(msg['tool_calls'])]
                            chunk = dict(id=response['id'], object='chat.completion.chunk',
                                         created=response.get('created',int(time.time())),model=response['model'],
                                         choices=[dict(index=0,delta=delta,finish_reason=None)])
                            final = dict(chunk,choices=[dict(index=0,delta={},finish_reason=choice['finish_reason'])],usage=response.get('usage',{}))
                            raw = ('data: '+json.dumps(chunk)+'\n\ndata: '+json.dumps(final)+'\n\ndata: [DONE]\n\n').encode()
                            content_type = 'text/event-stream'
                        else:
                            raw, content_type = encoded(response), 'application/json'
                    else:
                        self.send_error(404)
                        return
                    self.send_response(200)
                    self.send_header('Content-Type',content_type)
                    self.send_header('Content-Length',str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                except Exception as error:
                    with job['lock']:
                        job['errors'].append(dict(type=type(error).__name__, message=str(error).replace(collector.key,'[REDACTED]')[:300]))
                    self.send_error(400, 'Bounded request failed')
        server = http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        return server

    def agent(self, job, utterance):
        text = self.native_pool.run(job,utterance)
        return validate_agent(text,self.catalog,job['tools'])

    def run(self, row, split, condition):
        out = self.base/split/row['id']/condition
        if (out/'result.json').exists():
            result = read(out/'result.json')
            if result['signature'] != self.signature or result['input_hash'] != digest(row['text']):
                raise RuntimeError('Resume signature mismatch')
            return dict(result,resumed=True)
        # Never silently replay partially paid attempts.
        if out.exists():
            raise RuntimeError('Incomplete job requires explicit audit: '+str(out))
        out.mkdir(parents=True)
        job = dict(id=self.signature[:16]+'/'+split+'/'+row['id']+'/'+condition,
                   route=secrets.token_hex(16),token=secrets.token_urlsafe(24),out=out,
                   phase=split,condition=condition,tools=[],errors=[],lock=threading.Lock())
        with self.lock:
            self.jobs[job['route']] = job
        started = time.monotonic()
        result = dict(signature=self.signature,id=row['id'],split=split,condition=condition,
                      input_hash=digest(row['text']),source_sha256=digest(Path(__file__).read_bytes()),status='failed',prediction=None)
        dump(out/'input.json',dict(id=row['id'],utterance=row['text']))
        try:
            if condition=='jev':
                body = dict(model=P['jev_model'],state={'user_utterance':row['text']},
                    questions={'intent':{'type':'choice','instructions':P['decision_instructions'],
                      'criteria':{k:dict(description=v['description'],example=v['example']) for k,v in self.catalog.items()}}})
                result.update(parse_jev(self.call(job,P['jev_model'],body,'/alpha/decisions'),self.catalog))
            elif condition=='direct':
                body = dict(messages=[dict(role='system',content=P['direct_instructions']+'\nCatalog: '+json.dumps(self.catalog,ensure_ascii=False)),
                                      dict(role='user',content=json.dumps({'user_utterance':row['text']},ensure_ascii=False))])
                response = self.strong(job,body)
                result['prediction'] = parse_prediction(response['choices'][0]['message']['content'],self.catalog)['intent']
            else:
                result.update(self.agent(job,row['text']))
            result['status'] = 'complete'
        except Exception as error:
            result['error'] = dict(type=type(error).__name__,message=str(error).replace(self.key,'[REDACTED]')[:500])
        records = self.ledger.records(job['id'])
        result.update(elapsed_s=time.monotonic()-started,cost_usd=sum(r['amount'] for r in records),
            unresolved_calls=sum(r['state'] in ('reserved','unresolved') for r in records),
            calls=len(records),retrieval_calls=len(job['tools']),adapter_errors=job['errors'])
        dump(out/'result.json',result)
        return result

    def collect(self, split, conditions, limit, workers, offset=0):
        if 'jev' in conditions and P.get('reuse_jev'):
            raise RuntimeError('This protocol reuses Jev decisions from ' + P['reuse_jev']['from_protocol'] + '; collect only the agent')
        rows = read(CACHE/(split+'.json'))
        if split=='test':
            frozen = read(RUNS/'frozen_protocol.json')
            if frozen['signature'] != self.signature or frozen['source_sha256'] != source_hashes():
                raise RuntimeError('Frozen implementation changed since freeze')
        rows = rows[offset:None if limit==0 else offset+limit]
        plan = [(row,cond) for row in rows for cond in conditions]
        started, completed, failures = time.monotonic(), [], 0
        progress = Progress(len(plan), self.ledger, split)
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(self.run,row,split,cond):(row['id'],cond) for row,cond in plan}
            for future in concurrent.futures.as_completed(futures):
                result = future.result()
                completed.append(result)
                failures += result['status']!='complete'
                progress.update(result)
                if result['status']!='complete':
                    progress.note(json.dumps(dict(failed={k:result.get(k) for k in ('id','condition','status','elapsed_s','cost_usd','error')})))
        progress.finish()
        report = dict(split=split,conditions=conditions,offset=offset,limit=limit,workers=workers,
                      wall_s=time.monotonic()-started,completed=len(completed),failures=failures,
                      signature=self.signature,budget=self.ledger.status())
        dump(self.base/f'collection-{split}-{time.time_ns()}.json',report)
        return report

    def close(self):
        self.native_pool.close()
        self.server.shutdown()
        self.server.server_close()

def clock(seconds):
    seconds = int(max(0, seconds))
    h, rest = divmod(seconds, 3600)
    return f'{h}:{rest // 60:02d}:{rest % 60:02d}' if h else f'{rest // 60:02d}:{rest % 60:02d}'


class Progress:
    """Live progress: bar, rate, ETA and projected spend. One updating line in a terminal;
    periodic plain lines when output is redirected to a file. Resumed jobs (already paid)
    are counted as done but excluded from the rate and cost projection."""

    def __init__(self, total, ledger, split, width=28):
        self.total, self.ledger, self.split, self.width = total, ledger, split, width
        self.done = self.resumed = self.failures = 0
        self.started = time.monotonic()
        self.spent0 = ledger.status()['accounted_usd']
        self.tty = os.isatty(2)
        self.last_print = 0.0
        self.lines = 0

    def update(self, result):
        self.done += 1
        self.resumed += bool(result.get('resumed'))
        self.failures += result.get('status') != 'complete'
        now = time.monotonic()
        if self.tty and (now - self.last_print >= 0.5 or self.done == self.total):
            sys.stderr.write('\r' + self.line() + '\033[K')
            sys.stderr.flush()
            self.last_print = now
        elif not self.tty and (self.done % 100 == 0 or self.done == self.total):
            print(self.line(), flush=True)

    def line(self):
        elapsed = time.monotonic() - self.started
        fresh = self.done - self.resumed
        remaining = self.total - self.done
        rate = fresh / elapsed if elapsed > 0 and fresh else 0
        eta = clock(remaining / rate) if rate else '--:--'
        spent = self.ledger.status()['accounted_usd'] - self.spent0
        projected = spent + (spent / fresh) * remaining if fresh else 0
        filled = int(self.width * self.done / self.total) if self.total else self.width
        bar = '█' * filled + '░' * (self.width - filled)
        return (f'{self.split} [{bar}] {self.done}/{self.total} ({100 * self.done / self.total:.1f}%)  '
                f'elapsed {clock(elapsed)}  ETA {eta}  {rate * 60:.0f} jobs/min  failures {self.failures}  '
                f'spent ${spent:.2f} → ~${projected:.2f}' + (f'  ({self.resumed} resumed)' if self.resumed else ''))

    def note(self, text):
        if self.tty:
            sys.stderr.write('\r\033[K')
        print(text, flush=True)

    def finish(self):
        if self.tty:
            sys.stderr.write('\r' + self.line() + '\033[K\n')
            sys.stderr.flush()
        print(f'finished {self.done}/{self.total} in {clock(time.monotonic() - self.started)}; failures {self.failures}', flush=True)


def source_hashes():
    return {name: digest((ROOT / name).read_bytes()) for name in SOURCES}


def signature_for(protocol):
    return digest(dict(protocol=protocol, data=read(CACHE/'data_receipt.json'), tools=digest((ROOT/'clinc_tools.js').read_bytes())))


def protocol_signature():
    return signature_for(P)


# Fields that fully determine a Jev request; reuse is allowed only when all of them match.
JEV_FIELDS = ('jev_model', 'decision_instructions', 'dataset_sha256', 'dataset_commit', 'seed', 'labels', 'catalog', 'splits')


def foreign_results(protocol_file, runs_dir, split, condition):
    """Results that another (earlier) protocol collected, read in place and never modified."""
    other = json.loads((ROOT/protocol_file).read_text())
    signature = signature_for(other)
    base = ROOT/runs_dir/signature[:16]
    manifest = read(base/'manifest.json')
    receipt = read(CACHE/'data_receipt.json')
    if manifest['signature'] != signature or any(manifest['data'][k] != receipt[k] for k in ('catalog_hash', 'split_hash')):
        raise RuntimeError(f'{protocol_file} results do not match the current data or protocol')
    found = {p.parent.parent.name: read(p) for p in (base/split).glob('*/'+condition+'/result.json')}
    if any(r['signature'] != signature for r in found.values()):
        raise RuntimeError(f'{protocol_file} result signature mismatch')
    return other, found


def reused_jev(split):
    source = P['reuse_jev']
    other, found = foreign_results(source['from_protocol'], source['runs_dir'], split, 'jev')
    differs = [k for k in JEV_FIELDS if other.get(k) != P.get(k)]
    if differs:
        raise RuntimeError('Cannot reuse Jev decisions; these fields differ: ' + ', '.join(differs))
    return found


def results(split, condition):
    if condition == 'jev' and P.get('reuse_jev'):
        return reused_jev(split)
    base = RUNS/protocol_signature()[:16]/split
    return {p.parent.parent.name: read(p) for p in base.glob('*/'+condition+'/result.json')}


SMOKE_GATE_WAIVER = ('Team decision 2026-12-03: the 5% smoke-failure check is a pipeline sanity check, not part of the '
                     'analysis. The smoke failures were audited and are model behaviour, not pipeline faults (the agent '
                     'answered without citing a retrieved support example). The study compares the same agent with and '
                     'without Jev in the loop and makes no claim about either model\'s absolute accuracy; failures count '
                     'as incorrect in every policy, exactly as failure_policy states.')


def freeze(waive_smoke_gate=False):
    """Lock code and data before any test call; requires a complete (and normally clean) smoke run."""
    smoke = read(CACHE/'smoke.json')
    smoke_failures = {}
    for condition in ('jev', 'agent'):
        rs = results('smoke', condition)
        if set(rs) != {r['id'] for r in smoke}:
            raise RuntimeError(f'Complete smoke collection required for {condition}')
        smoke_failures[condition] = sum(r['status'] != 'complete' for r in rs.values())
        if smoke_failures[condition] / len(rs) > .05 and not waive_smoke_gate:
            raise RuntimeError(f'More than 5% smoke failures for {condition}; audit them, then freeze with '
                               '--waive-smoke-gate if they are model behaviour rather than pipeline faults')
    frozen = dict(signature=protocol_signature(), source_sha256=source_hashes(),
                  harness_binary_sha256=digest((ROOT/'.runtime/opencode').read_bytes()),
                  data=read(CACHE/'data_receipt.json'), models=read(RUNS/'model_snapshot.json')['models'],
                  threshold=P['threshold'], at=dt.datetime.now(dt.timezone.utc).isoformat(),
                  reused_jev_signature=signature_for(json.loads((ROOT/P['reuse_jev']['from_protocol']).read_text()))
                  if P.get('reuse_jev') else None,
                  smoke_failures=smoke_failures, smoke_gate=SMOKE_GATE_WAIVER if waive_smoke_gate else 'applied (<= 5% failures)')
    path = RUNS/'frozen_protocol.json'
    if path.exists():
        old = read(path)
        if (old['signature'], old['source_sha256']) != (frozen['signature'], frozen['source_sha256']):
            raise RuntimeError('A different implementation is already frozen; do not overwrite')
        print('Existing frozen protocol retained')
        return
    dump(path, frozen)
    dump(ROOT/f'clinc_frozen{SUFFIX}.json', frozen)
    print(json.dumps({k: frozen[k] for k in ('signature', 'threshold', 'at')}, indent=2))


# ------------------------------------------------------------------ analysis

def mcnemar_exact(b, c):
    """Two-sided exact McNemar p-value from discordant counts b and c."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def normal_two_sided(z):
    return math.erfc(abs(z) / math.sqrt(2))


def paired_t(diffs):
    """Paired t statistic; p from the normal approximation (df in the thousands)."""
    n = len(diffs)
    mean = sum(diffs) / n
    sd = math.sqrt(sum((d - mean) ** 2 for d in diffs) / (n - 1)) if n > 1 else 0.0
    t = mean / (sd / math.sqrt(n)) if sd > 0 else 0.0
    return dict(mean=mean, sd=sd, t=t, df=n - 1, p_normal_approx=normal_two_sided(t) if sd > 0 else 1.0)


def bootstrap_ci(values, seed, reps=2000):
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(reps))
    return [means[int(.025 * reps)], means[int(.975 * reps) - 1]]


def combine(rows, jev, agent, threshold):
    """Per-utterance outcomes for agent alone, Jev alone and Jev-in-the-loop (paired replay)."""
    out = []
    for r in rows:
        j, a = jev.get(r['id'], {}), agent.get(r['id'], {})
        j_ok = j.get('status') == 'complete' and j.get('prediction') is not None
        a_pred = a.get('prediction') if a.get('status') == 'complete' else None
        use_jev = j_ok and j.get('score', -1) >= threshold
        hybrid = j['prediction'] if use_jev else a_pred
        out.append(dict(id=r['id'], gold=r['label'], oos=r['label'] == 'oos', score=j.get('score'),
                        jev=j.get('prediction') if j_ok else None, agent=a_pred, with_jev=hybrid, used_jev=use_jev,
                        agent_cost=a.get('cost_usd', 0.0), jev_cost=j.get('cost_usd', 0.0),
                        with_jev_cost=j.get('cost_usd', 0.0) + (0.0 if use_jev else a.get('cost_usd', 0.0)),
                        agent_s=a.get('elapsed_s'), with_jev_s=(j.get('elapsed_s') or 0) + (0 if use_jev else (a.get('elapsed_s') or 0))))
    return out


def summarize(outcomes, policy):
    n = len(outcomes)
    correct = [o[policy] == o['gold'] for o in outcomes]
    ins = [c for c, o in zip(correct, outcomes) if not o['oos']]
    oos = [c for c, o in zip(correct, outcomes) if o['oos']]
    cost_key = {'agent': 'agent_cost', 'jev': 'jev_cost', 'with_jev': 'with_jev_cost'}[policy]
    costs = [o[cost_key] for o in outcomes]
    return dict(n=n, accuracy=sum(correct) / n, in_scope_accuracy=sum(ins) / len(ins) if ins else None,
                oos_accuracy=sum(oos) / len(oos) if oos else None, missing=sum(o[policy] is None for o in outcomes),
                mean_cost_usd=sum(costs) / n, total_cost_usd=sum(costs))


def percentile(values, q):
    values = sorted(v for v in values if v is not None)
    return values[min(len(values) - 1, int(q * len(values)))] if values else None


def analyze(split):
    rows = read(CACHE/(split+'.json'))
    jev, agent = results(split, 'jev'), results(split, 'agent')
    missing = {c: len({r['id'] for r in rows} - set(rs)) for c, rs in (('jev', jev), ('agent', agent))}
    outcomes = combine(rows, jev, agent, P['threshold'])
    policies = {p: summarize(outcomes, p) for p in ('agent', 'with_jev', 'jev')}
    b = sum(o['with_jev'] == o['gold'] and o['agent'] != o['gold'] for o in outcomes)
    c = sum(o['with_jev'] != o['gold'] and o['agent'] == o['gold'] for o in outcomes)
    used = [o for o in outcomes if o['used_jev']]
    cost_diff = [o['with_jev_cost'] - o['agent_cost'] for o in outcomes]
    evidence = dict(protocol=P['name'], split=split, signature=protocol_signature(), threshold=P['threshold'],
        n=len(rows), not_yet_collected=missing,
        failures={cond: sum(r.get('status') != 'complete' for r in rs.values()) for cond, rs in (('jev', jev), ('agent', agent))},
        policies=policies,
        jev_coverage=dict(answered_by_jev=len(used), share=len(used) / len(rows),
                          accuracy_when_used=sum(o['jev'] == o['gold'] for o in used) / len(used) if used else None,
                          oos_answered_by_jev=sum(o['oos'] for o in used)),
        accuracy_test=dict(test='exact two-sided McNemar', with_jev_right_agent_wrong=b, with_jev_wrong_agent_right=c,
                           accuracy_difference=policies['with_jev']['accuracy'] - policies['agent']['accuracy'],
                           p_value=mcnemar_exact(b, c)),
        cost_test=dict(test='paired t on per-utterance cost difference (with_jev - agent)', **paired_t(cost_diff),
                       bootstrap_95=bootstrap_ci(cost_diff, P['seed']),
                       relative_change=policies['with_jev']['mean_cost_usd'] / policies['agent']['mean_cost_usd'] - 1
                       if policies['agent']['mean_cost_usd'] else None),
        latency=dict(agent_p50_s=percentile([o['agent_s'] for o in outcomes], .5), agent_p95_s=percentile([o['agent_s'] for o in outcomes], .95),
                     with_jev_p50_s=percentile([o['with_jev_s'] for o in outcomes], .5), with_jev_p95_s=percentile([o['with_jev_s'] for o in outcomes], .95)),
        spend=Ledger(RUNS/'ledger.sqlite3').status())
    if P.get('reuse_jev'):
        evidence['reused_jev_from'] = P['reuse_jev']['from_protocol']
    if P.get('compare_with_agent'):
        evidence['vs_reference'] = compare_with_reference(rows, outcomes, split)
    dump(ROOT/f'clinc_evidence{SUFFIX}_{split}.json', evidence)
    a, h, j = policies['agent'], policies['with_jev'], policies['jev']
    print(f"{split}: n={len(rows)}  not collected={missing}  failures={evidence['failures']}")
    for name, s in (('agent (' + P['strong_model'].split('/')[-1] + ')', a), ('with Jev', h), ('Jev alone', j)):
        print(f"  {name:20} accuracy {s['accuracy']:.3f}  in-scope {s['in_scope_accuracy'] if s['in_scope_accuracy'] is None else round(s['in_scope_accuracy'], 3)}  "
              f"oos {s['oos_accuracy'] if s['oos_accuracy'] is None else round(s['oos_accuracy'], 3)}  mean cost ${s['mean_cost_usd']:.5f}")
    print(f"  Jev answered {len(used)}/{len(rows)} ({100 * len(used) / len(rows):.0f}%); McNemar b={b} c={c} p={evidence['accuracy_test']['p_value']:.4f}; "
          f"cost change {100 * (evidence['cost_test']['relative_change'] or 0):+.1f}% (p≈{evidence['cost_test']['p_normal_approx']:.2g})")
    if evidence.get('vs_reference'):
        ref = evidence['vs_reference']
        print(f"  vs {ref['label']}: accuracy {ref['reference']['accuracy']:.3f}, mean cost ${ref['reference']['mean_cost_usd']:.5f}")
        for policy in ('agent', 'with_jev'):
            t = ref[policy]
            print(f"    {policy:9} accuracy {t['accuracy_difference']:+.4f}  McNemar b={t['policy_right_reference_wrong']} "
                  f"c={t['policy_wrong_reference_right']} p={t['p_value']:.4f}  cost {100 * t['relative_cost_change']:+.1f}% (p≈{t['cost_p_normal_approx']:.2g})")
    print(f"  spend so far ${evidence['spend']['accounted_usd']:.4f}; wrote clinc_evidence{SUFFIX}_{split}.json")


def compare_with_reference(rows, outcomes, split):
    """Paired comparison of this protocol's policies with another protocol's agent on the same utterances."""
    cw = P['compare_with_agent']
    other = json.loads((ROOT/cw['protocol']).read_text())
    _, ref = foreign_results(cw['protocol'], other.get('runs_dir', 'runs/clinc150'), split, 'agent')
    reference = {o['id']: o for o in combine(rows, {}, ref, P['threshold'])}
    cost_key = {'agent': 'agent_cost', 'with_jev': 'with_jev_cost'}
    out = dict(label=cw['label'], protocol=cw['protocol'], reference_signature=signature_for(other)[:16],
               reference_missing=len({r['id'] for r in rows} - set(ref)),
               reference=summarize(list(reference.values()), 'agent'))
    for policy in ('agent', 'with_jev'):
        b = sum(o[policy] == o['gold'] and reference[o['id']]['agent'] != o['gold'] for o in outcomes)
        c = sum(o[policy] != o['gold'] and reference[o['id']]['agent'] == o['gold'] for o in outcomes)
        diffs = [o[cost_key[policy]] - reference[o['id']]['agent_cost'] for o in outcomes]
        t = paired_t(diffs)
        ref_mean = out['reference']['mean_cost_usd']
        out[policy] = dict(policy_right_reference_wrong=b, policy_wrong_reference_right=c,
                           accuracy_difference=(sum(o[policy] == o['gold'] for o in outcomes) -
                                                sum(reference[o['id']]['agent'] == o['gold'] for o in outcomes)) / len(outcomes),
                           p_value=mcnemar_exact(b, c), cost_difference_mean=t['mean'], cost_t=t['t'],
                           cost_p_normal_approx=t['p_normal_approx'], cost_bootstrap_95=bootstrap_ci(diffs, P['seed']),
                           relative_cost_change=(sum(o[cost_key[policy]] for o in outcomes) / len(outcomes)) / ref_mean - 1 if ref_mean else None)
    return out


def show_status(width=28):
    """Safe to run from a second terminal while collect is running (reads files only, no calls)."""
    spend = Ledger(RUNS/'ledger.sqlite3').status()
    print(f"{P['name']}  ({RUNS.relative_to(ROOT)})")
    print(f"spent ${spend['accounted_usd']:.4f} of ${P['total_budget_usd']}  "
          + '  '.join(f"{k} ${v:.4f}/${P['phase_budget_usd'][k]}" for k, v in spend['phases'].items())
          + (f"  (${spend['reserved_usd']:.4f} reserved/unresolved)" if spend['reserved_usd'] else ''))
    for split in ('smoke', 'test'):
        total = len(read(CACHE/(split+'.json')))
        for condition in ('jev', 'agent'):
            rs = results(split, condition)
            done, failed = len(rs), sum(r['status'] != 'complete' for r in rs.values())
            filled = int(width * done / total)
            note = '  (reused from ' + P['reuse_jev']['from_protocol'] + ')' if condition == 'jev' and P.get('reuse_jev') else ''
            print(f"  {split:5} {condition:5} [{'█' * filled}{'░' * (width - filled)}] {done}/{total} "
                  f"({100 * done / total:.1f}%)  {total - done} left  failures {failed}{note}")
    started = [p.stat().st_mtime for p in (RUNS/protocol_signature()[:16]/'test').glob('*/agent/result.json')] \
        if (RUNS/protocol_signature()[:16]/'test').exists() else []
    if len(started) >= 20:
        total = len(read(CACHE/'test.json'))
        recent = sorted(started)[-200:]
        rate = (len(recent) - 1) / max(recent[-1] - recent[0], 1e-9)
        if len(started) < total:
            print(f"  test agent rate ~{rate * 60:.0f}/min over the last {len(recent)} results; "
                  f"ETA ~{clock((total - len(started)) / rate)} if still running")


def key_from_environment():
    key = os.environ.get('OPENROUTER_API_KEY')
    if key:
        return key
    path = ROOT/'.env'
    if path.exists():
        for line in path.read_text().splitlines():
            if line.startswith('OPENROUTER_API_KEY='):
                return line.split('=',1)[1].strip().strip('\"\'')
    raise RuntimeError('Set OPENROUTER_API_KEY or project .env; never commit the key')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('action', choices=['prepare', 'snapshot', 'collect', 'freeze', 'analyze', 'status', 'pack'])
    parser.add_argument('--split', choices=['smoke', 'test'], default='smoke')
    parser.add_argument('--conditions', nargs='+', choices=['jev', 'agent'], default=None,
                        help='default: jev and agent, or only agent when the protocol reuses Jev decisions')
    parser.add_argument('--limit', type=int, default=0, help='0 means the complete split')
    parser.add_argument('--offset', type=int, default=0)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--waive-smoke-gate', action='store_true',
                        help='freeze only: skip the 5%% smoke-failure check after auditing the failures; the reason is recorded')
    args = parser.parse_args()
    if args.conditions is None:
        args.conditions = ['agent'] if P.get('reuse_jev') else ['jev', 'agent']
    if args.action == 'prepare':
        prepare()
    elif args.action == 'snapshot':
        RUNS.mkdir(parents=True, exist_ok=True)
        snapshot(key_from_environment())
    elif args.action == 'freeze':
        freeze(args.waive_smoke_gate)
    elif args.action == 'analyze':
        analyze(args.split)
    elif args.action == 'status':
        show_status()
    elif args.action == 'pack':
        # One solid xz stream: the 151-label catalog repeated in every agent prompt compresses
        # away (zip compresses files separately and would exceed GitHub's 100 MB file limit).
        archive = ROOT/f'clinc_runs{SUFFIX}.tar.xz'
        paths = [p for p in sorted(RUNS.rglob('*'))
                 if p.is_file() and not p.name.endswith(('.sqlite3', '-wal', '-shm', '.lock'))]
        print(f'packing {len(paths)} files ...', flush=True)
        with tarfile.open(archive, 'w:xz', preset=6) as tar:
            for path in paths:
                tar.add(path, path.relative_to(ROOT).as_posix())
            for name in ('data_receipt.json', 'catalog.json'):
                tar.add(CACHE/name, 'clinc_data/'+name)
        size = archive.stat().st_size
        dump(ROOT/f'clinc_archive{SUFFIX}.json', dict(file=archive.name, sha256=digest(archive.read_bytes()), bytes=size, files=len(paths) + 2))
        print(f'{archive} ({size / 1e6:.1f} MB)' + ('  WARNING: over GitHub\'s 100 MB file limit' if size > 100e6 else ''))
    else:
        if not 1 <= args.workers <= 24:
            raise ValueError('workers must be 1..24')
        RUNS.mkdir(parents=True, exist_ok=True)
        with (RUNS/'collector.lock').open('w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            collector = Collector(key_from_environment(), args.workers)
            try:
                collector.collect(args.split, args.conditions, args.limit, args.workers, args.offset)
            finally:
                collector.close()


if __name__ == '__main__':
    main()
