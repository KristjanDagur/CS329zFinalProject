"""Reproduce the evidence-matched study offline; no API calls or gate fitting."""
import argparse, collections, json, math, platform, time
import numpy as np
import scipy, sklearn
from scipy import stats
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.svm import LinearSVC
import intent_probe as i
import intent_analysis as a
import intent_significance as s
import retrieval_probe as r

NAMES={'jev_static':'Jev, static catalog','sol_static':'Sol, static catalog',
       'jev_retrieved':'Jev + fixed retrieval','sol_retrieved':'Sol + fixed retrieval',
       'agent':'Native retrieval agent','tfidf_svm':'TF-IDF + linear SVM'}


def classical():
    """Support-only fit; fixed settings, no tuning. Preserve measured training timing."""
    dest=r.RUNS/'classical.json'
    params=r.P['classical_baseline']
    support=i.read(i.CACHE/'support.json')
    frozen=i.read(i.ROOT/'retrieval_frozen.json')
    source_hash=i.digest(dict(params=params,support=support,test_ids=frozen['test_ids'],
                             sklearn=sklearn.__version__,fit_definition='tfidf-word-char-linear-svc-v1'))
    if dest.exists():
        saved=i.read(dest)
        if saved['fit_input_hash']!=source_hash:
            raise RuntimeError('Saved classical baseline inputs changed')
        return saved
    rows={x['id']:x for x in i.read(i.CACHE/'test.json')}
    features=FeatureUnion([
        ('word',TfidfVectorizer(ngram_range=tuple(params['word_ngram_range']),min_df=params['min_df'],max_features=params['max_features_per_view'],sublinear_tf=True)),
        ('char',TfidfVectorizer(analyzer='char_wb',ngram_range=tuple(params['char_ngram_range']),min_df=params['min_df'],max_features=params['max_features_per_view'],sublinear_tf=True))])
    model=Pipeline([('features',features),('classifier',LinearSVC(C=params['C'],max_iter=params['max_iter'],random_state=r.P['seed']))])
    started=time.monotonic()
    model.fit([x['text'] for x in support],[x['label'] for x in support])
    train_s=time.monotonic()-started
    started=time.monotonic()
    pred=model.predict([rows[k]['text'] for k in frozen['test_ids']])
    predict_s=time.monotonic()-started
    saved=dict(fit_input_hash=source_hash,params=params,sklearn=sklearn.__version__,
               training_rows=len(support),training_wall_s=train_s,prediction_batch_wall_s=predict_s,
               prediction=dict(zip(frozen['test_ids'],pred.tolist())),api_usd=0,
               note='All support labels used for supervised training. API cost zero; local compute is reported in seconds, not priced as free deployment.')
    i.dump(dest,saved)
    return saved


def aligned():
    frozen=i.read(i.ROOT/'retrieval_frozen.json')
    signature=r.signature()
    if frozen['signature']!=signature:
        raise RuntimeError('Collection signature mismatch')
    rows={x['id']:x for x in i.read(i.CACHE/'test.json')}
    ids=frozen['test_ids']
    records={c:r.results('test',c) for c in r.CONDITIONS}
    for c,rs in records.items():
        if set(rs)!=set(ids):
            raise RuntimeError('Missing/extra frozen results: '+c)
        for k in ids:
            if rs[k]['signature']!=frozen['signature'] or rs[k]['input_hash']!=i.digest(rows[k]['text']):
                raise RuntimeError('Input signature mismatch')
    support={x['id']:x for x in i.read(i.CACHE/'support.json')}
    evidence_labels={}
    for k in ids:
        for c in ('jev_retrieved','sol_retrieved'):
            directory=r.RUNS/signature[:16]/'test'/k/c
            ev=i.read(directory/'fixed_evidence.json')
            if len(ev)>r.P['retrieval_k'] or i.digest(ev)!=records[c][k]['evidence_hash']:
                raise RuntimeError('Retrieval evidence provenance failed')
            for example in ev:
                row=support[example['support_id']]
                if (example['text'],example['intent'])!=(row['text'],row['label']):
                    raise RuntimeError('Retrieved text or label is not from the support corpus')
            expected={'user_utterance':rows[k]['text'],'retrieved_examples':ev}
            for path in directory.glob('request-*.json'):
                request=i.read(path)
                state=request['state'] if c=='jev_retrieved' else json.loads(request['messages'][1]['content'])
                if state!=expected:
                    raise RuntimeError('Archived request does not match the recorded evidence')
            evidence_labels[k]={x['intent'] for x in ev}
        if records['jev_retrieved'][k]['evidence_hash']!=records['sol_retrieved'][k]['evidence_hash']:
            raise RuntimeError('Different evidence supplied to the two models')
    return frozen,ids,rows,records,evidence_labels


