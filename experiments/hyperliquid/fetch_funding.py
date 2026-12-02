"""Fetch non-funding ledger history (deposits, withdrawals, transfers) for accounts active in the
JELLY and XPL event windows, and derive per-account funding features.

Accounts: per episode, every account whose traded notional (px * sz, liquidation fills excluded)
inside the event window is at least 10,000 USD, excluding the zero address. Each account is queried
with userNonFundingLedgerUpdates from 0 (account creation) to the episode end + 1 day, paginating
on startTime. Raw responses are cached per account in DATADIR/ledger_cache/<address>.json, so a
rerun skips finished accounts and retries the rest.

Outputs per episode:
  funding_<episode>.parquet           one row per ledger update
  funding_features_<episode>.parquet  one row per account

Deposit features use kind == "deposit". "Before event" means before the episode window start.
The usdc amount is taken from delta.usdc, then delta.usdcValue, then delta.amount. The counterparty
is the first of delta.destination / source / vault / user that is not the account itself.

Usage: python fetch_funding.py DATADIR [jelly] [xpl]
"""
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pandas as pd

API = "https://api.hyperliquid.xyz/info"
ZERO = "0x" + "0" * 40
MIN_NOTIONAL = 10_000.0
PAGE = 2000
DAY_MS = 86_400_000
SLEEP_S = 1.2
MAX_TRIES = 8

EPISODES = {
    "jelly": dict(file="jelly_fills.parquet", start="2025-03-25 09:00", end="2025-03-26 16:00"),
    "xpl": dict(file="xpl_fills.parquet", start="2025-08-26 18:00", end="2025-08-27 00:00"),
}
LEDGER_COLS = ["episode", "user", "time", "kind", "usdc", "counterparty", "delta"]
FEAT_COLS = ["user", "first_ledger_time", "first_deposit_time", "n_deposits", "total_deposit_usd",
             "last_deposit_before_event_time", "last_deposit_before_event_usd",
             "n_distinct_counterparties"]
_last_call = [0.0]


def to_ms(ts):
    return int(pd.Timestamp(ts, tz="UTC").value // 10**6)


def select_accounts(d, ep):
    cfg = EPISODES[ep]
    f = pd.read_parquet(d / cfg["file"], columns=["t", "user", "px", "sz", "liq"])
    w = f[(f.t >= pd.Timestamp(cfg["start"])) & (f.t <= pd.Timestamp(cfg["end"]))
          & ~f.liq & (f.user != ZERO)]
    notional = (w.px * w.sz).groupby(w.user).sum()
    return set(notional[notional >= MIN_NOTIONAL].index)


def post(body):
    data = json.dumps(body).encode()
    for attempt in range(MAX_TRIES):
        wait = SLEEP_S - (time.time() - _last_call[0])
        if wait > 0:
            time.sleep(wait)
        _last_call[0] = time.time()
        req = urllib.request.Request(API, data=data, headers={"Content-Type": "application/json"})
        try:
            return json.load(urllib.request.urlopen(req, timeout=60))
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                time.sleep(min(2 ** (attempt + 1), 120))  # exponential back-off
                continue
            raise
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            time.sleep(min(2 ** attempt, 60))
    raise RuntimeError(f"gave up after {MAX_TRIES} tries: {body}")


def fetch_account(addr, end_ms):
    rows, seen, start = [], set(), 0
    while True:
        page = post({"type": "userNonFundingLedgerUpdates", "user": addr,
                     "startTime": start, "endTime": end_ms})
        new = 0
        for r in page:
            key = json.dumps(r, sort_keys=True)
            if key not in seen:
                seen.add(key)
                rows.append(r)
                new += 1
        if len(page) < PAGE:
            break
        last = page[-1]["time"]
        if new == 0 or last < start:
            raise RuntimeError(f"pagination stalled at startTime={start}")
        start = last  # inclusive; boundary duplicates are dropped by the seen-set
    return rows


def load_cache(p):
    try:
        return json.loads(p.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def save_cache(p, obj):
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj))
    os.replace(tmp, p)


def parse(addr, r):
    dl = r.get("delta") or {}
    usdc = math.nan
    for k in ("usdc", "usdcValue", "amount"):
        if dl.get(k) is not None:
            try:
                usdc = float(dl[k])
            except (TypeError, ValueError):
                pass
            break
    cp = None
    for k in ("destination", "source", "vault", "user"):
        v = dl.get(k)
        if isinstance(v, str) and v.lower() != addr.lower():
            cp = v.lower()
            break
    return dict(time=int(r["time"]), kind=dl.get("type"), usdc=usdc, counterparty=cp,
                delta=json.dumps(dl, sort_keys=True))


