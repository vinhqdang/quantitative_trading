"""Fetch the full history of the candidate POPCAT ring accounts from Hyperliquid's public info API.

Candidates: accounts with more than 0.8 M USD of POPCAT longs liquidated between 15:51 and
15:53 UTC on 12 Nov 2025 (from popcat_liquidations.parquet written by extract_events.py).
For each account: fills (userFillsByTime), orders with final status (historicalOrders) and
deposits, withdrawals and transfers (userNonFundingLedgerUpdates). The API keeps only the
most recent fills and orders of an account, so this works because these accounts went dormant;
each call returns at most about 2000 rows, so fills and ledger are paged (historicalOrders has no time
range and returns the latest 2000 orders; every account here has fewer).

Usage: python fetch_popcat_ring.py DATADIR
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

import duckdb
import pandas as pd

API = "https://api.hyperliquid.xyz/info"
DAY = 86_400_000
T0 = 1_762_905_600_000  # 2025-11-12 00:00 UTC


def info(body):
    req = urllib.request.Request(API, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    for k in range(5):
        try:
            return json.load(urllib.request.urlopen(req, timeout=60))
        except Exception:
            time.sleep(2 ** k)
    raise RuntimeError(body)


def paged(body, start, end, key="time"):
    """Call a time-ranged info endpoint repeatedly: each call returns at most about 2000 rows from startTime on."""
    out, seen = [], set()
    while start < end:
        rows = info({**body, "startTime": start, "endTime": end})
        new = [r for r in rows if json.dumps(r, sort_keys=True) not in seen]
        if not new:
            break
        for r in new:
            seen.add(json.dumps(r, sort_keys=True))
        out += new
        if len(rows) < 2000:
            break
        start = max(r[key] for r in rows)  # rows at the boundary time are de-duplicated above
        time.sleep(1.2)
    return out


def main(d):
    addrs = [a for (a,) in duckdb.sql(f"""
        SELECT address FROM '{d / "popcat_liquidations.parquet"}'
        WHERE is_liquidation AND direction LIKE '%Long%'
          AND timestamp >= '2025-11-12 15:51+00' AND timestamp < '2025-11-12 15:54+00'
        GROUP BY address HAVING sum(price*size) > 8e5""").fetchall()]
    fills, orders, ledger = [], [], []
    for a in addrs:
        for x in paged({"type": "userFillsByTime", "user": a}, T0 - 30 * DAY, T0 + 2 * DAY):
            fills.append({"user": a, **{k: (json.dumps(v) if isinstance(v, (dict, list)) else v)
                                        for k, v in x.items()}})
        for x in info({"type": "historicalOrders", "user": a}):
            o = x["order"]
            orders.append(dict(user=a, status=x["status"], status_time=x["statusTimestamp"],
                               coin=o["coin"], side=o["side"], px=float(o["limitPx"]),
                               sz=float(o["origSz"]), oid=o["oid"], placed=o["timestamp"],
                               order_type=o.get("orderType"), tif=o.get("tif"),
                               reduce_only=o.get("reduceOnly")))
        for x in paged({"type": "userNonFundingLedgerUpdates", "user": a}, T0 - 90 * DAY, T0 + 30 * DAY):
            ledger.append(dict(user=a, time=x["time"], hash=x["hash"], kind=x["delta"]["type"],
                               delta=json.dumps(x["delta"])))
        time.sleep(0.3)
    pd.DataFrame(fills).to_parquet(d / "popcat_ring_fills.parquet")
    pd.DataFrame(orders).to_parquet(d / "popcat_ring_orders.parquet")
    pd.DataFrame(ledger).to_parquet(d / "popcat_ring_ledger.parquet")
    print(len(addrs), "accounts,", len(fills), "fills,", len(orders), "orders,", len(ledger), "ledger rows")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
