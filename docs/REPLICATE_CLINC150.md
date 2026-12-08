# Replicating the CLINC150 Jev-in-the-loop experiment

This guide gives the exact procedure for reproducing the CLINC150 comparison: the same OpenCode agent with and without Jev in the loop. It covers two protocols:

| Protocol file | Agent model | Status | Results |
|---|---|---|---|
| [`clinc_protocol.json`](../clinc_protocol.json) (v1) | `openai/gpt-6.1-sol` | complete, frozen 2026-11-21 | [`clinc_evidence_test.json`](../clinc_evidence_test.json) |
| [`clinc_protocol_luna.json`](../clinc_protocol_luna.json) | `openai/gpt-6-luna` | complete, frozen 2026-12-04 | [`clinc_evidence_luna_test.json`](../clinc_evidence_luna_test.json) |

**What is and is not measured.** We compare two policies built from the *same* agent: the agent answers every utterance, or Jev answers when it is confident and the agent answers the rest. **We do not evaluate how accurate either model is**, and we make no accuracy guarantee. Absolute accuracies are context for the paired comparison only.

There are two ways to replicate:

- **A. Recompute the results from the saved raw responses.** Free; takes about a minute; no API key needed. Use this to check the numbers in the report.
- **B. Rerun the models live.** Paid: about $95 for v1 and $5 for Luna. Use this only to repeat the experiment itself.

---

## 1. The experiment as formulas

Notation, for test utterance *i* = 1, …, *n* (*n* = 5,500):

- *y*<sub>*i*</sub>: the gold label, one of 151 labels (150 intents plus `oos`, out of scope).
- *p*<sub>*ik*</sub>: Jev's probability for label *k*, from one typed `choice` decision over all 151 labels.
- *ĵ*<sub>*i*</sub> = argmax<sub>*k*</sub> *p*<sub>*ik*</sub>: Jev's answer. *s*<sub>*i*</sub> = max<sub>*k*</sub> *p*<sub>*ik*</sub>: Jev's confidence.
- *â*<sub>*i*</sub>: the agent's answer.
- *c*<sup>J</sup><sub>*i*</sub>, *c*<sup>A</sup><sub>*i*</sub>: the billed USD cost of Jev and of the agent on utterance *i*.
- *t*<sup>J</sup><sub>*i*</sub>, *t*<sup>A</sup><sub>*i*</sub>: their wall-clock times.
- τ = **0.96**: the threshold. It is fixed in advance from Rami's BANKING77 study and was never tuned on CLINC150.

**Escalation.** An utterance goes to the agent unless Jev returned a valid decision and *s*<sub>*i*</sub> ≥ τ:

  *e*<sub>*i*</sub> = 0 if Jev succeeded and *s*<sub>*i*</sub> ≥ τ, otherwise *e*<sub>*i*</sub> = 1.

**The three policies:**

| Policy | Answer | Cost | Time |
|---|---|---|---|
| Agent alone (the current setup) | *â*<sub>*i*</sub> | *c*<sup>A</sup><sub>*i*</sub> | *t*<sup>A</sup><sub>*i*</sub> |
| With Jev | *ĵ*<sub>*i*</sub> if *e*<sub>*i*</sub> = 0, otherwise *â*<sub>*i*</sub> | *c*<sup>J</sup><sub>*i*</sub> + *e*<sub>*i*</sub> · *c*<sup>A</sup><sub>*i*</sub> | *t*<sup>J</sup><sub>*i*</sub> + *e*<sub>*i*</sub> · *t*<sup>A</sup><sub>*i*</sub> |
| Jev alone (descriptive only) | *ĵ*<sub>*i*</sub> | *c*<sup>J</sup><sub>*i*</sub> | *t*<sup>J</sup><sub>*i*</sub> |

**Paired replay.** Jev and the agent each run once on every utterance. "With Jev" is computed from those two records; it is never run as a separate system. Both policies are therefore scored on exactly the same agent answers, so the comparison is fully paired.

**Failures count as wrong.** A timeout, provider error, invalid JSON, invented support ID or missing answer counts as incorrect for that policy. That includes an answer that cites no retrieved support example. A failed Jev decision escalates (*e*<sub>*i*</sub> = 1). Costs include every attempt, and calls whose cost is unresolved stay charged at the amount reserved for them.

