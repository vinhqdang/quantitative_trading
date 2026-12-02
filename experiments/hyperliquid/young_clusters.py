"""Candidate rings from the liquidation search: clusters dominated by young accounts.

Input: liq_clusters.parquet and liq_cluster_accounts.parquet from liquidation_clusters.py. A cluster is kept when at
least 3 of its accounts, and at least half of them, were younger than 3 days (first ledger event) when the
cluster started. Ages are also recomputed at each account's own episode start to check that chaining does not
inflate the count. The shared-sender rule of liquidation_clusters.py is not used: the most common senders are hub
wallets that fund hundreds of liquidated accounts. Candidates are not labels.

Usage: python young_clusters.py DATADIR OUTDIR
"""
import sys
from pathlib import Path

import pandas as pd


def main(d, out):
    c = pd.read_parquet(d / "liq_clusters.parquet")
    a = pd.read_parquet(d / "liq_cluster_accounts.parquet")
    a["young_at_episode"] = (a.ep_start_ms - a.first_ledger_ms) < 3 * 86_400_000
    a["span_min"] = (a.ep_start_ms - a.cluster_start_ms) / 60_000
    g = a.groupby("cluster_id").agg(young_at_episode=("young_at_episode", "sum"), span_min=("span_min", "max"))
    y = c[(c.n_young >= 3) & (c.share_young >= 0.5)].join(g, on="cluster_id")
    y = y.sort_values("liq_usd", ascending=False)
    cols = ["coin", "side", "start_utc", "n_accounts", "n_young", "young_at_episode", "share_young", "liq_usd", "span_min"]
    y[cols].to_csv(out / "liquidation_candidates_young.csv", index=False)
    print(len(c), "clusters;", len(y), "dominated by young accounts")
    print(y[cols].to_string(index=False))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
