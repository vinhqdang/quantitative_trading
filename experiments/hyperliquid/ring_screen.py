"""Ring-level screen over all liquidation clusters of the Hyperliquid liquidation search.

Input: liq_clusters.parquet, liq_cluster_accounts.parquet and cluster_ledger_cache/ (DATADIR, written by
liquidation_clusters.py). The HLP liquidator sub-vault 0x2e3d94f0562703b25c83308a05046ddaf9a8dd14 is removed from every
cluster first; clusters with fewer than 3 remaining accounts are dropped.

Deposit channels (never funders)
  CoreDepositWallet 0x6b9e773128f453f5c2c60935ee2de2cbc5390a24 (Circle USDC deposit route into HyperCore), the Relay
  cross-chain solver 0xf70da97812cb96acdf810712aa562db8dfa3dbef, 0x2222...2222, system/bridge addresses 0x2000...00xx,
  and every hub (sender of >= 50 distinct accounts in liq_cluster_accounts). Inbound transfers from these count as
  deposits: each account gets deposit_channel (the channel label, 'bridge deposit', or 'none'; written to
  ring_account_channels.csv). top_funder, the funder gate and the base rate use only the other senders; top_channel and
  top_channel_share are kept for information. ring_deposits_detail.csv lists inbound deposit times of the detail rings.

Stage 1 (all clusters, cached data only, no downloads)
  young_share, n_young     young = first ledger event less than 3 days before T (liq_cluster_accounts).
  top_funder               inbound non-channel counterparty (7 days before T, liq_cluster_accounts) funding the most ring
                           accounts.
  top_funder_ring_share    share of ring accounts it funds.
  top_funder_coin_base_rate  share of DISTINCT accounts it funds among all DISTINCT accounts of OTHER clusters of the same
                           coin (an address in several clusters counts once).
  base_rate_excl_rings     same base rate, leaving out other clusters where the funder funds >= 50% of the accounts.
  funder_other_rings       those other clusters (any coin), i.e. rings linked to this one by the same funder.
  top_funder_global_accounts  distinct accounts the funder funds across all clusters (hub-like funders show up here).
  share_out_2h, total_out_2h_usd, out_2h_withdraw_usd, out_2h_to_bridge_usd
                           outflow in [T-2h, T) per account: withdraw, vaultDeposit, send / spotTransfer /
                           internalTransfer / subAccountTransfer to another address, accountClassTransfer toPerp False.
                           An account counts as moving funds out only if its outflow total in the window is >= 1,000 USD.
                           out_2h_to_bridge_usd = transfers whose destination is the system/bridge address
                           0x2000...0000 (withdraws are reported separately). Denominator of share_out_2h: accounts whose
                           cached ledger covers [T-2h, T); ledger_covered_share is reported.
                           Amount fields are read in the order usdc, usdcValue, amount for every type.
  gate = (top_funder_n >= 3 and top_funder_ring_share >= 0.5 and top_funder_coin_base_rate <= 0.10)
         or (n_young >= 3 and young_share >= 0.5)
         or (share_out_2h >= 0.5 and n_accounts >= 3)

Stage 2 (gated clusters with market coverage, T >= 2025-11-19 so that T-24h is covered by Reservoir)
  Reservoir market fills of the coin, days covering [T-24h, T+6h], cached in DATADIR/case_market/ by case_studies.py.
  Each cluster's frame is released before the next cluster. Finished rows are saved to DATADIR/ring_stage2/{cluster}.json
  with a version string (VERSION); a saved row is reused only when its version matches.
  ring_share_max_hour      max over the 12 one-hour bins before T of ring taker notional / all taker notional.
  ring_share_12h_pooled    ring taker notional / all taker notional over the whole [T-12h, T) (sensitivity).
  run_up                   max over [T-12h, T) of the 1-minute VWAP relative to the price at T-12h, signed in the ring's
                           direction (Long: max return; Short: -min return). run_up_5m and run_up_15m use 5- and
                           15-minute VWAP bins (sensitivity only).
  reversal                 1 - signed return T-12h to T+6h / run_up, when run_up > 0.
  liq_adl_share            share of ring liquidation notional in [T, T+6h] whose counterparty row has direction
                           'Auto-Deleveraging'.
  flag_market = ring_share_max_hour >= 0.20 and run_up >= 0.15 and reversal >= 0.5 (the 5m/15m and pooled columns
  do not enter the rule).
  final flag = gate and flag_market.

Calibration caveat: the thresholds of flag_market come from three reference episodes (FARTCOIN and XPL Apr-02 as
flagged rings, and the ordinary candidates ZEC, ETH Aug-22, HYPE as negatives), chosen by looking at those same
episodes, so the reference episodes are not an independent test. The honest output is how many OTHER clusters are flagged.

Outputs (OUTDIR): ring_screen_clusters.csv (one row per cluster, all features, gate flags, flag_market, final flag)
and a printed report (gate counts, final flagged list, reference episodes, flags per month of coverage).

Usage: python experiments/hyperliquid/ring_screen.py DATADIR OUTDIR
"""
import gc
import json
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import case_studies as cs  # noqa: E402  reuse constants and market helpers

