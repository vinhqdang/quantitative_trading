"""Screen "fresh and large": among accounts younger than D days, rank by notional traded in the event window.

Account age = time from the account's first ledger event (deposit or transfer, public info API) to the start of
the event window. Inputs in DATADIR:
  funding_features_jelly.parquet, funding_features_xpl.parquet (fetch_funding.py: accounts with >= 10k USD in window),
  age_fartcoin.parquet (fetch_account_age.py, same rule), jelly_fills.parquet, xpl_fills.parquet,
  coinhour_top_age_B.parquet (fetch_account_age.py: top account by volume of every perp coin-hour of 26-28 Aug 2025
  with at least 100k USD, from background_allcoins.py).
Outputs in OUTDIR: fresh_large_ranks.csv (rank of each labelled account) and fresh_large_false_alarms.csv
(share of ordinary coin-hours whose largest account is younger than D days: alarms the screen would raise
across the exchange when no labelled episode is going on).

Usage: python fresh_large.py DATADIR OUTDIR
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from benchmark import LABELS  # noqa: E402

AGES = (1, 3, 7, 14, 30)
WINDOWS = {"JELLY": ("2025-03-25 09:00", "2025-03-26 16:00"), "XPL": ("2025-08-26 18:00", "2025-08-27 00:00"),
           "FARTCOIN": ("2026-04-08 20:00", "2026-04-09 00:00")}


def age_days(first_ms, t0):
    return (t0 - pd.to_datetime(first_ms.astype("float"), unit="ms", utc=True)).dt.total_seconds() / 86400


def event_table(d, name):
    t0, t1 = (pd.Timestamp(x, tz="UTC") for x in WINDOWS[name])
    if name == "FARTCOIN":
        a = pd.read_parquet(d / "age_fartcoin.parquet").rename(columns={"address": "user", "event_volume_usd": "vol"})
        a["age_d"] = age_days(a.first_ledger_time, t0)
        return a[["user", "vol", "age_d"]]
    f = pd.read_parquet(d / f"funding_features_{name.lower()}.parquet")
    f["age_d"] = age_days(f.first_ledger_time, t0)
    x = pd.read_parquet(d / f"{name.lower()}_fills.parquet")
    x = x[~x.liq]
    x["t"] = pd.to_datetime(x.t, utc=True)
    x = x[(x.t >= t0) & (x.t < t1)]
    vol = (x.px * x.sz).groupby(x.user).sum().rename("vol")
    return f.join(vol, on="user")[["user", "vol", "age_d"]]


def main(d, out):
    rows = []
    for name in WINDOWS:
        t = event_table(d, name)
        lab = t.user.isin(LABELS[name])
        for D in AGES:
            g = t[t.age_d < D].sort_values("vol", ascending=False).reset_index(drop=True)
            ranks = (g.index[g.user.isin(LABELS[name])] + 1).tolist()
            rows.append(dict(episode=name, max_age_days=D, accounts_in_window=len(t), young_accounts=len(g),
                             labelled=int(lab.sum()), labelled_found=len(ranks), label_ranks=" ".join(map(str, ranks))))
    ranks = pd.DataFrame(rows)
    ranks.to_csv(out / "fresh_large_ranks.csv", index=False)

    c = pd.read_parquet(d / "coinhour_top_age_B.parquet")
    c = c[~c.coin.str.startswith("@") & ~c.top_vol_account.str.startswith("0xffffffff")]
    c["age_d"] = age_days(c.first_ledger_time, pd.to_datetime(c.hour, utc=True))
    c = c[c.coin != "XPL"]  # XPL is the labelled episode of this period
    days = c.hour.nunique() / 24
    fa = []
    for D in AGES:
        for vmin in (1e5, 1e6):
            h = c[(c.age_d < D) & (c.top_vol_usd >= vmin)]
            n = c[c.top_vol_usd >= vmin]
            fa.append(dict(max_age_days=D, min_top_volume_usd=vmin, coin_hours=len(n), alarms=len(h),
                           share=len(h) / max(len(n), 1), alarms_per_day=len(h) / days, coins=h.coin.nunique()))
    fa = pd.DataFrame(fa)
    fa.to_csv(out / "fresh_large_false_alarms.csv", index=False)
    with pd.option_context("display.width", 200):
        print(ranks.to_string(index=False))
        print(fa.to_string(index=False))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
