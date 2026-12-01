# Does fixed retrieval replace the retrieval agent?

Exploratory follow-up on the previously examined BANKING77 test set. Protocol and new collection were frozen before new outcomes. Original results and failed risk certification remain unchanged.

All 1,540 frozen examples are included in each condition. Static and retrieved Jev/Sol arms were collected contemporaneously with the native agent. Fixed retrieval supplies the same eight support-only BM25 examples to both models; it never uses gold test labels or agent-generated queries.

## Accuracy and actual API cost

| Condition | Correct | Accuracy | Mean API USD/query | Failures |
|---|---:|---:|---:|---:|
| Jev, static catalog | 1296/1540 | 84.16% | 0.0001518 | 0 |
| Sol, static catalog | 1359/1540 | 88.25% | 0.0006024 | 0 |
| Jev + fixed retrieval | 1406/1540 | 91.30% | 0.0001748 | 0 |
| Sol + fixed retrieval | 1450/1540 | 94.16% | 0.0014388 | 0 |
| Native retrieval agent | 1438/1540 | 93.38% | 0.0108330 | 12 |
| TF-IDF + linear SVM | 1386/1540 | 90.00% | 0.0000000 | 0 |

The supervised TF-IDF baseline uses all 7,039 support labels for fitting. The prompted static arms receive one exemplar per intent. The local SVM took 1.68 seconds to fit and 0.081 seconds to predict the test batch, with zero API spend.

## Prespecified paired comparisons

The four primary exact McNemar tests receive Holm correction. Bootstrap intervals use 10,000 paired within-intent draws; whole-intent sensitivity appears alongside them. The already observed benchmark makes these follow-up findings exploratory.

- **Jev + fixed retrieval minus Jev, static catalog:** +7.143 percentage points; paired 95% CI [5.779, 8.571], intent-cluster bootstrap [4.610, 10.000]. Exact McNemar p=1.2381e-21; Holm p=4.95238e-21. Relative API cost reduction -15.17% (95% CI -15.23 to -15.12%). Negative values indicate higher cost.

- **Sol + fixed retrieval minus Sol, static catalog:** +5.909 percentage points; paired 95% CI [4.675, 7.143], intent-cluster bootstrap [3.506, 8.506]. Exact McNemar p=8.49002e-19; Holm p=2.54701e-18. Relative API cost reduction -138.84% (95% CI -143.01 to -134.56%). Negative values indicate higher cost.

- **Jev + fixed retrieval minus Sol + fixed retrieval:** -2.857 percentage points; paired 95% CI [-3.766, -1.948], intent-cluster bootstrap [-4.156, -1.688]. Exact McNemar p=1.01821e-09; Holm p=2.03642e-09. Relative API cost reduction +87.85% (95% CI 87.75 to 87.96%). Negative values indicate higher cost.

- **Sol + fixed retrieval minus Native retrieval agent:** +0.779 percentage points; paired 95% CI [0.065, 1.494], intent-cluster bootstrap [0.065, 1.558]. Exact McNemar p=0.0576127; Holm p=0.0576127. Relative API cost reduction +86.72% (95% CI 86.57 to 86.84%). Negative values indicate higher cost. Cluster one-sided 95% accuracy lower bound 0.125 points against the -2-point tolerance.

- **Jev + fixed retrieval minus Native retrieval agent:** -2.078 percentage points; paired 95% CI [-3.117, -1.039], intent-cluster bootstrap [-3.442, -0.844]. Exact McNemar p=0.000207716 (secondary). Relative API cost reduction +98.39% (95% CI 98.38 to 98.39%). Negative values indicate higher cost. Cluster one-sided 95% accuracy lower bound -3.170 points against the -2-point tolerance.

## What the comparison identifies

The secondary difference in retrieval gains (Jev gain minus Sol gain) is +1.234 percentage points. This distinguishes the effect of supplying evidence within each model from a comparison of model families. The native agent can choose its queries and perform multiple calls, so its contrast with fixed retrieval measures that entire package, not reasoning alone.

Excluding normalized support/test overlap leaves 1534 examples. Accuracies are Jev, static catalog 84.09%, Sol, static catalog 88.20%, Jev + fixed retrieval 91.26%, Sol + fixed retrieval 94.13%, Native retrieval agent 93.35%.

