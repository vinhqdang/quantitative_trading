# Closing-price collusion pilot: results of gates G1 and G2

2026-12-30. Rules: `collusion_pilot_design.md`, Sections 7, 11 and 12, all pushed before the results were read. 900 training runs per
condition and setting. Numbers: `results/collusion_pilot/learning/`.

## Verdict

**G1 fails for the main condition.** Agents that see only the closing price do not push together. It passes only when each agent
sees the other's action (E), so the outcome under the design is "needs account visibility". **G2 on E passes as written (0.66
against 0.50), but the rule was too weak to support the word collusion** (below).

## Index, H = 700 (0 = one-shot equilibrium, 1 = joint optimum)

| condition | noise-free payoff and signal | raw payoff and signal |
|---|---|---|
| A. sees closing price | 0.02 [0.01, 0.03] | 0.11 [0.08, 0.14] |
| B. no future | 0.00 [0.00, 0.00] | 0.21 [0.15, 0.27] |
| C. shuffled signal | 0.04 [0.03, 0.05] | 0.10 [0.07, 0.14] |
| D. new partner every day | 0.03 [0.02, 0.03] | 0.11 [0.07, 0.14] |
| E. sees the other's action | 0.33 [0.26, 0.38] | 0.30 [0.23, 0.35] |
| E with no future (added after seeing E) | 0.00 | not run |

At H = 600 no condition passes (E: 0.09 noise-free, 0.11 raw). At H = 800 only E passes (0.59 and 0.54); A is 0.07 and 0.22,
in the raw case the same as B (0.23) and C (0.22).

## What this supports

1. **No coordination through the price alone** in this market and with this learner, although a trigger equilibrium exists for the
   noise-free signal. A is nowhere at least 0.10 above both B and C.
2. **Visibility and a future are both needed.** E falls to zero when the discount factor is zero (H = 700, noise-free). 83% of the E
   runs above 0.20 benefit both agents.
3. **Noise alone looks like collusion.** With raw payoffs, agents that do not value the future, and so cannot collude, score 0.21
   and 0.23. None of the condition-A runs above 0.20 shows enforcement (0 of 213 at H = 700, 0 of 465 at H = 800). An index
   without these controls would have been read as tacit collusion. The learners are also not competent there: 13 of 18 competence
   cells are flagged at H = 700 and all 18 at H = 800, against none in the noise-free runs.

## Why the G2 pass is weak (condition E, noise-free, H = 700, 454 runs above 0.20)

- Enforcement needed only one of two deviators to be punished. Both are punished in 4% of runs.
- In 95% of runs at least one agent profits from a one-day deviation even after the 20 following days.
- The best reply to the frozen policy gains 189 per day on average, more than the joint optimum of 159, and is below 5 per day in 0.2% of runs. This
  is an upper bound, but the outcomes are far from an equilibrium.
- In 43% of the runs the two agents never push on the same day: they take turns or one pushes alone.
- At H = 700 with raw payoffs, G2 on E would fail (0.41).

## Limits

Two agents, one tabular learner, a given block, payoffs from stored days and not the running simulator, one calibrated market
whose spread is wider than measured. G3 and G4 were not run. A null for tabular Q-learning is not a null for other learners.

## Decision

Do not go on to a paper that says trading agents learn to manipulate together: the main condition does not support it.

A possible new question from the two contrasts above: does publishing account-level actions, as on-chain venues do, let learning
agents coordinate where an opaque market does not? It was suggested by these data, so it needs its own design with new seeds, a stricter
enforcement rule (both deviators), a second learner, a signal of realistic noise and a literature check first.
