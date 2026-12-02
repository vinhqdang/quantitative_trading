"""Find each Hyperliquid account's first non-funding ledger event (deposit/transfer) time, as an
account-age proxy.

Modes:
  fartcoin    accounts with traded notional (px * sz, liquidation fills excluded) >= 10,000 USD in
              the FARTCOIN window (2026-04-08 20:00 to 2026-04-09 00:00 UTC) from fartcoin_fills.parquet.
              Output DATADIR/age_fartcoin.parquet: address, event_volume_usd, event_net_usd
              (signed, side == 'buy' positive), first_ledger_time (ms, nullable).
  background  distinct top_vol_account values over perp coin-hours (coin not starting with '@') with
              top_vol_usd >= 100,000 in allcoins_coin_hour_B.parquet.
              Outputs DATADIR/age_background_B.parquet (account, first_ledger_time) and
              DATADIR/coinhour_top_age_B.parquet (coin, hour, top_vol_account, top_vol_usd,
              side_volume_usd, first_ledger_time).

First ledger time lookup per account, in order:
  1. DATADIR/age_cache/<addr>.json  (written by this script; first row or [] if none)
  2. DATADIR/ledger_cache/<addr>.json (written by fetch_funding.py; startTime=0, so the earliest
     row is the account's first event). A cache with no rows is NOT trusted as "no events" because
     that cache was bounded by an endTime in 2025; such accounts are queried from the API.
  3. Otherwise one userNonFundingLedgerUpdates call with startTime=0 (first row only, no pagination).

Sleeps >= 1.2 s between API calls, exponential back-off on 429/5xx and on network errors, and is
resumable: finished accounts are cached, failed ones are retried on the next run.

Usage: python fetch_account_age.py DATADIR fartcoin background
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
SENTINEL = "0x" + "f" * 40  # top_vol_account placeholder seen in the coin-hour data, not an account
MIN_NOTIONAL = 10_000.0
TOP_MIN_USD = 100_000.0
FART_START = pd.Timestamp("2026-04-08 20:00", tz="UTC")
FART_END = pd.Timestamp("2026-04-09 00:00", tz="UTC")
SLEEP_S = 1.2
MAX_TRIES = 8
_last_call = [0.0]
API_CALLS = [0]


def post(body):
    data = json.dumps(body).encode()
    for attempt in range(MAX_TRIES):
        wait = SLEEP_S - (time.time() - _last_call[0])
        if wait > 0:
            time.sleep(wait)
        _last_call[0] = time.time()
        API_CALLS[0] += 1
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
    raise RuntimeError(f"gave up after {MAX_TRIES} tries")


def load_json(p):
    try:
        return json.loads(p.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def save_json(p, obj):
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj))
    os.replace(tmp, p)


def cached_first(d, addr):
    """Return (found, first_ms). found=False means the account still needs an API call."""
    a = load_json(d / "age_cache" / f"{addr}.json")
    if a is not None:
        rows = a.get("first") if isinstance(a, dict) else a
        if not rows:
            return True, None
        return True, int(rows["time"])
    c = load_json(d / "ledger_cache" / f"{addr}.json")
    if c and c.get("rows"):
        return True, min(int(r["time"]) for r in c["rows"])
    return False, None


def first_ledger_time(d, addr):
    found, val = cached_first(d, addr)
    if found:
        return val, "cache"
    page = post({"type": "userNonFundingLedgerUpdates", "user": addr, "startTime": 0})
    first = min(page, key=lambda r: int(r["time"])) if page else None
    save_json(d / "age_cache" / f"{addr}.json", {"user": addr, "first": first if first else []})
    return (int(first["time"]) if first else None), "api"


def fartcoin_accounts(d):
    f = pd.read_parquet(d / "fartcoin_fills.parquet",
                        columns=["address", "price", "size", "side", "timestamp", "is_liquidation"])
    f = f[(f.timestamp >= FART_START) & (f.timestamp <= FART_END) & ~f.is_liquidation]
    f = f.assign(addr=f.address.str.lower(), notional=f.price * f.size,
                 signed=(f.price * f.size) * f.side.map({"buy": 1.0, "sell": -1.0}).fillna(0.0))
    g = f.groupby("addr").agg(event_volume_usd=("notional", "sum"), event_net_usd=("signed", "sum"))
    g = g[(g.event_volume_usd >= MIN_NOTIONAL) & (g.index != ZERO)].reset_index()
    return g.rename(columns={"addr": "address"})


def background_rows(d):
    b = pd.read_parquet(d / "allcoins_coin_hour_B.parquet",
                        columns=["coin", "hour", "side_volume_usd", "top_vol_account",
                                 "top_vol_usd"])
    b = b[~b.coin.str.startswith("@") & (b.top_vol_usd >= TOP_MIN_USD)].copy()
    b["top_vol_account"] = b.top_vol_account.str.lower()
    b = b[~b.top_vol_account.isin([ZERO, SENTINEL])]
    return b.reset_index(drop=True)


def count_status(d, addrs):
    done = sum(1 for a in addrs if cached_first(d, a)[0])
    return done, len(addrs) - done


def run_accounts(d, addrs, label):
    """Resolve first_ledger_time for all addresses, with progress lines. Returns dict and error list."""
    out, errors = {}, {}
    t0 = time.time()
    for i, a in enumerate(addrs, 1):
        try:
            out[a], src = first_ledger_time(d, a)
        except Exception as e:  # keep going; the account is retried on the next run
            errors[a] = repr(e)
            print(f"[{label} {i}/{len(addrs)}] ERROR {a}: {e!r}", flush=True)
            continue
        if src == "api" and API_CALLS[0] % 25 == 0:
            print(f"[{label} {i}/{len(addrs)}] api_calls={API_CALLS[0]} "
                  f"elapsed={time.time() - t0:.0f}s", flush=True)
    return out, errors


def main(d, modes):
    t0 = time.time()
    (d / "age_cache").mkdir(exist_ok=True)
    results = {}

    if "fartcoin" in modes:
        fa = fartcoin_accounts(d)
        addrs = sorted(fa.address)
        done, todo = count_status(d, addrs)
        print(f"fartcoin: {len(addrs)} accounts (>= {MIN_NOTIONAL:,.0f} USD in window); "
              f"already cached={done}, to fetch={todo}", flush=True)
        ft, err = run_accounts(d, addrs, "fartcoin")
        fa["first_ledger_time"] = fa.address.map(ft).astype("Int64")
        fa.to_parquet(d / "age_fartcoin.parquet", index=False)
        results["fartcoin"] = (len(addrs), err)
        print(f"fartcoin: wrote {d / 'age_fartcoin.parquet'} ({len(fa)} rows, "
              f"first_ledger_time null={fa.first_ledger_time.isna().sum()}, errors={len(err)})",
              flush=True)

    if "background" in modes:
        bg = background_rows(d)
        addrs = sorted(bg.top_vol_account.unique())
        done, todo = count_status(d, addrs)
        print(f"background: {len(bg)} perp coin-hours with top_vol_usd >= {TOP_MIN_USD:,.0f}; "
              f"{len(addrs)} distinct top_vol_account (zero and 0xff..ff sentinel excluded); "
              f"already cached={done}, to fetch={todo}", flush=True)
        bt, err = run_accounts(d, addrs, "background")
        acc = pd.DataFrame({"account": addrs})
        acc["first_ledger_time"] = acc.account.map(bt).astype("Int64")
        acc.to_parquet(d / "age_background_B.parquet", index=False)
        bg["first_ledger_time"] = bg.top_vol_account.map(bt).astype("Int64")
        bg[["coin", "hour", "top_vol_account", "top_vol_usd", "side_volume_usd",
            "first_ledger_time"]].to_parquet(d / "coinhour_top_age_B.parquet", index=False)
        results["background"] = (len(addrs), err)
        print(f"background: wrote {d / 'age_background_B.parquet'} ({len(acc)} accounts, "
              f"null={acc.first_ledger_time.isna().sum()}, errors={len(err)}) and "
              f"{d / 'coinhour_top_age_B.parquet'} ({len(bg)} rows)", flush=True)

    print(f"done in {time.time() - t0:.0f}s; api_calls={API_CALLS[0]}", flush=True)
    for mode, (n, err) in results.items():
        for a, e in err.items():
            print(f"  {mode} errored {a}: {e}", flush=True)


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) < 2:
        print(__doc__)
        sys.exit(2)
    d = Path(args[0])
    modes = args[1:]
    bad = [m for m in modes if m not in ("fartcoin", "background")]
    if bad:
        sys.exit(f"unknown mode(s): {bad}; choose from fartcoin, background")
    main(d, modes)
