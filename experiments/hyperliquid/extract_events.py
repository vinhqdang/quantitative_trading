"""Extract per-account fills for three alleged manipulation episodes on Hyperliquid.

JELLY (26 Mar 2025): node_trades mirror, both counterparties per trade.
XPL   (26 Aug 2025, 21:50 UTC spike): node_fills_by_block mirror, one row per account fill.
POPCAT (12 Nov 2025): liquidation fills only (Hydromancer Reservoir, CC BY 4.0);
       the full fills of that day are in requester-pays S3 and are not fetched here
       (the ring accounts' own history comes from fetch_popcat_ring.py). POPCAT fills of
       18-24 Nov 2025 (Reservoir) serve as the honest background.

Usage: python extract_events.py OUTDIR [jelly xpl popcat]
Needs duckdb and pyarrow; reads remote Parquet files over HTTP.
"""
import json
import sys
from pathlib import Path

import duckdb
import pandas as pd

HF = "https://huggingface.co/datasets/"
TRADES = HF + "gionuibk/hyperliquid-node-trades/resolve/main/data/"
FBB = HF + "gionuibk/hyperliquid-node-fills-by-block/resolve/main/"
RES = HF + "Hydromancer/hyperliquid-reservoir/resolve/main/"


def con():
    c = duckdb.connect()
    c.sql("INSTALL httpfs; LOAD httpfs;")
    return c


def jelly(out):
    files = [TRADES + "batch_upto_20250325_3.lz4_1765105282.parquet",
             TRADES + "batch_upto_20250326_9.lz4_1765105407.parquet"]
    # the two files overlap; de-duplicate on the record itself, not on the source-file column
    d = con().sql(f"""SELECT DISTINCT coin, side, time, px, sz, hash, trade_dir_override, side_info
                      FROM read_parquet({files}) WHERE coin='JELLY'""").df()
    rows = []
    for trade, r in d.iterrows():
        for k, s in enumerate(json.loads(r.side_info)):
            # side_info is [buyer, seller]; `side` is the aggressor's side (B: the buyer took liquidity).
            # Checked by position continuity: start_pos + signed size matches the next start_pos.
            buy = k == 0
            taker = buy == (r.side == "B")
            rows.append(dict(trade=trade, t=pd.Timestamp(r.time), user=s["user"], px=r.px, sz=r.sz,
                             buy=buy, taker=taker, start_pos=float(s["start_pos"]), oid=s["oid"],
                             hash=r.hash, dir=r.trade_dir_override,
                             liq=isinstance(r.trade_dir_override, str) and r.trade_dir_override != "Na"))
    f = pd.DataFrame(rows)
    f.to_parquet(out / "jelly_fills.parquet")
    return f


def xpl(out):
    import urllib.request
    tree = json.load(urllib.request.urlopen(
        "https://huggingface.co/api/datasets/gionuibk/hyperliquid-node-fills-by-block/tree/main/data"))
    files = [FBB + x["path"] for x in tree
             if any(f"upto_202508{d}" in x["path"] for d in ("26", "27", "28"))]
    d = con().sql(f"""SELECT block_time, events FROM read_parquet({files})
                      WHERE events LIKE '%"coin": "XPL"%'""").df()
    rows = []
    for _, r in d.iterrows():
        for user, e in json.loads(r.events):
            if e.get("coin") != "XPL":
                continue
            rows.append(dict(t=r.block_time, user=user, px=float(e["px"]), sz=float(e["sz"]),
                             buy=e["side"] == "B", start_pos=float(e["startPosition"]),
                             oid=e["oid"], tid=e["tid"], taker=e["crossed"], dir=e["dir"],
                             liq="liquidation" in e))
    f = pd.DataFrame(rows).drop_duplicates(["tid", "user"])
    f.to_parquet(out / "xpl_fills.parquet")
    return f


def popcat(out):
    u = RES + "liquidations/liquidations_2025-11.parquet"
    f = con().sql(f"""SELECT * FROM '{u}' WHERE coin='POPCAT'
                      AND timestamp BETWEEN '2025-11-12 14:00+00' AND '2025-11-12 18:00+00'""").df()
    f.to_parquet(out / "popcat_liquidations.parquet")
    return f


def popcat_background(out, days=("2025-11-18", "2025-11-19", "2025-11-20", "2025-11-21", "2025-11-22", "2025-11-23", "2025-11-24")):
    """All POPCAT fills of the first week of Reservoir (the event day itself is not in the free archive)."""
    files = [RES + f"fills_perp/hyperliquid/fills_perp_hyperliquid_{d}.parquet" for d in days]
    f = con().sql(f"SELECT * FROM read_parquet({files}) WHERE coin='POPCAT'").df()
    f.to_parquet(out / "popcat_background_fills.parquet")
    return f


if __name__ == "__main__":
    out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
    which = sys.argv[2:] or ["jelly", "xpl", "popcat", "popcat_background"]
    for w in which:
        f = globals()[w](out)
        print(w, len(f), "rows")
