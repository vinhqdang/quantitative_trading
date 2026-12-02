"""Does the alarm rule of false_alarm_days.py fire on the labelled episodes?

Rule: in a coin-hour whose largest account traded at least 1 M USD (liquidation fills excluded), alarm if one of
the two largest accounts by notional is younger than D days (first ledger event, public API) at the start of the
hour. Ages come from fetch_funding.py (JELLY, XPL) and fetch_account_age.py (FARTCOIN); top accounts outside
those lists have unknown age and cannot raise an alarm here, so the alarm counts are lower bounds.
POPCAT cannot be scored (no market-wide fills for its day).

Usage: python label_hits.py DATADIR OUTDIR
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from benchmark import LABELS  # noqa: E402


def fills(d, name):
    if name == "FARTCOIN":
        x = pd.read_parquet(d / "fartcoin_fills.parquet"); x = x[~x.is_liquidation.astype(bool)]
        return pd.DataFrame(dict(t=pd.to_datetime(x.timestamp, utc=True), user=x.address,
                                 usd=x["price"].astype(float) * x["size"].astype(float)))
    x = pd.read_parquet(d / f"{name.lower()}_fills.parquet"); x = x[~x.liq]
    return pd.DataFrame(dict(t=pd.to_datetime(x.t, utc=True), user=x.user, usd=x.px * x.sz))


def main(d, out):
    ages = {}
    for f in ("funding_features_jelly", "funding_features_xpl"):
        a = pd.read_parquet(d / f"{f}.parquet"); ages.update(zip(a.user, a.first_ledger_time.astype(float)))
    a = pd.read_parquet(d / "age_fartcoin.parquet"); ages.update(zip(a.address, a.first_ledger_time.astype(float)))
    rows = []
    for name in ("JELLY", "XPL", "FARTCOIN"):
        x = fills(d, name); x["h"] = x.t.dt.floor("h")
        v = x.groupby(["h", "user"]).usd.sum().reset_index().sort_values(["h", "usd"], ascending=[True, False])
        v["rk"] = v.groupby("h").cumcount() + 1
        top = v[v.rk <= 2].copy()
        top = top[top.groupby("h").usd.transform("max") >= 1e6]
        top["age_h"] = [(h.value / 1e6 - ages.get(u, float("nan"))) / 3.6e6 for h, u in zip(top.h, top.user)]
        for D in (1, 3, 7, 14):
            al = top[top.age_h < 24 * D]
            lab = al[al.user.isin(LABELS[name])]
            rows.append(dict(episode=name, D_days=D, qualifying_hours=top.h.nunique(), alarm_hours=al.h.nunique(),
                             labelled_alarm_hours=lab.h.nunique(),
                             labelled_hours=" ".join(sorted(lab.h.dt.strftime("%Y-%m-%d %H:00").unique())),
                             top_accounts_unknown_age=int(top.age_h.isna().sum())))
    r = pd.DataFrame(rows)
    r.to_csv(out / "label_hits.csv", index=False)
    print(r.to_string(index=False))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
