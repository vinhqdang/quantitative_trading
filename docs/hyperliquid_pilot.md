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

## Round 3 (2026-12-02): false alarms over a year, the alarm rule on the episodes, candidate search

Scripts: `false_alarm_days.py`, `label_hits.py`, `liquidation_clusters.py`, `young_clusters.py`; results in `results/hyperliquid/` (`false_alarm_days.csv`, `label_hits.csv`, `liquidation_candidates.csv`, `liquidation_candidates_young.csv`). All three scripts were reviewed independently; the review found no error that changes the numbers below, and its points are checked or stated as limits.

**Alarm rule.** In a coin-hour whose largest account traded at least 1 M USD (liquidation fills excluded), alarm if one of the two largest accounts is younger than D days (first ledger event) at the start of the hour.

**False alarms over 30 random days** (seed 20261202, 18 Nov 2025 – 17 Nov 2026, the FARTCOIN days excluded; 3,877 qualifying coin-hours; ages of all 1,197 top accounts fetched, one unknown):

| D | alarm coin-hours | per day | distinct (account, coin, day) per day | distinct accounts per day | coins |
|---|---|---|---|---|---|
| 1 day | 68 (1.8%) | 2.3 | 1.5 | 1.3 | 13 |
| 3 days | 148 (3.8%) | 4.9 | 3.1 | 2.5 | 18 |
| 7 days | 273 (7.0%) | 9.1 | 5.3 | 4.5 | 22 |
| 14 days | 425 (11.0%) | 14.2 | 8.4 | 7.0 | 28 |

At D = 3 days a reviewer would look at about three new accounts a day across the whole exchange. Twelve alarms involve accounts that trade before their first ledger event (negative age by up to one hour); they are counted as young, which slightly overstates the alarm load. Many alarms are on BTC and ETH, where a new large account is common and harmless; restricting the rule to smaller coins would cut the load but was not tested.

**The same rule on the labelled episodes** (`label_hits.csv`; ages known for every top account in JELLY and FARTCOIN, unknown for 7 top-account slots in XPL, which can only lower the counts):

| episode | D = 1 day | D = 3 days | alarm hours with a labelled account (D = 3) |
|---|---|---|---|
| JELLY | fires | fires | 26 Mar 12:00, the attack hour |
| XPL | does not fire (the account is 2.5 days old) | fires | 26 Aug 04:00 and 05:00 (position building), 21:00 (the spike), 27 Aug 00:00 |
| FARTCOIN | fires | fires | 8 Apr 20:00, 21:00, 22:00, before the liquidation at 23:00 |

At D = 3 days the rule fires on all three episodes that can be scored, in FARTCOIN and XPL before the price move, at a cost of about three new accounts a day to review. With three episodes, recall is a count, not an estimate.

**Systematic search of the liquidation record** (`liquidation_clusters.py`: 6.4 M liquidation fills, 28 Jul 2025 – 17 Nov 2026; account episodes of at least 250k USD; clusters of at least 3 accounts on one coin and side within 30 minutes; 1,695 clusters, 5,522 accounts with ages and 7-day ledgers from the public API). Both known episodes are found: POPCAT (28 accounts, 27 younger than 3 days, 57.7 M USD) and FARTCOIN (3 of the 4 accounts; the fourth was liquidated 52 minutes later, at 23:52, beyond the 30-minute linkage, and the later group has fewer than 3 accounts). The shared-sender rule is useless: the most common senders appear in 540 to 1,290 cluster-account rows each (hub wallets, including the FARTCOIN "common funder"), and it flags 303 clusters, mostly market-wide crashes. Requiring at least 3 young accounts making up at least half of the cluster leaves 8 clusters (`liquidation_candidates_young.csv`): POPCAT, FARTCOIN and six candidates not reported as manipulation in the sources we checked:

