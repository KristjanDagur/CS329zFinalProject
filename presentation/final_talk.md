---
title: "Is an Expensive Agent Always the Way to Go?"
author: "Kristján Dagur Egilsson, Ómar Ingi Halldórsson, Rami Ratl Mrad"
date: "CS329Z Final Project, December 2026"
custom_css: talk.css
fonts:
  heading: "Source Sans 3"
  body: "Source Sans 3"
footer:
  left: "CS329Z Final Project"
  right: "{n}"
---

# Is an Expensive Agent Always the Way to Go?

Cheap typed decisions in the loop of strong agents

Kristján Dagur Egilsson, Ómar Ingi Halldórsson, Rami Ratl Mrad

<!-- notes: Hi everyone, I'm Ómar and Im rami and Kristján is also on our team but sadly he couldnt make ittoday. our project is titled is an Expensive Agent always the Way to go -->

---

## Motivation

- Agents send almost every decision to a frontier model, including routine ones
  - which file to open, which intent a query belongs to
- Jev returns a probability for each answer at a fraction of the cost
- Can Jev take the routine decisions and pass the rest to the agent without losing accuracy?

<!-- notes: A lot of an agent's decisions are trivial, like which file to open or which intent a message belongs to, but despite that every decision goes to a frontier model. Jev is a typed decision model that gives you a well calibrated probability for each answer, at a fraction of the cost of LLM calls. So our question was: if Jev takes the routine decisions and the agent handles the rest, do we save cost and time without losing accuracy? -->

---

## Setup

<div class="flow-title">Coding agent (SWE-bench Verified, OpenCode)</div>
<div class="flow"><div class="box">Issue</div><div class="arrow">→</div><div class="box gone">Explorer sub-agent<small>(second Sol agent)</small></div><div class="arrow">→</div><div class="box">BM25<small>12 files</small></div><div class="arrow">→</div><div class="box">Jev<small>scores each file</small></div><div class="arrow">→</div><div class="box">Writer<small>top 3 files, patch, tests</small></div></div>

<div class="flow-title">Intent classification (BANKING77, CLINC150)</div>
<div class="flow"><div class="box">Query</div><div class="arrow">→</div><div class="box">Jev<small>label from full catalog</small></div><div class="arrow">→</div><div class="split"><div class="box">p ≥ 0.96: use Jev's label</div><div class="box">otherwise: retrieval agent</div></div></div>

<!-- notes: We put Jev in two places. First, a coding agent. We used the Opencode harness in which the writer asks an explorer, which in our case is a second Sol agent, to go find the right files. We swap out the subagent with a top 12 BM25 retrieval, that Jev then scores in one call, and the writer gets the top three. Second, intent classification. Jev picks a label, and if it's less than 96% sure, we hand the query to a retrieval agent. -->

---

## Evaluation

- Paired: all arms on the same 100 SWE-bench Verified tasks and full intent test sets
- Tasks, prompts and the 0.96 threshold frozen before collection
- Threshold set on BANKING77 dev, certified on a held-out split, reused on CLINC150
- Controls: BM25 only, oracle files, writer restricted to the chosen files
- Two agent models (GPT-6.1 Sol, GPT-6 Luna), exact McNemar tests

<!-- notes: Every comparison is paired, on the same 100 SWE-bench Verified tasks and the full intent test sets, with prompts and the threshold frozen in advance. We added some controls, plain BM25, the true files, and a writer locked to its files, and repeated it all with a second model, Luna. -->

---

## Results overview

<!-- img-align: center -->

![](figures/cost_speed_accuracy.png)

<!-- notes: Here are the main results, Each arrow goes from an agent alone to the same agent with Jev. Every arrow moves left meaning cheaper and faster, while accuracy barely moves, and this holds over different tasks and models. -->

---

## SWE-bench Verified: normal writer

<table class="wide">
<thead>
<tr><th></th><th colspan="2" class="grp">GPT-6.1 Sol</th><th colspan="2" class="grp">GPT-6 Luna</th></tr>
<tr><th>File source</th><th>resolved</th><th>$/task</th><th>resolved</th><th>$/task</th></tr>
</thead>
<tbody>
<tr><td>Native explorer</td><td>84</td><td>0.099</td><td>69</td><td>0.0088</td></tr>
<tr><td>Jev top 3</td><td>85</td><td>0.057</td><td>66</td><td>0.0056</td></tr>
<tr><td>BM25 top 3</td><td>84</td><td>0.060</td><td>68</td><td>0.0055</td></tr>
<tr><td>Oracle files</td><td>83</td><td>0.054</td><td>63</td><td>0.0055</td></tr>
</tbody>
</table>

