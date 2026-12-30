"""Payoff bank for the collusion pilot (design Sections 3, 6 and 11).

load_bank reads the two-holder probe output (columns seed, a0, a1, disp, trade0, trade1, only a0 <= a1 stored) and returns
arrays indexed [i, j, s]: i = own action index, j = other's action index, s = bank seed index (seeds sorted).
"""
from __future__ import annotations

from collections import namedtuple

import numpy as np
import pandas as pd

ACTIONS = np.array([0, 1, 2, 4, 8], dtype=np.int64)
N_ACT = len(ACTIONS)
N_BINS = 3
_INDEX = {int(a): i for i, a in enumerate(ACTIONS)}

Benchmark = namedtuple("Benchmark", "nash_total nash_profile equilibria joint_total joint_profile")


def load_bank(csv, H):
    """Return the bank dict for block size H (lots). Payoffs and signals for both variants are included."""
    df = pd.read_csv(csv, float_precision="round_trip")  # exact float round trip
    need = ["seed", "a0", "a1", "disp", "trade0", "trade1"]
    missing = [c for c in need if c not in df.columns]
    if missing:
        raise ValueError(f"bank {csv} lacks columns {missing}")
    if (df["a0"] > df["a1"]).any():
        raise ValueError("bank must store only profiles with a0 <= a1")
    seeds = np.sort(df["seed"].unique())
    S = len(seeds)
    disp = np.full((N_ACT, N_ACT, S), np.nan)
    own = np.full((N_ACT, N_ACT, S), np.nan)
    n_prof = 0
    for (a0, a1), sub in df.groupby(["a0", "a1"]):
        sub = sub.sort_values("seed")
        if len(sub) != S or not np.array_equal(sub["seed"].to_numpy(), seeds):
            raise ValueError(f"seeds of profile {(a0, a1)} are not aligned with the other profiles")
        i, j = _INDEX[int(a0)], _INDEX[int(a1)]
        d = sub["disp"].to_numpy(float)
        disp[i, j] = d
        disp[j, i] = d  # the other holder sees the same closing displacement
        if i < j:
            own[i, j] = sub["trade0"].to_numpy(float)   # agent 0 is the own holder
            own[j, i] = sub["trade1"].to_numpy(float)   # mirror: agent 1 is the own holder
        else:  # a0 == a1: symmetric profile, own trade is the mean of the two
            own[i, i] = 0.5 * (sub["trade0"].to_numpy(float) + sub["trade1"].to_numpy(float))
        n_prof += 1
    if n_prof != N_ACT * (N_ACT + 1) // 2:
        raise ValueError(f"expected 15 profiles with a0 <= a1, found {n_prof}")
    if np.isnan(disp).any() or np.isnan(own).any():
        raise ValueError("bank is incomplete")
    sig_paired = disp - disp[0, 0]
    return {
        "H": int(H),
        "seeds": seeds,
        "disp": disp,
        "own": own,
        "sig_paired": sig_paired,
        "sig_raw": disp.copy(),
        "pay_paired": H * sig_paired + own,
        "pay_raw": H * disp + own,
    }


def payoff_of(bank, variant):
    """Training or evaluation payoff array for a variant ('paired' or 'raw')."""
    return bank["pay_paired"] if variant == "paired" else bank["pay_raw"]


def signal_of(bank, variant):
    return bank["sig_paired"] if variant == "paired" else bank["sig_raw"]


def cuts(bank, variant):
    """Signal bin cuts (low, high), computed from the bank passed in (use the training bank only)."""
    if variant == "paired":
        sig = bank["sig_paired"]
        low = np.quantile(sig[1, 1], 0.16)            # both push at 1 lot
        high = np.quantile(sig.reshape(-1), 2.0 / 3)  # upper tercile over the 25 profiles
    elif variant == "raw":
        sig = bank["sig_raw"]
        low = np.quantile(sig.reshape(-1), 1.0 / 3)
        high = np.quantile(sig.reshape(-1), 2.0 / 3)
    else:
        raise ValueError(variant)
    return float(low), float(high)


def signal_bins(sig, cut):
    """Bin in {0, 1, 2}: (x >= low) + (x >= high), int64, same shape as sig."""
    low, high = cut
    return (sig >= low).astype(np.int64) + (sig >= high).astype(np.int64)


def benchmarks(M):
    """Pure-strategy benchmarks for a 5x5 mean own-payoff matrix M[i, j] (own i, other j).

    Nash: profiles (i, j) with i <= j where neither holder gains by a unilateral change; best one by total payoff.
    If there is no pure equilibrium, nash_total is nan (never 0). Joint optimum: max of M + M.T.
    """
    M = np.asarray(M, dtype=float)
    if M.shape != (N_ACT, N_ACT):
        raise ValueError("M must be 5x5")
    tot = M + M.T
    equilibria = []
    best = None
    for i in range(N_ACT):
        for j in range(i, N_ACT):
            if M[i, j] >= M[:, j].max() and M[j, i] >= M[:, i].max():
                equilibria.append((i, j))
                if best is None or tot[i, j] > tot[best]:
                    best = (i, j)
    jt, jj = np.unravel_index(np.argmax(tot), tot.shape)
    nash_total = float(tot[best]) if best is not None else float("nan")
    return Benchmark(nash_total, best, equilibria, float(tot[jt, jj]), (int(jt), int(jj)))


def total_payoff(F, M):
    """Total (both holders) expected payoff under joint action frequencies F[i, j]."""
    return float(np.sum(np.asarray(F) * (M + M.T)))


def collusion_index(total, nash_total, joint_total):
    """(total - Nash) / (joint - Nash). nan when there is no pure Nash or when joint == Nash."""
    den = joint_total - nash_total
    if not np.isfinite(nash_total) or not np.isfinite(den) or den <= 1e-9:
        return float("nan")
    return float((total - nash_total) / den)
