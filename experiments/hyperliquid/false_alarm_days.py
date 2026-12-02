"""False-alarm rate of a label-free "young large account" screen on ordinary Hyperliquid perp coin-hours.

Sample 30 days uniformly from 2025-11-18 to 2026-11-17 (numpy seed 20261202; 2025-11-18 and
2026-04-07..2026-04-10 excluded). For each day, the Hydromancer Reservoir fills_perp file is aggregated
remotely with duckdb (httpfs), liquidation fills excluded, to one row per coin-hour: coin_volume
(sum over accounts / 2), top1 and top2 accounts by traded notional and their notionals.
DATADIR/fa_coinhour_top.parquet is saved cumulatively after every day (resumable).

Qualifying coin-hours are those whose largest account traded >= 1,000,000 USD. For the top1 and top2
accounts of those coin-hours, the first ledger event time comes from fetch_account_age.py (same
functions, caches and >= 1.2 s pacing). The screen alarms for D days when top1 or top2 has a first
ledger event less than D days before the start of the hour; the top1-only variant uses top1 alone.

Outputs:
  DATADIR/fa_coinhour_top.parquet  all sampled coin-hours (day, coin, hour_ms, coin_volume, n_accounts,
                                   top1_addr, top1_notional, top2_addr, top2_notional)
  DATADIR/fa_alarms.parquet        one row per (D_days, qualifying coin-hour) where the screen alarms
  results/hyperliquid/false_alarm_days.csv  summary table per D (top1 or top2, and top1 only)

Usage: python experiments/hyperliquid/false_alarm_days.py DATADIR
"""
import datetime as dt
import os
import sys
import time
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_account_age as fa  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
RESULTS = REPO / "results" / "hyperliquid"
URL = ("https://huggingface.co/datasets/Hydromancer/hyperliquid-reservoir/resolve/main/"
       "fills_perp/hyperliquid/fills_perp_hyperliquid_{day}.parquet")
FIRST, LAST = dt.date(2025, 11, 18), dt.date(2026, 11, 17)
EXCLUDE = {FIRST} | {dt.date(2026, 4, 7) + dt.timedelta(i) for i in range(4)}
N_DAYS, SEED = 30, 20261202
TOP_MIN_USD = 1_000_000.0
DS = (1, 3, 7, 14)
HOUR_MS, DAY_MS = 3_600_000, 86_400_000
SENTINELS = {fa.ZERO, fa.SENTINEL}
MAX_DAY_TRIES = 3
MAX_ACCOUNT_PASSES = 3

DAY_SQL = """
WITH f AS (
  SELECT coin, epoch_ms(date_trunc('hour', "timestamp")) AS hour_ms, lower(address) AS addr,
         sum(CAST(price AS DOUBLE) * CAST(size AS DOUBLE)) AS notional
  FROM read_parquet('{url}')
  WHERE NOT is_liquidation
  GROUP BY 1, 2, 3
), r AS (
  SELECT coin, hour_ms, addr, notional,
         row_number() OVER (PARTITION BY coin, hour_ms ORDER BY notional DESC, addr) AS rn,
         sum(notional) OVER (PARTITION BY coin, hour_ms) AS tot,
         count(*) OVER (PARTITION BY coin, hour_ms) AS n_accounts
  FROM f
)
SELECT coin, hour_ms,
       max(tot) / 2 AS coin_volume,
       max(n_accounts) AS n_accounts,
       max(CASE WHEN rn = 1 THEN addr END) AS top1_addr,
       max(CASE WHEN rn = 1 THEN notional END) AS top1_notional,
       max(CASE WHEN rn = 2 THEN addr END) AS top2_addr,
       max(CASE WHEN rn = 2 THEN notional END) AS top2_notional
FROM r
GROUP BY coin, hour_ms
"""