<p class="note">Out of 100 tasks. Jev vs native: p = 1.00 (Sol), p = 0.58 (Luna).</p>

<!-- notes: So with Sol, Jev solved 85 tasks against 84, and it cost 42% less. With Luna it was 66 against 69, which isn't significant, and 36% cheaper. But plain BM25 did just as well since the writer can still search the repo itself, so the saving comes from dropping the explorer, and Jev doesnt add anything beyond BM25. -->

---

## SWE-bench Verified: restricted writer

<p class="sub">Writer may only open the three selected files</p>

| File source | Contains a fixed file | Sol resolved | Luna resolved |
|---|---|---|---|
| BM25 top 3 | 63% | 56 | 40 |
| Jev top 3 | 85% | 76 | 58 |
| Oracle files | 100% | 84 | 68 |

<p class="note">Jev vs BM25: p &lt; 0.001 for both models.</p>

<!-- notes: We can however see a difference when we lock the writer to the three files it was given. Now Jev's files solved 76 tasks, and BM25's only 56 and Luna tells the same story, 58 against 40. And the true files get you to 84 and 68 respectively. -->

---

## File reranking without an agent

<p class="sub">BM25 top 50 → reorder → is a changed file in the top 5? (hit@5, %)</p>

| Dataset | Issues | BM25 order | Jev | Luna | Sol |
|---|---|---|---|---|---|
| SWE-bench test | 2,292 | 67.8 | 92.0 | 92.8 | – |
| SWE-bench Lite | 300 | 67.0 | 88.3 | 89.7 | 90.3 |
| Loc-Bench | 550 | 64.7 | 87.1 | 88.2 | – |

<p class="note">Cost per call: Jev $0.0008, Luna $0.0023, Sol $0.044. Median latency: 0.4 s, 2.8 s, 7.1 s.</p>

<!-- notes: To check the file retrival against ground truth at scale, we dropped the agent and reranked BM25's top fifty files on all 2,292 SWE-bench issues as well as Loc-bench a benchmark that is specialized for file localization.  Jev gets a correct file into its top five 92%  of the time on swebench and 87 % on Locbench., compared with 68% for BM25. Luna and Sol do one to two points better, but they cost three and fifty times more and are 6 -18 times slower. -->

---

<!-- img-align: center -->

## Jev's confidence scores

![](figures/jev_scores.png)

<!-- notes: Here we see Jev´s confidence scores across the tasks. The threshold is at .96 and On CLINC150, 77% of queries are above it. BANKING77 has a longer tail, so 61% make it and the rest go to the agent. And on the right, for SWE-bench, we always take the top three files, so there's no threshold but the best file usually scores between 0.7 and 0.95. -->

---

<!-- class: intent -->

## Intent classification

| Sol fallback | BANKING77 | CLINC150 |
|---|---|---|
| Cost reduction | 59% | 75% |
| Accuracy change | −0.68 pts | −0.07 pts (n.s.) |

<div class="center-img"><img src="figures/jev_coverage.png" alt=""></div>

<!-- notes: When Jev does answer, it's right 96.7% of the time on BANKING77 and 99.1% on CLINC150. With Sol as the backup, that cut cost by 59% on BANKING77 for a drop of less than one point, and by 75% on CLINC150 with no real change in accuracy. -->

---

## Fixed retrieval on BANKING77

| Policy | Accuracy | $/query | Latency |
|---|---|---|---|
| Adaptive Sol agent | 93.4% | 0.0108 | 5.5 s |
| One Sol call + 8 retrieved examples | 94.2% | 0.0014 | 1.9 s |
| Jev + 8 retrieved examples | 91.3% | 0.0002 | 0.4 s |

<!-- notes: One more thing we tried, a single Sol call with eight retrieved examples matched the full agent's accuracy, at about an eighth of the cost, but is still about 10 times more expensive and 5 times slower than Jev. -->

---

## Summary

- Largest savings where Jev replaced a whole generative step
- File choice mattered only when the writer was restricted to it; there Jev is within 2 points of an LLM reranker
- The 0.96 gate transferred to CLINC150 and to Luna
- Limitation: the coding-agent framing is somewhat contrived; Jev's advantage over BM25 only shows when the writer is restricted

<!-- notes: To sum it up, Jev saves the most when it replaces a whole generative step. Its file choice only matters when the agent has to trust it, and there it's within two points of an LLM reranker. The 0.96 threshold carried over to a new dataset and a new model. The main limit is the somewhat contrived coding agent framing, where Jev´s advangtages to BM25 only show up when the agent is restricted. -->

---

<!-- layout: section-break -->
<!-- chapter: none -->

## Questions?

<!-- notes: That's our talk, thank you. Now we'll show you a quick demo, and after that we're happy to take your questions. -->