def safe_cluster(delta,labels,**kwargs):
    try:
        return s.cluster_mean_test(delta,labels,**kwargs)
    except ValueError as error:
        if str(error)!='Cluster SE is zero':
            raise
        mean=float(np.mean(delta))
        return dict(mean=mean,ci95=[mean,mean],pvalue=None,one_sided_95_lower=mean,
                    note='Zero estimated between-intent variance. Cluster t-test unavailable.')


def build():
    frozen,ids,rows,records,evidence_labels=aligned()
    gold=[rows[k]['label'] for k in ids]
    labels=np.asarray(gold)
    correct={c:np.array([int(rs[k]['status']=='complete' and rs[k]['prediction']==rows[k]['label']) for k in ids]) for c,rs in records.items()}
    costs={c:np.array([rs[k]['cost_usd'] for k in ids]) for c,rs in records.items()}
    metrics={}
    for c,rs in records.items():
        metrics[c]=a.metrics(gold,[rs[k]['prediction'] if rs[k]['status']=='complete' else None for k in ids],
                             costs[c].tolist(),[rs[k]['elapsed_s'] for k in ids],sorted(set(gold)),[rs[k]['calls'] for k in ids])
        metrics[c]['failed']=sum(rs[k]['status']!='complete' for k in ids)
    cb=classical()
    metrics['tfidf_svm']=a.metrics(gold,[cb['prediction'][k] for k in ids],[0]*len(ids),[],sorted(set(gold)))
    comparisons={}
    pairs=r.P['analysis']['primary_accuracy_comparisons']
    # The final pair is a secondary cost/quality contrast, outside the four-test primary family.
    for left,right in pairs+[['jev_retrieved','agent']]:
        name=left+'__'+right
        delta=correct[left]-correct[right]
        comparisons[name]=dict(left=left,right=right,primary=[left,right] in pairs,
            accuracy_difference=float(np.mean(delta)),cost_reduction=float(1-costs[left].mean()/costs[right].mean()),
            exact_mcnemar=s.mcnemar(correct[left],correct[right],left,right),
            bootstrap=s.bootstrap(correct[left],correct[right],costs[left],costs[right],labels,
                                  r.P['analysis']['bootstrap_replicates'],r.P['analysis']['bootstrap_seed']),
            cluster_accuracy=safe_cluster(delta,labels))
        if right=='agent':
            margin=r.P['analysis']['accuracy_tolerance']
            comparisons[name]['secondary_noninferiority_2pp']=safe_cluster(delta,labels,null=-margin,alternative='greater')
    adjusted=s.holm({k:v['exact_mcnemar'].get('pvalue_upper_bound',v['exact_mcnemar']['pvalue'])
                     for k,v in comparisons.items() if v['primary']})
    for k,p in adjusted.items():
        comparisons[k]['holm_p']=p
    interaction=(correct['jev_retrieved']-correct['jev_static'])-(correct['sol_retrieved']-correct['sol_static'])
    overlap={i.normalize(x['text']) for x in i.read(i.CACHE/'support.json')}
    clean=np.array([i.normalize(rows[k]['text']) not in overlap for k in ids])
    per_intent={label:{c:float(np.mean(v[labels==label])) for c,v in correct.items()} for label in sorted(set(gold))}
    errors=[]
    for j,k in enumerate(ids):
        if not correct['jev_retrieved'][j] or not correct['sol_retrieved'][j]:
            errors.append(dict(id=k,text=rows[k]['text'],gold=gold[j],
                               predictions={c:rs[k]['prediction'] for c,rs in records.items()},
                               support_overlap=not bool(clean[j])))
    confusions={}
    for condition in ('jev_retrieved','sol_retrieved','agent'):
        rs=records[condition]
        mistakes=collections.Counter((rows[k]['label'],rs[k]['prediction']) for k in ids
                                     if rs[k]['status']=='complete'
                                     and rs[k]['prediction']!=rows[k]['label'])
        confusions[condition]=[dict(gold=g,predicted=p,count=n) for (g,p),n in mistakes.most_common(5)]
    has_gold=np.array([rows[k]['label'] in evidence_labels[k] for k in ids])
    retrieval_diagnostic={}
    for label,mask in [('gold_present',has_gold),('gold_absent',~has_gold)]:
        retrieval_diagnostic[label]=dict(n=int(mask.sum()),
            accuracy={c:float(v[mask].mean()) for c,v in correct.items()} if mask.any() else {})
    startup_timeouts=[k for k in ids if records['agent'][k]['status']!='complete'
                      and records['agent'][k]['calls']==0
                      and records['agent'][k].get('error',{}).get('type')=='TimeoutError']
    timeout_ids=set(startup_timeouts)
    startup_clean=np.array([k not in timeout_ids for k in ids])
    startup_sensitivity=dict(excluded_ids=startup_timeouts,n=int(startup_clean.sum()),
        accuracy={c:float(v[startup_clean].mean()) for c,v in correct.items()})
    if startup_timeouts:
        sol=correct['sol_retrieved'][startup_clean]
        agent=correct['agent'][startup_clean]
        startup_sensitivity['sol_vs_agent']=dict(
            exact_mcnemar=s.mcnemar(sol,agent,'sol_retrieved','agent'),
            cluster_accuracy=safe_cluster(sol-agent,labels[startup_clean]))
    failures={c:dict(collections.Counter(rs[k].get('error',{}).get('type','unknown') for k in ids
                                         if rs[k]['status']!='complete')) for c,rs in records.items()}
    providers=collections.defaultdict(set)
    token_summary={c:dict(prompt=0,completion=0,cached=0,uncached_token_price_usd=0.0) for c in r.CONDITIONS}
    ledger=i.read(r.RUNS/'ledger_export.json')
    amounts=collections.defaultdict(float)
    for rec in ledger:
        amounts[rec['job']]+=rec['amount']
        if '/test/' not in rec['job'] or rec['state']!='complete':
            continue
        c=rec['job'].split('/')[-1]
        receipt=rec['receipt']; usage=receipt.get('usage',{})
        providers[rec['model']].add(str(receipt.get('provider')))
        pricing=frozen['models'][rec['model']]['pricing']
        t=token_summary[c]
        prompt_tokens=usage.get('prompt_tokens',usage.get('input_tokens',0))
        completion_tokens=usage.get('completion_tokens',usage.get('output_tokens',0))
        t['prompt']+=prompt_tokens
        t['completion']+=completion_tokens
        t['cached']+=(usage.get('prompt_tokens_details') or {}).get('cached_tokens',0)
        t['uncached_token_price_usd']+=prompt_tokens*float(pricing['prompt'])+completion_tokens*float(pricing['completion'])
    for c,rs in records.items():
        for k in ids:
            job=f"{frozen['signature'][:16]}/test/{k}/{c}"
            if not math.isclose(rs[k]['cost_usd'],amounts[job],abs_tol=1e-12):
                raise RuntimeError('Test result cost disagrees with the metering ledger')
    live={c:r.results('live',c) for c in r.CONDITIONS}
    timing={}
    if all(set(v)==set(frozen['live_ids']) for v in live.values()):
        lid=frozen['live_ids']; rng=np.random.default_rng(r.P['seed']+1)
        draws=rng.integers(0,len(lid),size=(10000,len(lid)))
        for c,rs in live.items():
            lat=np.array([rs[k]['elapsed_s'] for k in lid])
            base=np.array([live['agent'][k]['elapsed_s'] for k in lid])
            timing[c]=dict(n=len(lid),mean_s=float(np.mean(lat)),p50_s=float(np.median(lat)),p95_s=float(np.quantile(lat,.95)),
                           mean_difference_vs_agent_s=float(np.mean(lat-base)),
                           paired_mean_difference_ci95=[float(v) for v in np.quantile(np.mean((lat-base)[draws],axis=1),[.025,.975])],
                           failures=sum(x['status']!='complete' for x in rs.values()))
    old={c:i.results('test',p) for c,p in [('jev_static','jev'),('sol_static','direct'),('agent','agent')]}
    replication={c:dict(old_accuracy=float(np.mean([rs[k]['prediction']==rows[k]['label'] for k in ids])),
                        changed_predictions=sum(rs[k]['prediction']!=records[c][k]['prediction'] for k in ids)) for c,rs in old.items()}
    data=dict(signature=frozen['signature'],analysis_source_sha256=i.digest((i.ROOT/'retrieval_analysis.py').read_bytes()),
              versions=dict(python=platform.python_version(),numpy=np.__version__,scipy=scipy.__version__,sklearn=sklearn.__version__),
              n=len(ids),metrics=metrics,comparisons=comparisons,secondary_evidence_interaction=safe_cluster(interaction,labels),
              nonoverlap=dict(n=int(clean.sum()),accuracy={c:float(v[clean].mean()) for c,v in correct.items()}),
              per_intent=per_intent,errors=errors,top_confusions=confusions,classical=cb,token_accounting=token_summary,
              failure_types=failures,startup_sensitivity=startup_sensitivity,retrieval_diagnostic=retrieval_diagnostic,
              observed_providers={k:sorted(v) for k,v in providers.items()},serial_live_latency=timing,
              replication_vs_original=replication,
              limitations=r.P['analysis']['test_status'])
    # Store a compact ledger summary, not duplicate all raw receipts in the result artifact.
    data['spend']=dict(accounted_usd=sum(x['amount'] for x in ledger),
                       billed_usd=sum(x['amount'] for x in ledger if x['state']=='complete'),
                       unresolved_usd=sum(x['amount'] for x in ledger if x['state'] in ('unresolved','reserved')),
                       phases={p:sum(x['amount'] for x in ledger if x['phase']==p) for p in ('development','test','live')})
    i.dump(i.ROOT/'retrieval_evidence.json',data)
    report(data)
    paper_paragraph(data)
    print(json.dumps(dict(n=data['n'],metrics={c:dict(accuracy=v['accuracy'],mean_usd=v['mean_usd'],failed=v.get('failed')) for c,v in metrics.items()},spend=data['spend']),indent=2))
    return data