def sample_days():
    pool = [FIRST + dt.timedelta(i) for i in range((LAST - FIRST).days + 1)]
    pool = [x for x in pool if x not in EXCLUDE]
    np.random.seed(SEED)
    idx = np.random.choice(len(pool), N_DAYS, replace=False)
    return sorted(pool[i] for i in idx)


def save_parquet(df, path):
    tmp = path.with_suffix(".tmp")
    df.to_parquet(tmp, index=False)
    os.replace(tmp, path)


def aggregate_coinhours(d):
    t0 = time.time()
    coinhour_path = d / "fa_coinhour_top.parquet"
    cum = pd.read_parquet(coinhour_path) if coinhour_path.exists() else None
    done = set(cum.day) if cum is not None else set()
    days = sample_days()
    print(f"sampled {len(days)} days (numpy seed {SEED}; pool {(LAST - FIRST).days + 1 - len(EXCLUDE)} days):",
          flush=True)
    for x in days:
        print(f"  {x.isoformat()}", flush=True)

    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs; SET TimeZone='UTC';")
    failed_attempts = 0
    for x in days:
        key = x.isoformat()
        if key in done:
            print(f"skip {key} (already aggregated)", flush=True)
            continue
        part = None
        for attempt in range(1, MAX_DAY_TRIES + 1):
            try:
                part = con.execute(DAY_SQL.format(url=URL.format(day=key))).df()
                part.insert(0, "day", key)
                break
            except Exception as e:  # retry; the day is resumed on the next run if all tries fail
                failed_attempts += 1
                print(f"{key} attempt {attempt} failed: {e!r}", flush=True)
                time.sleep(10 * attempt)
        if part is None:
            raise SystemExit(f"day {key} failed {MAX_DAY_TRIES} times; rerun to resume")
        cum = part if cum is None else pd.concat([cum, part], ignore_index=True)
        save_parquet(cum, coinhour_path)
        done.add(key)
        print(f"{key}: {len(part)} coin-hours (cumulative {len(cum)}, {len(done)}/{len(days)} days, "
              f"elapsed {time.time() - t0:.0f}s)", flush=True)
    print(f"aggregation done: failed attempts={failed_attempts}", flush=True)
    return cum, days


def resolve_ages(d, q):
    addrs = pd.unique(pd.concat([q.top1_addr, q.top2_addr]).dropna())
    addrs = sorted(a for a in addrs if a not in SENTINELS)
    done, todo = fa.count_status(d, addrs)
    print(f"accounts: {len(addrs)} distinct top1/top2 of qualifying coin-hours (sentinels excluded); "
          f"already cached={done}, to fetch={todo}", flush=True)
    ages = {}
    errs = {}
    for p in range(1, MAX_ACCOUNT_PASSES + 1):
        got, errs = fa.run_accounts(d, [a for a in addrs if a not in ages], f"age pass {p}")
        ages.update(got)
        if not errs:
            break
        print(f"pass {p}: {len(errs)} accounts errored, retrying", flush=True)
        time.sleep(30 * p)
    if errs:
        raise SystemExit(f"{len(errs)} accounts still failing after {MAX_ACCOUNT_PASSES} passes; rerun to resume")
    return {a: (np.nan if v is None else float(v)) for a, v in ages.items()}