| coin | side | start (UTC) | accounts | young | liquidated (M USD) |
|---|---|---|---|---|---|
| ZEC | short | 2025-11-19 20:37 | 5 | 3 | 63.0 |
| XPL | long | 2026-11-01 04:32 | 15 | 11 | 18.9 |
| XPL | long | 2026-04-02 21:10 | 7 | 7 | 17.2 |
| ETH | long | 2025-10-14 06:22 | 8 | 4 | 13.1 |
| ETH | long | 2026-08-22 05:09 | 6 | 3 | 8.3 |
| HYPE | short | 2025-11-26 17:29 | 7 | 7 | 2.1 |

Recomputing ages at each account's own liquidation instead of the cluster start gives the same young counts (every one of these clusters spans less than 30 minutes). These are candidates for case study, not labels: a cluster of young accounts liquidated together can also be one trader using several new accounts without manipulating the price.

### Status for a paper

Four labelled episodes, a fully free and reproducible pipeline, one negative result (the coincidence test fails on every episode and is miscalibrated on every background) and one positive result (a two-line age-and-size rule fires on all three scorable episodes, mostly before the price move, at about three accounts a day across the exchange over 30 random days), plus a short list of new candidates from a systematic search. The weakest parts are the small number of labelled episodes and the reliance on press-reported labels; the case studies of the six candidates are in Round 4.

## Round 4 (2026-12-03): case studies of the six candidates

Script `case_studies.py`, outputs `case_studies_summary.csv`, `case_studies_accounts.csv` and `case_studies_counterparties.csv`. For each cluster: market fills of the coin from Reservoir for the 7 days before the liquidation (coverage starts 18 Nov 2025, so ETH Oct-14 and POPCAT rely on the public API alone, and ZEC is covered from 18 Nov only); fills, ledger and orders of every ring account from the public API; 4-hour candles of the coin and of BTC. POPCAT and FARTCOIN are run as references. The HLP liquidator `0x2e3d94…` was removed from the POPCAT ring, where it appeared as the counterparty (21.3 M USD), leaving 27 accounts.

Three method points came out of the review of this step:

