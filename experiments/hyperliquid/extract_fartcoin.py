"""Extract the FARTCOIN manipulation episode of 9 Apr 2026 (UTC) on Hyperliquid.

Reported (PeckShield, Lookonchain): four wallets held a ~15 M USD (~145.24 M token) FARTCOIN long
that was liquidated ("suicide liquidation"), triggering ADL; HLP lost ~1.5 M USD.

Free sources only:
- Perp fills per day from Hydromancer Reservoir (CC BY 4.0), read as remote Parquet over HTTP
  with duckdb httpfs, FARTCOIN rows only. Event: 7-10 Apr 2026. Background: 14-20 Apr 2026.
- Candidate ring: accounts with liquidated FARTCOIN longs above 1 M USD on 9 Apr 2026. For each,
  userNonFundingLedgerUpdates over [T0-30 d, T0+2 d] (T0 = 8 Apr 2026 00:00 UTC) and
  historicalOrders from the public Hyperliquid info API, sleeping >= 1.2 s between calls.

A liquidated long is a fill with is_liquidation True and a direction containing 'Long'.
The event is on 8 Apr UTC (reported on 9 Apr in Asian time zones); the first run used 9 Apr and found no candidates.
The ring itself is fetched by fetch_fartcoin_ring.py.

Usage: python extract_fartcoin.py OUTDIR
Needs duckdb, pandas and pyarrow.
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

import duckdb
import pandas as pd

RES = ("https://huggingface.co/datasets/Hydromancer/hyperliquid-reservoir/resolve/main/"
       "fills_perp/hyperliquid/fills_perp_hyperliquid_{}.parquet")
API = "https://api.hyperliquid.xyz/info"
DAY = 86_400_000
T0 = int(pd.Timestamp("2026-04-08", tz="UTC").value // 10**6)  # ms, 8 Apr 2026 00:00 UTC (the liquidation is at 23:00-23:52 UTC on 8 Apr)
EVENT_DAY = pd.Timestamp("2026-04-08", tz="UTC")
EVENT_DAYS = ["2026-04-07", "2026-04-08", "2026-04-09", "2026-04-10"]
BG_DAYS = [f"2026-04-{d:02d}" for d in range(14, 21)]
CAND_MIN_USD = 1e6
PAUSE = 1.2


def con():
    c = duckdb.connect()
    c.sql("INSTALL httpfs; LOAD httpfs;")
    return c


def fills(days):
    files = [RES.format(d) for d in days]
    f = con().sql(f"SELECT * FROM read_parquet({files}) WHERE coin='FARTCOIN'").df()
    for col in ("price", "size", "start_position", "fee", "realized_pnl"):
        f[col] = f[col].astype(float)
    f["ts"] = pd.to_datetime(f["timestamp"], utc=True)
    f["usd"] = f["price"] * f["size"]
    f["is_liquidation"] = f["is_liquidation"].fillna(False).astype(bool)
    return f


def info(body):
    req = urllib.request.Request(API, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    for k in range(5):
        try:
            return json.load(urllib.request.urlopen(req, timeout=60))
        except Exception:
            time.sleep(2 ** k)
    raise RuntimeError(body)


def fetch_candidates(cands, out):
    ledger, orders = [], []
    start, end = T0 - 30 * DAY, T0 + 2 * DAY
    for a in cands:
        for x in info({"type": "userNonFundingLedgerUpdates", "user": a,
                       "startTime": start, "endTime": end}):
            ledger.append(dict(user=a, time=x["time"], hash=x["hash"], kind=x["delta"]["type"],
                               delta=json.dumps(x["delta"])))
        time.sleep(PAUSE)
        for x in info({"type": "historicalOrders", "user": a}):
            o = x["order"]
            orders.append(dict(user=a, status=x["status"], status_time=x["statusTimestamp"],
                               coin=o["coin"], side=o["side"], px=float(o["limitPx"]),
                               sz=float(o["origSz"]), oid=o["oid"], placed=o["timestamp"],
                               order_type=o.get("orderType"), tif=o.get("tif"),
                               reduce_only=o.get("reduceOnly")))
        time.sleep(PAUSE)
    led = pd.DataFrame(ledger)
    ord_ = pd.DataFrame(orders)
    led.to_parquet(out / "fartcoin_candidates_ledger.parquet")
    ord_.to_parquet(out / "fartcoin_candidates_orders.parquet")
    return led, ord_


def funding_report(cands, led):
    """Print first deposit, total deposits and funding timing per candidate."""
    if not cands:
        print("\nNo candidates: no funding to compare.")
        return
    start = pd.Timestamp(T0 - 30 * DAY, unit="ms", tz="UTC")
    rows = []
    for a in cands:
        l = led[led.user == a] if len(led) else led
        l = l.assign(t=pd.to_datetime(l["time"], unit="ms", utc=True)) if len(l) else l
        dep = l[l.kind == "deposit"] if len(l) else l
        amt = dep["delta"].map(lambda s: float(json.loads(s).get("usdc", 0) or 0)) if len(dep) else pd.Series(dtype=float)
        first = dep.iloc[0] if len(dep) else None
        rows.append(dict(
            address=a,
            ledger_rows=len(l),
            first_deposit=first["t"] if first is not None else pd.NaT,
            first_deposit_usd=float(amt.iloc[0]) if len(amt) else float("nan"),
            n_deposits=len(dep),
            total_deposits_usd=float(amt.sum()) if len(amt) else 0.0,
            earliest_ledger=l["t"].min() if len(l) else pd.NaT,
            kinds=dict(l.kind.value_counts()) if len(l) else {},
        ))
    r = pd.DataFrame(rows).sort_values("first_deposit")
    print("\nCandidate funding (ledger window starts "
          f"{start:%Y-%m-%d %H:%M} UTC; a first deposit within 1 d of it may be truncated):")
    for _, x in r.iterrows():
        flag = ""
        if pd.notna(x.first_deposit) and x.first_deposit - start < pd.Timedelta(days=1):
            flag = "  [near window start: earlier deposits may be cut off]"
        print(f"  {x.address}  first_deposit={x.first_deposit}  "
              f"usd={x.first_deposit_usd:,.2f}  n_dep={x.n_deposits}  "
              f"total_dep={x.total_deposits_usd:,.2f}  ledger_rows={x.ledger_rows}  "
              f"kinds={x.kinds}{flag}")
    t = r.first_deposit.dropna().sort_values()
    if len(t) >= 2:
        gaps = (t.diff().dt.total_seconds() / 60).dropna()
        spread = (t.max() - t.min()).total_seconds() / 60
        print(f"\n  first deposits span {spread:.1f} min (max-min) across {len(t)} candidates; "
              f"gaps between consecutive first deposits (min): "
              + ", ".join(f"{g:.1f}" for g in gaps))
        print(f"  pairs of consecutive candidates funded within 10 min: "
              f"{int((gaps <= 10).sum())} of {len(gaps)}")
    else:
        print("\n  fewer than two candidates with a deposit in the window")


def main(out):
    out.mkdir(parents=True, exist_ok=True)

    # 1. Fills: event days and background week.
    ev = fills(EVENT_DAYS)
    ev.drop(columns=["ts", "usd"]).to_parquet(out / "fartcoin_fills.parquet")
    bg = fills(BG_DAYS)
    bg.drop(columns=["ts", "usd"]).to_parquet(out / "fartcoin_background_fills.parquet")
    print(f"fills 7-10 Apr: {len(ev)} rows; background 14-20 Apr: {len(bg)} rows")

    d9 = ev[(ev.ts >= EVENT_DAY) & (ev.ts < EVENT_DAY + pd.Timedelta(days=1))]
    liq9 = d9[d9.is_liquidation].assign(long=lambda x: x.direction.str.contains("Long"))
    print(f"9 Apr: {len(d9)} fills, {d9.address.nunique()} accounts, "
          f"price min {d9.price.min()} max {d9.price.max()}")
    print("9 Apr liquidation_method counts:", dict(liq9.liquidation_method.value_counts(dropna=False)))

    # 2a. Hours with large liquidation value.
    h = liq9.assign(hour=liq9.ts.dt.floor("h"),
                    long_usd=lambda x: x.usd.where(x.long, 0.0),
                    short_usd=lambda x: x.usd.where(~x.long, 0.0))
    hourly = h.groupby("hour").agg(liq_usd=("usd", "sum"), long_usd=("long_usd", "sum"),
                                   short_usd=("short_usd", "sum"), n=("usd", "size"))
    print("\nTop 10 hours by liquidated USD (9 Apr, UTC):")
    print(hourly.sort_values("liq_usd", ascending=False).head(10).round(0).to_string())
    event_hour = hourly.long_usd.idxmax()
    print(f"\nEvent hour (max liquidated long USD): {event_hour}")

    # 2b. Accounts with the largest liquidated longs.
    L = liq9[liq9.long]
    acc = L.groupby("address").agg(liq_usd=("usd", "sum"), n_fills=("usd", "size"),
                                   t_first=("ts", "min"), t_last=("ts", "max"),
                                   max_start_position=("start_position", "max"))
    acc = acc.sort_values("liq_usd", ascending=False)
    print(f"\nTop 30 accounts by liquidated long USD on 9 Apr ({len(acc)} accounts):")
    top = acc.head(30).copy()
    top["t_first"] = top.t_first.dt.strftime("%Y-%m-%d %H:%M:%S")
    top["t_last"] = top.t_last.dt.strftime("%Y-%m-%d %H:%M:%S")
    print(top.round(2).to_string())

    # 3. Candidate ring and API history.
    cands = acc.index[acc.liq_usd > CAND_MIN_USD].tolist()
    print(f"\nCandidates (liquidated longs > {CAND_MIN_USD:,.0f} USD): {len(cands)}")
    led, ord_ = fetch_candidates(cands, out)
    print(f"ledger rows: {len(led)}, historical orders: {len(ord_)}")
    funding_report(cands, led)

    # 4. Summary: price path around the event hour (5-minute min/max, +-2 h).
    lo, hi = event_hour - pd.Timedelta(hours=2), event_hour + pd.Timedelta(hours=2)
    w = ev[(ev.ts >= lo) & (ev.ts < hi)]
    path = w.groupby(w.ts.dt.floor("5min")).price.agg(["min", "max", "size"])
    print(f"\nPrice path {lo:%H:%M}-{hi:%H:%M} UTC, 5-minute bins (min, max, fills):")
    print(path.to_string())

    print(f"\nSummary: {len(ev)} fills in 7-10 Apr, {len(bg)} background fills, "
          f"{len(acc)} liquidated-long accounts on 9 Apr, {len(cands)} candidates: ")
    for a in cands:
        print("  ", a, f"{acc.loc[a, 'liq_usd']:,.0f} USD")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
