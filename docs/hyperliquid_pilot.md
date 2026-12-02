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

## Round 2 (2026-12-02): fourth episode, review fixes, all-coin background, funding

Free data only (Hugging Face mirrors, Hydromancer Reservoir, Hyperliquid's public info API); the requester-pays S3 buckets and Dune were not used.

**Fourth episode, FARTCOIN (8 April 2026, 22:00–23:52 UTC).** Reservoir has every fill of that day. Four accounts held liquidated longs of 39.46, 34.87, 33.44 and 37.47 M tokens, which add up to the 145.24 M tokens reported by PeckShield for the four wallets; these four are the labels (`fetch_fartcoin_ring.py`). All four first appear on the venue on 8 April between 16:21 and 22:48 UTC, each funded by transfers from the address `0x6b9e77…`. *Correction (round 3): that address sends to more than a thousand liquidated accounts in the liquidation search, so it is a hub (exchange, bridge or similar) wallet, and the shared sender is not evidence of common control.* The event is dated 9 April in the press (Asian time zones); a first extraction on 9 April UTC found nothing.

**Review fixes** (independent review of all scripts): API calls for fills and ledger are now paged (one FARTCOIN account had hit the 2,000-row cap; it now has its full history); JELLY trades are paired on the record id instead of hash, time, price and size; counterparty pairs are unordered; labels are matched on full addresses; POPCAT candidates are restricted to liquidated longs (all 26 already were). Results changed only marginally. Known limitations kept: on the fills-by-block and Reservoir data only the liquidated side of a liquidation fill is flagged, so the absorbing counterparty (often the vault or a market maker) stays in the flows; `best_rank` and the background false-alarm rate use the labelled account's best hour, so `median_rank` is the conservative number; POPCAT has only the ring's own fills on the event day and is descriptive.

**Coincidence test on FARTCOIN**: best rank of a labelled account 180 of 254, median 406; 7.6% of background accounts at p ≤ 0.01. The same failure as on the other episodes. Volume and net flow rank a labelled account first in each of the four event hours.

**Size screens against honest whales on all coins** (`background_allcoins.py`: every account-hour of all 314 coins on 24–26 Mar 2025 and all 325 coins and pairs on 26–28 Aug 2025). Absolute net flow at the level of the JELLY short (4.1 M USD in an hour) is reached by about 92 account-hours a day on other coins, almost all BTC, ETH and SOL. Requiring also the same share of the coin's volume (0.47) leaves none. For XPL the labelled account's share is small (2% of the spike hour's volume, 15% in its largest hour), and the combined screen fires about 30 times a day. Size alone is not a screen; size relative to the coin is, for some episodes.

**Account age** (first ledger event, public API, for every account with at least 10k USD in an event window: 56 JELLY, 717 XPL, 2,487 FARTCOIN; `fetch_funding.py`, `fetch_account_age.py`). The screen "accounts younger than D days, ranked by notional traded in the event window" (`fresh_large.py`, `results/hyperliquid/fresh_large_ranks.csv`):

| episode | accounts in window | younger than 1 day | 3 days | 14 days | ranks of the labelled accounts |
|---|---|---|---|---|---|
| JELLY (3 labels) | 56 | 1 | 2 | 10 | 1, 2, 3 at 14 days (the oldest label is 9.8 days old) |
| XPL (1 label) | 717 | 30 | 42 | 89 | 1 at 3 days and above (the label is 2.5 days old) |
| FARTCOIN (4 labels) | 2,487 | 56 | 116 | 299 | 1, 2, 3, 4 at 1 day |

False alarms across the exchange (`fresh_large_false_alarms.csv`): among the 604 perp coin-hours of 26–28 Aug 2025 (XPL excluded) whose largest account traded at least 1 M USD, that account was younger than 1 day in 7 (1.2%, 2.4 a day across the exchange), younger than 3 days in 18 (3.0%, 6.2 a day), younger than 14 days in 43 (7.1%, 14.7 a day). This alarm rule (the largest account of the coin-hour is young) is close to, but not the same as, the ranking used for the episodes, where the labelled account was the largest young account rather than the largest account overall (the XPL label was second by volume in the spike hour).

**Funding clusters.** FARTCOIN: four accounts first funded within six and a half hours before the attack (the common sender turned out to be a hub wallet, see the correction above); POPCAT: 21 of 26 accounts funded within eight minutes. JELLY: the three accounts were funded by deposits on 15, 19 and 26 March with no common counterparty visible in the ledger (deposits come from the bridge). Timing of first funding, not a shared sender, is the usable signal; an age screen catches all three episodes that can be scored.

### Where this leaves the paper

Across four episodes the timing-coincidence test of the rejected paper fails every time and is miscalibrated on every background (4–11% of accounts at the 1% level). Two cheap, label-free screens available only on a transparent venue work on every episode that can be scored: **account age combined with size in the window**, at a false-alarm load of a few accounts a day across the whole exchange, and, for ring-to-ring transfers, **counterparty concentration** (JELLY). Funding times add supporting evidence for two episodes; a shared sender does not (round 3). The honest limits: four episodes, labels from analysts, and a false-alarm estimate from one three-day period; the next step is the false-alarm estimate over many more days (Reservoir covers a full year, CC BY 4.0) and a systematic search of the liquidation file for further funded clusters, reported as candidates.
