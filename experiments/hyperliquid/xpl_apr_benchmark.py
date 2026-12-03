"""Score the account-level screens on the XPL episode of 2 April 2026 (seven accounts, liquidated 21:10 UTC).

Arkham reported the episode on 3 April 2026 (seven coordinated accounts, 1.85 M USD deposited, 4.63 M USD
withdrawn, about 2.78 M USD gained, about 0.6 M USD loss to the HLP vault). Labels are the seven accounts of the
liquidation-cluster case study (case_studies_accounts.csv, candidate XPL_Long_20260402_2110), whose deposits,
withdrawals and net extraction match the reported figures.

Inputs: DATADIR/case_market/XPL_2026-03-26 ... 04-03.parquet (Hydromancer Reservoir fills, all accounts).
Screens and metrics as in benchmark.py (coinc, volume, net, pair; hourly windows; background = XPL hours of
26 Mar - 3 Apr without a labelled account), fresh_large.py (accounts with >= 10k USD in the build-up window
09:00-21:00 UTC on 2 April; age from the first ledger event, fetch_account_age.py cache or API) and
label_hits.py (alarm rule: top account of the coin-hour >= 1 M USD, alarm if top1 or top2 younger than D days),
plus counterparty concentration (largest share of an account's traded value done against one other account).

Usage: python experiments/hyperliquid/xpl_apr_benchmark.py DATADIR
Outputs: results/hyperliquid/xpl_apr_{ranks,calibration,fresh_large,label_hits,concentration}.csv
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_account_age as fa  # noqa: E402
from benchmark import evaluate, per_window, unify  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
RES = REPO / "results" / "hyperliquid"
DAYS = pd.date_range("2026-03-26", "2026-04-03").strftime("%Y-%m-%d")
W0, W1 = pd.Timestamp("2026-04-02 09:00", tz="UTC"), pd.Timestamp("2026-04-02 21:00", tz="UTC")


def main(d):
    raw = pd.concat([pd.read_parquet(d / "case_market" / f"XPL_{x}.parquet") for x in DAYS], ignore_index=True)
    acc = pd.read_csv(RES / "case_studies_accounts.csv")
    labels = set(acc.loc[acc.candidate == "XPL_Long_20260402_2110", "address"].str.lower())
    assert len(labels) == 7
    f = unify("FARTCOIN", raw)  # Reservoir schema
    f["user"] = f.user.str.lower()
    print("fills", len(f), "hours", f.t.dt.floor("h").nunique(), flush=True)

    sc = per_window(f)
    tab, cal = evaluate("XPL Apr", sc, sc.user.isin(labels))
    tab.to_csv(RES / "xpl_apr_ranks.csv", index=False)
    pd.DataFrame([cal]).to_csv(RES / "xpl_apr_calibration.csv", index=False)
    print(tab.to_string(index=False)); print(cal, flush=True)

    # counterparty concentration (trade_id pairs, forced fills dropped)
    r = raw[~raw.is_liquidation.astype(bool)].copy()
    r["address"] = r.address.str.lower()
    r["usd"] = r.price * r["size"]
    m = r.merge(r[["trade_id", "address"]], on="trade_id", suffixes=("", "_cp"))
    m = m[m.address != m.address_cp]
    m = m[m.address.isin(labels)]
    conc = []
    for u, g in m.groupby("address"):
        by = g.groupby("address_cp").usd.sum().sort_values(ascending=False)
        conc.append(dict(account=u, traded_usd=g.usd.sum(), top_cp=by.index[0], top_cp_share=by.iloc[0] / by.sum(),
                         ring_cp_share=by[by.index.isin(labels)].sum() / by.sum()))
    conc = pd.DataFrame(conc)
    conc.to_csv(RES / "xpl_apr_concentration.csv", index=False)
    print(conc.to_string(index=False), flush=True)

    # fresh and large
    w = f[(f.t >= W0) & (f.t < W1)]
    vol = w.groupby("user").usd.sum()
    vol = vol[vol >= 10_000]
    hub = f.groupby([f.t.dt.floor("h"), "user"]).usd.sum().reset_index()
    hub.columns = ["h", "user", "usd"]
    hub = hub.sort_values(["h", "usd"], ascending=[True, False])
    hub["rk"] = hub.groupby("h").cumcount() + 1
    top = hub[(hub.rk <= 2)]
    top = top[top.groupby("h").usd.transform("max") >= 1e6]
    need = sorted(set(vol.index) | set(top.user))
    need = [a for a in need if a not in (fa.ZERO, fa.SENTINEL)]
    print("ages needed", len(need), flush=True)
    first = {}
    for i, a in enumerate(need):
        for k in range(3):
            try:
                v, src = fa.first_ledger_time(d, a)
                break
            except Exception as e:  # noqa: BLE001
                print("retry", a, e, flush=True)
        first[a] = np.nan if v is None else float(v)
        if src == "api":
            import time; time.sleep(1.2)
        if i % 100 == 0:
            print(i, flush=True)
    t = pd.DataFrame(dict(user=vol.index, vol=vol.values))
    t["age_d"] = (W0.value / 1e6 - t.user.map(first)) / 86_400_000
    rows = []
    for D in (1, 3, 7, 14, 30):
        g = t[t.age_d < D].sort_values("vol", ascending=False).reset_index(drop=True)
        ranks = (g.index[g.user.isin(labels)] + 1).tolist()
        rows.append(dict(episode="XPL Apr", max_age_days=D, accounts_in_window=len(t), young_accounts=len(g),
                         labelled=7, labelled_found=len(ranks), label_ranks=" ".join(map(str, ranks))))
    fr = pd.DataFrame(rows)
    fr.to_csv(RES / "xpl_apr_fresh_large.csv", index=False)
    print(fr.to_string(index=False))

    # alarm rule
    top = top.assign(age_h=(top.h.astype("int64") // 10**6 if top.h.dtype.kind == "M" else 0))
    top["age_h"] = [(h.value / 1e6 - first.get(u, np.nan)) / 3.6e6 for h, u in zip(top.h, top.user)]
    lh = []
    for D in (1, 3, 7, 14):
        al = top[top.age_h < 24 * D]
        lab = al[al.user.isin(labels)]
        lh.append(dict(episode="XPL Apr", D_days=D, qualifying_hours=top.h.nunique(), alarm_hours=al.h.nunique(),
                       labelled_alarm_hours=lab.h.nunique(), labelled_accounts_firing=lab.user.nunique(),
                       labelled_hours=" ".join(sorted(lab.h.dt.strftime("%Y-%m-%d %H:00").unique())),
                       first_labelled_alarm=lab.h.min()))
    lh = pd.DataFrame(lh)
    lh.to_csv(RES / "xpl_apr_label_hits.csv", index=False)
    print(lh.to_string(index=False))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
