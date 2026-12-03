"""Case studies of the young-account liquidation candidates on Hyperliquid.

For each candidate in OUTDIR/liquidation_candidates_young.csv (matched to liq_clusters.parquet by coin, side and
start time within 1 s) this script builds a per-account and a per-candidate picture of the ring around the
cluster start T, so that a manipulation-like ring (freshly funded accounts that build one coordinated position,
pull funds out and get liquidated onto the HLP vault) can be told apart from ordinary traders losing in a move.
Two known episodes (POPCAT 2025-11-12, FARTCOIN 2026-04-08) are included as references.

The HLP liquidator sub-vault (0x2e3d94f0562703b25c83308a05046ddaf9a8dd14) is removed from every ring; its
liquidated notional is reported as hlp_liquidator_usd.

Sources
  liq_clusters.parquet, liq_cluster_accounts.parquet      from liquidation_clusters.py (DATADIR)
  Hydromancer Reservoir fills_perp/hyperliquid, daily      market fills (taker rows, every account's fills), read over
                                                           HTTPS with duckdb httpfs; only the candidate coin and the
                                                           columns in MARKET_COLS. Days from date(T-7d) to date(T),
                                                           plus T+1d when T is after 18:00 UTC, restricted to
                                                           2025-11-18 onwards (coverage start). Cached as
                                                           DATADIR/case_market/{coin}_{day}.parquet
  Hyperliquid info API (rate-limited through                ring account fills (userFillsByTime), ledger
  fetch_account_age.post)                                   (userNonFundingLedgerUpdates), orders (historicalOrders),
                                                           candles (candleSnapshot, 4h, coin and BTC). Cached as JSON in
                                                           DATADIR/case_cache/.

Windows (T = cluster start, UTC)
  Market build-up: [max(T-7d, 2025-11-18), T). market_window_partial is True when T-7d is before coverage (ZEC).
  Account API fills: [T-7d, T+1d). Ledger: [T-30d, T+2d). Orders: the latest 2000 orders; orders_window_covered is
  True when the oldest returned order is older than T-7d or fewer than 2000 orders came back (complete history).

Build-up (side-aligned)
  The opening side is buy for Long rings and sell for Short rings. opened_pre_usd is the notional on that side,
  bought_pre_usd and sold_pre_usd are the raw totals. Build-up fills are non-liquidation fills before T.
  If market fills cover the window, build-up comes from market fills (fills_source='market'); otherwise from API
  fills (fills_source='api'). When not truncated, the API fills are also reported (api_first_coin_fill_utc,
  api_opened_pre_usd, api_bought_pre_usd) and buildup_before_window flags API opening fills earlier than the market
  window start. api_fills_truncated is True when the API returned >= 10,000 fills, or when its earliest coin fill
  is later than the earliest market row of the account.

Prices
  Anchor price at t = VWAP of taker trades with ts in [t-60s, t); if none, the last trade before t. Anchors: T-12h,
  T-6h, T-1h, T-30m, T, T+1h, T+6h. Window max and min use 1-minute VWAP bins aligned to the window start and fully
  inside it (so no trade after the window end is used). The minute price series saved to DATADIR/case_market/ is
  for display only.

Synchronised activity
  last_wave: the largest set of ring accounts placing opening-side coin fills within any 120 s window in [T-60m, T).

Funders
  top_funder: inbound counterparty (liq_cluster_accounts, 7 days before T) of the most ring accounts, hubs included.
  top_funder_coin_base_rate: share of the accounts in other clusters of the same coin (liq_cluster_accounts rows)
  that the same funder funds. hub_funded_share: share of ring accounts with a transfer from a hub (funder of >= 50
  accounts in liq_cluster_accounts) in the 30 days before T, ledger based.

Liquidation absorption
  Counterparty rows of ring liquidation fills ([T, T+6h]) are classed by the counterparty row: 'adl' when
  direction is 'Auto-Deleveraging', 'hlp' when the address is the HLP liquidator sub-vault, otherwise 'book'.

Ledger and equity
  Handles transfers (send, spotTransfer, internalTransfer), withdraw, deposit, vaultDeposit (outflow),
  vaultWithdraw (inflow), accountClassTransfer (toPerp False = perp to spot) and liquidation (accountValue).
  equity_after_liq_usd is the accountValue of the first liquidation row at or after T-1h (within T+1d).
  bad_debt_usd is the sum of negative equity_after_liq_usd. net_cash_extracted_usd is outflows minus inflows
  (deposits, inbound transfers, vault withdrawals) in [T-30d, T).

Outputs (OUTDIR)
  case_studies_accounts.csv       one row per ring account
  case_studies_summary.csv        one row per candidate
  case_studies_counterparties.csv top 5 counterparties of ring build-up and top 3 of ring liquidations (role, class)
  DATADIR/case_market/price_{candidate}.parquet   1-minute VWAP series (display)
  DATADIR/case_studies.log        progress log

Usage: python experiments/hyperliquid/case_studies.py DATADIR OUTDIR
"""
import bisect
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_account_age as faa  # noqa: E402  rate-limited post(), load_json(), save_json()
import fetch_popcat_ring as fpr  # noqa: E402  paged() helper for time-ranged calls

fpr.info = faa.post  # paged() then uses the rate-limited, retrying POST