def features(addr, ev_start, parsed):
    deps = [p for p in parsed if p["kind"] == "deposit"]
    before = [p for p in deps if p["time"] < ev_start]
    last_t, last_usd = None, None
    if before:
        last_t = max(p["time"] for p in before)
        vals = [p["usdc"] for p in before if p["time"] == last_t and not math.isnan(p["usdc"])]
        last_usd = sum(vals) if vals else math.nan
    total = sum(p["usdc"] for p in deps if not math.isnan(p["usdc"]))
    cps = {p["counterparty"] for p in parsed if p["counterparty"]}
    return dict(user=addr,
                first_ledger_time=min(p["time"] for p in parsed) if parsed else None,
                first_deposit_time=min(p["time"] for p in deps) if deps else None,
                n_deposits=len(deps), total_deposit_usd=total,
                last_deposit_before_event_time=last_t,
                last_deposit_before_event_usd=last_usd,
                n_distinct_counterparties=len(cps))


def main(d, episodes):
    t0 = time.time()
    cdir = d / "ledger_cache"
    cdir.mkdir(exist_ok=True)
    members, need_end = {}, {}
    for ep in episodes:
        members[ep] = select_accounts(d, ep)
        print(f"{ep}: {len(members[ep])} accounts with >= {MIN_NOTIONAL:,.0f} USD traded "
              f"notional in the event window (zero address excluded)", flush=True)
        end = to_ms(EPISODES[ep]["end"]) + DAY_MS
        for a in members[ep]:
            need_end[a] = max(need_end.get(a, 0), end)
    todo = sorted(need_end)
    print(f"{len(todo)} unique accounts across episodes", flush=True)

    errors, fetched_rows, fetched = {}, 0, 0
    for i, a in enumerate(todo, 1):
        p = cdir / f"{a}.json"
        cached = load_cache(p)
        if cached and cached["end_ms"] >= need_end[a]:
            continue
        try:
            rows = fetch_account(a, need_end[a])
        except Exception as e:  # keep going; the account is retried on the next run
            errors[a] = repr(e)
            print(f"[{i}/{len(todo)}] ERROR {a}: {e!r}", flush=True)
            continue
        save_cache(p, {"user": a, "end_ms": need_end[a], "rows": rows})
        fetched += 1
        fetched_rows += len(rows)
        if fetched % 20 == 0:
            print(f"[{i}/{len(todo)}] fetched={fetched} rows_this_run={fetched_rows} "
                  f"elapsed={time.time() - t0:.0f}s", flush=True)

    for ep in episodes:
        ep_end = to_ms(EPISODES[ep]["end"]) + DAY_MS
        ev_start = to_ms(EPISODES[ep]["start"])
        ledger, feats, missing = [], [], []
        for a in sorted(members[ep]):
            c = load_cache(cdir / f"{a}.json")
            if not c or c["end_ms"] < ep_end:
                missing.append(a)
                continue
            parsed = [parse(a, r) for r in c["rows"] if r["time"] <= ep_end]
            for q in parsed:
                ledger.append(dict(episode=ep, user=a, time=q["time"], kind=q["kind"],
                                   usdc=q["usdc"], counterparty=q["counterparty"],
                                   delta=q["delta"]))
            feats.append(features(a, ev_start, parsed))
        ldf = pd.DataFrame(ledger, columns=LEDGER_COLS)
        ldf["time"] = ldf["time"].astype("int64")
        ldf["usdc"] = ldf["usdc"].astype("float64")
        fdf = pd.DataFrame(feats, columns=FEAT_COLS)
        for col in ["first_ledger_time", "first_deposit_time", "n_deposits",
                    "last_deposit_before_event_time", "n_distinct_counterparties"]:
            fdf[col] = fdf[col].astype("Int64")
        fdf["total_deposit_usd"] = fdf["total_deposit_usd"].astype("float64")
        fdf["last_deposit_before_event_usd"] = fdf["last_deposit_before_event_usd"].astype("float64")
        ldf.to_parquet(d / f"funding_{ep}.parquet", index=False)
        fdf.to_parquet(d / f"funding_features_{ep}.parquet", index=False)
        print(f"{ep}: wrote {len(ldf)} ledger rows for {len(fdf)} accounts; "
              f"{len(missing)} accounts without a complete cache", flush=True)

    print(f"done in {time.time() - t0:.0f}s; accounts fetched this run={fetched}, "
          f"raw rows fetched this run={fetched_rows}, errored={len(errors)}", flush=True)
    for a, e in errors.items():
        print(f"  errored {a}: {e}", flush=True)


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(2)
    eps = args[1:] or list(EPISODES)
    bad = [e for e in eps if e not in EPISODES]
    if bad:
        sys.exit(f"unknown episode(s): {bad}; choose from {list(EPISODES)}")
    main(Path(args[0]), eps)
