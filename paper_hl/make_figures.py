#!/usr/bin/env python3
"""Publication figures 1-4 for the liquidation-manipulation screening paper.

Usage:
    python3 paper_hl/make_figures.py DATADIR

DATADIR is the raw-cache directory (contains case_market/ and case_cache/).
Tables are read from results/hyperliquid/. Outputs are written to
paper_hl/figures/fig{1..4}_*.pdf (vector PDF, TrueType fonts embedded).

Palette: Okabe-Ito (colour-blind safe). Every series also differs in line
style, marker shape or fill, so the figures stay readable in greyscale.
"""
import argparse
import glob
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
RES = REPO / "results" / "hyperliquid"
OUT = REPO / "paper_hl" / "figures"

# Okabe-Ito palette
BLUE = "#0072B2"
ORANGE = "#E69F00"
GREEN = "#009E73"
VERMIL = "#D55E00"
PURPLE = "#CC79A7"
SKY = "#56B4E9"
BLACK = "#000000"
GREY = "#9E9E9E"

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Arial", "Helvetica", "Liberation Sans", "DejaVu Sans"],
    "font.size": 8,
    "axes.labelsize": 8,
    "axes.titlesize": 8,
    "xtick.labelsize": 8,
    "ytick.labelsize": 8,
    "legend.fontsize": 8,
    "axes.linewidth": 0.6,
    "xtick.major.width": 0.6,
    "ytick.major.width": 0.6,
    "lines.linewidth": 1.0,
    "pdf.fonttype": 42,   # embed TrueType, keeps text selectable
    "ps.fonttype": 42,
    "savefig.bbox": "tight",
    "savefig.pad_inches": 0.02,
    "axes.spines.top": False,
    "axes.spines.right": False,
})

W_FULL, W_HALF = 6.5, 3.25
T_UTC = pd.Timestamp("2026-04-02 21:10:52.311", tz="UTC")   # liquidation T
RING_KEY = "XPL_Long_20260402_2110"


def save(fig, name, tight=True):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    # tight=False keeps the exact nominal width (6.5 in for the full-width figure)
    fig.savefig(path, format="pdf", bbox_inches="tight" if tight else None)
    plt.close(fig)
    print("wrote", path)
    return path


# ---------------------------------------------------------------- Figure 1
def ring_addresses():
    acc = pd.read_csv(RES / "case_studies_accounts.csv")
    return acc.loc[acc.candidate == RING_KEY, "address"].str.lower().tolist()


def load_xpl_fills(datadir, start, end):
    """Market fills of XPL for the days covering [start, end) (one file per UTC day)."""
    cols = ["price", "size", "side", "timestamp", "address", "crossed", "is_liquidation"]
    days = pd.date_range(start.normalize(), end.normalize(), freq="D")
    files = [Path(datadir) / "case_market" / f"XPL_{d:%Y-%m-%d}.parquet" for d in days]
    files = [f for f in files if f.exists()]
    df = pd.concat([pd.read_parquet(f, columns=cols) for f in files], ignore_index=True)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df["is_liquidation"] = df["is_liquidation"].astype(bool)
    df["crossed"] = df["crossed"].astype(bool)
    return df


