"""Counterparty concentration: share of an account's traded value done against one other account.

JELLY trades carry both counterparties in one record (matched on hash, time, price and size; several fills can
share a hash, so values are approximate); XPL fills are matched on the trade id. Liquidation and settlement fills
are dropped. For POPCAT only the ring's own fills exist: count trade ids shared by two ring accounts.

Usage: python cross_trades.py DATADIR OUTDIR
"""
import sys
from pathlib import Path

import pandas as pd


def pairs(m):
    m = m[m.buyer != m.seller]
    tot = pd.concat([m[["buyer", "usd"]].rename(columns={"buyer": "u"}),
                     m[["seller", "usd"]].rename(columns={"seller": "u"})]).groupby("u").usd.sum()
    pv = m.groupby(["buyer", "seller"]).usd.sum().reset_index()
    pv["share"] = pv.usd / pv.buyer.map(tot).combine(pv.seller.map(tot), max)
    pv = pv[pv.usd > 1e5].sort_values("share", ascending=False).reset_index(drop=True)
    pv["rank"] = pv.index + 1
    return pv


def main(d, out):
    out.mkdir(parents=True, exist_ok=True)
    f = pd.read_parquet(d / "jelly_fills.parquet"); f = f[~f.liq]
    b = f[f.buy][["hash", "t", "px", "sz", "user"]].rename(columns={"user": "buyer"})
    s = f[~f.buy][["hash", "t", "px", "sz", "user"]].rename(columns={"user": "seller"})
    m = b.merge(s, on=["hash", "t", "px", "sz"]); m["usd"] = m.px * m.sz
    pj = pairs(m); pj.insert(0, "episode", "JELLY")
    x = pd.read_parquet(d / "xpl_fills.parquet"); x = x[~x.liq]; x["usd"] = x.px * x.sz
    m = x[x.buy][["tid", "user", "usd"]].rename(columns={"user": "buyer"}).merge(
        x[~x.buy][["tid", "user"]].rename(columns={"user": "seller"}), on="tid")
    px_ = pairs(m); px_.insert(0, "episode", "XPL")
    res = pd.concat([pj, px_])
    res.to_csv(out / "cross_trade_pairs.csv", index=False)
    lab = res[res.buyer.str.startswith(("0xde95", "0x20e8", "0x67fe", "0xb9c0"))
              | res.seller.str.startswith(("0xde95", "0x20e8", "0x67fe", "0xb9c0"))]
    print(res.groupby("episode").head(3).to_string(index=False))
    print(lab.groupby("episode").head(3).to_string(index=False))
    r = pd.read_parquet(d / "popcat_ring_fills.parquet")
    r["usd"] = r.px.astype(float) * r.sz.astype(float)
    k = r.groupby("tid").user.nunique()
    shared = r[r.tid.isin(k[k > 1].index)]
    print("POPCAT ring-to-ring trades:", int((k > 1).sum()), "value", round(shared.usd.sum() / 2))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
