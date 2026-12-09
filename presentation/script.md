# Final presentation script (5 minutes, then the 2-minute demo)


## 1. Title (0:00, 10 s)
Hi everyone, I'm Ómar and Im rami and Kristján is also on our team but sadly he couldnt make ittoday. our project is titled is an Expensive Agent always the Way to go 

## 2. Motivation (0:10, 25 s)
A lot of an agent's decisions are trivial, like which file to open or which intent a message belongs to, but despite that every decision goes to a frontier model. Jev is a typed decision model that gives you a well calibrated probability for each answer, at a fraction of the cost of LLM calls. So our question was: if Jev takes the routine decisions and the agent handles the rest, do we save cost and time without losing accuracy?

## 3. Setup (0:35, 30 s)
We put Jev in two places. First, a coding agent. We used the Opencode harness in which the writer asks an explorer, which in our case is a second Sol agent, to go find the right files. We swap out the subagent with a top 12 BM25 retrieval, that Jev then scores in one call, and the writer gets the top three. Second, intent classification. Jev picks a label, and if it's less than 96% sure, we hand the query to a retrieval agent.

## 4. Evaluation (1:05, 20 s)
Every comparison is paired, on the same 100 SWE-bench Verified tasks and the full intent test sets, with prompts and the threshold frozen in advance. We added some controls, plain BM25, the true files, and a writer locked to its files, and repeated it all with a second model, Luna.

## 5. Results overview (1:25, 20 s)
Here are the main results, Each arrow goes from an agent alone to the same agent with Jev. Every arrow moves left meaning cheaper and faster, while accuracy barely moves, and this holds over different tasks and models. 

## 6. SWE-bench Verified, normal writer (1:45, 25 s)
 So with Sol, Jev solved 85 tasks against 84, and it cost 42% less. With Luna it was 66 against 69, which isn't significant, and 36% cheaper. But plain BM25 did just as well since the writer can still search the repo itself, so the saving comes from dropping the explorer, and Jev doesnt add anything beyond BM25. 

## 7. SWE-bench Verified, restricted writer (2:10, 25 s)
We can however see a difference when we lock the writer to the three files it was given. Now Jev's files solved 76 tasks, and BM25's only 56 and Luna tells the same story, 58 against 40. And the true files get you to 84 and 68 respectively. 

## 8. File reranking without an agent (2:35, 25 s)
To check the file retrival against ground truth at scale, we dropped the agent and reranked BM25's top fifty files on all 2,292 SWE-bench issues as well as Loc-bench a benchmark that is specialized for file localization.  Jev gets a correct file into its top five 92%  of the time on swebench and 87 % on Locbench., compared with 68% for BM25. Luna and Sol do one to two points better, but they cost three and fifty times more and are 6 -18 times slower. 

## 9. Jev's confidence scores (3:00, 25 s)
 Here we see Jev´s confidence scores across the tasks. The threshold is at .96 and On CLINC150, 77% of queries are above it. BANKING77 has a longer tail, so 61% make it and the rest go to the agent. And on the right, for SWE-bench, we always take the top three files, so there's no threshold but the best file usually scores between 0.7 and 0.95.

## 10. Intent classification (3:25, 25 s)
When Jev does answer, it's right 96.7% of the time on BANKING77 and 99.1% on CLINC150. With Sol as the backup, that cut cost by 59% on BANKING77 for a drop of less than one point, and by 75% on CLINC150 with no real change in accuracy.

## 11. Fixed retrieval on BANKING77 (3:50, 15 s)
One more thing we tried, a single Sol call with eight retrieved examples matched the full agent's accuracy, at about an eighth of the cost, but is still about 10 times more expensive and 5 times slower than Jev.

## 12. Summary (4:05, 25 s)
To sum it up, Jev saves the most when it replaces a whole generative step. Its file choice only matters when the agent has to trust it, and there it's within two points of an LLM reranker. The 0.96 threshold carried over to a new dataset and a new model. The main limit is the somewhat contrived coding agent framing, where Jev´s advangtages to BM25 only show up when the agent is restricted. 

## 13. Questions (4:30)
That's our talk, thank you. Now we'll show you a quick demo, and after that we're happy to take your questions.