The primary result includes 12 native session timeouts before any model request. On the remaining 1,528 paired examples, the native agent scored 94.11% and one-call Sol with retrieval scored 94.11%. The intent-cluster 95% interval for the difference was [-0.59, 0.59] points (exact McNemar p=1). This sensitivity check was added after observing startup delays.

Fixed retrieval included an example with the correct intent on 1,468 queries. In this group Jev with retrieval scored 93.60%, one-call Sol with retrieval 96.05%, and the agent 95.23%. These descriptive groups can differ in difficulty.

Fixed retrieval did not include an example with the correct intent on 72 queries. In this group Jev with retrieval scored 44.44%, one-call Sol with retrieval 55.56%, and the agent 55.56%. These descriptive groups can differ in difficulty.

Common confusions (gold label → predicted label):

- Jev + fixed retrieval: `declined_transfer` → `declined_card_payment` (6), `wrong_exchange_rate_for_cash_withdrawal` → `cash_withdrawal_charge` (4), `card_linking` → `lost_or_stolen_card` (3).
- Sol + fixed retrieval: `declined_transfer` → `declined_card_payment` (4), `balance_not_updated_after_bank_transfer` → `transfer_timing` (3), `card_arrival` → `card_delivery_estimate` (2).
- Native retrieval agent: `card_payment_not_recognised` → `compromised_card` (4), `declined_transfer` → `declined_card_payment` (4), `balance_not_updated_after_bank_transfer` → `transfer_timing` (4).

## Serial timing and price sensitivity

- Jev, static catalog: median 0.306s, p95 0.386s, mean 0.316s; n=30 fresh serial development runs.
- Sol, static catalog: median 2.286s, p95 5.940s, mean 2.994s; n=30 fresh serial development runs.
- Jev + fixed retrieval: median 0.347s, p95 0.446s, mean 0.353s; n=30 fresh serial development runs.
- Sol + fixed retrieval: median 1.923s, p95 5.862s, mean 2.461s; n=30 fresh serial development runs.
- Native retrieval agent: median 5.544s, p95 11.972s, mean 6.211s; n=30 fresh serial development runs.

Native runtime was warmed without model calls. Serial measurements include per-query fixed retrieval and model calls but exclude server startup and index construction. The 30-example panel gives limited tail precision and is not a production load test.

- Jev, static catalog: 0.0% cached prompt tokens; uncached token-price sensitivity $0.0001518/query.
- Sol, static catalog: 99.1% cached prompt tokens; uncached token-price sensitivity $0.0065381/query.
- Jev + fixed retrieval: 0.0% cached prompt tokens; uncached token-price sensitivity $0.0001748/query.
- Sol + fixed retrieval: 89.1% cached prompt tokens; uncached token-price sensitivity $0.0072821/query.
- Native retrieval agent: 49.8% cached prompt tokens; uncached token-price sensitivity $0.0162642/query.

Uncached estimates reprice recorded prompt/completion tokens at frozen list prices; they are not new cold-cache measurements or estimates of local CPU cost.

## Limitations and reproducibility

One public closed-set dataset, one sampled rollout per test arm, and one model pair. Prior test outcomes informed the motivation for this follow-up. No new threshold, trained router or certification is fitted. The original risk-certification failure cannot be repaired by these results. Provider prices/caching and model randomness limit deployment extrapolation. Raw errors, per-intent scores, changes versus the original rollout, full uncertainty and receipts are preserved.

Research spend: $22.785251 confirmed, $0.598576 unresolved/reserved. No Tinker spending.

Install `requirements-retrieval.txt`, prepare the pinned original data, and unpack both `intent_runs.tar.xz` and `retrieval_runs.tar.xz`. Run `python3 retrieval_analysis.py` to reproduce the report. Add `--figures` to export figures with matplotlib 3.11.2. The original archive supplies the matched historical comparison. Reproduction requires zero paid calls.

AI-use disclosure. Rami directed the extension. Codex assisted with design, implementation, collection, analysis, and drafting. Team review is required before paper submission.
