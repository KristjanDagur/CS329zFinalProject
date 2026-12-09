# Final presentation script (5 minutes, then the 2-minute demo)

Both decks have the same 13 slides in this order. Suggested split: Kristjan 1 to 5, Ómar 6 to 8, Rami 9 to 13.

## 1. Title (0:00, 10 s)
Hi, we're Kristjan, Ómar and Rami. We asked whether you always need an expensive agent, or whether a cheap model can make some of its decisions.

## 2. Motivation (0:10, 25 s)
Agents send almost every decision to a frontier model, even simple ones like which file to open or which intent a query belongs to. Jev is a typed decision model: it returns a well calibrated probability for each answer at a fraction of the cost. If Jev makes the routine decisions and the agent handles the rest, do we save on cost and time without losing accuracy?

## 3. Setup (0:35, 30 s)
We tried two places. In the coding agent, the writer normally asks an explorer sub-agent, a second Sol agent, to find files. We replace only that step: BM25 retrieves twelve files, Jev scores them in one call, and the writer gets the top three. In intent classification, Jev picks a label, and if its probability is below 0.96 the query goes to a retrieval agent.

## 4. Evaluation (1:05, 20 s)
Every comparison is paired on the same 100 SWE-bench Verified tasks and full test sets, with prompts and the threshold frozen before collection. For coding we added BM25-only, oracle files, and a writer restricted to the chosen files, and we repeated everything with Luna.

## 5. Results overview (1:25, 20 s)
Each arrow goes from an agent alone to the same agent with Jev. Every arrow moves left, so it's cheaper and faster, and accuracy stays about the same. Ómar has the coding results.

## 6. SWE-bench Verified, normal writer (1:45, 25 s)
With Sol, Jev resolved 85 tasks against 84 at 42% lower cost. With Luna it was 66 against 69, not significant, and 36% cheaper. But plain BM25 did just as well. The writer can still search the repository, so the saving comes from removing the explorer, not from Jev's choice.

## 7. SWE-bench Verified, restricted writer (2:10, 25 s)
When the writer can only open the three chosen files, the choice matters. With Sol, Jev resolved 76 tasks against 56 for BM25: 21 only with Jev, one only with BM25. Luna shows the same, 58 against 40. The true files reach 84.

## 8. File reranking without an agent (2:35, 25 s)
To test that choice at scale, we reranked BM25's top fifty files on all 2,292 SWE-bench issues. Jev puts a changed file in its top five 92% of the time, against 68% for BM25. Luna and Sol are one to two points better, at three and fifty times Jev's cost. Rami will cover intent.

## 9. Jev's confidence scores (3:00, 25 s)
This is how confident Jev is. The dashed line is our 0.96 threshold. On CLINC150, 77% of queries clear it; BANKING77 has a longer tail, so 61% clear it and the rest go to the agent. On SWE-bench we always take the top three files, and Jev's best file score is usually between 0.7 and 0.95.

## 10. Intent classification (3:25, 25 s)
The answers Jev keeps are right 96.7% and 99.1% of the time. With Sol as the fallback, cost fell 59% on BANKING77 for a 0.68 point accuracy drop, and 75% on CLINC150 with no significant change.

## 11. Fixed retrieval on BANKING77 (3:50, 15 s)
In an exploratory follow-up, one Sol call with eight retrieved examples matched the full agent's accuracy at an eighth of the cost.

## 12. Summary (4:05, 25 s)
The savings were largest when Jev replaced a whole generative step. Its file choice only mattered when the writer was bound to it, and there it came within two points of an LLM reranker. The 0.96 threshold carried over to a new dataset and fallback model. Limits: our certification bound was 5.16%, just above the 5% target, and we ran one rollout per task.

## 13. Questions (4:30)
That's the talk. Next we'll show the demo, and then we're happy to take questions.
