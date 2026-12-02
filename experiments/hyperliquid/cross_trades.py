"""Counterparty concentration: share of an account's traded value done against one other account.

JELLY trades carry both counterparties in one record (matched on the record id); XPL fills are matched on the
trade id. Pairs are unordered: value traded between A and B in either direction. Liquidation and settlement fills
are dropped. For POPCAT only the ring's own fills exist: count trade ids shared by two ring accounts.

Usage: python cross_trades.py DATADIR OUTDIR
"""
import sys
from pathlib import Path

import pandas as pd

LABELS = ("0xde9593fe5cdc5cb0917f5d5618a111f1174f5c91", "0x20e8fd36dcdef8dfbb983b0bc06c658105b9a808",
          "0x67fe6f372c2bd7ce0aa660144568f80a7cd85ca2", "0xb9c0283968744b80aef904455bb3dfc7ffd6801e",
          "0x2b85bb51d3045a065b8eba087bbb3f1f75d2d000", "0x511c495c0fbb033793b1c92f6df7402fed76d1e3",
          "0xc6cda4ed388719a2d7c119d702ae2ef97c40c406", "0x71c97d60d9301b2b98b9a788b0ea4dd8d33bd7c7")


def pairs(m):
    m = m[m.buyer != m.seller]
    tot = pd.concat([m[["buyer", "usd"]].rename(columns={"buyer": "u"}),
                     m[["seller", "usd"]].rename(columns={"seller": "u"})]).groupby("u").usd.sum()
    m = m.assign(a=m[["buyer", "seller"]].min(axis=1), b=m[["buyer", "seller"]].max(axis=1))
    pv = m.groupby(["a", "b"]).usd.sum().reset_index().rename(columns={"a": "buyer", "b": "seller"})
    pv["share"] = pv.usd / pv.buyer.map(tot).combine(pv.seller.map(tot), max)
    pv = pv[pv.usd > 1e5].sort_values("share", ascending=False).reset_index(drop=True)
    pv["rank"] = pv.index + 1
    return pv


def main(d, out):
    out.mkdir(parents=True, exist_ok=True)
    f = pd.read_parquet(d / "jelly_fills.parquet"); f = f[~f.liq]
    b = f[f.buy][["trade", "px", "sz", "user"]].rename(columns={"user": "buyer"})
    s = f[~f.buy][["trade", "user"]].rename(columns={"user": "seller"})
    m = b.merge(s, on="trade"); m["usd"] = m.px * m.sz
    pj = pairs(m); pj.insert(0, "episode", "JELLY")
    x = pd.read_parquet(d / "xpl_fills.parquet"); x = x[~x.liq]; x["usd"] = x.px * x.sz
    m = x[x.buy][["tid", "user", "usd"]].rename(columns={"user": "buyer"}).merge(
        x[~x.buy][["tid", "user"]].rename(columns={"user": "seller"}), on="tid")
    px_ = pairs(m); px_.insert(0, "episode", "XPL")
    fc = pd.read_parquet(d / "fartcoin_fills.parquet"); fc = fc[~fc.is_liquidation.astype(bool)]
    fc["usd"] = fc["price"].astype(float) * fc["size"].astype(float)
    m = fc[fc.side == "buy"][["trade_id", "address", "usd"]].rename(columns={"address": "buyer"}).merge(
        fc[fc.side == "sell"][["trade_id", "address"]].rename(columns={"address": "seller"}), on="trade_id")
    pf = pairs(m); pf.insert(0, "episode", "FARTCOIN")
    res = pd.concat([pj, px_, pf])
    res.to_csv(out / "cross_trade_pairs.csv", index=False)
    lab = res[res.buyer.str.startswith(LABELS)
              | res.seller.str.startswith(LABELS)]
    print(res.groupby("episode").head(3).to_string(index=False))
    print(lab.groupby("episode").head(3).to_string(index=False))
    r = pd.read_parquet(d / "popcat_ring_fills.parquet")
    r["usd"] = r.px.astype(float) * r.sz.astype(float)
    k = r.groupby("tid").user.nunique()
    shared = r[r.tid.isin(k[k > 1].index)]
    print("POPCAT ring-to-ring trades:", int((k > 1).sum()), "value", round(shared.usd.sum() / 2))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