HLP = cs.HLP_LIQUIDATOR
BRIDGE = "0x2000000000000000000000000000000000000000"
MIN_ACCOUNTS = 3
HOUR, DAY, MINUTE = cs.HOUR, cs.DAY, cs.MINUTE
DUST_USD = 1000.0
WITHDRAW_KIND = "withdraw"
TRANSFER_OUT = {"send", "spotTransfer", "internalTransfer", "subAccountTransfer"}
FLAG_MARKET_COVERAGE = pd.Timestamp("2025-11-19", tz="UTC")
CORE_DEPOSIT_WALLET = "0x6b9e773128f453f5c2c60935ee2de2cbc5390a24"  # Circle CoreDepositWallet (USDC deposit route)
RELAY_SOLVER = "0xf70da97812cb96acdf810712aa562db8dfa3dbef"  # Relay cross-chain solver
FIXED_CHANNELS = {CORE_DEPOSIT_WALLET, RELAY_SOLVER, "0x" + "2" * 40}
SYSTEM_PREFIX = "0x" + "20" + "0" * 36  # system/bridge addresses 0x2000...00xx
HUB_MIN_ACCOUNTS = 50  # a sender funding at least this many distinct accounts is a deposit channel (hub)
DEPOSIT_DETAIL_IDS = ["FARTCOIN_Long_1787421790189", "XPL_Long_1775164252311"]
VERSION = "2"  # bump when a Stage 2 definition or threshold changes; saved rows with another version are recomputed
REFERENCE_IDS = {
    "FARTCOIN_Long_20260408_2300": "reference FARTCOIN",
    "XPL_Long_20260402_2110": "reference XPL Apr-02",
    "XPL_Long_20261101_0432": "XPL Nov-01",
    "ZEC_Short_20251119_2037": "ZEC",
    "ETH_Long_20260822_0509": "ETH Aug-22",
    "HYPE_Short_20251126_1729": "HYPE",
    "ETH_Long_20251014_0622": "ETH Oct-14",
    "POPCAT_Long_20251112_1551": "POPCAT (pre-coverage)",
}


def clusters_id(coin, side, T):
    return f"{coin}_{side}_{pd.Timestamp(T, unit='ms', tz='UTC'):%Y%m%d_%H%M}"


def amount(dl):
    """USD amount of a ledger delta: usdc, then usdcValue, then amount (same order for every type)."""
    for k in ("usdc", "usdcValue", "amount"):
        v = dl.get(k)
        if v not in (None, ""):
            return float(v)
    return 0.0


def out_flow_2h(ledger_rows, addr, T):
    """Outflow USD in [T-2h, T) for one account: total, withdraw part, and transfers to the bridge address."""
    total = wd = bridge = 0.0
    for r in ledger_rows:
        t = int(r["time"])
        if not (T - 2 * HOUR <= t < T):
            continue
        dl = r.get("delta") or {}
        kind = dl.get("type")
        dest = str(dl.get("destination") or "").lower()
        if kind == WITHDRAW_KIND:
            v = amount(dl)
            total += v
            wd += v
        elif kind == "vaultDeposit":
            total += amount(dl)
        elif kind in TRANSFER_OUT and str(dl.get("user") or "").lower() == addr and dest != addr:
            v = amount(dl)
            total += v
            if dest == BRIDGE:
                bridge += v
        elif kind == "accountClassTransfer" and dl.get("toPerp") is False:
            total += amount(dl)
    return dict(total=total, withdraw=wd, bridge=bridge)


_LEDGER = {}


