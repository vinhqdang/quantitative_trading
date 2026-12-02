"""Fetch the history of the four FARTCOIN accounts of 8 April 2026 from Hyperliquid's public info API.

The four accounts are the liquidated longs of 23:00-23:52 UTC on 8 April 2026 whose positions add up to
145.24 M FARTCOIN, the figure reported by PeckShield for the four wallets (39.46 + 34.87 + 33.44 + 37.47 M).
Same outputs as fetch_popcat_ring.py: fills, orders with final status, ledger (deposits, transfers).

Usage: python fetch_fartcoin_ring.py DATADIR
"""
import json
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_popcat_ring import DAY, info, paged  # noqa: E402

RING = ["0x2b85bb51d3045a065b8eba087bbb3f1f75d2d000", "0x511c495c0fbb033793b1c92f6df7402fed76d1e3",
        "0xc6cda4ed388719a2d7c119d702ae2ef97c40c406", "0x71c97d60d9301b2b98b9a788b0ea4dd8d33bd7c7"]
T0 = 1_775_606_400_000  # 2026-04-08 00:00 UTC


def main(d):
    fills, orders, ledger = [], [], []
    for a in RING:
        for x in paged({"type": "userFillsByTime", "user": a}, T0 - 30 * DAY, T0 + 2 * DAY):
            fills.append({"user": a, **{k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in x.items()}})
        for x in info({"type": "historicalOrders", "user": a}):
            o = x["order"]
            orders.append(dict(user=a, status=x["status"], status_time=x["statusTimestamp"], coin=o["coin"],
                               side=o["side"], px=float(o["limitPx"]), sz=float(o["origSz"]), oid=o["oid"],
                               placed=o["timestamp"], order_type=o.get("orderType"), tif=o.get("tif"),
                               reduce_only=o.get("reduceOnly")))
        for x in paged({"type": "userNonFundingLedgerUpdates", "user": a}, T0 - 90 * DAY, T0 + 30 * DAY):
            ledger.append(dict(user=a, time=x["time"], hash=x["hash"], kind=x["delta"]["type"], delta=json.dumps(x["delta"])))
        time.sleep(1.2)
    pd.DataFrame(fills).to_parquet(d / "fartcoin_ring_fills.parquet")
    pd.DataFrame(orders).to_parquet(d / "fartcoin_ring_orders.parquet")
    pd.DataFrame(ledger).to_parquet(d / "fartcoin_ring_ledger.parquet")
    print(len(RING), "accounts,", len(fills), "fills,", len(orders), "orders,", len(ledger), "ledger rows")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
