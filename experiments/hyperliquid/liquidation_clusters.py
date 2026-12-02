"""Search Hyperliquid's public liquidation record for candidate manipulation rings.

Source: Hydromancer Reservoir liquidations_YYYY-MM.parquet (CC BY 4.0), 2025-07 to 2026-11, read
over HTTPS with duckdb httpfs. Only dex == 'hyperliquid' and is_liquidation rows are kept; the side is
'Long' or 'Short' taken from the direction text.

Steps:
  1. Episodes: per (address, coin, side), consecutive liquidation fills less than 10 minutes apart form
     one episode. Recorded: start, end, liquidated notional (sum of price * size), fill count.
  2. Clusters: episodes with liquidated notional >= 250,000 USD are grouped per (coin, side) by
     single-linkage on start time (a gap of more than 30 minutes starts a new cluster). Clusters with
     >= 3 distinct accounts are kept.
  3. Account age: first non-funding ledger event of every clustered account, via
     fetch_account_age.first_ledger_time (same caches: age_cache, ledger_cache). Young = first event
     less than 3 days before the cluster start.
  4. Funding: userNonFundingLedgerUpdates for the 7 days before the cluster start (paged with
     fetch_popcat_ring.paged, one cache per account in cluster_ledger_cache). Counterparties of
     send / spotTransfer / internalTransfer rows are taken from the field that is not the account.
     Only inbound transfers (account is the destination) count as funders for the shared-funder group.
     First deposit = earliest deposit row in that window; if none, the first ledger event when it is a
     deposit.
  5. Cluster features and flag: flagged = at least 3 young accounts OR a funder shared by at least 3
     cluster accounts.

Outputs (DATADIR): liq_hl_fills.parquet (cache of the extracted liquidation fills), liq_clusters.parquet,
liq_cluster_accounts.parquet, cluster_ledger_cache/. Output (repo): results/hyperliquid/liquidation_candidates.csv.
A recall check prints the POPCAT (2025-11-12) and FARTCOIN (2026-04-08) episodes.

Rate limit: >= 1.2 s between Hyperliquid API calls (fetch_account_age.post); failed accounts are logged
and retried on the next run.

Usage: python experiments/hyperliquid/liquidation_clusters.py DATADIR
"""
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

import duckdb
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_account_age as faa  # noqa: E402  rate-limited post(), first_ledger_time(), caches
import fetch_popcat_ring as fpr  # noqa: E402  paged() helper for time-ranged ledger calls

fpr.info = faa.post  # paged() then uses the rate-limited, retrying POST

REPO = Path(__file__).resolve().parents[2]
HF_TREE = "https://huggingface.co/api/datasets/Hydromancer/hyperliquid-reservoir/tree/main/liquidations"
HF_FILE = "https://huggingface.co/datasets/Hydromancer/hyperliquid-reservoir/resolve/main/liquidations/{name}"
MONTH_RE = re.compile(r"liquidations_(\d{4})-(\d{2})\.parquet$")
FIRST_MONTH, LAST_MONTH = (2025, 7), (2026, 11)

DAY = 86_400_000
EPISODE_GAP_MS = 10 * 60_000
CLUSTER_GAP_MS = 30 * 60_000
MIN_LIQ_USD = 250_000.0
MIN_ACCOUNTS = 3
YOUNG_MS = 3 * DAY
WINDOW_MS = 7 * DAY
MIN_YOUNG = 3
MIN_FUNDER_GROUP = 3
TRANSFER_KINDS = {"send", "spotTransfer", "internalTransfer"}

# Known episodes for the recall check: (label, coin, side, window start UTC, window end UTC, addresses or None)
RECALL = [
    ("POPCAT 2025-11-12", "POPCAT", "Long", "2025-11-12 15:30", "2025-11-12 16:15", None),
    ("FARTCOIN 2026-04-08", "FARTCOIN", None, "2026-04-08 22:30", "2026-04-09 00:00",
     ["0x2b85bb51d3045a065b8eba087bbb3f1f75d2d000", "0x511c495c0fbb033793b1c92f6df7402fed76d1e3",
      "0xc6cda4ed388719a2d7c119d702ae2ef97c40c406", "0x71c97d60d9301b2b98b9a788b0ea4dd8d33bd7c7"]),
]


def log(msg):
    print(msg, flush=True)


def hf_month_urls():
    with urllib.request.urlopen(HF_TREE, timeout=60) as r:
        tree = json.load(r)
    urls = []
    for f in tree:
        m = MONTH_RE.search(f["path"])
        if m and FIRST_MONTH <= (int(m[1]), int(m[2])) <= LAST_MONTH:
            urls.append(HF_FILE.format(name=Path(f["path"]).name))
    return sorted(urls)