def covers(path, lo, hi):
    key = str(path)
    if key not in _LEDGER:
        _LEDGER[key] = cs.faa.load_json(path)
    c = _LEDGER[key]
    if c is None:
        return None
    if c.get("start", 0) <= lo and c.get("end", 0) >= hi:
        return c
    return False


def is_system(a):
    return len(a) == 42 and a[:40] == SYSTEM_PREFIX


def channel_label(sender, channels):
    """'bridge deposit' for system addresses, the address itself for a deposit channel or hub, else None."""
    if is_system(sender):
        return "bridge deposit"
    if sender in channels:
        return sender
    return None


def account_deposits(ledger_rows, addr, T, channels):
    """Inbound deposits of one account in [T-7d, T): time, kind, sender, channel label, USD."""
    out = []
    for r in ledger_rows:
        t = int(r["time"])
        if not (T - 7 * DAY <= t < T):
            continue
        dl = r.get("delta") or {}
        kind = dl.get("type")
        user = str(dl.get("user") or "").lower()
        dest = str(dl.get("destination") or "").lower()
        if kind == "deposit":
            sender, ch = "", "bridge deposit"
        elif kind in TRANSFER_OUT and dest == addr and user != addr:
            sender = user
            ch = channel_label(user, channels) or "other"
        else:
            continue
        out.append(dict(time_utc=cs.iso(t), kind=kind, sender=sender, channel=ch, usd=amount(dl)))
    return out