MINUTE = 60_000
HOUR = 3_600_000
DAY = 86_400_000
EPOCH = pd.Timestamp(0, tz="UTC")
WALL_MIN_USD = 250_000.0
ORDER_CAP = 2000  # historicalOrders returns at most this many (the latest) orders
API_FILL_CAP = 10_000  # userFillsByTime keeps about the most recent 10,000 fills per account
HUB_MIN_ACCOUNTS = 50  # a funder of at least this many accounts in liq_cluster_accounts is a hub
WAVE_MS = 120_000
WAVE_LOOKBACK_MS = HOUR
HLP_LIQUIDATOR = "0x2e3d94f0562703b25c83308a05046ddaf9a8dd14"
ADL_DIRECTION = "Auto-Deleveraging"
MARKET_FIRST_DAY = date(2025, 11, 18)
MARKET_FIRST_MS = int(pd.Timestamp("2025-11-18", tz="UTC").value // 1_000_000)
HF_URL = ("https://huggingface.co/datasets/Hydromancer/hyperliquid-reservoir/resolve/main/"
          "fills_perp/hyperliquid/fills_perp_hyperliquid_{day}.parquet")
MARKET_COLS = ("coin, price::DOUBLE AS price, size::DOUBLE AS size, side, timestamp, direction, "
               "realized_pnl::DOUBLE AS realized_pnl, trade_id, fee::DOUBLE AS fee, address, crossed, "
               "start_position::DOUBLE AS start_position, is_liquidation, order_id")
TRANSFER_KINDS = {"send", "spotTransfer", "internalTransfer"}
VAULT_KINDS = {"vaultDeposit", "vaultWithdraw"}
REFERENCE = {("POPCAT", "Long", "2025-11-12"), ("FARTCOIN", "Long", "2026-04-08")}
LOG_PATH = None
ACCOUNT_COLS = ["candidate", "coin", "side", "address", "young", "age_days", "first_ledger_utc",
                "first_deposit_utc", "first_deposit_ms", "first_funding_utc", "first_funding_ms",
                "deposited_pre30d_usd", "received_transfers_pre30d_usd", "inbound_transfer_sources",
                "out_pre6h_usd", "out_post2d_usd", "moved_to_spot_pre6h_usd", "moved_to_spot_post2d_usd",
                "out_pre30d_usd", "inflow_pre30d_usd", "net_cash_extracted_usd", "equity_after_liq_usd",
                "fills_source", "market_window_start_utc", "market_window_partial", "buildup_before_window",
                "market_pre_count", "api_pre_count",
                "api_fills_n", "api_fills_truncated", "api_first_coin_fill_utc", "api_opened_pre_usd",
                "api_bought_pre_usd", "first_fill_utc", "first_fill_ms", "build_hours", "opened_pre_usd",
                "bought_pre_usd", "sold_pre_usd", "taker_share_opening", "n_other_coins",
                "realized_pnl_coin_usd", "liquidated_coin_usd", "wall_orders_placed", "wall_orders_canceled",
                "orders_total", "orders_oldest_utc", "orders_window_covered", "hub_funded", "hub_funders",
                "error"]


def log(msg):
    line = f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S} {msg}"
    print(line, flush=True)
    if LOG_PATH is not None:
        with LOG_PATH.open("a") as f:
            f.write(line + "\n")


def iso(ms):
    if ms is None or (isinstance(ms, float) and np.isnan(ms)):
        return None
    return pd.Timestamp(int(ms), unit="ms", tz="UTC").strftime("%Y-%m-%d %H:%M:%S")


def ms_of(ts):
    return pd.Timestamp(ts).value // 1_000_000


def opening(side):
    """(API side code, market side) of the opening fills of a ring on this side."""
    return ("B", "buy") if side == "Long" else ("A", "sell")


# ---------------------------------------------------------------- inputs and candidate matching

def load_candidates(out, cl):
    csv = pd.read_csv(out / "liquidation_candidates_young.csv")
    cands = []
    for r in csv.itertuples(index=False):
        ts = pd.Timestamp(r.start_utc)
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        m = cl[(cl.coin == r.coin) & (cl.side == r.side)
               & ((cl.start_utc - ts).abs() <= pd.Timedelta(seconds=1))]
        if len(m) != 1:
            raise SystemExit(f"candidate {r.coin} {r.side} {r.start_utc}: {len(m)} matching clusters")
        c = m.iloc[0]
        T = ms_of(c.start_utc)
        day = pd.Timestamp(T, unit="ms", tz="UTC").strftime("%Y-%m-%d")
        cid = f"{r.coin}_{r.side}_{pd.Timestamp(T, unit='ms', tz='UTC'):%Y%m%d_%H%M}"
        cands.append(dict(id=cid, coin=r.coin, side=r.side, T=T, cluster_id=c.cluster_id,
                          liq_usd=float(c.liq_usd), reference=(r.coin, r.side, day) in REFERENCE))
    return cands


def market_days(T):
    """Days needed for [T-7d, T+6h] (T+1d only when T is after 18:00 UTC)."""
    t = pd.Timestamp(T, unit="ms", tz="UTC")
    d0 = (t - pd.Timedelta(days=7)).date()
    d1 = t.date()
    if t > t.normalize() + pd.Timedelta(hours=18):
        d1 = (t + pd.Timedelta(days=1)).date()
    return [d0 + timedelta(days=k) for k in range((d1 - d0).days + 1)]