def main(d):
    t0 = time.time()
    d.mkdir(parents=True, exist_ok=True)
    (d / "age_cache").mkdir(exist_ok=True)
    RESULTS.mkdir(parents=True, exist_ok=True)

    cum, days = aggregate_coinhours(d)

    q = cum[cum.top1_notional >= TOP_MIN_USD].copy()
    print(f"coin-hours: {len(cum)} over {cum.day.nunique()} days; qualifying (top1 >= 1M USD): {len(q)}",
          flush=True)

    ages = resolve_ages(d, q)
    print(f"ages resolved for {len(ages)} accounts; elapsed {time.time() - t0:.0f}s", flush=True)

    q["age1_h"] = (q.hour_ms - q.top1_addr.map(ages)) / HOUR_MS
    q["age2_h"] = (q.hour_ms - q.top2_addr.map(ages)) / HOUR_MS
    q["hour_utc"] = pd.to_datetime(q.hour_ms, unit="ms", utc=True)
    unknown = int((q.age1_h.isna() | (q.top2_addr.notna() & q.age2_h.isna())).sum())
    print(f"qualifying coin-hours with an unknown top1/top2 age (no ledger event or sentinel): {unknown}",
          flush=True)

    summary, alarm_rows = [], []
    for D in DS:
        lim = D * 24.0
        y1 = (q.age1_h < lim).to_numpy()
        y2 = (q.age2_h < lim).to_numpy()
        alarm = y1 | y2
        a = q[alarm]
        n_alarm, n_top1 = int(alarm.sum()), int(y1.sum())
        summary.append({
            "D_days": D,
            "sampled_days": len(days),
            "qualifying_coinhours": len(q),
            "alarm_coinhours_top1_or_top2": n_alarm,
            "share_top1_or_top2": n_alarm / len(q) if len(q) else np.nan,
            "alarms_per_day_top1_or_top2": n_alarm / len(days),
            "distinct_coins_top1_or_top2": int(a.coin.nunique()),
            "alarm_coinhours_top1_only": n_top1,
            "share_top1_only": n_top1 / len(q) if len(q) else np.nan,
            "alarms_per_day_top1_only": n_top1 / len(days),
            "distinct_coins_top1_only": int(q[y1].coin.nunique()),
            "qualifying_coinhours_unknown_age": unknown,
        })
        alarm_rows.append(a.assign(
            D_days=D,
            top1_alarm=y1[alarm],
            young_side=np.select([y1[alarm] & y2[alarm], y1[alarm]], ["both", "top1"], "top2"),
        ))

    alarms = pd.concat(alarm_rows, ignore_index=True)[[
        "D_days", "day", "coin", "hour_utc", "coin_volume", "n_accounts",
        "top1_addr", "top1_notional", "age1_h", "top2_addr", "top2_notional", "age2_h",
        "top1_alarm", "young_side"]]
    save_parquet(alarms, d / "fa_alarms.parquet")

    summary = pd.DataFrame(summary)
    out = summary.copy()
    for c in ("share_top1_or_top2", "share_top1_only"):
        out[c] = out[c].round(4)
    for c in ("alarms_per_day_top1_or_top2", "alarms_per_day_top1_only"):
        out[c] = out[c].round(3)
    out.to_csv(RESULTS / "false_alarm_days.csv", index=False)
    print("\nSUMMARY", flush=True)
    print(out.to_string(index=False), flush=True)

    q["young_h"] = np.fmin(q.age1_h, q.age2_h)
    young_top1 = q.age1_h.fillna(np.inf) <= q.age2_h.fillna(np.inf)
    q["account"] = np.where(young_top1, q.top1_addr, q.top2_addr)
    q["role"] = np.where(young_top1, "top1", "top2")
    q["notional"] = np.where(young_top1, q.top1_notional, q.top2_notional)
    youngest = (q[q.young_h < 14 * 24].sort_values("young_h").head(20)
                [["coin", "hour_utc", "account", "role", "young_h", "notional"]]
                .rename(columns={"young_h": "age_hours"}))
    youngest["age_days"] = (youngest.age_hours / 24).round(2)
    youngest["age_hours"] = youngest.age_hours.round(2)
    youngest["notional"] = youngest.notional.round(0)
    print("\nTOP 20 YOUNGEST ALARM ACCOUNTS (any D; all of them alarm at D=14)", flush=True)
    print(youngest.to_string(index=False), flush=True)

    print(f"\nwrote {d / 'fa_alarms.parquet'} ({len(alarms)} rows)")
    print(f"wrote {RESULTS / 'false_alarm_days.csv'}")
    print(f"done in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    main(Path(sys.argv[1]))