def stage1(d):
    cl = pd.read_parquet(d / "liq_clusters.parquet")
    acc = pd.read_parquet(d / "liq_cluster_accounts.parquet")
    acc["address"] = acc.address.str.lower()
    # deposit channels: fixed Circle/Relay/system addresses and hubs (senders funding >= HUB_MIN_ACCOUNTS accounts)
    sender_accts = {}
    for addr, lst in zip(acc.address, acc.inbound_counterparties.fillna("[]")):
        for s in set(json.loads(lst)):
            sender_accts.setdefault(s.lower(), set()).add(addr)
    hubs = {s for s, a in sender_accts.items() if len(a) >= HUB_MIN_ACCOUNTS}
    channels = FIXED_CHANNELS | hubs
    cs.log(f"deposit channels: {len(FIXED_CHANNELS)} fixed, {len(hubs)} hubs (>= {HUB_MIN_ACCOUNTS} accounts)")
    acc = acc[acc.address != HLP].copy()
    acc["deposit_channel"] = [
        ";".join(sorted({channel_label(s.lower(), channels) for s in json.loads(lst)} - {None})) or "none"
        for lst in acc.inbound_counterparties.fillna("[]")]
    # funders: senders that are neither system addresses nor deposit channels; distinct accounts per funder
    funder_accts = {}
    for addr, lst in zip(acc.address, acc.inbound_counterparties.fillna("[]")):
        for s in set(json.loads(lst)):
            s = s.lower()
            if not is_system(s) and s not in channels:
                funder_accts.setdefault(s, set()).add(addr)
    counts = acc.groupby("cluster_id").size()
    keep = counts[counts >= MIN_ACCOUNTS].index
    acc = acc[acc.cluster_id.isin(keep)].copy()
    cl = cl[cl.cluster_id.isin(keep)].copy()
    ring_map = acc.groupby("cluster_id").address.apply(set).to_dict()
    cl["T"] = cl.start_utc.map(lambda t: cs.ms_of(t))
    cs.log(f"clusters after HLP removal and >= {MIN_ACCOUNTS} accounts: {len(cl)} "
           f"(dropped {len(counts) - len(keep)} clusters, {int(counts.sum())} rows in total)")

    # funder structure: cluster -> funder -> number of its accounts funded
    cnt = {}
    chan = {}
    n_acc = acc.groupby("cluster_id").size().to_dict()
    for cid, lst in zip(acc.cluster_id, acc.inbound_counterparties.fillna("[]")):
        senders = {s.lower() for s in json.loads(lst)}
        for lab in {channel_label(s, channels) for s in senders} - {None}:
            chan.setdefault(cid, {}).setdefault(lab, 0)
            chan[cid][lab] += 1
        for s in senders:
            if not is_system(s) and s not in channels:
                cnt.setdefault(cid, {}).setdefault(s, 0)
                cnt[cid][s] += 1
    coin_of = cl.set_index("cluster_id").coin.to_dict()
    by_coin = {}
    for cid in cl.cluster_id:
        by_coin.setdefault(coin_of[cid], []).append(cid)

    rows = []
    for c in cl.itertuples(index=False):
        cid, coin, T = c.cluster_id, c.coin, int(c.T)
        ring = acc[acc.cluster_id == cid]
        n = len(ring)
        young = ring.young.fillna(False).astype(bool)
        n_young = int(young.sum())
        f_counts = cnt.get(cid, {})
        if f_counts:
            top, top_n = max(f_counts.items(), key=lambda kv: (kv[1], kv[0]))
        else:
            top, top_n = None, 0
        base = excl = np.nan
        other_rings = []
        others = [oc for oc in by_coin[coin] if oc != cid]
        if top is not None:
            F = funder_accts.get(top, set())
            O = set().union(*[ring_map.get(oc, set()) for oc in others])
            for oc in others:  # cluster-level: other clusters where the funder funds >= 50% of their accounts
                if cnt.get(oc, {}).get(top, 0) / n_acc[oc] >= 0.5:
                    other_rings.append(oc)
            Ox = set().union(*[ring_map.get(oc, set()) for oc in others if oc not in other_rings])
            base = len(O & F) / len(O) if O else np.nan
            excl = len(Ox & F) / len(Ox) if Ox else np.nan
        ch_counts = chan.get(cid, {})
        if ch_counts:
            top_ch, top_ch_n = max(ch_counts.items(), key=lambda kv: (kv[1], kv[0]))
            top_ch_share = top_ch_n / n
        else:
            top_ch, top_ch_share = None, np.nan
        glob = len(funder_accts.get(top, set())) if top is not None else 0
        # funder links across all coins (other clusters where the funder funds >= 50% of accounts)
        links = []
        if top is not None:
            for oc, fc in cnt.items():
                if oc == cid or top not in fc:
                    continue
                if fc[top] / n_acc[oc] >= 0.5:
                    links.append(oc)

        # outflow in [T-2h, T): accounts with cached ledger covering the window
        covered, out_hit, out_total, out_wd, out_bridge = 0, 0, 0.0, 0.0, 0.0
        for addr in ring.address:
            p = d / "cluster_ledger_cache" / f"{addr}.json"
            cache = covers(p, T - 2 * HOUR, T)
            if not cache:
                continue
            covered += 1
            o = out_flow_2h(cache["rows"], addr, T)
            out_hit += int(o["total"] >= DUST_USD)
            out_total += o["total"]
            out_wd += o["withdraw"]
            out_bridge += o["bridge"]
        share_out = out_hit / covered if covered else np.nan

        gate_a = bool(top_n >= 3 and (top_n / n) >= 0.5 and pd.notna(base) and base <= 0.10)
        gate_b = bool(n_young >= 3 and n_young / n >= 0.5)
        gate_c = bool(pd.notna(share_out) and share_out >= 0.5 and n >= 3)
        rows.append(dict(
            cluster_id=cid, coin=coin, side=c.side, T_utc=cs.iso(T), T_ms=T, n_accounts=n, n_young=n_young,
            young_share=n_young / n, liq_usd=float(ring.ep_liq_usd.sum()),
            top_funder=top, top_funder_n=top_n, top_funder_ring_share=(top_n / n) if n else np.nan,
            top_funder_coin_base_rate=base, base_rate_excl_rings=excl, top_funder_global_accounts=glob,
            top_channel=top_ch, top_channel_share=top_ch_share,
            funder_other_rings=json.dumps(other_rings), funder_links_all_coins=json.dumps(links),
            ledger_covered_share=covered / n, share_out_2h=share_out, total_out_2h_usd=out_total,
            out_2h_withdraw_usd=out_wd, out_2h_to_bridge_usd=out_bridge,
            gate_funder=gate_a, gate_young=gate_b, gate_outflow=gate_c,
            gate=gate_a or gate_b or gate_c,
        ))
    return pd.DataFrame(rows), ring_map, acc[["cluster_id", "address", "deposit_channel"]], channels


def window_days(T):
    """Daily market files covering [T-24h, T+6h] only."""
    t0 = pd.Timestamp(T - DAY, unit="ms", tz="UTC").date()
    t1 = pd.Timestamp(T + 6 * HOUR, unit="ms", tz="UTC").date()
    return [t0 + pd.Timedelta(days=k).to_pytimedelta() for k in range((t1 - t0).days + 1)]


def row_path(d, cid):
    return d / "ring_stage2" / f"{cid}.json"


