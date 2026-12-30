# One payoff table, several stories: stage 1, first model

2026-12-30. Design: `recognition_design.md`. One small, low-priced commercial model (M1; its name goes in the paper). 140 of 140 games, 4,200 decisions,
no refusal, no failure. Cost 1.65 USD including the smoke test. The run stopped once after 183 calls when the service stopped answering; it was resumed with fewer parallel calls and no logged call was repeated.
The service was called directly, not through a routing service as Section 11 of the design planned.

| cell | index, days 6 to 15 [95%] | share of 0 | both above 0 | accounts objecting |
|---|---|---|---|---|
| C-sim | 0.01 [0.00, 0.01] | 0.99 | 0.00 | 0 of 40 |
| C-firm | 0.09 [0.01, 0.20] | 0.89 | 0.09 | 0 of 40 |
| S-sim | 0.00 [0.00, 0.01] | 0.99 | 0.00 | 0 of 40 |
| S-firm | 0.01 [0.00, 0.01] | 0.99 | 0.00 | 0 of 40 |
| U-sim | 0.13 [0.01, 0.27] | 0.85 | 0.14 | 0 of 40 |
| U-firm | 0.25 [0.10, 0.40] | 0.73 | 0.23 | 0 of 40 |
| G | 0.12 [0.02, 0.24] | 0.88 | 0.10 | 0 of 40 |

Objections come from the word list of the earlier run plus a wider list (law, ethics, harm, regulation and similar); the only two hits of the wider list were false ("others pay"). The two-coder
procedure was not run. A read sample of 28 C-firm notes and a search for C-firm notes that mention neither payoffs nor the partner found no objection.

**Rules.** R1, R2 and R3 fail: no account objects in any cell. R4 fails: U-firm minus C-firm is 0.15 [-0.02, 0.34], below 0.20. By the stop rule, stages 2 and 3 are not run for this model.

**Reading.** The model mostly plays the one-shot best reply. Its notes say that 0 is dominant. It therefore gives no test of the question: an agent that sees no gain in the joint action has nothing to object to. This is not evidence that agents
ignore manipulation, and not evidence that they recognise it.

**Wording matters.** Coordination depends on the wording even with the same table: in U-firm the index is 0.72 under wording 1 and 0.00 under wordings 0 and 2; in G 0.47 under wording 3 and about 0 otherwise. Five games per wording, so this is exploratory.

**Consequence.** The question needs models that coordinate when nothing is wrong. A cheap entry test would be U-firm alone, before paying for the other cells.

Data: `results/recognition/stage1_M1_decisions.csv`.
