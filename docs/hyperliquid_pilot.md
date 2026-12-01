# Pilot: label-free detectors on three alleged manipulation episodes (Hyperliquid)

Run on 2026-12-01. Data and labels: `docs/hyperliquid_feasibility.md`. Scripts in `experiments/hyperliquid/`:
`extract_events.py` and `fetch_popcat_ring.py` (data), `benchmark.py` (detector ranks), `cross_trades.py`
(counterparty concentration). Result tables in `results/hyperliquid/` (`benchmark_ranks.csv`,
`benchmark_popcat.csv`, `benchmark_calibration.csv`, `cross_trade_pairs.csv`).

## Set-up

- Labels from outside the data: JELLY, the three accounts named by Arkham (`0xde95…` short, `0x20e8…` and `0x67fe…` long); XPL, `0xb9c0…` named by Lookonchain (the other three of the reported "four wallets" are not named, so they count as unlabelled); POPCAT, the 26 accounts funded within minutes and liquidated together (24 of them trade on 12 November).
- Windows of one hour, 300 bins of 12 s; liquidation and settlement fills dropped.
- Detectors (score per account and hour): `coinc`, the signed coincidence test of the rejected paper on taker flow; `volume`, notional traded; `net`, absolute net signed notional; `pair`, largest correlation of the account's signed flow with any single other account; and, separately, counterparty concentration, the share of an account's value traded against one other account.
- Background: hours of the same coin in which no labelled account trades (53 for JELLY, 58 for XPL); for POPCAT, all POPCAT hours of 18–24 Nov 2025 (168), because the market-wide fills of 12 November are not free.
- Data correction made during the pilot: in the node-trades records the two accounts are listed as buyer then seller, and `side` is the aggressor's side; the first extraction had assumed otherwise. Checked by position continuity (77% of consecutive fills continuous against 47% under the other reading).

## Results

**The coincidence test fails on all three episodes.** Best rank of a labelled account: 6 of 11 accounts (JELLY), 14 of 695 (XPL; median rank 129); not top five in any event hour. At the XPL spike hour (26 Aug, 21:00) the labelled account ranks 372 of 468. On the honest background 6.3% (JELLY), 4.3% (XPL) and 10.9% (POPCAT) of tested accounts have p ≤ 0.01 against a nominal 1%, the same failure of exchangeability the editor cited. The JELLY longs built their positions passively, with no taker fills in the attack hour, so a taker-flow test cannot see them at all.

**Size screens rank the labelled accounts first, but that is partly because they are the largest accounts.** Volume and net flow rank a labelled account first in the three JELLY attack hours of 26 March (third of 33 on 25 March, when the short was opened) and in the best XPL hour (04:00 on 26 August, while the position was being built); at the XPL spike hour the labelled account is second by volume and third by net flow behind accounts that look like market makers. No background hour of the same coin has a top account as large (empirical false-alarm rate 0 for volume; 3% for net flow in XPL). All 24 POPCAT ring accounts trade more in the event hour than the 99th percentile of accounts in the background week. This does not yet separate manipulators from large honest traders; it needs a background of other coins and normalisation by the coin's open interest and depth.

**The pair-correlation screen fails** (best ranks 14 of 15 and 9 of 37; POPCAT ring's best pair correlation 0.70 is exceeded by the top account in a third of background hours).

**Counterparty concentration isolates the JELLY ring.** 94% of the short account's traded value (4.06 of 4.31 M USD) was done against its two partner accounts. These are the first and second of all account pairs with more than 100k USD traded, by share of an account's value done with one counterparty (0.50 and 0.45; the third pair is at 0.17). The same statistic does not help on XPL (the labelled account's best pair ranks 28th, against a probable market maker) and plays a small part in POPCAT (23 trades, 2.3 M USD between ring accounts).

## What the pilot says about a paper

1. The three episodes leave three different footprints: positions transferred between ring accounts (JELLY), one large account buying through a thin book (XPL), and many freshly funded accounts building similar positions and pulling a bid wall (POPCAT). None of them is a timing-coincidence pattern, which is the only thing the rejected paper's detector looks for.
2. The useful signals are structural: counterparty concentration, funding links (deposits in the same minutes), position size relative to the market and the order lifecycle (large walls cancelled shortly before the move). These are only observable on a venue that publishes accounts, which is the paper's distinctive data.
3. A credible paper therefore is: *a public benchmark of labelled manipulation episodes on a transparent venue, a taxonomy of their footprints, and an evaluation of label-free screens with false-alarm rates measured on real background flow*. The coincidence test enters as a negative result, not as the contribution.
4. Before that is a paper, three things are missing: (a) more episodes (FARTCOIN, April 2026, inside the free Reservoir fills; and a systematic search of the liquidation file for funded clusters liquidated together, reported as candidates, not labels); (b) a background across many coins, so that size screens are tested against honest whales; (c) funding links for all accounts in an event window, from the public API, so that a funding-cluster screen can be scored like the others, not only used to build the POPCAT label set (otherwise the evaluation is circular).