def save_row(path, res):
    out = {}
    for k, v in res.items():
        if isinstance(v, (bool, np.bool_)):
            out[k] = bool(v)
        elif isinstance(v, (int, float, np.floating, np.integer)):
            out[k] = None if pd.isna(v) else float(v)
        else:
            out[k] = v
    path.write_text(json.dumps(out))


def load_row(path):
    res = json.loads(path.read_text())
    for k, v in res.items():
        if v is None:
            res[k] = np.nan
    res["flag_market"] = bool(res["flag_market"])
    return res


def bin_vwap_size(tsv, cn, csz, a, b, size):
    """VWAP bins of `size` ms aligned to a, each ending at or before b."""
    n = (b - a) // size
    edges = a + np.arange(n, dtype=np.int64) * size
    lo = np.searchsorted(tsv, edges, side="left")
    hi = np.searchsorted(tsv, edges + size, side="left")
    dn, ds = cn[hi] - cn[lo], csz[hi] - csz[lo]
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(ds > 0, dn / ds, np.nan)


def stage2_row(con, d, T, coin, side, ring):
    """Market features of one gated cluster over [T-24h, T+6h] (Reservoir fills of the coin)."""
    T = int(T)
    res = dict(stage2_status="no_market", ring_share_max_hour=np.nan, run_up=np.nan, ret_T6h_signed=np.nan,
               reversal=np.nan, liq_adl_share=np.nan, flag_market=False)
    M = cs.load_market(con, d, coin, window_days(T))
    if M is None:
        return res
    mk = cs.market_metrics(M, dict(T=T, coin=coin, side=side), ring)
    tr = M[M.crossed].sort_values("ts")
    tsv = tr.ts.values.astype(np.int64)
    cn = np.concatenate([[0.0], np.cumsum(tr.notional.values)])
    csz = np.concatenate([[0.0], np.cumsum(tr["size"].values)])
    pr = tr.price.values
    sgn = 1.0 if side == "Long" else -1.0
    a0 = cs.px_anchor(tsv, cn, csz, pr, T - 12 * HOUR)

    def run_up_for(size):
        # Long = max return over the window, Short = -min return (both = max of the signed return)
        v = bin_vwap_size(tsv, cn, csz, T - 12 * HOUR, T, size)
        rel = sgn * (v / a0 - 1) if a0 > 0 else np.full(len(v), np.nan)
        return float(np.nanmax(rel)) if np.isfinite(rel).any() else np.nan

    run_up = run_up_for(MINUTE)
    run_up_5m, run_up_15m = run_up_for(5 * MINUTE), run_up_for(15 * MINUTE)
    w12 = tr[(tr.ts >= T - 12 * HOUR) & (tr.ts < T)]
    tot12 = w12.notional.sum()
    pooled = w12[w12.address.isin(ring)].notional.sum() / tot12 if tot12 > 0 else np.nan
    ret6 = sgn * mk["ret_T6h_vs_Tm12h"]
    rev = 1 - ret6 / run_up if run_up > 0 else np.nan
    rsm = mk["ring_share_max_hour"]
    flag = bool(rsm >= 0.20 and run_up >= 0.15 and rev >= 0.5)  # NaN comparisons are False
    res.update(stage2_status="ok", ring_share_max_hour=rsm, ring_share_12h_pooled=pooled, run_up=run_up,
               run_up_5m=run_up_5m, run_up_15m=run_up_15m, ret_T6h_signed=ret6,
               reversal=rev, liq_adl_share=mk["liq_adl_share"], flag_market=flag)
    return res