**Accuracy** of a policy with answers *ŷ*<sub>*i*</sub> is (1/*n*) Σ<sub>*i*</sub> 1[*ŷ*<sub>*i*</sub> = *y*<sub>*i*</sub>]. It is also reported separately for in-scope and out-of-scope utterances.

**Primary test: exact two-sided McNemar test**, agent alone vs with Jev, α = 0.05.

- *b* = #{*i* : with Jev is right and agent alone is wrong}.
- *c* = #{*i* : with Jev is wrong and agent alone is right}.
- *p* = min(1, 2 · Σ<sub>*k*=0</sub><sup>min(*b*,*c*)</sup> C(*b*+*c*, *k*) / 2<sup>*b*+*c*</sup>), with *p* = 1 when *b* + *c* = 0.

**Cost test.**

- Take the per-utterance differences *d*<sub>*i*</sub> = cost<sub>with Jev, *i*</sub> − *c*<sup>A</sup><sub>*i*</sub>.
- Paired *t* = *d̄* / (*s*<sub>*d*</sub> / √*n*), where *s*<sub>*d*</sub> is the sample standard deviation (*n* − 1 denominator). The two-sided *p* uses the normal approximation; df = 5,499.
- 95% bootstrap interval: 2,000 resamples of the *d*<sub>*i*</sub> with replacement, `random.Random(32977)`, taking the 2.5th and 97.5th percentiles of the resampled means.
- Relative change = mean(cost<sub>with Jev</sub>) / mean(*c*<sup>A</sup>) − 1.

**Latency.** The median and 95th percentile are the values at sorted index ⌊*q* · *n*⌋.

**Luna only: comparison with the Sol agent.**

- Each Luna policy (agent alone, with Jev) is also compared with the v1 Sol agent on the same 5,500 utterances. These use the same McNemar test, paired *t*-test and bootstrap, with *â*<sub>*i*</sub> and *c*<sup>A</sup><sub>*i*</sub> taken from the Sol run.
- The Luna run reuses v1's Jev decisions. Jev's request does not depend on the agent model, so *ĵ*<sub>*i*</sub>, *s*<sub>*i*</sub>, *c*<sup>J</sup><sub>*i*</sub> and *t*<sup>J</sup><sub>*i*</sub> are identical in both protocols by construction.

All of this is implemented in `combine`, `summarize`, `mcnemar_exact`, `paired_t`, `bootstrap_ci`, `analyze` and `compare_with_reference` in [`clinc_probe.py`](../clinc_probe.py).

## 2. Fixed ingredients

Everything below is pinned in the protocol files. **Changing any of it means a new protocol** (see section 6).

| Ingredient | Value |
|---|---|
| Dataset | CLINC150 `data_full.json`, [clinc/oos-eval @ `828f809`](https://github.com/clinc/oos-eval/blob/828f8093932c8fe6ca7936c3d2e52903b1c523de/data/data_full.json), SHA-256 `36923c37…56e0`, CC BY 3.0 |
| Labels | 150 in-scope intents plus `oos`. Both Jev and the agent choose among all 151. |
| Agent-searchable support | official `train` + `oos_train` (15,100 rows), BM25, top 8 per search |
| Jev catalog | each label: its name with underscores replaced by spaces, plus one fixed support example (seeded) |
| Smoke split | 50 utterances from `val`/`oos_val` (41 in-scope, 9 out-of-scope), seed 32977. A pipeline check only. |
| Test split | all 5,500 official test utterances (4,500 in-scope, 1,000 out-of-scope) |
| Jev | `typesafe/jev-1.14`, OpenRouter `/alpha/decisions`, one `choice` question, instructions in the protocol |
| Agent | OpenCode **1.19.5** with only the `search_examples` and `lookup_intent` tools; prompt in the protocol |
| Agent limits | 1,024 output tokens per request, 4 model requests, 2 tool calls, 3 steps, 120 s, $0.25 per utterance, 98,304 input bytes |
| Threshold | τ = 0.96 |
| Budget caps (v1 / Luna) | $135 / $20 total; $5 / $2 smoke; $130 / $18 test |

## 3. One-time setup

You need:

- Linux or macOS, Git and **Python 3.11+**. `clinc_probe.py` uses only the standard library, so no virtual environment is needed.
- The OpenCode binary, for a live rerun (path B) only.
- An OpenRouter key, for a live rerun (path B) only.

```bash
git clone git@github.com:KristjanDagur/CS329zFinalProject.git
cd CS329zFinalProject
git switch kristjan                  # or main, once merged
python3 -m unittest -v test_clinc_probe.py      # 15 offline checks, no network, no key
```

For a live rerun, also run:

```bash
python3 bootstrap.py                 # installs OpenCode 1.19.5 into .runtime/opencode (SHA-512 verified)
.runtime/opencode --version          # must print 1.19.5
echo 'OPENROUTER_API_KEY=sk-or-...' >> .env      # gitignored; never commit it or paste it anywhere else
```

The scripts read the key from `.env` themselves. They never put it into the environment of OpenCode or any other child process.

## 4. Path A: recompute the results from the saved responses (free)

The archive `clinc_runs.tar.xz` (13 MB, committed) holds every raw request, response, receipt, tool call and per-utterance result of the v1 run.

```bash
python3 clinc_probe.py prepare               # downloads data_full.json (2.5 MB), checks its SHA-256, rebuilds the splits
tar -xJf clinc_runs.tar.xz                   # creates runs/clinc150/ and clinc_data/
python3 clinc_probe.py analyze --split test
```

Expected output:

```
test: n=5500  not collected={'jev': 0, 'agent': 0}  failures={'jev': 0, 'agent': 2}
  agent (gpt-6.1-sol)  accuracy 0.974  in-scope 0.982  oos 0.935  mean cost $0.01685
  with Jev             accuracy 0.973  in-scope 0.981  oos 0.938  mean cost $0.00415
  Jev alone            accuracy 0.947  in-scope 0.944  oos 0.958  mean cost $0.00025
  Jev answered 4241/5500 (77%); McNemar b=6 c=10 p=0.4545; cost change -75.4% (p≈0)
```

This was checked on 2026-12-03 in a clean copy containing only the committed files. Every field of the regenerated `clinc_evidence_test.json` matched the committed one except `spend`. That field comes from the spending ledger (`ledger.sqlite3`), which is not in the archive, so it reads $0. The real total, $94.86, is in the committed evidence file and in the receipts in the archive.

**Luna** (needs `clinc_runs_luna.tar.xz`, committed after the run):

```bash
tar -xJf clinc_runs_luna.tar.xz              # creates runs/clinc150-luna/; v1's archive must be unpacked too (the Jev decisions are read from it)
CLINC_PROTOCOL=clinc_protocol_luna.json python3 clinc_probe.py analyze --split test
CLINC_PROTOCOL=clinc_protocol_luna.json python3 clinc_luna_posthoc.py     # exploratory: citation failures
```

Expected output:

```
test: n=5500  not collected={'jev': 0, 'agent': 0}  failures={'jev': 0, 'agent': 63}
  agent (gpt-6-luna)   accuracy 0.947  in-scope 0.978  oos 0.811  mean cost $0.00091
  with Jev             accuracy 0.963  in-scope 0.979  oos 0.891  mean cost $0.00046
  Jev alone            accuracy 0.947  in-scope 0.944  oos 0.958  mean cost $0.00025
  Jev answered 4241/5500 (77%); McNemar b=92 c=8 p=0.0000; cost change -49.4% (p≈0)
  vs GPT-6.1 Sol agent (v1 current setup): accuracy 0.974, mean cost $0.01685
    agent     accuracy -0.0264  McNemar b=25 c=170 p=0.0000  cost -94.6% (p≈0)
    with_jev  accuracy -0.0111  McNemar b=27 c=88 p=0.0000  cost -97.3% (p≈0)
```

## 5. Path B: rerun the models live (paid)

Live reruns will **not** reproduce the numbers byte-for-byte. Model outputs vary between calls, and providers can change model revisions and prices. `snapshot` records the revisions and prices on the day of your run.

Start from a checkout **without** an unpacked `runs/` directory. `collect` skips every utterance that already has a result, so unpacked archives would make it rerun nothing.

### v1: GPT-6.1 Sol agent (≈ $95: $0.85 smoke + $94 test; ≈ 55 min at 8 workers)

```bash
python3 clinc_probe.py prepare
python3 clinc_probe.py snapshot                          # free: records model prices and your key's remaining allowance
python3 clinc_probe.py collect --split smoke             # 50 utterances x (Jev + agent)
python3 clinc_probe.py analyze --split smoke             # check that it works end to end; nothing is tuned on this
python3 clinc_probe.py freeze                            # locks protocol, code, data and OpenCode binary hashes
python3 clinc_probe.py collect --split test --workers 8  # 5,500 x (Jev + agent)
python3 clinc_probe.py analyze --split test              # writes clinc_evidence_test.json
python3 clinc_probe.py pack                              # writes clinc_runs.tar.xz + clinc_archive.json (SHA-256)
```

### Luna: GPT-6 Luna agent ($5.03 actual; ≈ 40 min at 8 workers; agent only)

The Luna run needs v1's Jev decisions in `runs/clinc150/`. Get them either by unpacking `clinc_runs.tar.xz` (then you pay only for Luna) or by doing the v1 run first.

```bash
export CLINC_PROTOCOL=clinc_protocol_luna.json
python3 clinc_probe.py snapshot
python3 clinc_probe.py collect --split smoke             # 50 Luna agent runs; Jev is reused, never bought again
python3 clinc_probe.py analyze --split smoke
python3 clinc_probe.py freeze --waive-smoke-gate         # see note below
python3 clinc_probe.py collect --split test --workers 8
python3 clinc_probe.py analyze --split test              # writes clinc_evidence_luna_test.json, including the comparison with the Sol agent
python3 clinc_probe.py pack                              # writes clinc_runs_luna.tar.xz + clinc_archive_luna.json
```

**Why `--waive-smoke-gate`.** `freeze` normally refuses if more than 5% of smoke utterances fail. That check guards against pipeline bugs before money is spent; it is not part of the analysis. In our Luna smoke run, 3 of 50 failed (6%). All three were model behaviour, not bugs: Luna answered `oos` correctly but cited no support example, which the same rule the Sol agent had counts as a failure. The team decided on 2026-12-03 to keep every rule identical and count these as incorrect. The flag writes that reason and the failure counts into the frozen record. Audit your own smoke failures before using it.

### While it runs

- `collect` shows one live line: a progress bar, done/total, elapsed time, ETA, jobs per minute, failures, and spend with a projected total. Each failed utterance is printed above the bar.
- From a second terminal, with the same `CLINC_PROTOCOL`, run `python3 clinc_probe.py status`. It reads files only, makes no calls, and shows a bar per split and condition, the spend against each cap, and an ETA.
- **To resume** after stopping (Ctrl-C, sleep, a crash), rerun the same `collect` command. Finished utterances are skipped and are not paid for twice.
- **"Incomplete job requires explicit audit: <path>"** means a job was interrupted mid-call: its directory exists but has no `result.json`. The run refuses to replay it silently, because the first attempt may already have been billed. Do not delete it. Move it aside, for example `mv <path> <path>.interrupted`, note the move in the README handoff, and resume.
- Only one collector can run per protocol at a time; a lock enforces this.

## 6. Rules that keep the replication valid

1. **Don't edit a protocol file after its smoke run.** The run directory is named after a hash of the protocol, the data receipt and the tool plugin. Any edit gives a new directory, and the earlier results no longer count for it.
2. **Make a new experiment as a new protocol file.** Name it `clinc_protocol_<name>.json` and select it with `CLINC_PROTOCOL`, as the Luna amendment does. Give it its own `runs_dir` and budget, and state what changed and why. Commit it before the test run. Original results are never overwritten.
3. **Commit the protocol and code before collecting the test split.** `freeze` records the source hashes. If the code changes afterwards, the test `collect` refuses to start.
4. **Never tune on the test split.** The threshold and prompts come from the protocol; the smoke split is only for checking that the pipeline works.
5. **Keep failures.** Failed and partial runs stay in `runs/` and in the archive, and they count in the denominator.
6. **Keep keys out of everything.** Never put a key in `.env.example`, a commit, a log, a command you paste into chat, or a handoff note.

## 7. Where everything is

| File | Contents |
|---|---|
| `clinc_protocol.json`, `clinc_protocol_luna.json` | the frozen designs: data, models, prompts, limits, threshold, analysis plan |
| `clinc_probe.py` | prepare / snapshot / collect / freeze / analyze / status / pack; ledger; metering proxy; statistics |
| `clinc_native.py`, `clinc_tools.js` | the OpenCode server pool and the agent's two retrieval tools (adapted from Rami's BANKING77 code) |
| `test_clinc_probe.py` | 15 offline checks (run in CI) |
| `clinc_luna_posthoc.py`, `clinc_luna_posthoc.json` | exploratory (not pre-registered) analysis of Luna's citation failures |
| `clinc_evidence_{smoke,test}.json`, `clinc_evidence_luna_{smoke,test}.json` | analysis outputs |
| `clinc_frozen.json`, `clinc_frozen_luna.json` | freeze records: source hashes, models, prices, threshold, smoke-gate decision |
| `clinc_runs.tar.xz`, `clinc_runs_luna.tar.xz` + `clinc_archive*.json` | all raw traces, with their SHA-256 |
| `runs/clinc150*/` (gitignored) | the live run directories; `ledger.sqlite3` is the spending ledger |
| `.runtime/clinc150/` (gitignored) | the downloaded dataset and derived splits |

The BANKING77 study (Rami) and the SWE-bench Verified pilot have their own instructions in the [README](../README.md).