def load_fills(d, con):
    """Liquidation fills (hyperliquid, is_liquidation) as a compact parquet cache."""
    cache = d / "liq_hl_fills.parquet"
    if not cache.exists():
        urls = hf_month_urls()
        log(f"liquidations: reading {len(urls)} monthly files from Hydromancer (httpfs)")
        url_list = "[" + ",".join(f"'{u}'" for u in urls) + "]"
        con.execute(f"""
            COPY (
              SELECT lower(address) AS address, coin,
                     CASE WHEN direction LIKE '%Long%' THEN 'Long' ELSE 'Short' END AS side,
                     epoch_ms(timestamp) AS ts_ms,
                     CAST(price AS DOUBLE) * CAST(size AS DOUBLE) AS notional
              FROM read_parquet({url_list}, union_by_name=true)
              WHERE dex = 'hyperliquid' AND is_liquidation
            ) TO '{cache}' (FORMAT PARQUET)""")
    con.execute(f"CREATE OR REPLACE VIEW liq AS SELECT * FROM read_parquet('{cache}')")
    stats = con.sql("SELECT count(*), count(DISTINCT address), min(ts_ms), max(ts_ms) FROM liq").fetchall()[0]
    log(f"liquidation fills: {stats[0]:,} rows, {stats[1]:,} addresses, "
        f"{pd.Timestamp(stats[2], unit='ms', tz='UTC')} to {pd.Timestamp(stats[3], unit='ms', tz='UTC')}")
    return stats[0]


def episodes(con):
    return con.sql(f"""
        WITH o AS (
          SELECT address, coin, side, ts_ms, notional,
                 ts_ms - lag(ts_ms) OVER (PARTITION BY address, coin, side ORDER BY ts_ms) AS gap
          FROM liq),
        m AS (
          SELECT *, sum(CASE WHEN gap IS NULL OR gap >= {EPISODE_GAP_MS} THEN 1 ELSE 0 END)
                      OVER (PARTITION BY address, coin, side ORDER BY ts_ms) AS ep
          FROM o)
        SELECT address, coin, side, ep, min(ts_ms) AS start_ms, max(ts_ms) AS end_ms,
               sum(notional) AS liq_usd, count(*) AS n_fills
        FROM m GROUP BY address, coin, side, ep
    """).df()


def build_clusters(ep):
    q = ep[ep.liq_usd >= MIN_LIQ_USD].sort_values(["coin", "side", "start_ms"]).reset_index(drop=True)
    log(f"episodes: {len(ep):,} total, {len(q):,} with liquidated >= {MIN_LIQ_USD:,.0f} USD")
    key_change = (q.coin != q.coin.shift()) | (q.side != q.side.shift())
    gap_break = q.start_ms.diff() > CLUSTER_GAP_MS
    q["raw_cid"] = (key_change | gap_break).cumsum()
    g = q.groupby("raw_cid")
    raw = pd.DataFrame({
        "coin": g.coin.first(), "side": g.side.first(), "start_ms": g.start_ms.min(),
        "end_ms": g.end_ms.max(), "n_accounts": g.address.nunique(), "n_episodes": g.size(),
        "liq_usd": g.liq_usd.sum(),
    })
    log(f"clusters before filter: {len(raw):,} (single-linkage, 30 min)")
    kept = raw[raw.n_accounts >= MIN_ACCOUNTS].reset_index()  # keeps raw_cid for the merge
    kept["cluster_id"] = [f"{c}_{s}_{t}" for c, s, t in zip(kept.coin, kept.side, kept.start_ms)]
    members = q.merge(kept[["raw_cid", "cluster_id"]], on="raw_cid")
    log(f"clusters kept (>= {MIN_ACCOUNTS} accounts): {len(kept):,}")
    return kept, members


def first_event_kind(d, addr):
    a = faa.load_json(d / "age_cache" / f"{addr}.json")
    if a is not None:
        row = a.get("first") if isinstance(a, dict) else a
        return ((row or {}).get("delta") or {}).get("type") if isinstance(row, dict) else None
    c = faa.load_json(d / "ledger_cache" / f"{addr}.json")
    if c and c.get("rows"):
        row = min(c["rows"], key=lambda r: int(r["time"]))
        return (row.get("delta") or {}).get("type")
    return None


def account_ledger(d, addr, lo, hi):
    """Ledger rows of one account over [lo, hi). One cache file per account, reused when it covers [lo, hi)."""
    p = d / "cluster_ledger_cache" / f"{addr}.json"
    c = faa.load_json(p)
    if c is None or c["start"] > lo or c["end"] < hi:
        rows = fpr.paged({"type": "userNonFundingLedgerUpdates", "user": addr}, lo, hi)
        c = {"user": addr, "start": lo, "end": hi, "rows": rows}
        faa.save_json(p, c)
    return c["rows"]


