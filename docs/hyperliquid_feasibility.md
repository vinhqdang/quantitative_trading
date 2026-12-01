# Feasibility check: labelled manipulation episodes in public Hyperliquid data

Checked on 2026-12-01, after the rejection by Computational Economics (see `submission/SUBMISSION_LOG.md`).

Question: can a new paper evaluate detectors of coordinated manipulation on **real account-level data with real (alleged) episodes**, instead of simulated rings? The check covers data access, whether the episodes are in the data, and whether the reported accounts can be found.

Extraction script: `experiments/hyperliquid/extract_events.py` (writes Parquet files outside the repository; raw data are not committed).

## Episodes and coverage

| episode | date (UTC) | reported mechanism | free account-level data | status |
|---|---|---|---|---|
| JELLY | 25–26 Mar 2025 | short placed by one account and dumped onto the liquidation vault (HLP) while linked accounts bought the spot token; perps delisted by validator vote | node trades with both counterparties, mirror on Hugging Face, 22 Mar–23 May 2025 | **in the data** |
| XPL (pre-launch perp) | 26 Aug 2025, 21:50 | a few wallets bought through a thin book, price from about 0.6 to 2.5 within minutes, shorts liquidated | node fills by block, mirror on Hugging Face, 27 Jul–10 Oct 2025, all hours of 26–28 Aug present | **in the data** |
| POPCAT | 12 Nov 2025, 15:51–15:58 | about 19 funded wallets built a leveraged long, removed the supporting bid, positions liquidated onto HLP | liquidation fills (Hydromancer Reservoir, CC BY 4.0); complete fills, orders with status and deposits of the ring accounts from Hyperliquid's public info API (the accounts are dormant); the market-wide fills of that day are only in requester-pays S3 or paid archives | **ring fully in the data; background of that day missing** |
| TST | July 2025 (day not found) | listed by the press as the third attack of 2025, no detail found | fills mirror starts 27 Jul | not located |
| FARTCOIN | April 2026 | four freshly funded wallets, long then forced ADL | Reservoir fills cover 18 Nov 2025–17 Nov 2026 (CC BY 4.0) | not yet checked |

Sources for the episodes are press and on-chain analysts (The Block, Cointelegraph, CoinDesk, Arkham, Lookonchain, PeckShield), not enforcement decisions. In a paper they must be called alleged, and labels must be stated as press-attributed.

## What the data show

**JELLY.** 30,462 account-fills, 327 accounts, 24–26 March (hours 10–14 of 24 March missing in the mirror; 25–26 March complete until delisting at 15:15 on 26 March). The two addresses named in the press are there: `0xde9593…` (294 fills, about 9.1 M USD, 25 Mar 09:46 to 26 Mar 13:03) and `0x20e8fd…` (382 fills, 5.2 M USD, from 26 Mar 12:53). The HLP liquidator sub-vault `0x2e3d94…` takes the large short, and delisting settlement appears as trades against the zero address. Trade direction tags mark liquidations (`LiquidatedMarket`, `LiquidatedCross`) and settlement.

**XPL.** 582,948 account-fills, 6,203 accounts, 26–28 August. The spike is at 26 Aug 21:50–21:55 UTC (high 2.50). The wallet named in the press, `0xb9c0…`, is the second-largest account by traded value (46 M USD). 10,974 liquidation fills on 2,187 accounts. Each fill carries the account's start position, closed PnL, fee and order identifier.

**POPCAT.** In the free liquidation file, about 27 accounts each held a long of 4.8 to 12.5 M POPCAT and were closed between 15:51:48 and 15:52:16 on 12 November, within 28 seconds; HLP's liquidator then took 21 M USD at 16:08. That is consistent with the reported ring and gives candidate labels from the public record alone.

The public info API (`userFillsByTime`, `historicalOrders`, `userNonFundingLedgerUpdates`) still returns the complete history of the 26 candidate accounts, because they have not traded since (script `experiments/hyperliquid/fetch_popcat_ring.py`): 11,410 fills, 795 order records with final status and 83 ledger rows. The funding is coordinated: five accounts receive small test deposits (100 to 1,050 USD) between 06:17 and 07:37, and 21 of the 26 accounts receive 130k to 178k USD each between 14:36 and 14:44 (the others 90k to 150k between 13:38 and 14:29), about 3.9 M USD in all. Buy walls at 0.21 of 1.4 to 1.9 M USD per order are placed between 15:24 and 15:33; funds are sent out of these accounts between 15:29 and 15:34, and the walls end as `marginCanceled` or `openInterestCapCanceled`; the liquidations follow at 15:51. The press reports 19 wallets; the 26 candidates are a superset to be checked against the analysts' lists.

Dune was checked as a source for the missing market-wide fills: its Hyperliquid tables are restricted to enterprise and trial accounts, and a free account is read-only (no query execution).

## Gaps and risks

1. **Fills, not order submissions.** The free mirrors hold executed trades for March and August. Orders and cancels (needed to see a bid wall being pulled, as reported for POPCAT) are in `replica_cmds` on the requester-pays bucket, and in the L4 file of Albers (2026) for December 2025 only. The earlier finding that the coincidence test must run on submissions (fills mirror each trade onto the counterparty) applies: on fills, use the signed taker side only.
2. **Licence.** The two `gionuibk` mirrors carry no licence. For a publication, download the same files from Hyperliquid's own `hl-mainnet-node-data` bucket (requester pays, a few GB for the needed days; cost to be confirmed before download), or use Reservoir (CC BY 4.0) where it covers the date.
3. **Few episodes.** Three located, two more to check. That supports a careful multi-case study and a benchmark, not tight estimates of detection rates. More episodes can come from the liquidation file (every account liquidated since 28 Jul 2025): clusters of fresh accounts with similar positions liquidated within seconds, like POPCAT, can be searched systematically, but those would be candidates, not labels.
4. **Type of manipulation.** These are attacks on the liquidation mechanism of a perp venue (squeeze, wall-pull, self-liquidation), not the slow pump of the Vietnamese cases. The paper would be about perp venues and transparent exchanges.
5. **Labels are allegations.** The reported addresses come from analysts; attribution of identity is unverified and is not needed. The paper must not name persons.

## Verdict

Feasible. Two episodes are fully in free data with the reported addresses identifiable, a third is identifiable from free liquidation data, and its full fills cost little to obtain. Before writing, the next steps are:

1. Background flow of the POPCAT day: either pay requester-pays S3 transfer (or a Dune trial) for that day, or use POPCAT on other days (Reservoir fills from 18 Nov 2025, CC BY 4.0) as the honest background.
2. Build the label sets: reported addresses, plus accounts linked by funding transfers (on-chain deposits), stated with their source.
3. Build the honest background for each episode: the same coin on non-event days, and other coins at the same hours, to measure the false-alarm rate of each detector on real flow.
4. Run the detectors (coincidence test with and without block jitter, position-cluster and funding-link heuristics, simple volume-share and price-impact screens) and report rank of the labelled accounts against the background.
