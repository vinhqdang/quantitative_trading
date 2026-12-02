"""Pilot benchmark: do label-free detectors rank the reported manipulators of three Hyperliquid episodes?

Inputs (written by extract_events.py and fetch_popcat_ring.py into DATADIR):
  jelly_fills.parquet, xpl_fills.parquet, popcat_ring_fills.parquet, popcat_background_fills.parquet.

Labels are taken from outside the data:
  JELLY  three accounts named by Arkham (reported as 0xde9…, 0x20e…, 0x67f…; matched to the only accounts in the data
         with those prefixes and the reported position sizes);
  XPL    the account 0xb9c0 named by Lookonchain (the other three of the "four wallets" are unnamed);
  POPCAT the 26 accounts funded within minutes of each other and liquidated together (fetch_popcat_ring.py);
  FARTCOIN the four accounts whose liquidated longs add up to the 145.24 M tokens reported by PeckShield
         (8 Apr 2026; Reservoir fills of 7-10 Apr, so event and background hours come from the same days).

Windows of one hour, 300 bins of 12 seconds. Forced fills (liquidations, delisting settlement) are dropped.
Detectors, each a score per account and window (higher = more suspicious):
  coinc   signed coincidence test of the account's taker flow against everyone else's taker flow (z of marketsim.coordination);
  volume  notional traded;
  net     absolute net signed notional;
  pair    largest correlation of the account's signed notional series with that of any other single account.
Metrics: in event windows (hours in which a labelled account trades), the rank of the best-ranked labelled account;
in background windows of the same coin (no labelled account trades), the share of windows whose top-ranked account
scores at least as high as the best labelled account did (an empirical false-alarm rate per hour), and for coinc the
share of accounts with p <= 0.01.
For POPCAT only the ring's own fills exist for the event day, so ranks cannot be computed; the ring's scores are
compared with the background of 18-24 Nov 2025, and coinc is not available.

Usage: python benchmark.py DATADIR OUTDIR
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from marketsim.coordination import coincidence_scan  # noqa: E402

BIN_S, T = 12, 300
DETECTORS = ["coinc", "volume", "net", "pair"]
LABELS = {"JELLY": ("0xde9593fe5cdc5cb0917f5d5618a111f1174f5c91", "0x20e8fd36dcdef8dfbb983b0bc06c658105b9a808",
                    "0x67fe6f372c2bd7ce0aa660144568f80a7cd85ca2"),
          "XPL": ("0xb9c0283968744b80aef904455bb3dfc7ffd6801e",),
          "FARTCOIN": ("0x2b85bb51d3045a065b8eba087bbb3f1f75d2d000", "0x511c495c0fbb033793b1c92f6df7402fed76d1e3",
                       "0xc6cda4ed388719a2d7c119d702ae2ef97c40c406", "0x71c97d60d9301b2b98b9a788b0ea4dd8d33bd7c7")}


def unify(name, d):
    """Return columns t (UTC), user, buy, taker, usd, liq."""
    if name == "JELLY":
        f = pd.DataFrame(dict(t=pd.to_datetime(d.t, utc=True), user=d.user, buy=d.buy, taker=d.taker,
                              usd=d.px * d.sz, liq=d.liq))
    elif name == "XPL":
        taker = d["taker"] if "taker" in d else d["crossed"]
        f = pd.DataFrame(dict(t=pd.to_datetime(d.t, utc=True), user=d.user, buy=d.buy, taker=taker.astype(bool),
                              usd=d.px * d.sz, liq=d.liq))
    elif name == "POPCAT_RING":
        liq = d["liquidation"].notna() if "liquidation" in d else d.dir.str.contains("Liquidat", na=False)
        f = pd.DataFrame(dict(t=pd.to_datetime(d.time, unit="ms", utc=True), user=d.user, buy=d.side == "B",
                              taker=d.crossed.astype(bool), usd=d.px.astype(float) * d.sz.astype(float), liq=liq))
    elif name in ("POPCAT_BG", "FARTCOIN"):
        f = pd.DataFrame(dict(t=pd.to_datetime(d.timestamp, utc=True), user=d.address, buy=d.side == "buy",
                              taker=d.crossed.astype(bool), usd=d["price"].astype(float) * d["size"].astype(float),
                              liq=d.is_liquidation.astype(bool)))
    return f[~f.liq].reset_index(drop=True)


def scores(g, with_coinc=True):
    """Scores of every account active in one window g (rows of unify), and coinc p-values."""
    users, inv = np.unique(g.user.to_numpy(), return_inverse=True)
    n = len(users)
    b = ((g.t - g.t.dt.floor("h")).dt.total_seconds().to_numpy() // BIN_S).astype(int).clip(0, T - 1)
    sgn = np.where(g.buy, 1.0, -1.0)
    S = np.zeros((n, T)); np.add.at(S, (inv, b), sgn * g.usd.to_numpy())
    out = pd.DataFrame(index=users)
    out["volume"] = np.bincount(inv, g.usd.to_numpy(), n)
    out["net"] = np.abs(S.sum(axis=1))
    active_bins = (S != 0).sum(axis=1)
    Z = S - S.mean(axis=1, keepdims=True)
    nz = np.linalg.norm(Z, axis=1)
    ok = (active_bins >= 3) & (nz > 0)
    pair = np.full(n, np.nan)
    if ok.sum() >= 2:
        Zo = Z[ok] / nz[ok, None]
        C = Zo @ Zo.T
        np.fill_diagonal(C, -np.inf)
        pair[ok] = C.max(axis=1)
    out["pair"] = pair
    out["coinc"] = np.nan; out["p"] = np.nan
    if with_coinc:
        tk = g[g.taker]
        tu, tinv = np.unique(tk.user.to_numpy(), return_inverse=True)
        if len(tu) >= 3:
            tb = b[g.taker.to_numpy()]
            F = np.zeros((2, len(tu), T))
            np.add.at(F, ((~tk.buy.to_numpy()).astype(int), tinv, tb), 1.0)
            z, p = coincidence_scan(F, signed=True)
            cnt = F.sum(axis=(0, 2))
            z = np.where(cnt >= 3, z, np.nan); p = np.where(cnt >= 3, p, np.nan)
            out.loc[tu, "coinc"] = z; out.loc[tu, "p"] = p
    return out


def per_window(f, with_coinc=True):
    res = []
    for h, g in f.groupby(f.t.dt.floor("h")):
        s = scores(g, with_coinc)
        s["hour"] = h
        res.append(s.rename_axis("user").reset_index())
    return pd.concat(res, ignore_index=True)


def is_label(users, prefixes):
    return users.str.lower().str.startswith(tuple(p.lower() for p in prefixes))


def evaluate(name, sc, lab):
    sc = sc.assign(label=lab)
    ev_hours = sc.loc[sc.label, "hour"].unique()
    ev = sc[sc.hour.isin(ev_hours)]
    bg = sc[~sc.hour.isin(ev_hours)]
    rows = []
    for det in DETECTORS:
        ranks, tops, best_lab = [], [], -np.inf
        for h, g in ev.groupby("hour"):
            g = g.dropna(subset=[det])
            if not g.label.any():
                continue
            r = g[det].rank(ascending=False, method="min")
            ranks.append((h, int(r[g.label].min()), len(g)))
            best_lab = max(best_lab, g.loc[g.label, det].max())
        bg_top = bg.dropna(subset=[det]).groupby("hour")[det].max()
        if not ranks:
            continue
        best = min(ranks, key=lambda x: x[1])
        rows.append(dict(episode=name, detector=det, event_hours=len(ranks),
                         best_rank=best[1], accounts_in_that_hour=best[2], best_hour=str(best[0]),
                         median_rank=float(np.median([r[1] for r in ranks])),
                         top5_hours=sum(r[1] <= 5 for r in ranks),
                         bg_hours=len(bg_top), bg_false_alarm=float((bg_top >= best_lab).mean()) if len(bg_top) else np.nan))
    cal = dict(episode=name, bg_accounts_tested=int(bg.p.notna().sum()),
               bg_share_p01=float((bg.p <= 0.01).sum() / max(bg.p.notna().sum(), 1)))
    return pd.DataFrame(rows), cal


def popcat(ring, bg_f):
    sr = per_window(ring, with_coinc=False)
    sb = per_window(bg_f, with_coinc=False)
    rows = []
    for det in ["volume", "net", "pair"]:
        bg_top = sb.dropna(subset=[det]).groupby("hour")[det].max()
        bg_all = sb[det].dropna()
        by_hour = sr.dropna(subset=[det]).groupby("hour")[det].max()
        best_lab = by_hour.max()
        rows.append(dict(episode="POPCAT", detector=det, event_hours=len(by_hour), best_hour=str(by_hour.idxmax()),
                         ring_best_score=float(best_lab),
                         ring_accounts_above_bg_p99=int((sr.groupby("user")[det].max() > bg_all.quantile(0.99)).sum()),
                         ring_accounts=int(sr.user.nunique()),
                         bg_hours=len(bg_top), bg_false_alarm=float((bg_top >= best_lab).mean())))
    return pd.DataFrame(rows)


def main(d, out):
    out.mkdir(parents=True, exist_ok=True)
    tabs, cals = [], []
    for name, file in [("JELLY", "jelly_fills.parquet"), ("XPL", "xpl_fills.parquet"),
                       ("FARTCOIN", "fartcoin_fills.parquet")]:
        f = unify(name, pd.read_parquet(d / file))
        sc = per_window(f)
        sc.to_parquet(out / f"scores_{name.lower()}.parquet")
        lab = is_label(sc.user, LABELS[name])
        print(name, "labelled accounts found:", sorted(sc.loc[lab, "user"].unique()))
        t, c = evaluate(name, sc, lab)
        tabs.append(t); cals.append(c)
    ring = unify("POPCAT_RING", pd.read_parquet(d / "popcat_ring_fills.parquet"))
    ring = ring[ring.t.dt.date == pd.Timestamp("2025-11-12").date()]
    bg = unify("POPCAT_BG", pd.read_parquet(d / "popcat_background_fills.parquet"))
    pc = popcat(ring, bg)
    sb = per_window(bg)
    cals.append(dict(episode="POPCAT (18-24 Nov)", bg_accounts_tested=int(sb.p.notna().sum()),
                     bg_share_p01=float((sb.p <= 0.01).sum() / max(sb.p.notna().sum(), 1))))
    res = pd.concat(tabs, ignore_index=True)
    res.to_csv(out / "benchmark_ranks.csv", index=False)
    pc.to_csv(out / "benchmark_popcat.csv", index=False)
    pd.DataFrame(cals).to_csv(out / "benchmark_calibration.csv", index=False)
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print(res.to_string(index=False)); print(pc.to_string(index=False)); print(pd.DataFrame(cals).to_string(index=False))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