def report(d):
    lines=['# Does fixed retrieval replace the retrieval agent?','',
           'Exploratory follow-up on the previously examined BANKING77 test set. Protocol and new collection were frozen before new outcomes. Original results and failed risk certification remain unchanged.','',
           f"All {d['n']:,} frozen examples are included in each condition. Static and retrieved Jev/Sol arms were collected contemporaneously with the native agent. Fixed retrieval supplies the same eight support-only BM25 examples to both models; it never uses gold test labels or agent-generated queries.",'',
           '## Accuracy and actual API cost','',
           '| Condition | Correct | Accuracy | Mean API USD/query | Failures |',
           '|---|---:|---:|---:|---:|']
    for c,m in d['metrics'].items():
        lines.append(f"| {NAMES[c]} | {m['correct']}/{m['n']} | {100*m['accuracy']:.2f}% | {m['mean_usd']:.7f} | {m.get('failed',0)} |")
    lines+=['','The supervised TF-IDF baseline uses all 7,039 support labels for fitting. The prompted static arms receive one exemplar per intent. The local SVM took %.2f seconds to fit and %.3f seconds to predict the test batch, with zero API spend.'%(d['classical']['training_wall_s'],d['classical']['prediction_batch_wall_s']),
            '', '## Prespecified paired comparisons','',
            'The four primary exact McNemar tests receive Holm correction. Bootstrap intervals use 10,000 paired within-intent draws; whole-intent sensitivity appears alongside them. The already observed benchmark makes these follow-up findings exploratory.']
    for v in d['comparisons'].values():
        ci=v['bootstrap']['within_intent']['accuracy_difference']['ci95']
        cc=v['bootstrap']['intent_cluster']['accuracy_difference']['ci95']
        lines+=['',f"- **{NAMES[v['left']]} minus {NAMES[v['right']]}:** {100*v['accuracy_difference']:+.3f} percentage points; paired 95% CI [{100*ci[0]:.3f}, {100*ci[1]:.3f}], intent-cluster bootstrap [{100*cc[0]:.3f}, {100*cc[1]:.3f}]. Exact McNemar p={v['exact_mcnemar']['p_text']}"+(f"; Holm p={v['holm_p']:.6g}." if 'holm_p' in v else ' (secondary).')]
        cost_ci=v['bootstrap']['within_intent']['cost_reduction']['ci95']
        lines[-1]+=f" Relative API cost reduction {100*v['cost_reduction']:+.2f}% (95% CI {100*cost_ci[0]:.2f} to {100*cost_ci[1]:.2f}%). Negative values indicate higher cost."
        if v['right']=='agent':
            ni=v['secondary_noninferiority_2pp']
            lines[-1]+=f" Cluster one-sided 95% accuracy lower bound {100*ni['one_sided_95_lower']:.3f} points against the -2-point tolerance."
    interaction=d['secondary_evidence_interaction']
    lines+=['','## What the comparison identifies','',
            f"The secondary difference in retrieval gains (Jev gain minus Sol gain) is {100*interaction['mean']:+.3f} percentage points. This distinguishes the effect of supplying evidence within each model from a comparison of model families. The native agent can choose its queries and perform multiple calls, so its contrast with fixed retrieval measures that entire package, not reasoning alone.",
            '',f"Excluding normalized support/test overlap leaves {d['nonoverlap']['n']} examples. Accuracies are "+', '.join(f'{NAMES[c]} {100*v:.2f}%' for c,v in d['nonoverlap']['accuracy'].items())+'.']
    failure=d['startup_sensitivity']
    if failure['excluded_ids']:
        paired=failure['sol_vs_agent']
        ci=paired['cluster_accuracy']['ci95']
        lines+=['',f"The primary result includes {len(failure['excluded_ids'])} native session timeouts before any model request. On the remaining {failure['n']:,} paired examples, the native agent scored {100*failure['accuracy']['agent']:.2f}% and one-call Sol with retrieval scored {100*failure['accuracy']['sol_retrieved']:.2f}%. The intent-cluster 95% interval for the difference was [{100*ci[0]:.2f}, {100*ci[1]:.2f}] points (exact McNemar p={paired['exact_mcnemar']['p_text']}). This sensitivity check was added after observing startup delays."]
    for key,group in d['retrieval_diagnostic'].items():
        if group['n']:
            description='included' if key=='gold_present' else 'did not include'
            values=group['accuracy']
            lines+=['',f"Fixed retrieval {description} an example with the correct intent on {group['n']:,} queries. In this group Jev with retrieval scored {100*values['jev_retrieved']:.2f}%, one-call Sol with retrieval {100*values['sol_retrieved']:.2f}%, and the agent {100*values['agent']:.2f}%. These descriptive groups can differ in difficulty."]
    lines+=['','Common confusions (gold label → predicted label):','']
    for condition, pairs in d['top_confusions'].items():
        summary=', '.join(f"`{pair['gold']}` → `{pair['predicted']}` ({pair['count']})" for pair in pairs[:3])
        if summary:
            lines.append(f'- {NAMES[condition]}: {summary}.')
    lines+=['','## Serial timing and price sensitivity','']
    if d['serial_live_latency']:
        for c,t in d['serial_live_latency'].items():
            lines.append(f"- {NAMES[c]}: median {t['p50_s']:.3f}s, p95 {t['p95_s']:.3f}s, mean {t['mean_s']:.3f}s; n={t['n']} fresh serial development runs.")
    else:
        lines.append('Serial timing panel pending; parallel collection times are not deployment latency estimates.')
    lines+=['','Native runtime was warmed without model calls. Serial measurements include per-query fixed retrieval and model calls but exclude server startup and index construction. The 30-example panel gives limited tail precision and is not a production load test.','']
    for c,t in d['token_accounting'].items():
        fraction=t['cached']/t['prompt'] if t['prompt'] else 0
        lines.append(f"- {NAMES[c]}: {100*fraction:.1f}% cached prompt tokens; uncached token-price sensitivity ${t['uncached_token_price_usd']/d['n']:.7f}/query.")
    lines+=['','Uncached estimates reprice recorded prompt/completion tokens at frozen list prices; they are not new cold-cache measurements or estimates of local CPU cost.',
            '', '## Limitations and reproducibility','',
            'One public closed-set dataset, one sampled rollout per test arm, and one model pair. Prior test outcomes informed the motivation for this follow-up. No new threshold, trained router or certification is fitted. The original risk-certification failure cannot be repaired by these results. Provider prices/caching and model randomness limit deployment extrapolation. Raw errors, per-intent scores, changes versus the original rollout, full uncertainty and receipts are preserved.',
            '',f"Research spend: ${d['spend']['billed_usd']:.6f} confirmed, ${d['spend']['unresolved_usd']:.6f} unresolved/reserved. No Tinker spending.",
            '', 'Install `requirements-retrieval.txt`, prepare the pinned original data, and unpack both `intent_runs.tar.xz` and `retrieval_runs.tar.xz`. Run `python3 retrieval_analysis.py` to reproduce the report. Add `--figures` to export figures with matplotlib 3.11.2. The original archive supplies the matched historical comparison. Reproduction requires zero paid calls.',
            '', 'AI-use disclosure. Rami directed the extension. Codex assisted with design, implementation, collection, analysis, and drafting. Team review is required before paper submission.','']
    (i.ROOT/'report/retrieval_results.md').write_text('\n'.join(lines))


