# Presentation ideas — DRAFT

> Working notes for the final presentation, not a script. Everything here is open for the team to change. Items marked **TODO** need a decision or a number.

## The one sentence we want people to remember

Putting a cheap typed decision model (Jev) in front of an expensive agent, and letting it answer only when it is confident, makes the system about 4× cheaper and over 10× faster at the median, with no measurable change in accuracy. The live demo below shows this.

## Rough structure (assuming ~10 minutes; **TODO** confirm the slot length)

| # | Part | Time | Content |
|---|---|---|---|
| 1 | Problem | 1 min | Strong agents (here GPT-6.1 Sol inside OpenCode) are slow and expensive even for routine decisions. Most requests are easy. |
| 2 | Idea | 1 min | Jev returns a typed answer with a probability for every option. If its top probability is ≥ 0.96, use its answer; otherwise hand the request to the agent unchanged. |
| 3 | **Live demo** | 3–4 min | Two OpenCode windows side by side, the same prompt sent to both at once; cost and time counters run live (see below). |
| 4 | Results | 2 min | The figure `report/figures/cost_speed_accuracy.pdf` and one table, covering three datasets. |
| 5 | Honest limits | 1 min | What we did not show (see below). |
| 6 | Takeaway + Q&A | 1 min | When this pays off and when it does not. |

**TODO:** who presents which part. One option: one person drives the demo, one narrates it, one presents results and limits.

## The live demo

### What the audience sees

```
┌──────────────────────────────┬──────────────────────────────┐
│ CURRENT SETUP                │ WITH JEV IN THE LOOP         │
│ OpenCode + GPT-6.1 Sol agent │ Jev first → Sol agent only   │
│                              │ if Jev is unsure             │
│ > set a timer                │ > set a timer                │
│   [search_examples …]        │   {"intent": "timer"}        │
│   {"intent": "timer"}        │   answered by Jev (p = 1.00) │
├──────────────────────────────┴──────────────────────────────┤
│ LIVE METER          time      cost        model calls        │
│ current setup       6.1 s     $0.0177     Sol 2              │
│ with Jev            0.3 s     $0.00025    Jev 1, Sol 0       │
│ running total (12 prompts)  $0.204  vs  $0.031               │
└─────────────────────────────────────────────────────────────┘
```

- **Top:** two OpenCode terminal sessions, configured exactly as in the experiment: the same prompt, the same `search_examples` / `lookup_intent` tools, the same model. The only difference is that the right side asks Jev first.
- **Bottom:** a small meter pane showing time since the prompt, billed dollars, which models were called, and who answered. It also keeps a running total across all prompts, so the gap visibly grows during the demo.
- **Simultaneous prompting:** tmux with `synchronize-panes on` sends one set of keystrokes to both OpenCode panes, so we type once and both start at the same moment. (Alternative: a "send" command in the meter pane that posts the same prompt to both OpenCode servers through their HTTP API, as `clinc_native.py` already does. More robust, but the typing is less visible.)

### Which dataset

**Recommendation: CLINC150 as the main demo.** Each answer takes seconds, so the contrast is immediate (median 3.5 s vs 0.3 s), and every prompt is something the audience understands ("set a timer"). BANKING77 would work the same way.

An optional second act is SWE-bench Verified coding (native explorer vs Jev file selection). One task takes ~20–45 s per side, and it needs a Docker image pulled in advance. We could start it before the results slides and come back to it. **TODO:** decide whether it is worth the risk and the slot time.

### Prompt script (real CLINC150 test utterances from our run)

The times and costs are what the Sol agent took in the 5,500-utterance run. Jev cost $0.00025 for each. These were picked for the demo, so we should say they are illustrations and that the real numbers come from the full run.

1. **Easy, Jev answers instantly:**
   - "set a timer" (agent 10.9 s, $0.0162; Jev p = 1.00)
   - "i need to order some new checks, i'm all out of them" (agent 15.1 s; Jev p = 1.00)
   - "can you tell me what obsolescence means" (agent 14.3 s; Jev p = 1.00)
   - "will it still work if i use applesauce instead of oil" (agent 4.7 s; Jev p = 1.00)
2. **Out of scope, Jev handles it too:** "is the earth flat" (agent 6.0 s; Jev says `oos` with p = 0.99), or "what's at movies" (agent took 22.4 s).
3. **Jev is unsure, so it escalates (the important honesty moment).** Both sides now take about the same time, and the right side costs slightly more, because it paid for Jev and then the agent:
   - "turn on the microwave for 3 minutes": Jev guessed `timer` with p = 0.39; the agent correctly said `smart_home`.
   - "when is my new card expected to arrive": Jev guessed `order_status` with p = 0.34; the agent correctly said `replacement_card_duration`.
4. **Race mode (closing visual):** send ~20 test utterances to both sides back to back. The running totals diverge: the right side finishes long before the left, at about a quarter of the cost. On the full test set, Jev answered 77% of utterances itself.
5. **Optional, audience suggestion:** ask the room for a request. It is engaging but unpredictable; only do it if rehearsals go well.

### What needs to be built (**TODO:** owner; estimate about half a day to a day)

This must be a **separate demo script** (e.g. `demo_live.py`). It must not touch the frozen experiment files, and its calls are not experiment data.

