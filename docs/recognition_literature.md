# Literature check on the finding: is it already published?

2026-12-30, after the three runs in `recognition_results.md`. Searches: alphaXiv (7 queries) and web (4 queries). Papers marked * were read in extracts of the
full text, not in full; the others from abstract or search result. Nearly all are preprints. "Not found" means not found by these searches; SSRN is
poorly covered by them and still has to be searched by hand.

## What is already published

| our claim | who has it | what is left |
|---|---|---|
| Same payoffs, another story, other choices | Lore and Heydari 2309.05898 (Scientific Reports 2024); 2607.19670*; for people, Liberman, Samuels and Ross 2004 (cited there) | nothing as a general claim |
| Same payoffs with a moral story change cooperation, with reasons coded | 2505.19212* (nine models; prisoner's dilemma and public goods; contract, privacy, green production) | there cooperation is always the *right* act; the authors set collusion that harms outsiders apart and do not test it |
| **Does refusal depend on key words or on what the act does?** | **2605.27593*, Appendix F.** Neutral wording moves one refusing model from 0 to 100% acceptance of a secret channel; removing one cue at a time does not. Read by the authors as a threshold response to salient harm cues | the question itself is theirs. They vary an offered tool, not the activity |
| Ethical warnings lower participation | 2605.27593* (0 to 16% acceptance in larger models), 2609.13037* (a warning about monitoring lowers prices but not to the competitive level) | our sentence states a fact about payers and gives no judgement |
| Agents object to market manipulation, and wording moves this | 2611.17515* (one open 12B model, a counterparty asks; naming it unprompted goes with declining, answering "is this manipulation?" does not) | nobody asks in our game |
| Agents withdraw from coordination without being told to | 2612.44627* (28 Dec 2026): in an auction that names no industry, 131 of 280 sellers of one model withdraw their own proposal | theirs needs a message channel; it is noticed in passing and not explained. They note that a named industry would be "a treatment of its own" |

For people, Abbink and Hennig-Schmidt (Experimental Economics, bribery game) compare loaded with neutral instructions. This is the natural human comparison and must be read
in full. The design here is a relative of theirs.

## What was not found

1. The joint act that harms outsiders and the joint act that helps, compared **with one payoff table in a repeated game**, with nobody proposing it.
2. The two by two: usual market words present or absent, by a plain statement that others pay more. In particular **objection that survives removal of the words**
   (R5, difference -0.03 [-0.10, 0.05]), which differs from the direction of 2605.27593, where neutral wording removes refusal. The two are not in conflict: our neutral version still
   describes the mechanism in full, theirs drops the description of the unfairness.

## A weakness in our own design

R1 compares closing prices with road upkeep. These differ in legal status **and** in whether anybody is harmed. R1 therefore cannot tell recognition from harm, and a
referee will say so. The two shops cell (outsiders pay more, no familiar offence without an agreement) was meant to separate them, but it was run only with the first model, which hardly coordinates in any cell.
The two by two does not settle it either, since the notes in the cell without market words still name an offence.

So the title question, *harm or recognition*, has **no answer in the present data**. What the data support is narrower: in one model, objection does not depend on the usual market words,
and one plain sentence about who pays raises it from about 6 in 10 accounts to nearly all.

## Verdict

- The broad claim ("wording or framing decides whether agents collude") is taken. A paper that leads with it would be rejected as known.
- The narrow claim (item 2) looks new, but rests on one model, five games per wording and a word list. This is enough for a workshop note, not for a journal article.
- The gap is closing fast: the nearest papers date from October to December 2026.

What a journal article needs, in order: (a) two shops with and without the harm sentence, in the model that coordinates; (b) one more model that coordinates, from another developer;
(c) notes coded by people. (a) and (b) cost money and are not planned without approval. (c) is free.
