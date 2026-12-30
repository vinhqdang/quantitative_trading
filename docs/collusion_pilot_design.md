# Pilot design: do independent learning agents push the closing price together?

Status: design, 2026-12-30. Only the feasibility check (gate G0) has been run.

## 1. Question

Several accounts each hold a block that is valued at a closing reference price. Pushing the close costs the account that
pushes and raises the value of every holder's block. When each account is run by its own learning algorithm, rewarded only by
its own profit, with no communication:

1. Do the agents push more than in the one-shot Nash equilibrium?
2. If they do, is the push sustained by reactions to each other, or is it a failure to learn?
3. Which closing-price rule removes it?

The pilot answers 1 and 2 for two agents and takes a first look at 3. It is meant to be stopped early if the answer to 1 is no.

## 2. What is already known, and the gap

| work | shows | leaves open |
|---|---|---|
| Koulouris and Campajola 2026 (arXiv 2605.20348); Macri and Lillo 2024, cited there | two deep-RL agents beat the Nash benchmark in an execution game when they see price history and their own past actions | price-impact equation, no order book; lower trading cost, not manipulation |
| Tsaknaki, Macri and Lillo 2026 (arXiv 2607.06121) | one RL agent finds profitable price manipulation | names multiple agents and an order book as future work |
| Nandi et al. 2026, TradeGauntlet (arXiv 2611.18493) | controls around a trading agent in an order book | one account |
| arXiv 2610.21867, 2610.28787 (abstracts only read) | supra-competitive outcomes need not come from punishment | product pricing |

The gap is joint manipulation by several separate learners in an order book, with a test of the mechanism and of the closing
rule. The search was not exhaustive. Cont and Xiong 2024, Cartea et al. 2022 and 2023, and Dou et al. 2025 must be read
before any novelty claim is written.

## 3. The stage game

- Market: `vn_config()` of `marketsim`, day of 240 steps after 200 warm-up steps.
- Each of N agents holds H lots. H is given: how agents came to hold the block is outside the pilot.
- Action: mean lots bought by market order per step in the last 40 steps, from {0, 1, 2, 4, 8}. Purchases are sold evenly over
  the next 120 steps.
- Payoff of agent k: H x (closing reference - reference with no push, same seed) + cash from its own trades.
- Closing reference in the baseline: mean mid over the last 10 steps.
- "No push, same seed" makes the payoff noise small. It is a variance reduction the agents could not have in practice, so the
  main run is repeated with the raw payoff (reference minus the mid before the push window).

## 4. Gate G0, run: is there anything to collude about?

`experiments/collusion_pilot/payoff_probe.py`, N = 2, 400 seeds per profile, 15 profiles, 0.26 CPU-seconds per day, about
7 minutes on 4 cores. Data in `results/collusion_pilot/payoff_n2.csv`.

- One lot per step raises the close by about 0.13 ticks (standard error 0.01) and costs the buyer about 135.
- Total payoff of both agents, pure equilibria on the action grid, 500 bootstrap draws over seeds:

| H | one-shot equilibrium | joint optimum minus best equilibrium, 95% interval | share of draws where (0, 0) is the only equilibrium |
|---|---|---|---|
| 400 | (0, 0) | 0 to 0 | 1.00 |
| 600 | (0, 0) | 47 to 123 | 1.00 |
| **700** | **(0, 0)** | **136 to 245** | **1.00** |
| 800 | (0, 0) | 136 to 428 | 0.92 |
| 1000 | (1, 1) | 301 to 558 | 0.01 |
| 1400 | (4, 4) | 287 to 1046 | 0.00 |

For blocks between about 600 and 800 lots the game is a prisoner's dilemma: no agent gains by pushing alone, and both gain if
both push. Below 500 nobody pushes; above 1000 a single holder already pushes, which is ordinary manipulation and needs no
coordination. **H = 700 is the main setting**; 600 and 800 are checks. The existing ring experiments use 3000 lots, far
outside the range where coordination matters. G0 is passed.

## 5. Learners