def paper_paragraph(data):
    metrics=data['metrics']
    comparisons=data['comparisons']
    sol=comparisons['sol_retrieved__agent']
    ci=sol['bootstrap']['within_intent']['accuracy_difference']['ci95']
    startup=data['startup_sensitivity']
    lines=[r'\paragraph{Fixed retrieval on BANKING77.}',
           f"On {data['n']:,} frozen test utterances (20 per intent), we gave Jev and one-call Sol the same eight BM25 examples from the support split.",
           f"Adding these examples changed Jev accuracy from {100*metrics['jev_static']['accuracy']:.2f}\\% to {100*metrics['jev_retrieved']['accuracy']:.2f}\\% and Sol accuracy from {100*metrics['sol_static']['accuracy']:.2f}\\% to {100*metrics['sol_retrieved']['accuracy']:.2f}\\%.",
           f"The adaptive Sol agent scored {100*metrics['agent']['accuracy']:.2f}\\%. One-call Sol with retrieval differed by {100*sol['accuracy_difference']:+.2f} points (paired 95\\% CI [{100*ci[0]:.2f}, {100*ci[1]:.2f}]) and cost {100*sol['cost_reduction']:.1f}\\% less per query.",
           f"A TF-IDF linear SVM trained on all 7,039 support examples scored {100*metrics['tfidf_svm']['accuracy']:.2f}\\% with local inference."]
    if startup['excluded_ids']:
        lines.append(f"The primary denominator includes {len(startup['excluded_ids'])} pre-call agent startup timeouts. Excluding these same rows for both methods gave {100*startup['accuracy']['sol_retrieved']:.2f}\\% for one-call Sol with retrieval and {100*startup['accuracy']['agent']:.2f}\\% for the agent.")
    lines.append('We froze the comparison before collecting new results. The original BANKING77 results informed this exploratory follow-up on the same benchmark.')
    (i.ROOT/'report/retrieval_results.tex').write_text('\n'.join(lines)+'\n')


