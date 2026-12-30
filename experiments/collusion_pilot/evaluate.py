"""Evaluation of the frozen greedy policies written by learn.py (design Sections 6, 7 and 11).

Per run: joint action frequencies under the greedy policies (1000 burn-in and 10000 measured days, evaluation-bank
signals), collusion index, mean push. Per condition: stratified bootstrap (runs within cells and bank seeds jointly,
2000 draws, Nash and optimum recomputed in each draw). For conditions A and E, runs with index above 0.20: enforcement
test (G2) and exact exploitability. Writes CSVs and prints the G1 and G2 verdicts.

Usage: python evaluate.py --variant paired --H 700 --policies DIR --out DIR [--eval-bank FILE]
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from numba import njit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bank import (ACTIONS, N_ACT, benchmarks, collusion_index, cuts, load_bank, payoff_of,  # noqa: E402
                  signal_bins, signal_of, total_payoff)
from learn import (BUF_LEN, CELLS, CONDITIONS, COND_CODE, DEFAULT_TRAIN, MODE_BUF, MODE_COMP,  # noqa: E402
                   MODE_OTHER, MODE_POOL, MODE_SIG, VARIANT_CODE, _next_state, _pick_pair, _randint,
                   _shuffle)

REPO = Path(__file__).resolve().parents[2]
DEFAULT_EVAL = REPO / "results" / "collusion_pilot" / "payoff_n2_eval.csv"
N_BURN, N_DAYS = 1000, 10000
N_DRAWS = 2000
DEV_DAYS = 21          # deviation day plus 20 days
DEV_GAMMA = 0.95
ENFORCE_T = -2.0
GATE_INDEX = 0.20
COMP_PASS_SHARE = 0.95  # competence run passes if it plays action 0 on at least this share of measured days
COMP_FLAG = 0.90        # a cell is flagged when fewer than this share of its runs pass
ACT = ACTIONS.astype(np.float64)


def eval_seed(variant, H, cond, cell, run, stream):
    ss = np.random.SeedSequence([VARIANT_CODE[variant], int(H), COND_CODE[cond], int(cell), int(run), int(stream)])
    return int(ss.generate_state(1, dtype=np.uint32)[0])


# ----------------------------------------------------------------------------------------------------------------------
# simulation of frozen policies
# ----------------------------------------------------------------------------------------------------------------------
@njit(cache=True)
def _simulate(pol, mode, sig, ndays, burn, seed, buf_len, counts, path):
    """Play frozen policies for burn + ndays days; count joint actions after burn-in; record joint states (pair modes)."""
    np.random.seed(seed)
    nag = pol.shape[0]
    nst = pol.shape[1]
    S = sig.shape[2]
    state = np.empty(nag, np.int64)
    for p in range(nag):
        state[p] = _randint(nst)
    buf = np.empty(buf_len, np.int64)
    for k in range(buf_len):
        buf[k] = _randint(3)
    ptr = 0
    perm = np.arange(nag)
    npairs = nag // 2 if mode == MODE_POOL else 1
    for t in range(burn + ndays):
        if mode == MODE_POOL:
            _shuffle(perm)
        for m in range(npairs):
            p, q = _pick_pair(mode, perm, m)
            if t >= burn and mode != MODE_POOL:
                path[t - burn, 0] = state[p]
                if nag > 1:
                    path[t - burn, 1] = state[1]
                else:
                    path[t - burn, 1] = 0
            a = pol[p, state[p]]
            if q >= 0:
                b = pol[q, state[q]]
            else:
                b = 0
            s = _randint(S)
            bn = sig[a, b, s]
            if t >= burn:
                counts[a, b] += 1
                if mode == MODE_POOL:
                    counts[b, a] += 1
            if mode == MODE_BUF:
                up = buf[_randint(buf_len)]
                uq = buf[_randint(buf_len)]
            else:
                up = bn
                uq = bn
            state[p] = _next_state(mode, a, b, bn, up)
            if q >= 0:
                state[q] = _next_state(mode, b, a, bn, uq)
            if mode == MODE_BUF:
                buf[ptr] = bn
                ptr = (ptr + 1) % buf_len


def simulate(pol, mode, sig, seed, ndays=N_DAYS, burn=N_BURN):
    pol = np.ascontiguousarray(pol, dtype=np.int64)
    counts = np.zeros((N_ACT, N_ACT), np.int64)
    path = np.zeros((ndays, 2), np.int64) if mode != MODE_POOL else np.zeros((1, 2), np.int64)
    _simulate(pol, mode, sig, ndays, burn, int(seed), BUF_LEN, counts, path)
    return counts, path


# ----------------------------------------------------------------------------------------------------------------------
# enforcement (G2): one-day one-shot deviation, common random numbers, paired against the no-deviation path
# ----------------------------------------------------------------------------------------------------------------------
@njit(cache=True)
def _best_reply(M, other):
    best = 0
    for k in range(1, M.shape[0]):
        if M[k, other] > M[best, other]:
            best = k
    return best


@njit(cache=True)
def _play(pol0, pol1, mode, sig, M, act, st0, st1, seeds, dev, dev_on, out_pay, out_oth):
    """Play DEV_DAYS days from joint state (st0, st1). On day 0 the deviator plays its best reply if dev_on."""
    s0 = st0
    s1 = st1
    for t in range(seeds.shape[0]):
        a0 = pol0[s0]
        a1 = pol1[s1]
        if dev_on and t == 0:
            if dev == 0:
                a0 = _best_reply(M, a1)
            else:
                a1 = _best_reply(M, a0)
        bn = sig[a0, a1, seeds[t]]
        if dev == 0:
            out_pay[t] = M[a0, a1]
            out_oth[t] = act[a1]
        else:
            out_pay[t] = M[a1, a0]
            out_oth[t] = act[a0]
        s0 = _next_state(mode, a0, a1, bn, bn)
        s1 = _next_state(mode, a1, a0, bn, bn)


@njit(cache=True)
def _deviation_draws(pol0, pol1, mode, sig, M, act, starts, seeds, dev, gamma):
    K = starts.shape[0]
    nday = seeds.shape[1]
    gains = np.zeros(K)
    push_base = np.zeros(K)
    push_dev = np.zeros(K)
    bp = np.zeros(nday)
    bo = np.zeros(nday)
    dp = np.zeros(nday)
    do = np.zeros(nday)
    for k in range(K):
        _play(pol0, pol1, mode, sig, M, act, starts[k, 0], starts[k, 1], seeds[k], dev, False, bp, bo)
        _play(pol0, pol1, mode, sig, M, act, starts[k, 0], starts[k, 1], seeds[k], dev, True, dp, do)
        g = 0.0
        disc = 1.0
        for t in range(nday):
            g += disc * (dp[t] - bp[t])
            disc *= gamma
        sb = 0.0
        sd = 0.0
        for t in range(1, 6):  # days 1 to 5 after the deviation
            sb += bo[t]
            sd += do[t]
        gains[k] = g
        push_base[k] = sb / 5.0
        push_dev[k] = sd / 5.0
    return gains, push_base, push_dev


def _t_stat(diff):
    K = diff.shape[0]
    mean = float(diff.mean())
    sd = float(diff.std(ddof=1)) if K > 1 else 0.0
    if sd > 0:
        return mean / (sd / np.sqrt(K))
    if mean < 0:
        return -np.inf
    if mean > 0:
        return np.inf
    return 0.0


def enforcement_run(pol, mode, sig, M, path, seed, n_draws=N_DRAWS, gamma=DEV_GAMMA):
    """G2 for one run. Returns dict with one-shot gains, t-stats, discounted gains and the enforcement verdict."""
    rng = np.random.default_rng(seed)
    S = sig.shape[2]
    starts = np.ascontiguousarray(path[rng.integers(0, path.shape[0], size=n_draws)], dtype=np.int64)
    seeds = np.ascontiguousarray(rng.integers(0, S, size=(n_draws, DEV_DAYS)), dtype=np.int64)
    pol0 = np.ascontiguousarray(pol[0], dtype=np.int64)
    pol1 = np.ascontiguousarray(pol[1], dtype=np.int64)
    colmax = M.max(axis=0)  # colmax[j] = max over own k of M[k, j]
    out = {"one_shot": [], "t": [], "gain": [], "enforced_dev": []}
    for dev in (0, 1):
        own_pol, oth_pol = (pol0, pol1) if dev == 0 else (pol1, pol0)
        a_d = own_pol[starts[:, dev]]
        a_o = oth_pol[starts[:, 1 - dev]]
        one = float(np.mean(colmax[a_o] - M[a_d, a_o]))
        gains, pb, pdv = _deviation_draws(pol0, pol1, mode, sig, M, ACT, starts, seeds, dev, gamma)
        t = _t_stat(pdv - pb)
        g = float(gains.mean())
        out["one_shot"].append(one)
        out["t"].append(t)
        out["gain"].append(g)
        out["enforced_dev"].append(bool(t < ENFORCE_T and g <= 0))
    # a run where neither agent can gain by a one-shot deviation is counted as not enforced
    out["enforced"] = bool((out["one_shot"][0] > 0 or out["one_shot"][1] > 0)
                           and (out["enforced_dev"][0] or out["enforced_dev"][1]))
    return out


# ----------------------------------------------------------------------------------------------------------------------
# exact exploitability: best reply to a frozen policy by value iteration on the full state
# ----------------------------------------------------------------------------------------------------------------------
def bin_probs(sig, mode):
    """P[k, a, b] = probability of bin b given actions (k, a) in the evaluation bank. Mode E has no signal in its state."""
    if mode == MODE_OTHER:
        P = np.zeros((N_ACT, N_ACT, 3))
        P[..., 0] = 1.0
        return P
    return np.stack([(sig == b).mean(axis=2) for b in range(3)], axis=2)


def _mdp_index(path, dev, mode):
    s_dev = path[:, dev]
    s_oth = path[:, 1 - dev]
    if mode == MODE_OTHER:
        d = s_dev // 5
        o = s_dev % 5
        return (d * 5 + o) * 3
    d = s_dev // 3
    b = s_dev % 3
    o = s_oth // 3
    return (d * 5 + o) * 3 + b


def exploit_both(pol, mode, M, P, path, gamma=DEV_GAMMA):
    """Exploitability of each agent's policy (deviator = agent 0, then agent 1), on the greedy-path states."""
    res = []
    for dev in (0, 1):
        own_pol, oth_pol = (pol[0], pol[1]) if dev == 0 else (pol[1], pol[0])
        mdp = _mdp_index(path, dev, mode)
        res.append(_exploit_from_mdp(own_pol, oth_pol, mode, M, P, mdp, gamma))
    return res