def parse_window(addr, rows):
    """Deposit times, inbound and outbound transfer counterparties from one account's window."""
    deposits, inbound, outbound = [], set(), set()
    for r in rows:
        dl = r.get("delta") or {}
        kind = dl.get("type")
        if kind == "deposit":
            deposits.append(int(r["time"]))
        if kind not in TRANSFER_KINDS:
            continue
        dest = (dl.get("destination") or "").lower()
        cp = None
        for k in ("destination", "source", "user"):
            v = dl.get(k)
            if isinstance(v, str) and v and v.lower() != addr:
                cp = v.lower()
                break
        if cp is None:
            continue
        (inbound if dest == addr else outbound).add(cp)
    return deposits, sorted(inbound), sorted(outbound)


def account_features(d, members, kept):
    """One row per (cluster, account) with age, deposit and funding features."""
    per = (members.groupby(["cluster_id", "address"])
           .agg(ep_liq_usd=("liq_usd", "sum"), n_episodes=("liq_usd", "size"),
                ep_start_ms=("start_ms", "min"), n_fills=("n_fills", "sum"))
           .reset_index())
    per = per.merge(kept[["cluster_id", "coin", "side", "start_ms"]].rename(
        columns={"start_ms": "cluster_start_ms"}), on="cluster_id")
    addrs = sorted(per.address.unique())
    log(f"accounts in kept clusters: {len(addrs):,} distinct, {len(per):,} cluster-account rows")

    first_ms, first_kind, errors = {}, {}, {}
    t0 = time.time()
    for i, a in enumerate(addrs, 1):
        try:
            first_ms[a] = faa.first_ledger_time(d, a)[0]
            first_kind[a] = first_event_kind(d, a)
        except Exception as e:  # retried on the next run
            errors[a] = f"age: {e!r}"
            log(f"[age {i}/{len(addrs)}] ERROR {a}: {e!r}")
        if i % 50 == 0:
            log(f"[age {i}/{len(addrs)}] elapsed={time.time() - t0:.0f}s api_calls={faa.API_CALLS[0]}")
    log(f"age stage done: {len(first_ms)} resolved, {len(errors)} errors, {time.time() - t0:.0f}s")

    # Funding windows: one ledger fetch per account covering all of its cluster windows,
    # then the 7 days before each cluster start is cut out of it
    win = {}
    span = per.groupby("address").cluster_start_ms.agg(["min", "max"])
    t0 = time.time()
    for i, (a, lo_s, hi_s) in enumerate(span.itertuples(), 1):
        try:
            rows = account_ledger(d, a, int(lo_s) - WINDOW_MS, int(hi_s))
            for s in per.loc[per.address == a, "cluster_start_ms"].unique():
                s = int(s)
                win[(a, s)] = parse_window(a, [r for r in rows if s - WINDOW_MS <= int(r["time"]) < s])
        except Exception as e:
            for s in per.loc[per.address == a, "cluster_start_ms"].unique():
                errors[(a, int(s))] = f"window: {e!r}"
            log(f"[window {i}/{len(span)}] ERROR {a}: {e!r}")
        if i % 50 == 0:
            log(f"[window {i}/{len(span)}] elapsed={time.time() - t0:.0f}s api_calls={faa.API_CALLS[0]}")
    log(f"window stage done: {len(span)} accounts, {time.time() - t0:.0f}s")

    rows = []
    for r in per.itertuples(index=False):
        a, s = r.address, int(r.cluster_start_ms)
        fm = first_ms.get(a)
        age_days = (s - fm) / DAY if fm is not None else None
        deps, inb, outb = win.get((a, s), ([], [], []))
        if deps:
            first_dep = min(deps)
        elif fm is not None and first_kind.get(a) == "deposit":
            first_dep = fm
        else:
            first_dep = None
        rows.append(dict(
            cluster_id=r.cluster_id, coin=r.coin, side=r.side, address=a,
            cluster_start_ms=s, ep_start_ms=int(r.ep_start_ms), n_episodes=int(r.n_episodes),
            ep_liq_usd=float(r.ep_liq_usd), n_fills=int(r.n_fills),
            first_ledger_ms=fm, age_days=age_days,
            young=(None if fm is None else bool(s - fm < YOUNG_MS)),
            first_deposit_ms=first_dep,
            n_window_deposits=len(deps),
            inbound_counterparties=json.dumps(inb), outbound_counterparties=json.dumps(outb),
            error="; ".join(str(errors[k]) for k in (a, (a, s)) if k in errors) or None,
        ))
    return pd.DataFrame(rows)