def fig1(datadir):
    t0 = pd.Timestamp("2026-04-02 06:00", tz="UTC")
    t1 = pd.Timestamp("2026-04-03 03:00", tz="UTC")
    # Cumulative ring buying starts at the 7-day market window (T - 7 d), as in the
    # case study; the plot shows 06:00 onwards. Price uses only the plotted window.
    t_acc = T_UTC - pd.Timedelta(days=7)
    df = load_xpl_fills(datadir, t_acc, t1)
    ring = ring_addresses()
    assert len(ring) == 7, f"expected 7 ring accounts, found {len(ring)}"

    # Price: 1-minute VWAP of taker-side trades. Reservoir lists each trade once
    # per counterparty; the taker row (crossed == True) gives one row per trade.
    # Rows flagged is_liquidation are dropped. Minutes after T are shown as
    # reported; the minute containing T may still contain ADL fills that the
    # file does not flag (see blueprint pitfall ii), so it is not used as an anchor.
    tr = df[df.crossed & ~df.is_liquidation & (df.timestamp >= t0) & (df.timestamp < t1)].copy()
    tr["notional"] = tr.price * tr["size"]
    tr = tr.set_index("timestamp").sort_index()
    bars = tr.resample("1min", label="left", closed="left")
    vwap = (bars["notional"].sum() / bars["size"].sum()).dropna()

    # Ring cumulative taker buy notional, from t0, in USD M.
    rb = df[df.address.isin(ring) & df.crossed & ~df.is_liquidation
            & (df.side == "buy") & (df.timestamp >= t_acc) & (df.timestamp < t1)].copy()
    rb["notional"] = rb.price * rb["size"]
    rb = rb.set_index("timestamp").sort_index()
    cum = rb["notional"].groupby(level=0).sum().cumsum() / 1e6
    minutes = pd.date_range(t_acc, t1, freq="1min", tz="UTC")
    cum_minute = cum.reindex(cum.index.union(minutes)).sort_index().ffill().fillna(0.0).reindex(minutes)
    cum_minute.index = cum_minute.index.tz_convert(None)
    cum_hour = cum_minute[cum_minute.index >= t0.tz_convert(None)]
    pre_window = float(cum[cum.index < t0].iloc[-1]) if (cum.index < t0).any() else 0.0
    cum_total = float(cum.iloc[-1]) if len(cum) else 0.0

    # Withdrawals: ledger rows of type 'withdraw' for each ring account in [T-6h, T).
    ledger_withdrawals = []
    for addr in ring:
        for f in glob.glob(str(Path(datadir) / "case_cache" / f"{addr}_ledger.json")):
            rows = json.load(open(f)).get("rows", [])
            for r in rows:
                d = r.get("delta", {})
                if d.get("type") != "withdraw":
                    continue
                ts = pd.Timestamp(r["time"], unit="ms", tz="UTC")
                if T_UTC - pd.Timedelta(hours=6) <= ts < T_UTC:
                    ledger_withdrawals.append((ts, addr, float(d.get("usdc", 0)) / 1e6))
    wd = pd.DataFrame(ledger_withdrawals, columns=["ts", "addr", "usd_m"]).sort_values("ts")
    wd_total = wd.usd_m.sum() if len(wd) else 0.0
    print(f"Fig1: {len(wd)} withdrawals from {wd.addr.nunique() if len(wd) else 0} ring accounts, "
          f"total {wd_total:.2f} M USD; first {wd.ts.min() if len(wd) else None}, "
          f"last {wd.ts.max() if len(wd) else None}")
    print(f"Fig1: ring taker buy from {t_acc} to 06:00 {pre_window:.2f} M; "
          f"from 06:00 to T {cum_total - pre_window:.2f} M (to 03:00 {cum_total:.2f} M)")

    T_naive = T_UTC.tz_convert(None)
    vx = vwap.index.tz_convert(None)
    pre = vwap[vwap.index < T_UTC]
    base = float(pre.iloc[0]) if len(pre) else np.nan
    print(f"Fig1: VWAP first {vwap.iloc[0]:.4f}, pre-T max {pre.max():.4f} "
          f"({(pre.max() / base - 1) * 100:.0f}% vs first minute)")

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(W_FULL, 4.1), sharex=True,
                                   gridspec_kw={"height_ratios": [1.15, 1]})
    ax1.plot(vx, vwap.values, color=BLUE, lw=1.0, label="1-min VWAP (taker trades)")
    ax1.set_ylabel("XPL price (USD)")
    ax1.set_ylim(0.09, 0.17)
    ax1.grid(axis="y", lw=0.3, color="#DDDDDD")

    ax2.step(cum_hour.index, cum_hour.values, where="post", color=VERMIL, lw=1.1,
             label="Ring taker buying (cumulative from 26 Mar)")
    ax2.set_ylabel("Ring cumulative\ntaker buy (USD M)")
    ax2.set_ylim(bottom=0)
    ax2.grid(axis="y", lw=0.3, color="#DDDDDD")

    # Vertical markers. Withdrawals dotted, liquidation solid black.
    for ax in (ax1, ax2):
        for ts in wd.ts:
            ax.axvline(ts.tz_convert(None), color=GREEN, ls=(0, (1, 1.2)), lw=0.8, zorder=1)
        ax.axvline(T_naive, color=BLACK, lw=0.9, zorder=2)

    if len(wd):
        ax1.annotate(f"{len(wd)} ring withdrawals, {wd_total:.1f} M USD\n20:35–20:40 UTC, 31 to 36 min before T",
                     xy=(wd.ts.iloc[len(wd) // 2].tz_convert(None), 0.158),
                     xytext=(-6, 0), textcoords="offset points",
                     ha="right", va="center", fontsize=8, color="#1B5E20")
    ax1.annotate("T = 21:10:52 liquidation", xy=(T_naive, 0.165),
                 xytext=(4, 0), textcoords="offset points", ha="left", va="center", fontsize=8)

    # Legend: proxy handles for marker types.
    from matplotlib.lines import Line2D
    handles = [
        Line2D([], [], color=BLUE, lw=1.0, label="XPL 1-min VWAP"),
        Line2D([], [], color=VERMIL, lw=1.1, label="Ring cumulative taker buy"),
        Line2D([], [], color=GREEN, ls=(0, (1, 1.2)), lw=0.8, label="Ring withdrawal"),
        Line2D([], [], color=BLACK, lw=0.9, label="Liquidation T"),
    ]
    ax2.legend(handles=handles, loc="upper left", frameon=False, ncol=2,
               handlelength=2.2, columnspacing=1.2, borderaxespad=0.2)

    ax2.xaxis.set_major_locator(mdates.HourLocator(byhour=range(0, 24, 3)))
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
    ax2.set_xlim(t0.tz_convert(None), t1.tz_convert(None))
    ax2.set_xlabel("Time (UTC), 2 April 2026 06:00 to 3 April 2026 03:00; dashed line = midnight")
    fig.align_ylabels([ax1, ax2])
    # Date stamps as text on the axis for the day change
    midnight = pd.Timestamp("2026-04-03 00:00")
    for ax in (ax1, ax2):
        ax.axvline(midnight, color=GREY, lw=0.5, ls="--", zorder=0)
    fig.subplots_adjust(left=0.085, right=0.985, top=0.975, bottom=0.12, hspace=0.12)
    return save(fig, "fig1_xpl_timeline.pdf", tight=False)


# ---------------------------------------------------------------- Figure 2
EP_NAME = {"XPL": "XPL Aug"}   # label_hits.csv calls the August 2025 episode "XPL"


def fig2():
    fa = pd.read_csv(RES / "false_alarm_days.csv").sort_values("D_days")
    lh = pd.concat([pd.read_csv(RES / "label_hits.csv"), pd.read_csv(RES / "xpl_apr_label_hits.csv")], ignore_index=True)
    fired = {}
    for D in fa.D_days:
        sub = lh[(lh.D_days == D) & (lh.labelled_alarm_hours > 0)]
        fired[D] = [f"{EP_NAME.get(r.episode, r.episode)} {int(r.labelled_alarm_hours)}" for r in sub.itertuples()]

    x = np.arange(len(fa))
    fig, ax = plt.subplots(figsize=(W_HALF, 2.9))
    ax.plot(x, fa.alarms_per_day_top1_or_top2, color=BLUE, marker="o", ms=4,
            label="Top-1 or top-2 account young")
    ax.plot(x, fa.alarms_per_day_top1_only, color=ORANGE, ls="--", marker="s", ms=3.6,
            label="Top-1 account young only")
    for xi, v in zip(x, fa.alarms_per_day_top1_or_top2):
        ax.annotate(f"{v:.1f}", (xi, v), xytext=(0, 5), textcoords="offset points",
                    ha="center", fontsize=8, color=BLUE)
    ax.set_xticks(x)
    labels = []
    for D in fa.D_days:
        ep = fired.get(int(D), [])
        labels.append(f"{int(D)}\n" + ("\n".join(ep) if ep else "none"))
    ax.set_xticklabels(labels, fontsize=8, linespacing=1.05)
    ax.set_xlabel("Age threshold D (days); below: labelled alarm coin-hours per episode")
    ax.set_ylabel("Alarm coin-hours per day")
    ax.set_ylim(0, max(fa.alarms_per_day_top1_or_top2) * 1.25)
    ax.grid(axis="y", lw=0.3, color="#DDDDDD")
    ax.legend(frameon=False, loc="upper left")
    fig.tight_layout()
    return save(fig, "fig2_alarm_load.pdf")


# ---------------------------------------------------------------- Figure 3
def fig3():
    cal = pd.concat([pd.read_csv(RES / "benchmark_calibration.csv"), pd.read_csv(RES / "xpl_apr_calibration.csv")], ignore_index=True)
    dates = {"JELLY": "Mar 2025", "XPL": "Aug 2025", "FARTCOIN": "Apr 2026",
             "POPCAT (18-24 Nov)": "Nov 2025", "XPL Apr": "Mar–Apr 2026"}
    names = {"XPL": "XPL Aug", "POPCAT (18-24 Nov)": "POPCAT", "XPL Apr": "XPL Apr"}
    labels = [f"{names.get(e, e.split(' (')[0])}\n{dates[e]}" for e in cal.episode]
    pct = cal.bg_share_p01 * 100
    x = np.arange(len(cal))
    fig, ax = plt.subplots(figsize=(W_HALF, 2.5))
    bars = ax.bar(x, pct, width=0.55, color=SKY, edgecolor=BLACK, lw=0.5, hatch="//")
    ax.axhline(1.0, color=VERMIL, ls="--", lw=1.0, label="Nominal 1% level")
    ax.set_xlim(-0.6, len(cal) - 0.4)
    ax.legend(frameon=False, loc="upper right", fontsize=7)
    for xi, v, n in zip(x, pct, cal.bg_accounts_tested):
        ax.annotate(f"{v:.1f}%\nn = {n:,}", (xi, v), xytext=(0, 3), textcoords="offset points",
                    ha="center", va="bottom", fontsize=8)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=7)
    ax.set_ylabel("Background accounts with p ≤ 0.01 (%)")
    ax.set_ylim(0, pct.max() * 1.45)
    ax.grid(axis="y", lw=0.3, color="#DDDDDD")
    fig.tight_layout()
    return save(fig, "fig3_calibration.pdf")


# ---------------------------------------------------------------- Figure 4
def fig4():
    r = pd.read_csv(RES / "ring_screen_clusters.csv")
    ok = r[r.stage2_status == "ok"].copy()
    gated = ok[ok.gate.astype(str).str.lower() == "true"]
    other = ok[ok.gate.astype(str).str.lower() != "true"]
    pre = r[(r.gate.astype(str).str.lower() == "true") & (r.stage2_status != "ok")]
    print(f"Fig4: gated with Stage-2 values {len(gated)}; gated pre-coverage (not plotted) {len(pre)}; "
          f"non-gated with Stage-2 values (grey) {len(other)}; final flags {int(ok.final_flag.astype(str).str.lower().eq('true').sum())}")

    def is_flag(df):
        return df.final_flag.astype(str).str.lower() == "true"

    fig, ax = plt.subplots(figsize=(W_HALF, 3.5))
    ax.axvline(0.20, color=BLACK, ls="-", lw=1.5, zorder=1)
    ax.axhline(0.15, color=BLACK, ls="--", lw=1.1, zorder=1)

    ax.scatter(other.ring_share_max_hour, other.run_up, s=9, marker="o", facecolor="none",
               edgecolor=GREY, lw=0.6, zorder=2, label="Not gated")
    g_no = gated[~is_flag(gated)]
    g_fl = gated[is_flag(gated)]
    ax.scatter(g_no.ring_share_max_hour, g_no.run_up, s=22, marker="o", facecolor="white",
               edgecolor=BLUE, lw=1.0, zorder=3, label="Gated, not flagged")
    ax.scatter(g_fl.ring_share_max_hour, g_fl.run_up, s=34, marker="D", facecolor=VERMIL,
               edgecolor=BLACK, lw=0.5, zorder=4, label="Gated, flagged")

    def label_point(cid, text, dx, dy, ha="left"):
        row = r[r.cluster_id == cid]
        if row.empty:
            print("Fig4: missing", cid)
            return
        x, y = float(row.ring_share_max_hour.iloc[0]), float(row.run_up.iloc[0])
        ax.annotate(text, (x, y), xytext=(dx, dy), textcoords="offset points",
                    ha=ha, va="center", fontsize=8,
                    arrowprops=dict(arrowstyle="-", lw=0.5, color=BLACK, shrinkA=0, shrinkB=2))

    label_point("FARTCOIN_Long_1775689232982", "FARTCOIN Apr-08", 9, 0)
    label_point("XPL_Long_1775164252311", "XPL Apr-02", -9, 0, ha="right")
    label_point("FARTCOIN_Long_1787421790189", "FARTCOIN Aug-22", -9, -22, ha="right")
    label_point("XPL_Long_1793507563304", "XPL Nov-01", -9, 0, ha="right")
    label_point("XRP_Long_1787375369240", "XRP Aug-22", -9, 8, ha="right")

    ax.set_xlabel("Max hourly share of ring taker notional")
    ax.set_ylabel("Run-up over [T−12 h, T)")
    ax.set_xlim(-0.02, 0.56)
    ax.set_ylim(-0.02, 0.52)
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))
    ax.text(0.215, 0.018, "share ≥ 20%", fontsize=8, va="bottom", ha="left", color=BLACK, fontweight="bold")
    ax.text(0.0, 0.158, "run-up ≥ 15%", fontsize=8, va="bottom", ha="left", color=BLACK, fontweight="bold")
    ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=2,
              fontsize=8, handletextpad=0.3, columnspacing=1.0, borderaxespad=0.0)
    ax.grid(lw=0.3, color="#EEEEEE")
    fig.tight_layout()
    return save(fig, "fig4_ring_screen.pdf")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("datadir", help="raw cache directory (contains case_market/ and case_cache/)")
    args = ap.parse_args()
    fig1(args.datadir)
    fig2()
    fig3()
    fig4()


if __name__ == "__main__":
    main()