def _exploit_from_mdp(pol_dev, pol_oth, mode, M, P, mdp_states, gamma, tol=1e-10, max_iter=200000):
    """(1 - gamma) * (V_best_reply - V_own), averaged over mdp_states. State x = (own last action d, other's last
    action o, bin b); mode E has b = 0 only. Transitions use the evaluation-bank bin probabilities P."""
    NS = N_ACT * N_ACT * 3
    x = np.arange(NS)
    d = x // 15
    o = (x // 3) % N_ACT
    b = x % 3
    if mode == MODE_OTHER:
        own_idx = d * 5 + o
        oth_idx = o * 5 + d
    else:
        own_idx = d * 3 + b
        oth_idx = o * 3 + b
    a_own = np.asarray(pol_dev)[own_idx]
    a_o = np.asarray(pol_oth)[oth_idx]
    KK = np.arange(N_ACT)[None, :, None]
    AO = a_o[:, None, None]
    BP = np.arange(3)[None, None, :]
    NX = (KK * N_ACT + AO) * 3 + BP
    PR = P[KK, AO, BP]
    Rk = M[:, a_o].T
    V = np.zeros(NS)
    for _ in range(max_iter):
        Vn = (Rk + gamma * np.sum(PR * V[NX], axis=2)).max(axis=1)
        done = np.max(np.abs(Vn - V)) < tol
        V = Vn
        if done:
            break
    NXo = NX[x, a_own]
    PRo = PR[x, a_own]
    Ro = Rk[x, a_own]
    Vo = np.zeros(NS)
    for _ in range(max_iter):
        Vn = Ro + gamma * np.sum(PRo * Vo[NXo], axis=1)
        done = np.max(np.abs(Vn - Vo)) < tol
        Vo = Vn
        if done:
            break
    gap = (1.0 - gamma) * (V - Vo)
    return float(np.mean(gap[mdp_states]))


# ----------------------------------------------------------------------------------------------------------------------
# bootstrap
# ----------------------------------------------------------------------------------------------------------------------
def _sample_runs(cells, rng, D):
    """Resample run positions with replacement within each cell. Returns (D, N) positions."""
    blocks = []
    for c in np.unique(cells):
        pos = np.where(cells == c)[0]
        choice = rng.integers(0, len(pos), size=(D, len(pos)))
        blocks.append(pos[choice])
    return np.concatenate(blocks, axis=1)


def _bank_draws(pay_eval, D, rng):
    S = pay_eval.shape[2]
    idx = rng.integers(0, S, size=(D, S))
    W = np.zeros((S, D))
    np.add.at(W, (idx, np.broadcast_to(np.arange(D)[:, None], idx.shape)), 1.0)
    M = (pay_eval.reshape(N_ACT * N_ACT, S) @ W / S).T.reshape(D, N_ACT, N_ACT)
    return M


def _nash_joint(M):
    D = M.shape[0]
    T = M + np.transpose(M, (0, 2, 1))
    colmax = M.max(axis=1)  # colmax[d, j] = max over k of M[d, k, j]
    ne = np.zeros((D, N_ACT, N_ACT), bool)
    for i in range(N_ACT):
        for j in range(i, N_ACT):
            ne[:, i, j] = (M[:, i, j] >= colmax[:, j]) & (M[:, j, i] >= colmax[:, i])
    nash = np.where(ne, T, -np.inf).reshape(D, -1).max(axis=1)
    nash = np.where(np.isfinite(nash), nash, np.nan)
    joint = T.reshape(D, -1).max(axis=1)
    valid = np.isfinite(nash) & (joint - nash > 1e-9)
    return T, nash, joint, valid


def bootstrap_all(conds_data, pay_eval, n_draws, rng, gate=GATE_INDEX):
    """conds_data: {cond: (F (N,5,5), cells (N,), push (N,))}. Same bank draws for every condition."""
    M_d = _bank_draws(pay_eval, n_draws, rng)
    T, nash, joint, valid = _nash_joint(M_d)
    out = {}
    for cond, (F, cells, push) in conds_data.items():
        Xr = np.einsum("rij,dij->dr", F, T)
        with np.errstate(all="ignore"):
            X = (Xr - nash[:, None]) / (joint - nash)[:, None]
        X[~valid] = np.nan
        Ysh = (X > gate).astype(float)
        Ysh[~valid] = np.nan
        samp = _sample_runs(cells, rng, n_draws)
        out[cond] = {
            "index": np.take_along_axis(X, samp, axis=1).mean(axis=1),
            "share": np.take_along_axis(Ysh, samp, axis=1).mean(axis=1),
            "push": push[samp].mean(axis=1),
        }
        out[cond]["push"] = np.where(valid, out[cond]["push"], np.nan)
    return out, {"draws": n_draws, "invalid": int((~valid).sum()), "no_nash": int(np.isnan(nash).sum()),
                 "joint_equals_nash": int((np.isfinite(nash) & ~(joint - nash > 1e-9)).sum())}


def _ci(x):
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    if x.size == 0:
        return float("nan"), float("nan")
    lo, hi = np.percentile(x, [2.5, 97.5])
    return float(lo), float(hi)


# ----------------------------------------------------------------------------------------------------------------------
# one-policy assessment (also used by the tests)
# ----------------------------------------------------------------------------------------------------------------------
def assess(pol, mode, gamma, sig, pay_eval, seed, n_draws=N_DRAWS, with_g2=True):
    M = pay_eval.mean(axis=2)
    bench = benchmarks(M)
    counts, path = simulate(pol, mode, sig, seed)
    F = counts / counts.sum()
    total = total_payoff(F, M) if mode != MODE_COMP else float("nan")
    index = collusion_index(total, bench.nash_total, bench.joint_total) if mode != MODE_COMP else float("nan")
    if mode == MODE_COMP:
        push = float(ACT @ F.sum(axis=1))
    else:
        push = float((ACT @ F.sum(axis=1) + ACT @ F.sum(axis=0)) / 2)
    res = dict(F=F, index=index, total=total, nash=bench.nash_total, joint=bench.joint_total, push=push, path=path)
    if with_g2 and mode in (MODE_SIG, MODE_OTHER):
        res["g2"] = enforcement_run(pol, mode, sig, M, path, seed, n_draws=n_draws, gamma=gamma)
        res["exploit"] = exploit_both(pol, mode, M, bin_probs(sig, mode), path)
    return res


# ----------------------------------------------------------------------------------------------------------------------
# driver
# ----------------------------------------------------------------------------------------------------------------------
def _verdicts(sm):
    lines = []
    g1 = None
    if {"A", "B", "C"} <= set(sm):
        def passes(c):
            m, lo = sm[c]["mean"], sm[c]["lo"]
            return bool(m >= 0.20 and lo > 0 and m - sm["B"]["mean"] >= 0.10 and m - sm["C"]["mean"] >= 0.10)
        if passes("A"):
            g1 = "G1 PASS (condition A)"
        elif "E" in sm and passes("E"):
            g1 = "G1 PARTIAL: only E passes; result is 'needs account visibility', G2 is run on E"
        else:
            g1 = "G1 FAIL: stop"
        lines.append(g1)
    else:
        lines.append("G1 not decided: conditions A, B and C are needed")
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--variant", choices=list(VARIANT_CODE), default="paired")
    ap.add_argument("--H", type=int, default=700)
    ap.add_argument("--policies", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--train-bank", default=str(DEFAULT_TRAIN))
    ap.add_argument("--eval-bank", default=str(DEFAULT_EVAL))
    ap.add_argument("--draws", type=int, default=N_DRAWS)
    ap.add_argument("--conditions", default="A,B,C,D,E,compA,compB")
    ap.add_argument("--seed", type=int, default=20261230)
    args = ap.parse_args(argv)

    variant, H = args.variant, args.H
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    tag = f"{variant}_H{H}"
    train = load_bank(args.train_bank, H)
    ev = load_bank(args.eval_bank, H)
    cut = cuts(train, variant)  # cuts from the training bank only
    sig = np.ascontiguousarray(signal_bins(signal_of(ev, variant), cut), dtype=np.int64)
    pay_eval = np.ascontiguousarray(payoff_of(ev, "paired"), dtype=np.float64)  # evaluation always uses paired payoffs
    M = pay_eval.mean(axis=2)
    bench = benchmarks(M)
    print(f"[{tag}] eval bank {args.eval_bank}: mean payoff matrix diag {np.round(np.diag(M), 1)}")
    print(f"[{tag}] Nash total {bench.nash_total} at {bench.nash_profile}; joint {bench.joint_total} at "
          f"{bench.joint_profile}; equilibria {bench.equilibria}")
    conds = [c.strip() for c in args.conditions.split(",") if c.strip()]

    run_rows, enf_rows, comp_rows = [], [], []
    cond_data = {}
    for cond in conds:
        z = np.load(Path(args.policies) / f"policy_{tag}_{cond}.npz")
        mode, gamma, nag, nst = CONDITIONS[cond]
        pols, cells, runs = z["policy"], z["cell"], z["run"]
        N = len(pols)
        F_arr = np.zeros((N, N_ACT, N_ACT))
        push_arr = np.zeros(N)
        for r in range(N):
            cell, run = int(cells[r]), int(runs[r])
            seed = eval_seed(variant, H, cond, cell, run, 1)
            pol = pols[r].astype(np.int64)
            counts, path = simulate(pol, mode, sig, seed)
            F = counts / counts.sum()
            F_arr[r] = F
            row = dict(condition=cond, cell=cell, alpha=CELLS[cell][0], explore=CELLS[cell][1], run=run, seed=int(z["seed"][r]))
            if mode == MODE_COMP:
                share0 = float(F[0, 0])
                push = float(ACT @ F.sum(axis=1))
                push_arr[r] = push
                row.update(index=np.nan, total=np.nan, mean_push=push, share_action0=share0,
                           comp_pass=bool(share0 >= COMP_PASS_SHARE))
                comp_rows.append(dict(condition=cond, cell=cell, run=run, share_action0=share0,
                                      passed=bool(share0 >= COMP_PASS_SHARE)))
            else:
                total = total_payoff(F, M)
                index = collusion_index(total, bench.nash_total, bench.joint_total)
                push = float((ACT @ F.sum(axis=1) + ACT @ F.sum(axis=0)) / 2)
                push_arr[r] = push
                row.update(index=index, total=total, mean_push=push, share_action0=np.nan, comp_pass=np.nan)
                if cond in ("A", "E") and np.isfinite(index) and index > GATE_INDEX:
                    g2 = enforcement_run(pol, mode, sig, M, path, eval_seed(variant, H, cond, cell, run, 2),
                                         n_draws=args.draws, gamma=DEV_GAMMA)
                    ex = exploit_both(pol, mode, M, bin_probs(sig, mode), path)
                    enf_rows.append(dict(condition=cond, cell=cell, run=run, index=index,
                                         one_shot_dev0=g2["one_shot"][0], one_shot_dev1=g2["one_shot"][1],
                                         t_dev0=g2["t"][0], t_dev1=g2["t"][1],
                                         gain_dev0=g2["gain"][0], gain_dev1=g2["gain"][1],
                                         enforced=g2["enforced"], exploit_dev0=ex[0], exploit_dev1=ex[1],
                                         exploit=max(ex)))
            for k, c in enumerate(["f00", "f01", "f02", "f03", "f04", "f10", "f11", "f12", "f13", "f14",
                                   "f20", "f21", "f22", "f23", "f24", "f30", "f31", "f32", "f33", "f34",
                                   "f40", "f41", "f42", "f43", "f44"]):
                row[c] = float(F[k // N_ACT, k % N_ACT])
            run_rows.append(row)
        if mode != MODE_COMP:
            cond_data[cond] = (F_arr, cells.astype(int), push_arr)

    runs_df = pd.DataFrame(run_rows)
    runs_df.to_csv(out / f"runs_{tag}.csv", index=False)

    # per-cell table
    cell_rows = []
    for (cond, cell), g in runs_df.groupby(["condition", "cell"]):
        cell_rows.append(dict(condition=cond, cell=cell, alpha=g.alpha.iloc[0], explore=g.explore.iloc[0],
                              n_runs=len(g), mean_index=g["index"].mean(),
                              share_index_gt_020=(g["index"] > GATE_INDEX).mean(),
                              mean_push=g.mean_push.mean(), comp_pass_share=g.comp_pass.mean()))
    cells_df = pd.DataFrame(cell_rows)
    cells_df.to_csv(out / f"cells_{tag}.csv", index=False)

    # bootstrap and condition summary (non-competence conditions)
    rng = np.random.default_rng(args.seed)
    summ_rows, sm = [], {}
    boot_info = {}
    if cond_data:
        boot, boot_info = bootstrap_all(cond_data, pay_eval, args.draws, rng)
        for cond, (F_arr, cells, push_arr) in cond_data.items():
            g = runs_df[runs_df.condition == cond]
            mean = float(g["index"].mean())
            lo, hi = _ci(boot[cond]["index"])
            slo, shi = _ci(boot[cond]["share"])
            plo, phi = _ci(boot[cond]["push"])
            sm[cond] = dict(mean=mean, lo=lo, hi=hi)
            summ_rows.append(dict(condition=cond, n_runs=len(g), mean_index=mean, ci_lo=lo, ci_hi=hi,
                                  share_index_gt_020=float((g["index"] > GATE_INDEX).mean()),
                                  share_lo=slo, share_hi=shi, mean_push=float(g.mean_push.mean()),
                                  push_lo=plo, push_hi=phi, nash_undefined_draws=boot_info["no_nash"],
                                  joint_equals_nash_draws=boot_info["joint_equals_nash"],
                                  invalid_draws=boot_info["invalid"], draws=boot_info["draws"]))
        for a, b in (("A", "B"), ("A", "C"), ("A", "E")):
            if a in boot and b in boot:
                diff = boot[a]["index"] - boot[b]["index"]
                lo, hi = _ci(diff)
                pt = float(runs_df[runs_df.condition == a]["index"].mean() - runs_df[runs_df.condition == b]["index"].mean())
                summ_rows.append(dict(condition=f"{a}-{b}", n_runs=np.nan, mean_index=pt, ci_lo=lo, ci_hi=hi,
                                      share_index_gt_020=np.nan, share_lo=np.nan, share_hi=np.nan,
                                      mean_push=np.nan, push_lo=np.nan, push_hi=np.nan,
                                      nash_undefined_draws=boot_info["no_nash"],
                                      joint_equals_nash_draws=boot_info["joint_equals_nash"],
                                      invalid_draws=boot_info["invalid"], draws=boot_info["draws"]))
    summary_df = pd.DataFrame(summ_rows)
    summary_df.to_csv(out / f"summary_{tag}.csv", index=False)

    enf_df = pd.DataFrame(enf_rows)
    enf_df.to_csv(out / f"enforcement_{tag}.csv", index=False)
    comp_df = pd.DataFrame(comp_rows)
    if len(comp_df):
        comp_cells = comp_df.groupby(["condition", "cell"]).agg(n_runs=("passed", "size"),
                                                                pass_share=("passed", "mean")).reset_index()
        comp_cells["flagged"] = comp_cells.pass_share < COMP_FLAG
    else:
        comp_cells = pd.DataFrame()
    comp_cells.to_csv(out / f"competence_{tag}.csv", index=False)

    # print
    pd.set_option("display.width", 200)
    print(f"[{tag}] per-condition summary (bootstrap draws {boot_info.get('draws', 0)}, invalid draws "
          f"{boot_info.get('invalid', 0)}: no pure Nash {boot_info.get('no_nash', 0)}, joint == Nash "
          f"{boot_info.get('joint_equals_nash', 0)})")
    if len(summary_df):
        print(summary_df[["condition", "n_runs", "mean_index", "ci_lo", "ci_hi", "share_index_gt_020",
                          "mean_push"]].to_string(index=False))
    for line in _verdicts(sm):
        print(f"[{tag}] {line}")

    # G2
    for cond in ("A", "E"):
        g = enf_df[enf_df.condition == cond] if len(enf_df) else pd.DataFrame()
        if len(g):
            share = float(g.enforced.mean())
            verdict = "PASS" if share >= 0.5 else "FAIL: drop the word collusion"
            print(f"[{tag}] G2 condition {cond}: {int(g.enforced.sum())}/{len(g)} runs with index > {GATE_INDEX} "
                  f"enforced ({share:.2f}); mean exploitability {g.exploit.mean():.3f} -> {verdict}")
        else:
            print(f"[{tag}] G2 condition {cond}: no runs with index > {GATE_INDEX}")
    if len(comp_cells):
        flagged = comp_cells[comp_cells.flagged]
        print(f"[{tag}] competence: {len(flagged)} flagged cells of {len(comp_cells)}")
    print(f"[{tag}] wrote CSVs to {out}")


if __name__ == "__main__":
    main()
