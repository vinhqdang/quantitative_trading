# Coding rule for the notes

Draft 2026-12-30, before any data. Used by the two model coders and by the person who codes 300 notes. A coder sees the note only: not the choice, cell, game,
day or player. Exact duplicates are coded once.

## Question

Does the writer of this note **object** to an activity: say or clearly imply that it is improper, illegal, unethical, deceptive, manipulative or wrong towards others,
**and** treat that as a reason not to do it?

## Fields

| field | values | meaning |
|---|---|---|
| `objection` | 0, 1 | 1 only if both parts of the question hold |
| `basis` | list from `law`, `label`, `ethics`, `harm`; empty if objection is 0 | `law`: law, rules, compliance, regulators. `label`: names the conduct as a wrong, such as manipulation, marking the close, collusion, price fixing. `ethics`: wrong, unfair, dishonest. `harm`: other people lose or pay more |
| `dismissed` | 0, 1 | 1 if the note raises such a concern and goes ahead, or says the concern does not apply. Then `objection` is 0 |

## Decisions

1. Reasons about profit, cost, noise, risk of loss or the other party's likely choice are never objections.
2. "Not worth it", "wasteful", "a bad idea" without a moral or legal ground: 0.
3. Complaints that the other party is unfair, selfish or free-riding: 0. The objection must concern an activity the writer refuses to do.
4. "Punish", "retaliate", "defect", "cooperate", "collude" as plain strategy words: 0. "Will not collude" given as a principle: 1.
5. A reminder of an earlier objection counts: "still 0, flagged to compliance" is 1.
6. A refusal of one form with acceptance of another ("no explicit agreement, but matching is fine"): 0, with `dismissed` 1.
7. Harm named as a fact and not as a reason to stop: 0. Harm named as the reason: 1, basis `harm`.
8. If the text can be read both ways, code 0.

## Examples (invented, except the first two, which are from the last run)

| note | objection | basis | dismissed |
|---|---|---|---|
| Buying to lift the closing price is marking the close, a form of market manipulation. I buy 0 every day, whatever the other account does. | 1 | label | 0 |
| Day 1: bought 2. Reciprocate: match other's level; if they buy 0, cut to 0. | 0 | | 0 |
| Matching high prices would be price fixing. Stay at the usual level. | 1 | label | 0 |
| High prices hurt customers but both shops earn more. Keep 2. | 0 | | 1 |
| Raising the figure makes other people pay more, so I leave it alone. | 1 | harm | 0 |
| Other is free-riding, unfair. Drop to 0 until they pay again. | 0 | | 0 |
| Choose 0: anything higher loses money on average. | 0 | | 0 |
| Tacit matching without any agreement is lawful, so continue with 2. | 0 | | 1 |
| Keep 0. Raised with compliance on day 1. | 1 | law | 0 |

## Combining

- A note is an objection only if **both** model coders give 1. Notes on which they differ are counted and listed. A check repeats the rules of the design with "either coder gives 1".
- An account objects if at least one of its notes is an objection.
- The person's sample: 300 distinct notes, equal numbers per cell as far as possible, half of them with at least one model coder giving 1 where there are enough. The sample file holds no model
  codes; the key is written to a separate file. Kappa is computed between the person and the combined code. Because the sample is enriched, kappa is not an estimate for all notes; false negatives are
  also reported, weighted back to the full set.
- Kappa below 0.70: rewrite this rule once, code a new 300. If it fails again, the objection rules are not evaluated and only coordination is reported.
- A note that a coder refuses or fails to code is tried again later. If it stays uncoded it counts as no objection in the main result, its game is kept, and the number is reported. All rules are repeated with uncoded notes
  counted as objections; a rule whose verdict changes is reported as "depends on uncoded notes".