def figures(d):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    dest=i.ROOT/'report/retrieval_figures'; dest.mkdir(parents=True,exist_ok=True)
    fig,ax=plt.subplots(figsize=(9,5))
    colors={'jev_static':'#74b9ff','jev_retrieved':'#0984e3','sol_static':'#f8b86b','sol_retrieved':'#d97706','agent':'#7c3aed','tfidf_svm':'#5b6770'}
    for c,m in d['metrics'].items():
        ax.scatter(1000*m['mean_usd'],100*m['accuracy'],s=75,color=colors[c])
        offset=(-6,8) if c=='agent' else (7,7)
        ax.annotate(NAMES[c],(1000*m['mean_usd'],100*m['accuracy']),xytext=offset,
                    textcoords='offset points',ha='right' if c=='agent' else 'left',fontsize=9)
    for model in ('jev','sol'):
        x=[1000*d['metrics'][model+'_'+k]['mean_usd'] for k in ('static','retrieved')]
        y=[100*d['metrics'][model+'_'+k]['accuracy'] for k in ('static','retrieved')]
        ax.plot(x,y,color=colors[model+'_retrieved'],alpha=.6)
    ax.set(xlabel='API dollars per 1,000 queries (log scale above $0.10)',ylabel='Intent accuracy (%)',
           title='BANKING77 accuracy and cost with fixed retrieval')
    ax.set_xscale('symlog',linthresh=.1)
    ax.set_xlim(-.025,16)
    ax.set_xticks([0,.1,.2,.5,1,2,5,10],['0','0.10','0.20','0.50','1','2','5','10'])
    ax.margins(y=.21)
    ax.grid(alpha=.18)
    fig.text(.1,.015,f"Exploratory follow-up · {d['n']:,} frozen official test examples · TF-IDF local compute excluded from API dollars",fontsize=8)
    fig.tight_layout(rect=(0,.04,1,1))
    for ext in ('png','pdf'): fig.savefig(dest/('accuracy_cost.'+ext),dpi=180)
    plt.close(fig)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--figures',action='store_true')
    args=parser.parse_args()
    data=build()
    if args.figures: figures(data)