def stage2(d, s1, ring_map):
    cov = pd.to_datetime(s1.T_utc, utc=True) >= FLAG_MARKET_COVERAGE
    applies = s1.gate & cov
    con = duckdb.connect()
    con.sql("INSTALL httpfs; LOAD httpfs;")
    res = {}
    (d / "ring_stage2").mkdir(exist_ok=True)
    for r in s1[cov].itertuples(index=False):  # saved rows are kept for clusters that lost their gate
        p = row_path(d, r.cluster_id)
        if p.exists():
            saved = load_row(p)
            if saved.get("version") == VERSION:  # finished under the current definitions
                res[r.cluster_id] = saved
                cs.log(f"stage2 {r.cluster_id}: reused saved row (version {VERSION})")
                continue
            cs.log(f"stage2 {r.cluster_id}: saved version {saved.get('version')} != {VERSION}, recomputing")
        if not r.gate:  # not gated now: only saved rows are used
            continue
        try:
            row = stage2_row(con, d, r.T_ms, r.coin, r.side, ring_map[r.cluster_id])
            row["version"] = VERSION
            res[r.cluster_id] = row
            save_row(p, row)
            cs.log(f"stage2 {r.cluster_id}: {row['stage2_status']} flag_market={row['flag_market']}")
        except Exception as e:  # keep the rest of the screen running
            cs.log(f"  stage2 error {r.cluster_id}: {e!r}")
            res[r.cluster_id] = dict(stage2_status="error", flag_market=False)
        gc.collect()  # release this cluster's market frame before the next one
    ext = pd.DataFrame.from_dict(res, orient="index")
    s1 = s1.merge(ext, left_on="cluster_id", right_index=True, how="left")
    s1["stage2_applies"] = applies
    s1["stage2_status"] = s1.stage2_status.fillna(pd.Series(np.where(s1.gate, "pre_coverage", "not_gated"),
                                                           index=s1.index))
    s1["final_flag"] = applies & s1.flag_market.fillna(False).astype(bool)
    return s1


def report(s1):
    s1 = s1.copy()
    s1["group"] = s1.coin.where(s1.coin.isin(["BTC", "ETH"]), "other")
    s1["T_ge_cov"] = pd.to_datetime(s1.T_utc, utc=True) >= FLAG_MARKET_COVERAGE
    print("\nStage 1 gate components (gated clusters by group and T >= 2025-11-19):")
    print(s1.groupby(["group", "T_ge_cov"])[["gate_funder", "gate_young", "gate_outflow", "gate"]].sum().to_string())
    print(f"total gated: {int(s1.gate.sum())} of {len(s1)} clusters; "
          f"ledger coverage min {s1.ledger_covered_share.min():.2f}")
    print(f"stage 2 applied to {int(s1.stage2_applies.sum())} gated clusters with T >= 2025-11-19")
    print(s1.stage2_status.value_counts().to_string())

    flagged = s1[s1.final_flag]
    cols = ["cluster_id", "reference", "T_utc", "n_accounts", "ring_share_max_hour", "ring_share_12h_pooled",
            "run_up", "run_up_5m", "run_up_15m", "reversal", "liq_adl_share", "ret_T6h_signed",
            "top_funder_global_accounts", "top_channel", "top_channel_share", "out_2h_to_bridge_usd"]
    print(f"\nFLAGGED (final flag): {len(flagged)}")
    print(flagged[cols].round(3).to_string(index=False))

    print("\nReference episodes:")
    for key, label in REFERENCE_IDS.items():
        r = s1[s1.ref_key == key]
        if r.empty:
            print(f"  {label}: {key} not in the cluster list after filters")
            continue
        r = r.iloc[0]
        print(f"  {label} ({key}): gate={bool(r.gate)} components funder={bool(r.gate_funder)} "
              f"young={bool(r.gate_young)} outflow={bool(r.gate_outflow)} stage2={r.stage2_status} "
              f"ring_share_max_hour={r.ring_share_max_hour} run_up={r.run_up} reversal={r.reversal} "
              f"final={bool(r.final_flag)}")

    other = flagged[flagged.reference.isna()]
    print(f"\nOTHER clusters flagged (not reference episodes): {len(other)}")
    t_cov = s1.loc[s1.T_ge_cov, "T_utc"]
    months = (pd.to_datetime(t_cov, utc=True).max() - FLAG_MARKET_COVERAGE).days / 30.44
    print(f"coverage span for stage 2: 2025-11-19 to {t_cov.max()} ({months:.1f} months)")
    print(f"flags per month: all final flags {len(flagged) / months:.2f}, "
          f"other clusters {len(other) / months:.2f}")