def cluster_table(kept, acc):
    out = []
    for c in kept.itertuples(index=False):
        a = acc[acc.cluster_id == c.cluster_id]
        n = len(a)
        n_young = int(a.young.fillna(False).astype(bool).sum())
        # shared inbound funder: number of cluster accounts that received from the same counterparty
        cnt = {}
        for lst in a.inbound_counterparties:
            for cp in json.loads(lst):
                cnt[cp] = cnt.get(cp, 0) + 1
        top_funder, top_n = (max(cnt.items(), key=lambda kv: kv[1]) if cnt else (None, 0))
        fd = a.first_deposit_ms.dropna()
        span = (fd.max() - fd.min()) / 60_000 if len(fd) >= 2 else None
        out.append(dict(
            cluster_id=c.cluster_id, coin=c.coin, side=c.side,
            start_utc=pd.Timestamp(c.start_ms, unit="ms", tz="UTC"),
            end_utc=pd.Timestamp(c.end_ms, unit="ms", tz="UTC"),
            n_accounts=int(c.n_accounts), n_episodes=int(c.n_episodes), liq_usd=float(c.liq_usd),
            n_young=n_young, share_young=(n_young / n if n else None),
            n_age_known=int(a.first_ledger_ms.notna().sum()),
            shared_funder=top_funder, shared_funder_group=int(top_n),
            first_deposit_span_min=span,
            n_errors=int(a.error.notna().sum()),
            flagged=bool(n_young >= MIN_YOUNG or top_n >= MIN_FUNDER_GROUP),
        ))
    return pd.DataFrame(out)


def recall_check(cl, acc):
    log("recall check:")
    for label, coin, side, w0, w1, addrs in RECALL:
        s0 = pd.Timestamp(w0, tz="UTC").value // 1_000_000
        s1 = pd.Timestamp(w1, tz="UTC").value // 1_000_000
        m = cl[(cl.coin == coin) & (cl.start_utc.map(lambda t: t.value // 1_000_000) >= s0)
               & (cl.start_utc.map(lambda t: t.value // 1_000_000) <= s1)]
        if side:
            m = m[m.side == side]
        if m.empty:
            log(f"  {label}: NO cluster with >= {MIN_ACCOUNTS} qualifying accounts found in {w0}-{w1} UTC")
        for r in m.itertuples(index=False):
            log(f"  {label}: found {r.cluster_id} n={r.n_accounts} liq_usd={r.liq_usd:,.0f} "
                f"young={r.n_young} funder_group={r.shared_funder_group} flagged={r.flagged}")
        if addrs:
            hit = acc[acc.address.isin(addrs) & acc.cluster_id.isin(m.cluster_id)]
            log(f"  {label}: named accounts in matched clusters: {hit.address.nunique()} of {len(addrs)}")
            missing = sorted(set(addrs) - set(hit.address))
            for a in missing:
                log(f"    not in a matched cluster: {a}")


def main(d):
    t_all = time.time()
    d.mkdir(parents=True, exist_ok=True)
    (d / "cluster_ledger_cache").mkdir(exist_ok=True)
    (d / "age_cache").mkdir(exist_ok=True)
    (d / "ledger_cache").mkdir(exist_ok=True)
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs;")

    load_fills(d, con)
    ep = episodes(con)
    kept, members = build_clusters(ep)
    acc = account_features(d, members, kept)
    cl = cluster_table(kept, acc)

    cl.to_parquet(d / "liq_clusters.parquet", index=False)
    acc.to_parquet(d / "liq_cluster_accounts.parquet", index=False)
    flagged = cl[cl.flagged]
    out_csv = REPO / "results" / "hyperliquid" / "liquidation_candidates.csv"
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    flagged.assign(liq_usd=flagged.liq_usd.round(2))[[
        "coin", "side", "start_utc", "n_accounts", "liq_usd", "n_young", "shared_funder_group"
    ]].rename(columns={"start_utc": "start", "n_accounts": "n_accounts", "liq_usd": "liquidated_usd",
                       "n_young": "n_young"}).to_csv(out_csv, index=False)

    log(f"clusters kept: {len(cl):,}; flagged candidates: {len(flagged):,}; "
        f"cluster-account rows with errors: {int(acc.error.notna().sum())}")
    log(f"wrote {d / 'liq_clusters.parquet'}, {d / 'liq_cluster_accounts.parquet'}, {out_csv}")
    recall_check(cl, acc)
    log("flagged candidates:")
    log(flagged.to_string(index=False) if len(flagged) else "  none")
    log(f"done in {time.time() - t_all:.0f}s; api_calls={faa.API_CALLS[0]}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    main(Path(sys.argv[1]))