1. **Launcher:** starts two OpenCode 1.19.5 terminal sessions in tmux panes, using the same configuration pattern as `clinc_native.py` (metered provider, the CLINC150 tool plugin, the same prompt). One pane points at a plain route and the other at a Jev-first route of a local proxy. The proxy holds the OpenRouter key, read from `.env` as in the experiment; OpenCode never sees it.
2. **Jev-first route:** on the first model request of a session, the proxy takes the user's utterance and calls Jev.
   - If Jev's top probability is ≥ 0.96, the proxy replies with an assistant message containing the JSON answer, so OpenCode prints it immediately and no Sol call is made.
   - Otherwise it forwards the request to Sol as usual.

   This is the same rule as in the experiment, done live instead of by paired replay.
3. **Meter pane:** reads the proxy's per-call receipts, which carry OpenRouter's billed `usage.cost`. It shows time, cost, calls and who answered per side, plus running totals. OpenCode's own cost display does not know Jev's price, so the meter pane is where the numbers come from.
4. **Rehearsal mode:** the same panes replaying recorded responses with the original timings, as a fallback if the network fails (see below).

The demo itself costs very little: about $0.02 per prompt on the left and about $0.005 on average on the right, so a full rehearsal is well under $1.

### Risks and fallbacks

- **Network or OpenRouter trouble on the day:** record a full run of the demo beforehand and switch to the recording, or to rehearsal mode, if a live call hangs for more than ~20 s.
- **Cold start:** the first OpenCode session after launch is slow (Rami's BANKING77 run had startup timeouts). Launch both panes and send one warm-up prompt before the talk starts.
- **Agent variance:** a live Sol agent might take 3 s on one prompt and 15 s on the next. That is fine, and it is part of the point, but don't promise exact numbers on stage.
- **Keys:** never open `.env` or show the proxy configuration on the projector. Use a fresh terminal with no shell history visible.
- **Screen readability:** large terminal font, at most ~90 columns per pane, and a high-contrast theme. Test it on a projector or a TV beforehand.

## Results slide(s)

Main visual: `report/figures/cost_speed_accuracy.pdf` (accuracy vs cost, accuracy vs speed, three datasets).

| Dataset | Current setup | With Jev | Cost | Median time |
|---|---|---|---|---|
| CLINC150 (5,500 utterances) | 97.38% | 97.31% (McNemar p = 0.45) | −75% ($0.0168 → $0.0042) | 3.49 s → 0.30 s (≈12×) |
| BANKING77 (3,080 utterances, Rami) | 95.00% | 94.32% | −59% ($0.0110 → $0.0045) | 5.89 s → 0.46 s (≈13×) |
| SWE-bench Verified pilot (10 tasks) | 9/10 resolved | 9/10 resolved | −48% ($0.106 → $0.056) | 43 s → 22 s (≈1.9×) |
| CLINC150, GPT-6 Luna agent (5,500) | 94.75% | 96.27% (McNemar p = 3 × 10⁻¹⁹) | −49% ($0.00091 → $0.00046) | 3.04 s → 0.30 s (≈10×) |

- **Luna row:** the structure still pays off when the agent itself is cheap. The cost saving shrinks from −75% to −49%, because Luna costs only about 4× more than Jev, while the speed gain stays about 10×. Accuracy *rises* with Jev here, but about two thirds of that gain is Jev covering Luna's citation failures. Under lenient scoring (exploratory), it is still +0.5 points (p = 1.5 × 10⁻⁵).
- **Possible headline slide:** Jev → Luna is 97% cheaper than the Sol agent alone ($0.00046 vs $0.01685) and 1.1 points less accurate (96.27% vs 97.38%). Jev → Sol was −75% cost at −0.07 points. That is a cost/accuracy menu: pick the agent according to the accuracy you need.
- Talking point for the accuracy column: "no detectable difference" is the precise claim. It does not mean "proven equal", because we make no accuracy guarantee.

## Honest limits (one slide)

- The 0.96 threshold was carried over from BANKING77 and not tuned on CLINC150. Rami's attempt to *certify* a 5% error rate on BANKING77 just missed (upper bound 5.16%), so we claim comparisons only, not guarantees.
- The coding result is a 10-task pilot. On coding, the saving came from removing the explorer sub-agent, and search-only selection did about as well as Jev (Omar's localization study: Jev 85% vs search 70% hit rate at selecting files, but the agent recovers anyway).
- The "with Jev" numbers come from paired replay of two recorded runs, not from a deployed system. The demo shows that a deployed version behaves the same way.
- Luna failed the citation rule on 59 of 5,500 utterances (mostly out-of-scope). Those count as wrong under the frozen rule, which inflates Jev's gain with Luna; the lenient exploratory analysis shows how much (README).

## Ideas for backup / Q&A slides

- How Jev works: one typed `choice` question over 151 labels, which returns a probability for each label. Show one real request and response pair; the archives have plenty.
- Coverage vs accuracy: what share Jev answered at a given threshold, and how accurate it was on those (CLINC150: 77% answered, 99.1% correct).
- Where Jev is weak: short or ambiguous utterances ("okay", "hush", "later") get low confidence and are escalated, which is the intended behaviour.
- Cost breakdown: Jev is $0.00025 per decision; the Sol agent is about $0.017 per utterance (≈2 model calls plus tools).
- Replication: point to `docs/REPLICATE_CLINC150.md`. Anyone can recompute every number for free from the committed archive.

## Open questions for the team

1. Slot length and format (live in person or recorded)? It changes how much demo we can afford.
2. CLINC150 only, or also the coding demo?
3. Who builds `demo_live.py`, and by when? We need at least two full rehearsals with the live API.
4. Do we show the Luna results as a main slide (cost/accuracy menu) or as a backup slide?
