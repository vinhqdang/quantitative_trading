"""Per (coin, hour, account) features for ALL coins of two free Hyperliquid periods.

Period A (node_trades mirror, 24-26 Mar 2025): both counterparties of every trade.
    side_info is [buyer, seller]; `side` is the aggressor ('B': the buyer took liquidity).
    Rows with trade_dir_override != 'Na' (liquidation / settlement fills) are dropped.
    The two daily files overlap, so rows are deduplicated with SELECT DISTINCT.
Period B (node_fills_by_block mirror, 26-28 Aug 2025): one row per account fill.
    `events` is a JSON list of [user, fill]; fill.side 'B'/'A', fill.crossed = taker,
    fill.tid the trade id. Fills with a 'liquidation' key are dropped. Deduplicated
    on (tid, user) across all files. Files are streamed one at a time into a DuckDB
    work file, so the full period is never held in memory.

Outputs (DATADIR):
  allcoins_account_hour_<A|B>.parquet  one row per (coin, hour, account) with
      volume_usd >= 1000: volume_usd, net_usd (buys minus sells), n_fills, taker_volume_usd
  allcoins_coin_hour_<A|B>.parquet     one row per (coin, hour): coin_volume_usd (each trade
      counted once), side_volume_usd (sum of account volumes, i.e. twice the trade notional),
      n_accounts (all accounts, before the volume filter), and the top account by volume and
      by |net| with its volume, net and share. Shares are fractions of side_volume_usd.

Usage: python experiments/hyperliquid/background_allcoins.py DATADIR [A] [B]
Needs duckdb (with httpfs) and pyarrow; reads remote Parquet files over HTTP.
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

import duckdb

HF = "https://huggingface.co/datasets/"
TRADES = HF + "gionuibk/hyperliquid-node-trades/resolve/main/data/"
FBB = HF + "gionuibk/hyperliquid-node-fills-by-block/resolve/main/"
FBB_TREE = "https://huggingface.co/api/datasets/gionuibk/hyperliquid-node-fills-by-block/tree/main/data"
TRADE_FILES_A = [TRADES + "batch_upto_20250325_3.lz4_1765105282.parquet",
                 TRADES + "batch_upto_20250326_9.lz4_1765105407.parquet"]
MIN_ACCOUNT_VOLUME = 1000.0


def open_work(datadir, tag):
    c = duckdb.connect(str(datadir / f"_work_{tag}.duckdb"))
    c.sql("INSTALL httpfs; LOAD httpfs;")
    c.sql(f"SET temp_directory='{datadir}'; SET memory_limit='10GB'; SET threads=4;")
    return c


def stage_A(c):
    """Expand each trade into its two account-side rows (buyer and seller)."""
    c.sql(f"""
        CREATE TABLE fills AS
        WITH t AS (
            SELECT DISTINCT coin, side, time, px, sz, hash, trade_dir_override, side_info
            FROM read_parquet({TRADE_FILES_A})
            WHERE COALESCE(trade_dir_override, 'Na') = 'Na' AND coin IS NOT NULL
        )
        SELECT coin,
               date_trunc('hour', CAST(substr(time, 1, 19) AS TIMESTAMP)) AS hour,
               json_extract_string(side_info, '$[0].user') AS account,
               TRUE AS buy,
               px * sz AS usd,
               side = 'B' AS taker
        FROM t
        UNION ALL
        SELECT coin,
               date_trunc('hour', CAST(substr(time, 1, 19) AS TIMESTAMP)),
               json_extract_string(side_info, '$[1].user'),
               FALSE,
               px * sz,
               side = 'A'
        FROM t
    """)
    c.sql("DELETE FROM fills WHERE account IS NULL")
    print("period A trade rows staged:", c.sql("SELECT count(*) FROM fills").fetchall()[0][0], flush=True)


def stage_B(c, files):
    c.sql("""CREATE TABLE stage (coin VARCHAR, hour TIMESTAMP, account VARCHAR, buy BOOLEAN,
                                 usd DOUBLE, taker BOOLEAN, tid BIGINT)""")
    for i, f in enumerate(files, 1):
        t0 = time.time()
        c.sql(f"""
            INSERT INTO stage
            SELECT json_extract_string(p, '$[1].coin'),
                   date_trunc('hour', epoch_ms(CAST(json_extract_string(p, '$[1].time') AS BIGINT))),
                   json_extract_string(p, '$[0]'),
                   json_extract_string(p, '$[1].side') = 'B',
                   CAST(json_extract_string(p, '$[1].px') AS DOUBLE)
                       * CAST(json_extract_string(p, '$[1].sz') AS DOUBLE),
                   json_extract_string(p, '$[1].crossed') = 'true',
                   CAST(json_extract_string(p, '$[1].tid') AS BIGINT)
            FROM (SELECT unnest(from_json(events, '["JSON"]')) AS p FROM read_parquet('{f}'))
            WHERE NOT json_exists(p, '$[1].liquidation')
        """)
        print(f"  file {i}/{len(files)} staged in {time.time() - t0:.0f}s "
              f"({f.rsplit('/', 1)[-1]})", flush=True)
    before = c.sql("SELECT count(*) FROM stage").fetchall()[0][0]
    c.sql("""CREATE TABLE fills AS
             SELECT DISTINCT ON (tid, account) coin, hour, account, buy, usd, taker
             FROM stage WHERE account IS NOT NULL AND coin IS NOT NULL
             ORDER BY tid, account""")
    after = c.sql("SELECT count(*) FROM fills").fetchall()[0][0]
    print(f"period B fill rows: {before} staged, {after} after dedup on (tid, user)", flush=True)


def aggregate_and_save(c, datadir, tag):
    c.sql("""CREATE TABLE acct AS
             SELECT coin, hour, account,
                    SUM(usd) AS volume_usd,
                    SUM(CASE WHEN buy THEN usd ELSE -usd END) AS net_usd,
                    COUNT(*) AS n_fills,
                    SUM(CASE WHEN taker THEN usd ELSE 0 END) AS taker_volume_usd
             FROM fills GROUP BY ALL""")
    c.sql("""CREATE TABLE ch AS
             SELECT coin, hour,
                    SUM(volume_usd) AS side_volume_usd,
                    SUM(volume_usd) / 2 AS coin_volume_usd,
                    COUNT(*) AS n_accounts,
                    arg_max(account, volume_usd) AS top_vol_account,
                    max(volume_usd) AS top_vol_usd,
                    arg_max(net_usd, volume_usd) AS top_vol_net_usd,
                    arg_max(account, abs(net_usd)) AS top_abs_net_account,
                    max(abs(net_usd)) AS top_abs_net_usd,
                    arg_max(net_usd, abs(net_usd)) AS top_abs_net_signed_usd,
                    arg_max(volume_usd, abs(net_usd)) AS top_abs_net_vol_usd
             FROM acct GROUP BY ALL""")
    c.sql("""CREATE TABLE ch2 AS
             SELECT *, top_vol_usd / side_volume_usd AS top_vol_share,
                       top_abs_net_usd / side_volume_usd AS top_abs_net_share
             FROM ch""")
    n_coins, n_hours, n_accts = c.sql(
        "SELECT count(DISTINCT coin), count(DISTINCT hour), count(DISTINCT account) FROM acct").fetchall()[0]
    n_acct_rows = c.sql("SELECT count(*) FROM acct").fetchall()[0][0]
    big = c.sql(f"SELECT * FROM acct WHERE volume_usd >= {MIN_ACCOUNT_VOLUME}")
    out_a = datadir / f"allcoins_account_hour_{tag}.parquet"
    out_c = datadir / f"allcoins_coin_hour_{tag}.parquet"
    big.write_parquet(str(out_a))
    c.sql("SELECT * FROM ch2 ORDER BY coin, hour").write_parquet(str(out_c))
    n_big = c.sql(f"SELECT count(*) FROM acct WHERE volume_usd >= {MIN_ACCOUNT_VOLUME}").fetchall()[0][0]
    n_coin_hours = c.sql("SELECT count(*) FROM ch").fetchall()[0][0]
    print(f"period {tag}: coins={n_coins} hours={n_hours} accounts={n_accts} "
          f"coin-hours={n_coin_hours} account-hour rows={n_acct_rows} "
          f"kept (volume>=1000)={n_big}", flush=True)
    print(f"  saved {out_a}\n  saved {out_c}", flush=True)


def sanity(datadir, tag, coin, hour):
    c = duckdb.connect()
    rel = c.sql(f"""SELECT * FROM read_parquet('{datadir / f"allcoins_coin_hour_{tag}.parquet"}')
                    WHERE coin = '{coin}' AND hour = TIMESTAMP '{hour}'""")
    ch = rel.fetchall()
    cols = rel.columns
    print(f"\nSanity {tag} {coin} {hour} UTC:")
    if not ch:
        print("  no coin-hour row")
        return
    print("  " + ", ".join(f"{k}={v}" for k, v in zip(cols, ch[0])))
    acc = c.sql(f"""SELECT account, volume_usd, net_usd, n_fills,
                           volume_usd / {ch[0][cols.index('side_volume_usd')]} AS vol_share,
                           abs(net_usd) / {ch[0][cols.index('side_volume_usd')]} AS abs_net_share
                    FROM read_parquet('{datadir / f"allcoins_account_hour_{tag}.parquet"}')
                    WHERE coin = '{coin}' AND hour = TIMESTAMP '{hour}'
                    ORDER BY volume_usd DESC LIMIT 5""").fetchall()
    print("  top 5 accounts by volume (volume_usd >= 1000 only):")
    for r in acc:
        print("   ", r[0], f"vol={r[1]:.2f} net={r[2]:.2f} fills={r[3]} vol_share={r[4]:.4f} abs_net_share={r[5]:.4f}")


def fbb_files():
    """Follow the HF tree API pagination (1000 entries per page) and keep the Aug 26-28 files."""
    entries, url = [], FBB_TREE + "?recursive=false&expand=false&limit=1000"
    while url:
        resp = urllib.request.urlopen(url)
        entries += json.load(resp)
        link = resp.headers.get("Link") or ""
        url = link.split(";")[0].strip("<> ") if 'rel="next"' in link else None
    files = [FBB + x["path"] for x in entries
             if any(f"upto_202508{d}" in x["path"] for d in ("26", "27", "28"))]
    print(f"fills-by-block listing: {len(entries)} entries, {len(files)} files for 26-28 Aug", flush=True)
    return files


def main():
    datadir = Path(sys.argv[1])
    datadir.mkdir(parents=True, exist_ok=True)
    periods = [p.upper() for p in sys.argv[2:]] or ["A", "B"]
    t_total = time.time()
    for tag in periods:
        t0 = time.time()
        c = open_work(datadir, tag)
        if tag == "A":
            stage_A(c)
        elif tag == "B":
            files = fbb_files()
            print(f"period B: {len(files)} fills-by-block files", flush=True)
            stage_B(c, files)
        else:
            raise SystemExit(f"unknown period {tag}")
        aggregate_and_save(c, datadir, tag)
        c.close()
        (datadir / f"_work_{tag}.duckdb").unlink(missing_ok=True)
        (datadir / f"_work_{tag}.duckdb.wal").unlink(missing_ok=True)
        print(f"period {tag} runtime: {time.time() - t0:.0f}s", flush=True)
    if "A" in periods:
        sanity(datadir, "A", "JELLY", "2025-03-26 12:00:00")
    if "B" in periods:
        sanity(datadir, "B", "XPL", "2025-08-26 21:00:00")
    print(f"total runtime: {time.time() - t_total:.0f}s")


if __name__ == "__main__":
    main()