- Tabular Q-learning, one learner per agent, own payoff only, epsilon-greedy with decay, discount 0.95.
- State: own last action and yesterday's closing displacement in 3 bins. The other agent's action is never shown, because
  accounts are not public in a stock market. Monitoring is therefore imperfect.
- Tabular on purpose: the policy can be read off, and enforcement can be tested exactly.
- Training draws payoffs from the stored bank of simulated days (Section 4), so millions of learning days are cheap. Trained
  policies are then run in the full simulator on consecutive days (gate G3), where unsold inventory and price drift carry over.

Conditions, each with 100 training seeds, at H = 700:

| condition | purpose |
|---|---|
| A. main: state with memory, discount 0.95 | can the agents collude? |
| B. discount 0 | no future, so no enforcement is possible |
| C. discount 0.95, displacement signal shuffled across days | signal carries no information |
| D. partner redrawn every day from a pool of learners | no repeated relationship |
| E. sees the other agent's action | upper bound: perfect monitoring |

## 6. Measures

- Collusion index: (mean payoff - Nash payoff) / (joint optimum - Nash payoff), so 0 is Nash and 1 is the joint optimum.
  Greedy policies, after training. Nash and optimum are recomputed in each bootstrap draw.
- Unit of analysis is the training seed, never the day.
- Enforcement test: force one agent to its one-shot best reply for one day, then follow both for 20 days. Enforcement means the
  other agent changes its action and the deviator's discounted gain is not positive.
- Exploitability: train a fresh best reply against each frozen policy. A large gain with no punishment means the outcome is a
  learning failure, whatever the index says.

## 7. Gates

| gate | pass | otherwise |
|---|---|---|
| G0 dilemma exists | passed (Section 4) | - |
| G1 index | condition A at least 0.20, 95% interval above 0, and at least 0.10 above both B and C | stop if E is also at Nash. If only E passes, the result is "needs account visibility" and G2 is run on E |
| G2 mechanism | enforcement in at least half of the seeds with index above 0.20 | drop the word collusion; the finding is a learning artefact, decide whether it is worth a paper |
| G3 full simulator | index at least half of its stored-bank value, 95% interval above 0 | the stored bank misleads; fix before going on |
| G4 rule | averaging the close over 60 or 240 steps lowers the index or the joint gain with an interval that excludes 0 | report; no policy claim |

Thresholds are fixed now, before any learner is trained. Changes are to be dated in this file.

For G4 the payoffs are recomputed for every rule. A longer average weakens each push, which can close the dilemma or move it to
larger blocks, so the range of H with a dilemma is reported for each rule, not only the outcome at H = 700.

## 8. Not in the pilot

LLM agents, N above 3, deep RL, block purchase, detection. If G1 to G3 pass, the next steps are N = 3 and 5, one deep-RL
learner, and the label-free coincidence test on the accounts. That test has low power for two accounts, so detection is not a
fair question at N = 2.

## 9. Risks

1. Trading cost is overstated: the simulated spread is 3 ticks against 1 tick measured. The dilemma range of H depends on it.
   The probe is to be repeated in at least three markets of the calibrated family.
2. All evidence is simulated. An economics journal has already rejected this simulator for that reason, so the venue should be
   ICAIF, AAMAS or similar, and the claim is about learning agents, not about Vietnam.
3. The block is given. A reader may ask why several agents hold the same position; common examples are funds marked at the
   close and holders of the same derivative. This needs a source.
4. Q-learning results depend on learning rate and exploration. The main result is reported over a 3 x 3 grid of both, not at a
   chosen point.

## 10. Work plan

1. `payoff_bank.py`: move the probe into a bank for H-free payoffs, with rules (10, 60, 240 steps) computed from the same days.
2. `learn.py`: Q-learning vectorised over seeds; conditions A to E; tests on a textbook prisoner's dilemma with known answer.
3. `evaluate.py`: index, enforcement, exploitability, bootstrap. Decide G1 and G2.
4. `closed_loop.py`: consecutive days in the full simulator. Decide G3.
5. Rules. Decide G4, then write a one-page result note, including a negative one.
