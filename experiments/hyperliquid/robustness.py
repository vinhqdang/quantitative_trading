"""Robustness analyses for the alarm rule and the ring screen (no new downloads).

1. Alarm rule: day-bootstrap 95% intervals (10,000 resamples of the 30 sampled days) of alarms per day,
   for D in (1, 3, 7, 14), the top1-or-top2 rule.
2. Size threshold sensitivity: 0.5 M, 1 M, 2 M, 5 M USD for the coin-hour's largest account. Ages come
   from DATADIR/age_cache; for thresholds below 1 M some top accounts have no cached age and are
   counted as unknown (reported), so those alarm counts are lower bounds.
3. Size-only baseline: qualifying coin-hours per day (the load of the rule without the age condition).
4. Labelled episodes at D: which labelled account is top1/top2 and young (from label_hits inputs).
5. Stage 2 threshold grid of the ring screen over gated clusters with Stage 2 results.
6. One-sided 95% Clopper-Pearson lower bounds for recall k/n.

Usage: python experiments/hyperliquid/robustness.py DATADIR
Outputs: results/hyperliquid/robust_{alarm_bootstrap,threshold,stage2_grid,label_accounts}.csv
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import beta

sys.path.insert(0, str(Path(__file__).resolve().parent))
from benchmark import LABELS  # noqa: E402
from label_hits import fills  # noqa: E402
import fetch_account_age as fa  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
RES = REPO / "results" / "hyperliquid"
DS = (1, 3, 7, 14)
HOUR_MS = 3_600_000


def first_time(d, addr, memo={}):
    """First ledger event (ms); -inf (age +inf, never young) when the account has none or is a sentinel; nan when not cached."""
    if not isinstance(addr, str) or addr in (fa.ZERO, fa.SENTINEL):
        return -np.inf
    if addr not in memo:
        found, v = fa.cached_first(d, addr)
        memo[addr] = (-np.inf if v is None else float(v)) if found else np.nan
    return memo[addr]


def cp_lower(k, n, a=0.05):
    return 0.0 if k == 0 else float(beta.ppf(a, k, n - k + 1))


def main(d):
    ch = pd.read_parquet(d / "fa_coinhour_top.parquet")
    days = sorted(ch.day.unique())
    nd = len(days)
    rng = np.random.default_rng(20261203)
    boot_idx = rng.integers(0, nd, size=(10_000, nd))

    rows, boot = [], []
    for thr in (0.5e6, 1e6, 2e6, 5e6):
        q = ch[ch.top1_notional >= thr].copy()
        t1 = q.top1_addr.map(lambda a: first_time(d, a))
        t2 = q.top2_addr.map(lambda a: first_time(d, a))
        q["age1_h"] = (q.hour_ms - t1) / HOUR_MS
        q["age2_h"] = (q.hour_ms - t2) / HOUR_MS
        unknown = int((t1.isna() | t2.isna()).sum())
        per_day_q = q.groupby("day").size().reindex(days, fill_value=0).to_numpy()
        for D in DS:
            al = (q.age1_h < 24 * D) | (q.age2_h < 24 * D)
            a = q[al]
            per_day = a.groupby("day").size().reindex(days, fill_value=0).to_numpy()
            accts = pd.unique(pd.concat([a.top1_addr[a.age1_h < 24 * D], a.top2_addr[a.age2_h < 24 * D]]))
            r = dict(threshold_usd=thr, D_days=D, qualifying_coinhours=len(q),
                     qualifying_per_day=len(q) / nd, unknown_age_coinhours=unknown,
                     alarm_coinhours=int(al.sum()), alarms_per_day=al.sum() / nd,
                     distinct_young_accounts=len(accts), young_accounts_per_day=len(accts) / nd)
            if thr == 1e6:
                bs = per_day[boot_idx].sum(1) / nd
                r.update(ci_lo=np.percentile(bs, 2.5), ci_hi=np.percentile(bs, 97.5))
                bq = per_day_q[boot_idx].sum(1) / nd
                r.update(qual_ci_lo=np.percentile(bq, 2.5), qual_ci_hi=np.percentile(bq, 97.5))
            rows.append(r)
    t = pd.DataFrame(rows).round(3)
    t.to_csv(RES / "robust_threshold.csv", index=False)
    print(t.to_string(index=False))

    # labelled accounts that fire
    ages = {}
    for f in ("funding_features_jelly", "funding_features_xpl"):
        a = pd.read_parquet(d / f"{f}.parquet"); ages.update(zip(a.user, a.first_ledger_time.astype(float)))
    a = pd.read_parquet(d / "age_fartcoin.parquet"); ages.update(zip(a.address, a.first_ledger_time.astype(float)))
    lr = []
    for name in ("JELLY", "XPL", "FARTCOIN"):
        x = fills(d, name); x["h"] = x.t.dt.floor("h")
        v = x.groupby(["h", "user"]).usd.sum().reset_index().sort_values(["h", "usd"], ascending=[True, False])
        v["rk"] = v.groupby("h").cumcount() + 1
        top = v[v.rk <= 2].copy()
        top = top[top.groupby("h").usd.transform("max") >= 1e6]
        top["age_h"] = [(h.value / 1e6 - ages.get(u, np.nan)) / 3.6e6 for h, u in zip(top.h, top.user)]
        for u in LABELS[name]:
            s = top[top.user == u]
            lr.append(dict(episode=name, account=u, top2_hours=len(s),
                           min_age_h=s.age_h.min() if len(s) else np.nan,
                           first_top2_hour=s.h.min() if len(s) else None,
                           max_usd_in_hour=s.usd.max() if len(s) else np.nan,
                           fires_D1=bool((s.age_h < 24).any()), fires_D3=bool((s.age_h < 72).any()),
                           fires_D7=bool((s.age_h < 168).any()), fires_D14=bool((s.age_h < 336).any())))
    lr = pd.DataFrame(lr)
    lr.to_csv(RES / "robust_label_accounts.csv", index=False)
    print(lr.to_string(index=False))
    for k, n in ((3, 3), (2, 3), (1, 3)):
        print(f"Clopper-Pearson one-sided 95% lower bound {k}/{n}: {cp_lower(k, n):.3f}")

    # Stage 2 grid
    c = pd.read_csv(RES / "ring_screen_clusters.csv")
    g = c[c.stage2_applies.astype(bool) & c.run_up.notna()].copy()
    print("Stage 2 evaluated clusters:", len(g), "refs:", g.ref_key.notna().sum() if "ref_key" in g else "")
    grid = []
    for sh in (0.10, 0.15, 0.20, 0.25, 0.30):
        for ru in (0.10, 0.15, 0.20, 0.30):
            for rv in (0.3, 0.5, 0.7):
                f = g[(g.ring_share_max_hour >= sh) & (g.run_up >= ru) & (g.reversal >= rv)]
                grid.append(dict(share_min=sh, run_up_min=ru, reversal_min=rv, n_flagged=len(f),
                                 flagged=" ".join(f.cluster_id)))
    grid = pd.DataFrame(grid)
    grid.to_csv(RES / "robust_stage2_grid.csv", index=False)
    print(grid.groupby("n_flagged").size())
    print(g[["cluster_id", "reference", "ring_share_max_hour", "run_up", "reversal", "final_flag"]].to_string(index=False))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