def load_market(con, d, coin, days):
    """Daily Reservoir fills for one coin, cached. Days before the coverage start are skipped.
    Returns None when no covered day exists or a covered day fails to load."""
    frames, failed = [], False
    for day in days:
        if day < MARKET_FIRST_DAY:
            continue
        p = d / "case_market" / f"{coin}_{day}.parquet"
        if p.exists():
            frames.append(pd.read_parquet(p))
            continue
        url = HF_URL.format(day=day)
        try:
            df = con.sql(f"SELECT {MARKET_COLS} FROM read_parquet('{url}') WHERE coin = '{coin}'").fetchdf()
        except Exception as e:  # keep going; the candidate falls back to API fills
            log(f"  market {coin} {day}: load failed: {e!r}")
            failed = True
            continue
        df.to_parquet(p, index=False)
        log(f"  market {coin} {day}: {len(df)} rows cached")
        frames.append(df)
    if failed or not frames:
        return None
    m = pd.concat(frames, ignore_index=True)
    m["ts"] = ((pd.to_datetime(m.timestamp, utc=True) - EPOCH) // pd.Timedelta(1, "ms")).astype("int64")
    m["address"] = m.address.astype(str).str.lower()
    m["crossed"] = m.crossed.astype(bool)
    m["is_liquidation"] = m.is_liquidation.astype(bool)
    m["price"] = m.price.astype(float)
    m["size"] = m["size"].astype(float)
    m["notional"] = m.price * m["size"]
    m["direction"] = m.direction.fillna("").astype(str)
    return m.sort_values("ts").reset_index(drop=True)


# ---------------------------------------------------------------- API data with caches

def get_paged(d, addr, kind, body, start, end):
    """Time-ranged call, cached per account; a cache is reused when its window covers [start, end)."""
    p = d / "case_cache" / f"{addr}_{kind}.json"
    c = faa.load_json(p)
    if c is None or c["start"] > start or c["end"] < end:
        lo, hi = (min(start, c["start"]), max(end, c["end"])) if c else (start, end)
        rows = fpr.paged({**body, "user": addr}, lo, hi)
        c = {"user": addr, "start": lo, "end": hi, "rows": rows}
        faa.save_json(p, c)
    return c["rows"]


def get_orders(d, addr):
    p = d / "case_cache" / f"{addr}_orders.json"
    c = faa.load_json(p)
    if c is None:
        rows = faa.post({"type": "historicalOrders", "user": addr})
        c = {"user": addr, "rows": rows}
        faa.save_json(p, c)
    return c["rows"]


def get_candles(d, coin, T):
    p = d / "case_cache" / f"candles_{coin}_{T}.json"
    c = faa.load_json(p)
    if c is None:
        c = faa.post({"type": "candleSnapshot",
                      "req": {"coin": coin, "interval": "4h", "startTime": T - 3 * DAY, "endTime": T + 3 * DAY}})
        if not isinstance(c, list):
            raise RuntimeError(f"candleSnapshot {coin} {T}: {str(c)[:200]}")
        faa.save_json(p, c)
    return c


def bar_return(candles, T):
    for b in candles:
        if int(b["t"]) <= T <= int(b["T"]):
            return float(b["c"]) / float(b["o"]) - 1.0
    return np.nan


# ---------------------------------------------------------------- per-account features

def fills_df(rows):
    recs = [(r["coin"], float(r["px"]), float(r["sz"]), r["side"], int(r["time"]),
             float(r.get("closedPnl") or 0), float(r.get("fee") or 0), bool(r.get("crossed")),
             r.get("liquidation") is not None, str(r.get("tid")), str(r.get("oid")))
            for r in rows]
    df = pd.DataFrame(recs, columns=["coin", "px", "sz", "side", "time", "closed_pnl", "fee",
                                     "crossed", "liq", "tid", "oid"])
    df = df.drop_duplicates(["tid", "oid", "side", "coin"])
    df = df.astype({"time": "int64", "crossed": bool, "liq": bool, "px": float, "sz": float,
                    "closed_pnl": float, "fee": float})
    df["notional"] = df.px * df.sz
    return df


def ledger_df(rows, addr):
    recs = []
    for r in rows:
        dl = r.get("delta") or {}
        kind = dl.get("type")
        user = str(dl.get("user") or "").lower()
        dest = str(dl.get("destination") or "").lower()
        dex = str(dl.get("destinationDex") or "").lower()
        if kind == "vaultWithdraw":
            dest = str(dl.get("vault") or "").lower()
            v = dl.get("netWithdrawnUsd") or dl.get("requestedUsd")
        elif kind == "vaultDeposit":
            dest = str(dl.get("vault") or "").lower()
            v = dl.get("usdc")
        else:
            v = next((dl[k] for k in ("usdcValue", "usdc", "amount") if dl.get(k) not in (None, "")), None)
        val = float(v) if v not in (None, "") else 0.0
        equity = float(dl["accountValue"]) if kind == "liquidation" and dl.get("accountValue") not in (None, "") \
            else np.nan
        recs.append((int(r["time"]), kind, user, dest, dex, val, dl.get("toPerp"), equity))
    df = pd.DataFrame(recs, columns=["time", "kind", "user", "dest", "dest_dex", "value", "to_perp", "equity"])
    df = df.astype({"time": "int64", "value": float, "equity": float})
    transfer = df.kind.isin(TRANSFER_KINDS)
    vault = df.kind.isin(VAULT_KINDS)
    df["inbound_transfer"] = transfer & (df.dest == addr) & (df.user != addr) & (df.user != "")
    df["inbound"] = df.inbound_transfer | (df.kind == "vaultWithdraw")
    df["outbound"] = (df.kind == "withdraw") | (transfer & (df.user == addr) & (df.dest != addr)) \
        | (df.kind == "vaultDeposit")
    # perp to spot: self-addressed send with destinationDex spot, or accountClassTransfer with toPerp False
    df["to_spot"] = ((df.kind == "send") & (df.user == addr) & (df.dest == addr) & (df.dest_dex == "spot")) \
        | ((df.kind == "accountClassTransfer") & df.to_perp.apply(lambda x: x is False))
    df["cp"] = np.where(df.inbound_transfer, df.user,
                        np.where(vault, df.dest, np.where(df.outbound & transfer, df.dest, "")))
    return df


def orders_df(rows):
    recs = []
    for x in rows:
        o = x.get("order") or {}
        recs.append((o.get("coin"), o.get("side"), float(o.get("limitPx") or 0), float(o.get("origSz") or 0),
                     int(o.get("timestamp") or 0), str(x.get("status") or ""), int(x.get("statusTimestamp") or 0)))
    df = pd.DataFrame(recs, columns=["coin", "side", "px", "sz", "placed", "status", "status_time"])
    df = df.astype({"placed": "int64", "status_time": "int64", "px": float, "sz": float})
    return df


def market_account(M, addr, T, ws_ms, open_mkt):
    """Build-up and PnL features of one account from the covered market fills (coin only)."""
    mine = M[M.address == addr]
    b = mine[~mine.is_liquidation & (mine.ts < T) & (mine.ts >= ws_ms)]
    op = b[b.side == open_mkt]
    on = op.notional.sum()
    return dict(
        first=int(op.ts.min()) if len(op) else None,
        opened=on,
        bought=b[b.side == "buy"].notional.sum(),
        sold=b[b.side == "sell"].notional.sum(),
        taker=(op[op.crossed].notional.sum() / on) if on > 0 else np.nan,
        realized=mine.realized_pnl.sum() - mine.fee.sum(),
        liq=mine[mine.is_liquidation].notional.sum(),
        first_any=int(mine.ts.min()) if len(mine) else None,
        pre_count=int(((mine.ts >= ws_ms) & (mine.ts < T)).sum()),
        events=[(int(t), addr, float(n)) for t, n in zip(op.ts[op.ts >= T - WAVE_LOOKBACK_MS],
                                                          op.notional[op.ts >= T - WAVE_LOOKBACK_MS])],
    )


def account_row(cand, base, fills_rows, ledger_rows, orders_rows, M, ws_ms, partial):
    """One row per ring account. Returns (row, wave events) where events are (ts, address, notional)
    of opening-side fills in [T-60m, T)."""
    T, coin, addr = cand["T"], cand["coin"], base["address"]
    open_api, open_mkt = opening(cand["side"])
    f = fills_df(fills_rows)
    win = f[(f.time >= T - 7 * DAY) & (f.time < T + DAY)]
    cw = win[win.coin == coin]
    pre = cw[(cw.time < T) & ~cw.liq]
    api_op = pre[pre.side == open_api]
    api_n = len(fills_rows)
    api_coin_earliest = int(cw.time.min()) if len(cw) else None
    api_first = int(api_op.time.min()) if len(api_op) else None

    if M is not None:
        mk = market_account(M, addr, T, ws_ms, open_mkt)
        source = "market"
        api_pre_count = int(((cw.time >= ws_ms) & (cw.time < T)).sum())
        # truncated: the API hit its cap, misses the earliest market fill, or has fewer fills than the market
        # rows in the window (the API can return a partial history well below the cap)
        truncated = bool(api_n >= API_FILL_CAP or (
            mk["first_any"] is not None and (api_coin_earliest is None or api_coin_earliest > mk["first_any"]))
            or api_pre_count < mk["pre_count"])
        before = bool((not truncated) and api_first is not None and api_first < ws_ms)
        build = dict(first=mk["first"], opened=mk["opened"], bought=mk["bought"], sold=mk["sold"],
                     taker=mk["taker"], realized=mk["realized"], liq=mk["liq"], start=ws_ms,
                     events=mk["events"])
        mws = iso(ws_ms)
        mpartial = bool(partial)
    else:
        source = "api"
        truncated = bool(api_n >= API_FILL_CAP)
        before, mws, mpartial = None, None, None
        api_on = api_op.notional.sum()
        build = dict(
            first=api_first, opened=api_on, bought=pre[pre.side == "B"].notional.sum(),
            sold=pre[pre.side == "A"].notional.sum(),
            taker=(api_op[api_op.crossed].notional.sum() / api_on) if api_on > 0 else np.nan,
            realized=cw.closed_pnl.sum() - cw.fee.sum(), liq=cw[cw.liq].notional.sum(), start=T - 7 * DAY,
            events=[(int(t), addr, float(n)) for t, n in zip(api_op.time, api_op.notional)
                    if t >= T - WAVE_LOOKBACK_MS])
    first_fill = build["first"]

    L = ledger_df(ledger_rows, addr)
    w30 = (L.time >= T - 30 * DAY) & (L.time < T)
    dep_window = L[(L.kind == "deposit") & w30]
    inb_window = L[L.inbound_transfer & w30]
    out_pre = L[L.outbound & (L.time >= T - 6 * HOUR) & (L.time < T)]
    out_post = L[L.outbound & (L.time >= T) & (L.time <= T + 2 * DAY)]
    out_30 = L[L.outbound & w30]
    inflow_30 = L[((L.kind == "deposit") | L.inbound) & w30]
    spot_pre = L[L.to_spot & (L.time >= T - 6 * HOUR) & (L.time < T)]
    spot_post = L[L.to_spot & (L.time >= T) & (L.time <= T + 2 * DAY)]
    dep_before = L[(L.kind == "deposit") & (L.time < T)]
    first_dep = int(dep_before.time.min()) if len(dep_before) else base["first_deposit_ms"]
    fund_before = L[(L.kind == "deposit") | L.inbound_transfer]
    fund_before = fund_before[fund_before.time < T]
    first_fund = int(fund_before.time.min()) if len(fund_before) else None
    liq_rows = L[(L.kind == "liquidation") & (L.time >= T - HOUR) & (L.time < T + DAY)]
    equity = float(liq_rows.equity.iloc[0]) if len(liq_rows) and pd.notna(liq_rows.equity.iloc[0]) else np.nan

    O = orders_df(orders_rows)
    wall = O[(O.coin == coin) & (O.placed >= T - 6 * HOUR) & (O.placed < T)
             & (O.px * O.sz >= WALL_MIN_USD)]
    wall_cancel = wall.status.str.contains("anceled", na=False) & (wall.status_time < T)
    oldest = int(O.placed.min()) if len(O) else None

    row = dict(
        candidate=cand["id"], coin=coin, side=cand["side"], address=addr,
        young=base["young"], age_days=base["age_days"],
        first_ledger_utc=iso(base["first_ledger_ms"]),
        first_deposit_utc=iso(first_dep),
        first_deposit_ms=first_dep if first_dep is not None else np.nan,
        first_funding_utc=iso(first_fund),
        first_funding_ms=first_fund if first_fund is not None else np.nan,
        deposited_pre30d_usd=dep_window.value.sum(),
        received_transfers_pre30d_usd=inb_window.value.sum(),
        inbound_transfer_sources=json.dumps(sorted(set(inb_window.cp) - {""})),
        out_pre6h_usd=out_pre.value.sum(),
        out_post2d_usd=out_post.value.sum(),
        moved_to_spot_pre6h_usd=spot_pre.value.sum(),
        moved_to_spot_post2d_usd=spot_post.value.sum(),
        out_pre30d_usd=out_30.value.sum(),
        inflow_pre30d_usd=inflow_30.value.sum(),
        net_cash_extracted_usd=out_30.value.sum() - inflow_30.value.sum(),
        equity_after_liq_usd=equity,
        fills_source=source,
        market_window_start_utc=mws,
        market_window_partial=mpartial,
        buildup_before_window=before,
        api_fills_n=api_n,
        api_fills_truncated=truncated,
        market_pre_count=mk["pre_count"] if M is not None else np.nan,
        api_pre_count=api_pre_count if M is not None else np.nan,
        api_first_coin_fill_utc=iso(api_first),
        api_opened_pre_usd=api_op.notional.sum(),
        api_bought_pre_usd=pre[pre.side == "B"].notional.sum(),
        first_fill_utc=iso(first_fill),
        first_fill_ms=first_fill if first_fill is not None else np.nan,
        build_hours=(T - first_fill) / HOUR if first_fill is not None else np.nan,
        opened_pre_usd=build["opened"],
        bought_pre_usd=build["bought"],
        sold_pre_usd=build["sold"],
        taker_share_opening=build["taker"],
        n_other_coins=int(win[win.coin != coin].coin.nunique()),
        realized_pnl_coin_usd=build["realized"],
        liquidated_coin_usd=build["liq"],
        wall_orders_placed=len(wall),
        wall_orders_canceled=int(wall_cancel.sum()),
        orders_total=len(O),
        orders_oldest_utc=iso(oldest),
        orders_window_covered=bool((oldest is not None and oldest < T - 7 * DAY) or len(O) < ORDER_CAP),
        error=base.get("error"),
    )
    return row, build["events"]


def last_wave(events):
    """Largest set of distinct ring accounts with opening fills inside one 120 s window in [T-60m, T)."""
    if not events:
        return dict(n=0, start=None, notional=0.0, span_s=np.nan)
    ev = sorted(events)
    ts = [e[0] for e in ev]
    best = (0, 0.0, None, None)
    for i in range(len(ev)):
        j = bisect.bisect_left(ts, ts[i] + WAVE_MS)
        sub = ev[i:j]
        n = len({e[1] for e in sub})
        notional = sum(e[2] for e in sub)
        if (n, notional) > (best[0], best[1]):
            best = (n, notional, ts[i], ts[j - 1])
    return dict(n=best[0], start=best[2], notional=best[1], span_s=(best[3] - best[2]) / 1000.0)


# ---------------------------------------------------------------- market features

def counterparties(M, rows, ring):
    """Non-ring counterparty of each ring row (joined on trade_id), with its class.
    class: 'adl' if the counterparty row's direction is Auto-Deleveraging, 'hlp' if it is the HLP liquidator
    sub-vault, otherwise 'book'."""
    trades = rows.drop_duplicates("trade_id")[["trade_id", "notional"]]
    others = M[M.trade_id.isin(set(trades.trade_id)) & ~M.address.isin(ring)]
    others = others.drop_duplicates("trade_id")[["trade_id", "address", "direction"]]
    others = others.assign(cls=np.where(others.direction == ADL_DIRECTION, "adl",
                                        np.where(others.address == HLP_LIQUIDATOR, "hlp", "book")))
    j = trades.merge(others[["trade_id", "address", "cls"]].rename(columns={"address": "counterparty"}),
                     on="trade_id", how="left")
    unmatched = int(j.counterparty.isna().sum())
    j = j.dropna(subset=["counterparty"])
    g = (j.groupby(["counterparty", "cls"])
         .agg(notional_usd=("notional", "sum"), n_trades=("trade_id", "nunique")).reset_index())
    tot = j.notional.sum()
    shares = {c: (j.loc[j.cls == c, "notional"].sum() / tot if tot > 0 else np.nan) for c in ("adl", "hlp", "book")}
    return g, trades.notional.sum(), unmatched, shares


def px_anchor(tsv, cn, cs, pr, t):
    """VWAP of taker trades with ts in [t-60s, t); fallback: last trade before t."""
    lo = np.searchsorted(tsv, t - MINUTE, side="left")
    hi = np.searchsorted(tsv, t, side="left")
    if hi > lo and cs[hi] - cs[lo] > 0:
        return (cn[hi] - cn[lo]) / (cs[hi] - cs[lo])
    if hi > 0:
        return float(pr[hi - 1])
    return np.nan


def bin_vwaps(tsv, cn, cs, a, b):
    """1-minute VWAP bins aligned to a, each ending at or before b (a partial last minute is dropped)."""
    n = (b - a) // MINUTE
    edges = a + np.arange(n, dtype=np.int64) * MINUTE
    lo = np.searchsorted(tsv, edges, side="left")
    hi = np.searchsorted(tsv, edges + MINUTE, side="left")
    dn, ds = cn[hi] - cn[lo], cs[hi] - cs[lo]
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(ds > 0, dn / ds, np.nan)


def market_metrics(M, cand, ring):
    T, coin = cand["T"], cand["coin"]
    tr = M[M.crossed].sort_values("ts")  # one taker row per trade
    tsv = tr.ts.values.astype(np.int64)
    cn = np.concatenate([[0.0], np.cumsum(tr.notional.values)])
    cs = np.concatenate([[0.0], np.cumsum(tr["size"].values)])
    pr = tr.price.values
    m = {}

    # display series: 1-minute VWAP bins (for the saved parquet only)
    edges = (T - DAY) // MINUTE * MINUTE + np.arange(2 * 24 * 60, dtype=np.int64) * MINUTE
    vw = bin_vwaps(tsv, cn, cs, edges[0], edges[-1] + MINUTE)
    series = pd.DataFrame({"minute_utc": pd.to_datetime(edges, unit="ms", utc=True), "vwap": vw})
    m["series"] = series.dropna()

    anc = {k: px_anchor(tsv, cn, cs, pr, T + off) for k, off in
           [("m12", -12 * HOUR), ("m6", -6 * HOUR), ("m1", -HOUR), ("m30", -30 * MINUTE), ("0", 0),
            ("p1", HOUR), ("p6", 6 * HOUR)]}
    m["ret_pre_12h"] = anc["0"] / anc["m12"] - 1
    m["ret_pre_6h"] = anc["0"] / anc["m6"] - 1
    m["ret_pre_1h"] = anc["0"] / anc["m1"] - 1
    m["ret_post_1h"] = anc["p1"] / anc["0"] - 1
    m["ret_post_6h"] = anc["p6"] / anc["0"] - 1
    m["ret_T6h_vs_Tm12h"] = anc["p6"] / anc["m12"] - 1
    v12 = bin_vwaps(tsv, cn, cs, T - 12 * HOUR, T)
    m["max_ret_pre_12h"] = np.nanmax(v12) / anc["m12"] - 1 if np.isfinite(v12).any() else np.nan
    v30 = bin_vwaps(tsv, cn, cs, T - 30 * MINUTE, T + 30 * MINUTE)
    m["max_ret_pm30m"] = np.nanmax(v30) / anc["m30"] - 1 if np.isfinite(v30).any() else np.nan
    m["min_ret_pm30m"] = np.nanmin(v30) / anc["m30"] - 1 if np.isfinite(v30).any() else np.nan

    # ring share of taker notional, hour by hour over [T-12h, T)
    hourly = []
    for k in range(12):
        t0 = T - 12 * HOUR + k * HOUR
        w = tr[(tr.ts >= t0) & (tr.ts < t0 + HOUR)]
        tot = w.notional.sum()
        ring_n = w[w.address.isin(ring)].notional.sum()
        hourly.append(dict(hour_utc=iso(t0), ring_share=ring_n / tot if tot > 0 else np.nan, total_usd=tot))
    hs = pd.DataFrame(hourly)
    if hs.ring_share.notna().any():
        i = hs.ring_share.idxmax()
        m["ring_share_max_hour"] = hs.ring_share[i]
        m["ring_share_max_hour_utc"] = hs.hour_utc[i]
    else:
        m["ring_share_max_hour"], m["ring_share_max_hour_utc"] = np.nan, None
    m["ring_share_hourly"] = json.dumps(hourly)

    # ring net bought taker notional over [T-12h, T) as a share of all taker buying
    w12 = tr[(tr.ts >= T - 12 * HOUR) & (tr.ts < T)]
    buy_tot = w12[w12.side == "buy"].notional.sum()
    rb = w12[w12.address.isin(ring)]
    ring_net = rb[rb.side == "buy"].notional.sum() - rb[rb.side == "sell"].notional.sum()
    m["ring_taker_net_bought_usd_12h"] = ring_net
    m["ring_net_share_of_taker_buy_12h"] = ring_net / buy_tot if buy_tot > 0 else np.nan

    # ring share of market notional over [T-24h, T), each trade once (taker rows)
    w24 = tr[(tr.ts >= T - DAY) & (tr.ts < T)]
    tot24 = w24.notional.sum()
    m["ring_share_mkt_24h"] = w24[w24.address.isin(ring)].notional.sum() / tot24 if tot24 > 0 else np.nan

    # ring build-up counterparties: ring rows on the opening side, not liquidations, [T-24h, T)
    bs = "buy" if cand["side"] == "Long" else "sell"
    bu = M[M.address.isin(ring) & (M.ts >= T - DAY) & (M.ts < T) & ~M.is_liquidation & (M.side == bs)]
    cp_b, tot_b, un_b, _ = counterparties(M, bu, ring)
    cp_b["share_of_ring_buildup"] = cp_b.notional_usd / tot_b if tot_b > 0 else np.nan
    cp_b.insert(0, "role", "buildup")
    cp_b = cp_b.sort_values("notional_usd", ascending=False).head(5)
    m["buildup_unmatched"] = un_b

    # ring liquidations: ring rows with is_liquidation, [T, T+6h]
    lq = M[M.address.isin(ring) & M.is_liquidation & (M.ts >= T) & (M.ts <= T + 6 * HOUR)]
    cp_l, tot_l, un_l, shares = counterparties(M, lq, ring)
    cp_l["share_of_ring_liquidation"] = cp_l.notional_usd / tot_l if tot_l > 0 else np.nan
    cp_l.insert(0, "role", "liquidation")
    cp_l = cp_l.sort_values("notional_usd", ascending=False).head(3)
    m["liq_adl_share"], m["liq_hlp_share"], m["liq_book_share"] = shares["adl"], shares["hlp"], shares["book"]
    m["liquidation_unmatched"] = un_l
    m["counterparties"] = pd.concat([cp_b, cp_l], ignore_index=True)
    return m


# ---------------------------------------------------------------- hubs and funders

def hub_counts(acc_all):
    """Funders that appear as inbound counterparty of distinct accounts in liq_cluster_accounts."""
    seen = {}
    for addr, lst in zip(acc_all.address, acc_all.inbound_counterparties):
        if not isinstance(lst, str):
            continue
        for cp in json.loads(lst):
            seen.setdefault(cp.lower(), set()).add(addr)
    return {cp: len(v) for cp, v in seen.items()}


def top_funder_stats(acc_all, ring_df, cid, coin):
    """top funder of the ring (7-day inbound counterparties of liq_cluster_accounts) and its base rate among
    the accounts of other clusters of the same coin. Rows are (cluster, account) pairs."""
    counts = {}
    for lst in ring_df.inbound_counterparties.fillna("[]"):
        for cp in set(json.loads(lst)):
            counts[cp.lower()] = counts.get(cp.lower(), 0) + 1
    if not counts:
        return dict(top_funder=None, top_funder_n=0, top_funder_ring_share=np.nan,
                    top_funder_coin_base_rate=np.nan, top_funder_base_n=0, top_funder_base_total=0)
    top, n = max(counts.items(), key=lambda kv: (kv[1], kv[0]))
    others = acc_all[(acc_all.coin == coin) & (acc_all.cluster_id != cid)]
    funded = others.inbound_counterparties.fillna("[]").apply(lambda s: top in [x.lower() for x in json.loads(s)])
    nb, tb = int(funded.sum()), len(others)
    return dict(top_funder=top, top_funder_n=n, top_funder_ring_share=n / len(ring_df),
                top_funder_coin_base_rate=nb / tb if tb else np.nan, top_funder_base_n=nb,
                top_funder_base_total=tb)


def last_wave_fields(events):
    w = last_wave(events)
    return dict(last_wave_n_accounts=w["n"], last_wave_start_utc=iso(w["start"]),
                last_wave_notional_usd=w["notional"], last_wave_span_s=w["span_s"])


# ---------------------------------------------------------------- driver

def main(d, out):
    global LOG_PATH
    LOG_PATH = d / "case_studies.log"
    for sub in ("case_cache", "case_market"):
        (d / sub).mkdir(exist_ok=True)
    log(f"case_studies start: DATADIR={d} OUTDIR={out}")

    cl = pd.read_parquet(d / "liq_clusters.parquet")
    acc_all = pd.read_parquet(d / "liq_cluster_accounts.parquet")
    acc_all["address"] = acc_all.address.str.lower()
    counts = hub_counts(acc_all)
    hubs = {cp for cp, n in counts.items() if n >= HUB_MIN_ACCOUNTS}
    log(f"hubs (funder of >= {HUB_MIN_ACCOUNTS} accounts in liq_cluster_accounts): "
        + ", ".join(f"{cp} ({counts[cp]})" for cp in sorted(hubs, key=lambda c: -counts[c])))
    cands = load_candidates(out, cl)
    log(f"{len(cands)} candidates matched to clusters")

    con = duckdb.connect()
    con.sql("INSTALL httpfs; LOAD httpfs;")

    acc_rows, sum_rows, cp_rows, errors = [], [], [], []
    for cand in cands:
        T, coin, cid = cand["T"], cand["coin"], cand["cluster_id"]
        full = acc_all[acc_all.cluster_id == cid]
        hlp = full[full.address == HLP_LIQUIDATOR]
        hlp_usd = float(hlp.ep_liq_usd.sum())
        ring_df = full[full.address != HLP_LIQUIDATOR].copy()
        ring = set(ring_df.address)
        n_acc = len(ring_df)
        n_young = int(ring_df.young.fillna(False).astype(bool).sum())
        ring_liq = float(ring_df.ep_liq_usd.sum())
        log(f"== {cand['id']} T={iso(T)} ring={n_acc} (HLP liquidator removed: {len(hlp)}, "
            f"{hlp_usd:,.0f} USD) young={n_young} reference={cand['reference']}")

        # market fills first: they drive the build-up features when they cover the window
        M, ws_ms, partial = None, None, None
        days = market_days(T)
        M = load_market(con, d, coin, days)
        if M is None:
            log("  market_fills=False (no covered day, or a covered day failed to load)")
        else:
            ws_ms = max(T - 7 * DAY, MARKET_FIRST_MS)
            partial = bool(T - 7 * DAY < MARKET_FIRST_MS)
            log(f"  market window {iso(ws_ms)} to {iso(T)} partial={partial}")

        rows, events = [], []
        for base in ring_df.to_dict("records"):
            addr = base["address"]
            base["young"] = bool(base["young"]) if pd.notna(base["young"]) else None
            try:
                fr = get_paged(d, addr, "fills", {"type": "userFillsByTime", "aggregateByTime": False},
                               T - 7 * DAY, T + DAY)
                lr = get_paged(d, addr, "ledger", {"type": "userNonFundingLedgerUpdates"},
                               T - 30 * DAY, T + 2 * DAY)
                orr = get_orders(d, addr)
                row, ev = account_row(cand, base, fr, lr, orr, M, ws_ms, partial)
                events += ev
            except Exception as e:
                errors.append((cand["id"], addr, repr(e)))
                log(f"  ERROR account {addr}: {e!r}")
                row = dict(candidate=cand["id"], coin=coin, side=cand["side"], address=addr,
                           young=base["young"], age_days=base["age_days"], error=repr(e))
            srcs = set(json.loads(row.get("inbound_transfer_sources") or "[]"))
            row["hub_funders"] = json.dumps(sorted(srcs & hubs))
            row["hub_funded"] = bool(srcs & hubs)
            rows.append(row)
        acc_rows += rows
        A = pd.DataFrame(rows).reindex(columns=ACCOUNT_COLS)
        log(f"  accounts done: {len(rows)} (errors {A.error.notna().sum()}; "
            f"fills_source={A.fills_source.value_counts().to_dict()}; "
            f"api_truncated={int(A.api_fills_truncated.fillna(False).astype(bool).sum())})")

        mk = market_metrics(M, cand, ring) if M is not None else None
        if mk is not None:
            mk["series"].to_parquet(d / "case_market" / f"price_{cand['id']}.parquet", index=False)
            cp_rows += mk["counterparties"].assign(candidate=cand["id"]).to_dict("records")

        try:
            cc = get_candles(d, coin, T)
            cb = get_candles(d, "BTC", T)
            coin_ret, btc_ret = bar_return(cc, T), bar_return(cb, T)
        except Exception as e:
            errors.append((cand["id"], "candles", repr(e)))
            log(f"  ERROR candles: {e!r}")
            coin_ret = btc_ret = np.nan

        def mv(k):
            return mk[k] if mk is not None else np.nan

        fd = A.loc[A.young == True, "first_deposit_ms"].dropna()  # noqa: E712
        dep_span = (fd.max() - fd.min()) / MINUTE if len(fd) >= 2 else np.nan
        fu = A.loc[A.young == True, "first_funding_ms"].dropna()  # noqa: E712
        fund_span = (fu.max() - fu.min()) / MINUTE if len(fu) >= 2 else np.nan
        ff = A.first_fill_ms.dropna()
        bu_span = (ff.max() - ff.min()) / MINUTE if len(ff) >= 2 else np.nan
        share_24 = float((A.build_hours < 24).sum()) / n_acc if n_acc else np.nan
        funders = {}
        for addr, lst in zip(A.address, A.inbound_transfer_sources.fillna("[]").astype(str)):
            for s in json.loads(lst):
                funders.setdefault(s, set()).add(addr)
        shared = {s: sorted(v) for s, v in funders.items() if len(v) >= 2}
        hub_list = sorted({h for lst in A.hub_funders.fillna("[]").astype(str) for h in json.loads(lst)})
        eq = A.equity_after_liq_usd.dropna()
        tf = top_funder_stats(acc_all, ring_df, cid, coin)
        wave = last_wave_fields(events)
        sum_rows.append(dict(
            candidate=cand["id"], coin=coin, side=cand["side"], T_utc=iso(T), reference=cand["reference"],
            market_fills=M is not None, market_window_start_utc=iso(ws_ms),
            market_window_partial=partial,
            n_accounts=n_acc, n_young=n_young, ring_liq_usd=ring_liq, hlp_liquidator_usd=hlp_usd,
            deposit_span_min=dep_span, funding_span_min=fund_span, n_young_funded=len(fu),
            buildup_span_min=bu_span, share_buildup_lt24h=share_24,
            n_accounts_market_fills=int((A.fills_source == "market").sum()),
            n_api_truncated=int(A.api_fills_truncated.fillna(False).astype(bool).sum()),
            n_buildup_before_window=int(A.buildup_before_window.fillna(False).astype(bool).sum()),
            opened_pre_usd_total=A.opened_pre_usd.sum(),
            hub_funded_share=float(A.hub_funded.fillna(False).astype(bool).sum()) / n_acc if n_acc else np.nan,
            hub_funders=json.dumps(hub_list),
            **tf,
            n_shared_funders=len(shared), shared_funders=json.dumps(shared),
            ring_realized_pnl_usd=A.realized_pnl_coin_usd.sum(),
            out_pre6h_usd=A.out_pre6h_usd.sum(), moved_to_spot_pre6h_usd=A.moved_to_spot_pre6h_usd.sum(),
            net_cash_extracted_usd=A.net_cash_extracted_usd.sum(),
            bad_debt_usd=float(eq[eq < 0].sum()), n_accounts_equity=int(len(eq)),
            wall_orders_placed=int(A.wall_orders_placed.sum()),
            wall_orders_canceled=int(A.wall_orders_canceled.sum()),
            **wave,
            ret_pre_12h=mv("ret_pre_12h"), max_ret_pre_12h=mv("max_ret_pre_12h"),
            ret_T6h_vs_Tm12h=mv("ret_T6h_vs_Tm12h"),
            ret_pre_6h=mv("ret_pre_6h"), ret_pre_1h=mv("ret_pre_1h"),
            max_ret_pm30m=mv("max_ret_pm30m"), min_ret_pm30m=mv("min_ret_pm30m"),
            ret_post_1h=mv("ret_post_1h"), ret_post_6h=mv("ret_post_6h"),
            ring_share_mkt_24h=mv("ring_share_mkt_24h"),
            ring_share_max_hour=mv("ring_share_max_hour"),
            ring_share_max_hour_utc=mv("ring_share_max_hour_utc") if mk is not None else None,
            ring_share_hourly=mv("ring_share_hourly"),
            ring_taker_net_bought_usd_12h=mv("ring_taker_net_bought_usd_12h"),
            ring_net_share_of_taker_buy_12h=mv("ring_net_share_of_taker_buy_12h"),
            liq_adl_share=mv("liq_adl_share"), liq_hlp_share=mv("liq_hlp_share"),
            liq_book_share=mv("liq_book_share"),
            coin_candle_ret=coin_ret, btc_candle_ret=btc_ret,
            buildup_unmatched_rows=mv("buildup_unmatched"),
            n_account_errors=int(A.error.notna().sum()),
        ))
        log(f"  summary done: ret_pre_6h={sum_rows[-1]['ret_pre_6h']} coin_candle={coin_ret}")

    accounts = pd.DataFrame(acc_rows).reindex(columns=ACCOUNT_COLS)
    summary = pd.DataFrame(sum_rows)
    cps = pd.DataFrame(cp_rows)
    cps = cps[["candidate", "role", "cls", "counterparty", "notional_usd", "n_trades",
               "share_of_ring_buildup", "share_of_ring_liquidation"]] if len(cps) else cps
    accounts.to_csv(out / "case_studies_accounts.csv", index=False)
    summary.to_csv(out / "case_studies_summary.csv", index=False)
    cps.to_csv(out / "case_studies_counterparties.csv", index=False)
    log(f"wrote {out/'case_studies_accounts.csv'} ({len(accounts)} rows), "
        f"{out/'case_studies_summary.csv'} ({len(summary)} rows), "
        f"{out/'case_studies_counterparties.csv'} ({len(cps)} rows); errors={len(errors)}")
    for e in errors:
        log(f"  error: {e}")

    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 40)
    cols = ["candidate", "market_fills", "n_accounts", "n_young", "ring_liq_usd", "hlp_liquidator_usd",
            "buildup_span_min", "share_buildup_lt24h", "n_accounts_market_fills", "n_api_truncated",
            "n_buildup_before_window", "top_funder_ring_share", "top_funder_coin_base_rate",
            "n_shared_funders", "ring_realized_pnl_usd", "out_pre6h_usd", "net_cash_extracted_usd",
            "bad_debt_usd", "last_wave_n_accounts", "last_wave_notional_usd", "ret_pre_12h",
            "max_ret_pre_12h", "ret_T6h_vs_Tm12h", "ring_share_max_hour", "liq_adl_share", "liq_hlp_share",
            "liq_book_share", "coin_candle_ret", "btc_candle_ret"]
    print(summary[cols].to_string(index=False))


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) != 2:
        print(__doc__)
        sys.exit(2)
    main(Path(args[0]), Path(args[1]))