- The API understates the fills of active accounts, at the 10,000-fill cap and also well below it (one XPL account: 1,177 buy fills worth 0.59 M from the API against 4,912 trades worth 1.96 M in Reservoir). Build-up features are therefore taken from Reservoir whenever it covers the window.
- The price at the liquidation time must use trades strictly before it; the minute containing T already holds the liquidation and deleveraging fills (XPL Apr: 0.134 against 0.152).
- Excluding large "hub" funders hides the strongest link: `0x6b9e77…` funds 571 liquidated accounts, mostly on BTC and ETH, but it funds all 7 accounts of XPL Apr-02 and 13 of 15 of XPL Nov-01 and almost none of the other XPL clusters (base rate 2–4%, most of which is the other XPL ring). A funder is now judged against its base rate in the same coin, not by its size. *(Corrected in Round 6: `0x6b9e77…` is Circle's CoreDepositWallet, the standard USDC deposit route, not a funder.)*

| cluster | ring / young | liquidated (M USD) | opened before T (M USD) | top funder share (coin base rate) | max hourly share of taker flow | price T−12h→T (max) | price T−12h→T+6h | ring PnL (M USD) | net cash out (M USD) | bad debt (k USD) | liquidation absorbed by |
|---|---|---|---|---|---|---|---|---|---|---|---|
| XPL long 2026-04-02 | 7 / 7 | 17.2 | 15.1 | 1.00 (0.04) | 39% | +39% (+48%) | +5% | +2.18 | +2.78 | −606 | 94% auto-deleveraging |
| XPL long 2026-11-01 | 15 / 11 | 18.9 | 22.5 | 0.87 (0.02) | 48% | +4% (+7%) | −8% | −0.69 | −1.58 | 0 | order book |
| ZEC short 2025-11-19 | 5 / 3 | 63.0 | 30.4 | 0.60 (0.00), a ring member | 35% | +8% | +13% | −4.77 | −12.4 | 0 | order book |
| ETH long 2026-08-22 | 6 / 3 | 8.3 | 19.7 | 0.50 (0.05) | 2% | +3% | −1% | −0.27 | +0.15 | 0 | order book |
| ETH long 2025-10-14 (API) | 8 / 4 | 13.1 | n/a | 0.25 (0.00) | n/a | n/a | n/a | −1.21 | −10.3 | 0 | n/a |
| HYPE short 2025-11-26 | 7 / 7 | 2.1 | 6.0 | none | 3% | +1% | +4% | −0.38 | −0.63 | 0 | order book |
| FARTCOIN long (reference) | 3 / 3 | 23.4 | 25.6 | 1.00 (0.04) | 32% | +19% (+24%) | −12% | −2.15 | −2.16 | −260 | order book |
| POPCAT long (reference, API) | 27 / 27 | 36.4 (+21.3 HLP) | n/a | none | n/a | n/a | n/a | −3.34 | −4.10 | −1 | HLP liquidator |

Net cash out is withdrawals and transfers out minus deposits and transfers in over the 30 days before T; positive means the ring took out more than it put in.

**XPL long, 2 April 2026: a clear candidate (press-reported; see Round 7).** Seven accounts, each 0.1 to 1.5 days old, each received one USDC deposit through `0x6b9e77…`, Circle's CoreDepositWallet (230k to 300k USD each, 1.85 M in all; see Round 6). They bought 15.1 M USD of XPL, almost entirely as taker, mostly between 17:04 and 19:14 UTC; in the hour from 17:10 they made 39% of all taker flow in XPL, and over the 12 hours before the liquidation 25% of all taker buying. The price rose 39% over those 12 hours (peak +48%). Between 20:35 and 20:40, all seven accounts withdrew a total of 4.4 M USD, about 35 minutes before the positions were liquidated together within 6 seconds (21:10:52–58). The liquidation was closed mostly by auto-deleveraging against profitable shorts (94%), the accounts ended with −0.61 M of equity, and six hours later the price was only 5% above where the run-up started. The ring took out 2.78 M USD more than it put in. This is the pattern of a pump with leveraged taker longs, withdrawal of the unrealised gain, and positions left to be liquidated, with the loss falling on deleveraged shorts and the system. It is not reported as manipulation in the sources we checked, so it is a data-identified candidate, not a press label.

**XPL long, 1 November 2026: coordinated, but no extraction.** Thirteen of fifteen accounts deposited through the same route as the April ring (Circle's CoreDepositWallet, see Round 6), which links nothing. They built 22.5 M USD of longs from 28 to 31 October (up to 48% of hourly taker flow, 57% of net taker buying over the last 12 hours), and 11 accounts added to their longs within the same 120 seconds, four minutes before the liquidation. But the price fell (coin −10.6% in the 4-hour bar against BTC +0.2%), the ring lost 0.69 M USD, only 0.26 M was taken out in the last six hours, the ring put in 1.58 M more than it took out, and there was no bad debt. It looks like one operator's coordinated long that failed, possibly a squeeze attempt; it is not evidence of a successful manipulation. The shared sender `0x6b9e77…` seemed to link it to the April ring and to FARTCOIN; Round 6 shows it is the standard USDC deposit route, so there is no link.

**ZEC, ETH (both) and HYPE: ordinary losses.** In ZEC, a 13-day-old account that deposited 13.1 M funded three of the other four ring accounts; the ring held a 30 M short and lost 4.8 M in a rally that BTC also had (+8.6% against +3.0% in the 4-hour bar). That is one trader with several accounts, not a manipulation. The two ETH clusters and HYPE make up a few percent of the market's taker flow at most, move with BTC, and lose money; HYPE's seven new accounts were funded within two hours of each other, which again points to one trader splitting a position.

### Status after Round 4

The six candidates split into one strong new candidate (XPL Apr-02), one coordinated failure (XPL Nov-01), and four ordinary losses that the young-account filter alone could not exclude. The features that separate the strong candidate and the two references from the ordinary losses are:

- ~~one sender funding most of the ring~~ (withdrawn in Round 6: the sender was the USDC deposit route);
- a ring share of tens of percent of the coin's hourly taker flow before the liquidation;
- a price run-up that reverses after the liquidation;
- for XPL Apr-02 and POPCAT, funds moved out of the perp accounts in the hour before the liquidation (XPL Apr-02: withdrawals of 4.4 M; POPCAT: 0.83 M moved to spot balances).

These are candidates for a second, ring-level screen to run after the account-level age-and-size rule. Its false-alarm rate on ordinary clusters can be measured on the 1,695 clusters of the liquidation search. With XPL Apr-02 the set has five episodes: four press-labelled and one data-identified, the last to be presented separately.

## Round 5 (2026-12-03): ring-level screen over all liquidation clusters

Script `ring_screen.py`, output `ring_screen_clusters.csv` (one row per cluster, all features and flags). The HLP liquidator is removed from every cluster first, leaving 1,686 clusters of at least 3 accounts.

**Stage 1** uses only the data already collected for every cluster. A cluster passes if any of three conditions holds:

- One sender funds at least 3 ring accounts and at least half of the ring, while funding at most 10% of the distinct accounts in other clusters of the same coin. This passes 38 clusters.
- At least 3 accounts are younger than 3 days and make up at least half of the ring. This passes 8 clusters.
- At least half of the ring moves at least 1,000 USD each out of the perp account in the 2 hours before the liquidation. This passes 4 clusters.

In all, 43 clusters pass. 30 of them are late enough (from 19 Nov 2025) for Reservoir market fills.

**Stage 2** flags a cluster if all three of the following hold:

- In some hour of the 12 before the liquidation, the ring makes at least 20% of the coin's taker notional.
- The price runs at least 15% in the ring's direction over those 12 hours (1-minute VWAP, trades strictly before each anchor).
- At least half of that run-up is given back by 6 hours after the liquidation.

These thresholds were set by looking at FARTCOIN Apr-08 and XPL Apr-02 as positives and the ordinary candidates of Round 4 as negatives. The honest output is therefore the number of other clusters flagged.

**Results**

| cluster | role | max hourly ring share | ring share pooled over 12 h | run-up (1 / 5 / 15 min bins) | reversal | liquidation closed by | top funder (accounts it funds overall) |
|---|---|---|---|---|---|---|---|
| FARTCOIN long 2026-04-08 | calibration | 32% | 25% | 24% / 23% / 22% | 1.52 | order book | `0x6b9e77…` (571) |
| XPL long 2026-04-02 | calibration | 39% | 13% | 48% / 43% / 41% | 0.90 | 94% auto-deleveraging | `0x6b9e77…` (571) |
| FARTCOIN long 2026-08-22 18:03 | new | 48% | 15% | 17% / 16% / 15% | 1.38 | order book | `0x6b9e77…` (571) |

Where the other cases land:

- XPL Nov-01 passes Stage 1 but its run-up is 7%.
- XRP long 2026-08-22 05:09, whose accounts also deposited through `0x6b9e77…`, has a 20% run-up but a maximum hourly share of 16%.
- ZEC, ETH Aug-22 and HYPE fail on ring share or run-up.
- POPCAT and ETH Oct-14 predate the market data; both pass Stage 1 on account age.

Outside the two calibration episodes, the screen flags one cluster in 11.9 months of coverage.

**The new flag is weak evidence.**

FARTCOIN Aug-22 has eight accounts of 1 to 11 days (one older account), six of them funded by `0x6b9e77…`, and none shared with the earlier rings. From 10.3 to 0.6 minutes before the liquidation (sends at 10.25, 6.14, 5.00, 1.75, 1.30 and 0.64 minutes before T), six accounts sent a total of 3.79 M USD from their spot balances to the system address `0x2000…0000`, which is probably the bridge to HyperEVM.

Against reading it as manipulation:

- The run-up passes the threshold only with 1- and 5-minute bins (14.8% with 15-minute bins).
- The 48% hourly share falls in a thin hour (1.2 M USD of taker flow); over 12 hours the ring's share is 15%.
- The ring bought only 25k USD in the last 30 minutes, so it did not make the peak.
- The liquidations went through the order book, without auto-deleveraging or bad debt.

It is a lead for a case study, not a label.

**The common funder is probably a service, not one actor** (confirmed in Round 6: it is Circle's CoreDepositWallet). `0x6b9e77…` funds 571 of the 5,522 liquidated accounts with known ledgers. It is the top funder of 21 of the 38 funder-gated clusters, and it passes the base-rate test only on thin coins such as FARTCOIN and XPL (about 11% on BTC). The two calibration episodes, XPL Nov-01, XRP Aug-22 and the new flag all share it. The flag is therefore not out-of-sample evidence, and the link between these rings is a hypothesis to test, for example by the timing and amounts of the sends across all 571 accounts.

**Method notes from the review.**

- The base rate is computed on distinct accounts: 2,252 accounts appear in more than one cluster, up to 135 times.
- Internal transfers carry their amount in `usdc`.
- Reversal uses the price after the liquidation, so the screen classifies events after the fact; it is not an early warning. Its discriminating parts are the run-up and the ring share.

### Status after Round 5

The two-stage screen reproduces its calibration episodes and flags one further cluster in a year, so its false-alarm rate is low. Its recall cannot be measured with two calibration positives, and its only new flag is fragile. For a paper the screen is a triage tool, not a validated detector. The firm results remain:

- the coincidence test fails on every episode;
- the account-level age-and-size rule fires on all three scorable press-labelled episodes at about three accounts a day;
- the case studies identify XPL Apr-02 as a clear data-identified episode, with a cash extraction of 2.8 M USD and 0.6 M of bad debt.

## Round 6 (2026-12-03): the "common funder" is the USDC deposit route

`0x6b9e773128f453f5c2c60935ee2de2cbc5390a24` is not a wallet of one actor:

- On HyperEVM it is an upgradeable proxy contract: implementation `0x7537af00779cc053a696e47ebd451b5bc4790da3`, admin `0x8e66c6ac847f06b9502fa2512435a62005f5fb92`, more than 2.5 million transactions.
- HyperEVMscan and L2BEAT identify it as Circle's CoreDepositWallet. This is the escrow that moves USDC between HyperEVM and HyperCore and serves deposits and withdrawals over CCTP. Its upgrade history starts on 18 Nov 2025.
- Its HyperCore ledger is a pass-through. Each USDC credit from the system address `0x2000…0000` is forwarded to the depositing user about 0.4 s later, at about 1,000 transfers a day, and the balance is near zero (7.8k USD).
- The second-largest sender, `0xf70da97812cb96acdf810712aa562db8dfa3dbef`, is the solver wallet of the Relay cross-chain bridge.
- The next three (`0xa822a9ce…`, `0x8dafbe89…`, `0x574bafce…`) are plain accounts, not contracts, each sending to 100–300 liquidated accounts; they are probably exchange hot wallets.

A transfer from any of these is a deposit, not funding by an identifiable party. Three earlier statements are withdrawn:

- The links between FARTCOIN Apr-08, XPL Apr-02, XPL Nov-01, FARTCOIN Aug-22 and XRP Aug-22 through `0x6b9e77…` do not exist; those accounts only deposited USDC the standard way after 18 Nov 2025.
- The low base rates on FARTCOIN and XPL reflect how users of those coins deposit, not common control.
- The funder criterion of the ring screen was driven by these channels.

`ring_screen.py` now treats as deposit channels:

- the CoreDepositWallet;
- the Relay solver;
- `0x2222…2222` and the `0x2000…` system addresses;
- every sender of at least 50 distinct accounts.

It records each account's channel (`ring_account_channels.csv`; deposits of the two flagged rings in `ring_deposits_detail.csv`).

**Effect:**

- Stage 1 drops from 43 to 14 clusters: the funder criterion goes from 38 to 4 clusters, while the young-account criterion (8) and the outflow criterion (4) are unchanged. No cluster gains the gate.
- The final flags are unchanged: FARTCOIN Apr-08 and XPL Apr-02, which now pass on account age (and outflow for XPL), and FARTCOIN Aug-22, which now passes on outflow alone.
- FARTCOIN Aug-22's flag therefore rests on 3.79 M USD sent to the HyperEVM bridge address in the 18 minutes before the liquidation, and on a run-up that is just under the threshold with 15-minute bins. It stays a weak lead.

**What stands for XPL Apr-02:**

- seven accounts created within 36 hours of the liquidation, each funded by a single deposit (two on 1 April, five on 2 April);
- 15.1 M USD of taker buying, 39% of XPL taker flow in the peak hour;
- a 48% run-up that reversed;
- 4.4 M USD withdrawn by all seven within five minutes, 35 minutes before a liquidation that went 94% to auto-deleveraging and left 0.6 M of bad debt.

The case for coordination now rests on timing, size and behaviour, not on a shared funder. Tracing who deposited would mean following each CCTP transfer back to its source chain. That is possible with public RPC data but was not done.

## Round 7 (2026-12-03): press check of the liquidation-search candidates, XPL Apr-02 scored, robustness

**XPL Apr-02 was reported.** Arkham posted on 3 April 2026 that seven coordinated accounts deposited 1.85 M USD,
pushed XPL up with leveraged longs, withdrew 4.63 M USD and gained about 2.78 M USD, leaving about 0.6 M USD of
losses to the HLP vault (CoinRemark, 3 Apr 2026, 04:12 UTC; CoinEdition via KuCoin, 3 Apr 2026). The data match:
seven accounts, 1.85 M deposited, 4.40 M withdrawn in [T-2h, T), net cash extracted 2.78 M, bad debt 0.61 M. The
earlier statement that the episode was "not reported" is wrong: the liquidation search recovered a press-reported
episode independently. It is now a fifth labelled episode and the fourth one that can be scored by the
account-level screens (Reservoir covers it).

**XPL Nov-01 was reported, without an allegation.** ChainCatcher (1 and 2 Nov 2026, citing on-chain posts by Naeven_
and by Quote Markets) reports 16 linked wallets, 12 of which withdrew about 2.0 M USD of margin before the drop,
and a loss of about 0.56 M USD to the HLP vault; the second article says the investigation found no direct evidence
that the wallets caused the crash. Our Stage 2 does not flag the cluster (run-up 7%).

**Account-level screens on XPL Apr-02** (`xpl_apr_benchmark.py`, XPL fills 26 Mar - 3 Apr 2026, 216 hours):
volume and net rank a labelled account first (median rank 1; false alarm 1.0% of 205 background hours); coinc
best rank 67 (background p <= 0.01 share 7.7%); pair best rank 26; counterparty concentration 13-22% (no trading
inside the ring). Age and size: six of the seven accounts traded >= 10k USD in 09:00-21:00 UTC on 2 April and rank 1-6 among the 10 accounts younger than a day. The alarm rule fires at every D in 5 of the 10 qualifying XPL coin-hours of 26 Mar - 3 Apr, all on ring accounts (4 of 7), first at 14:00 UTC on 1 April, about 31 hours before the liquidation. Episode-level recall at D = 3 is therefore 4 of 4 (one-sided 95% Clopper-Pearson lower bound 0.47).

**Robustness** (`robustness.py`): alarm-rule load at 1 M and D = 3 is 4.9 coin-hours a day (day bootstrap 95%
interval 3.4-6.8), 2.5 distinct young accounts a day; the size-only baseline (qualifying coin-hours) is 129 a day
(118-140). Thresholds of 0.5/2/5 M give 5.7/3.7/2.0 alarms a day at D = 3. Stage 2 grid (share 0.10-0.30,
run-up 0.10-0.30, reversal 0.3-0.7): XPL Apr-02 is flagged in 60 of 60 cells, FARTCOIN Apr-08 in 45, FARTCOIN
Aug-22 in 30; nothing else is ever flagged.

