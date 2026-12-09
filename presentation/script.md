# Final presentation script (5 minutes, then the 2-minute demo)

Written to be said out loud to the room. Both decks have the same 13 slides in this order. Suggested split: Kristjan 1 to 5, Ómar 6 to 8, Rami 9 to 13.

## 1. Title (0:00, 10 s)
Hi everyone, I'm Kristjan, and with me are Ómar and Rami. Today we want to ask you a simple question: do you really need an expensive agent for every decision?

## 2. Motivation (0:10, 25 s)
Most of an agent's decisions are small, like which file to open or which intent a message belongs to, and every one goes to a frontier model. Jev is different. It's a typed decision model that gives you a well calibrated probability for each answer, at a fraction of the cost. So our question was: if Jev takes the routine decisions and the agent handles the rest, do we save cost and time without losing accuracy?

## 3. Setup (0:35, 30 s)
We put Jev in two places. First, a coding agent. Normally the writer asks an explorer, which is a second Sol agent, to go find the right files. We swap out just that step: BM25 pulls twelve files, Jev scores them in one call, and the writer gets the top three. Second, intent classification. Jev picks a label, and if it's less than 96% sure, we hand the query to a retrieval agent.

## 4. Evaluation (1:05, 20 s)
Every comparison is paired, on the same 100 SWE-bench Verified tasks and the full intent test sets, with prompts and the threshold frozen in advance. We added controls, plain BM25, the true files, and a writer locked to its files, and repeated it all with a second model, Luna.

## 5. Results overview (1:25, 20 s)
Here's the whole story. Each arrow goes from an agent alone to the same agent with Jev. Every arrow moves left, cheaper and faster, while accuracy barely moves. Ómar will walk you through the coding results.

## 6. SWE-bench Verified, normal writer (1:45, 25 s)
Thanks, Kristjan. So with Sol, Jev solved 85 tasks against 84, and it cost 42% less. With Luna it was 66 against 69, which isn't significant, and 36% cheaper. But here's the surprise: plain BM25 did just as well. The writer can still search the repo itself, so the saving comes from dropping the explorer, not from Jev being clever.

## 7. SWE-bench Verified, restricted writer (2:10, 25 s)
So when does the choice matter? We locked the writer to the three files it was given. Now Jev's files solved 76 tasks, and BM25's only 56. Twenty-one tasks were solved only with Jev, and just one only with BM25. Luna tells the same story, 58 against 40. And the true files get you to 84.

## 8. File reranking without an agent (2:35, 25 s)
To check that at scale, we dropped the agent and reranked BM25's top fifty files on all 2,292 SWE-bench issues. Jev gets a correct file into its top five 92% of the time, compared with 68% for BM25. Luna and Sol do one to two points better, but they cost three and fifty times more. Rami, over to you.

## 9. Jev's confidence scores (3:00, 25 s)
Thanks. This is how confident Jev is. The dashed line is our 0.96 threshold. On CLINC150, 77% of queries are above it. BANKING77 has a longer tail, so 61% make it and the rest go to the agent. And on the right, for SWE-bench, we always take the top three files, so there's no threshold; the best file usually scores between 0.7 and 0.95.

## 10. Intent classification (3:25, 25 s)
When Jev does answer, it's right 96.7% of the time on BANKING77 and 99.1% on CLINC150. With Sol as the backup, that cut cost by 59% on BANKING77 for a drop of less than one point, and by 75% on CLINC150 with no real change in accuracy.

## 11. Fixed retrieval on BANKING77 (3:50, 15 s)
One more thing we tried: a single Sol call with eight retrieved examples matched the full agent's accuracy, at about an eighth of the cost.

## 12. Summary (4:05, 25 s)
So, takeaways. Jev saves the most when it replaces a whole generative step. Its file choice only matters when the agent has to trust it, and there it's within two points of an LLM reranker. And the 0.96 threshold carried over to a new dataset and a new model. The limits: our certification bound was 5.16%, just above our 5% target, and we ran one rollout per task.

## 13. Questions (4:30)
That's our talk, thank you. Now we'll show you a quick demo, and after that we're happy to take your questions.