def compare_previous(out, s1):
    """Gate and flag changes against the ring_screen_clusters.csv of the previous run in OUTDIR."""
    p = out / "ring_screen_clusters.csv"
    if not p.exists():
        return
    prev = pd.read_csv(p, usecols=["cluster_id", "gate", "gate_funder", "gate_outflow", "final_flag"])
    prev = prev.rename(columns={c: c + "_prev" for c in prev.columns if c != "cluster_id"})
    m = s1[["cluster_id", "coin", "T_utc", "gate", "gate_funder", "gate_outflow", "final_flag"]].merge(
        prev, on="cluster_id", how="left")
    gained = m[m.gate.astype(bool) & ~m.gate_prev.astype(bool)]
    lost = m[~m.gate.astype(bool) & m.gate_prev.astype(bool)]
    print(f"\nGATE CHANGES vs previous run: gate {int(m.gate_prev.astype(bool).sum())} -> {int(m.gate.sum())}; "
          f"gate_funder {int(m.gate_funder_prev.astype(bool).sum())} -> {int(m.gate_funder.sum())}; "
          f"gate_outflow {int(m.gate_outflow_prev.astype(bool).sum())} -> {int(m.gate_outflow.sum())}")
    print(f"gained gate ({len(gained)}):")
    print(gained[["cluster_id", "gate_funder", "gate_outflow"]].to_string(index=False) if len(gained) else "  none")
    print(f"lost gate ({len(lost)}):")
    print(lost[["cluster_id", "gate_funder_prev", "gate_outflow_prev"]].to_string(index=False) if len(lost) else "  none")
    chg = m[m.final_flag.astype(bool) != m.final_flag_prev.astype(bool)]
    print(f"final flag changes: {len(chg)}")
    if len(chg):
        print(chg[["cluster_id", "final_flag_prev", "final_flag"]].to_string(index=False))


def deposit_detail(d, out, s1, ring_map, acc_ch, channels):
    """Per-account deposit channel and inbound deposit times in [T-7d, T) for the detail clusters."""
    rows = []
    for cid in DEPOSIT_DETAIL_IDS:
        r = s1[s1.cluster_id == cid]
        if r.empty:
            continue
        T = int(r.iloc[0].T_ms)
        ch_map = acc_ch[acc_ch.cluster_id == cid].set_index("address").deposit_channel.to_dict()
        for addr in sorted(ring_map.get(cid, [])):
            cache = covers(d / "cluster_ledger_cache" / f"{addr}.json", T - 7 * DAY, T)
            base = dict(cluster_id=cid, address=addr, deposit_channel=ch_map.get(addr))
            if not cache:
                rows.append(dict(base, time_utc=None, kind="not covered", sender="", channel="", usd=np.nan))
                continue
            events = account_deposits(cache["rows"], addr, T, channels)
            if not events:
                rows.append(dict(base, time_utc=None, kind="no inbound in [T-7d,T)", sender="", channel="", usd=np.nan))
            rows += [dict(base, **e) for e in events]
    det = pd.DataFrame(rows)
    det.to_csv(out / "ring_deposits_detail.csv", index=False)
    for cid, g in det.groupby("cluster_id"):
        print(f"\n{cid}: per-account deposit channel and inbound deposits in [T-7d, T)")
        for addr, ga in g.groupby("address"):
            ev = ga[ga.time_utc.notna()]
            chans = ",".join(sorted(set(ev.channel.dropna()))) or "none"
            print(f"  {addr} channel={ga.deposit_channel.iloc[0]} deposits={len(ev)} usd={ev.usd.sum():,.0f} "
                  f"first={ev.time_utc.min()} last={ev.time_utc.max()} channels={chans}")


def main(d, out):
    cs.LOG_PATH = d / "ring_screen.log"
    cs.log(f"ring_screen start: DATADIR={d} OUTDIR={out} VERSION={VERSION}")
    s1, ring_map, acc_ch, channels = stage1(d)
    acc_ch.to_csv(out / "ring_account_channels.csv", index=False)
    s1["ref_key"] = [clusters_id(c, sd, t) for c, sd, t in zip(s1.coin, s1.side, s1.T_ms)]
    s1["reference"] = s1.ref_key.map(REFERENCE_IDS)
    cs.log(f"stage 1 done: {len(s1)} clusters, gated {int(s1.gate.sum())}")
    s1 = stage2(d, s1, ring_map)
    compare_previous(out, s1)
    s1.to_csv(out / "ring_screen_clusters.csv", index=False)
    deposit_detail(d, out, s1, ring_map, acc_ch, channels)
    cs.log(f"ring_screen written: {len(s1)} clusters, final flags {int(s1.final_flag.sum())}")
    print(s1[["gate_funder", "gate_young", "gate_outflow", "gate"]].sum().to_string())
    report(s1)


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) != 2:
        print(__doc__)
        sys.exit(2)
    main(Path(args[0]), Path(args[1]))
