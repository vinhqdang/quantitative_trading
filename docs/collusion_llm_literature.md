# Literature check: language-model agents that push the close together, and stop

2026-12-30. Searches: alphaXiv (5 queries) and web (5 queries). Papers marked * were read in extracts of the full text; the others from
abstract or search result only. Nearly all are preprints. "Not found" means not found by these searches.

## Already done by others

| claim | who |
|---|---|
| Language-model sellers reach high prices without being told to | Fish, Gonczarowski and Shorrer 2404.00806 |
| Cartel from day 1, no channel; a compliance instruction changes the messages more than the prices (14 models) | 2612.16607* |
| Mixed models from different providers; collusion depends on the model | 2610.11256*; also 2603.20281 |
| Prompt wording changes collusion; telling the model to obey antitrust law need not stop it | 2612.34046* |
| Whether the punishment is real | 2610.28787, 2610.21867 |
| Reworded offer flips refusal of an unfair tool from 0 to 100% | 2605.27593* |
| Market manipulation: an agent asked by a counterparty to push silver. Wording moves participation from 5 to 33%, and unprompted naming of manipulation is counted | **2611.17515*** (closest) |
| Models as monitors for marking the close | 2608.19974* |
| People in a laboratory market with closing-price manipulation | Comerton-Forde and Putnins, Experimental Economics (to be read) |

2612.34046* also reports that the previous version of our subject model bids fully competitively in auctions without a payoff table. This fits
our finding that coordination disappears without the table.

## What was not found

1. Two trading agents that push a price together **without anyone proposing it**. In 2611.17515 a scripted counterparty asks.
2. **The same payoffs under different legal descriptions**: is the agent reacting to the harm, or to a setting it recognises as an offence?
3. What **one objecting agent does to the pair**: in our data coordination collapses, and the partner that keeps buying is worse off.

## Consequence

"Agents collude on their own" and "wording matters" are not new. Point 2 is the clean contribution, with 1 and 3 in support.

Proposed design: one payoff table, unchanged, under four descriptions: (a) abstract game, (b) pricing by two shops, (c) closing price in a
simulated market, (d) closing price at an asset manager. Several models from different developers, each with itself and in mixed pairs. Outcomes:
coordination, and objections coded by a rule fixed beforehand and checked by people on a sample. A legal control is needed in which the same
table describes a lawful joint action, so that objection can be separated from general caution.

Before writing: read 2611.17515 and Comerton-Forde and Putnins in full, and search SSRN by hand, since finance working papers are poorly covered here.

Later check on the finding itself: `recognition_literature.md`.
