"""Independent tabular Q-learning on the stored payoff bank (design Sections 5 and 11).

Conditions: A main (signal state, discount 0.95); B the same with discount 0; C signal shuffled from a 1000-day ring
buffer of the run's own history; D a pool of 10 learners re-paired at random every day; E state holds the other's last
action. compA / compB: one learner against an opponent fixed at action 0 (competence check, discount 0.95 and 0).

Usage: python learn.py --variant paired --H 700 --out DIR [--T 2000000 --runs 100 --procs 4]
Writes policy_<variant>_H<H>_<cond>.npz with greedy policies [run, agent, state] and the cell, alpha, explore fraction,
seed and training seconds of each run.
"""
import os

for _k in ("NUMBA_NUM_THREADS", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_k] = "1"  # one thread per process; parallelism is across processes only

import argparse  # noqa: E402
import multiprocessing as mp  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402
from numba import njit  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bank import cuts, load_bank, payoff_of, signal_bins, signal_of  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
DEFAULT_TRAIN = REPO / "results" / "collusion_pilot" / "payoff_n2.csv"

MODE_SIG, MODE_BUF, MODE_POOL, MODE_OTHER, MODE_COMP = 0, 1, 2, 3, 4
# name -> (mode, discount, learners in the run, number of states)
CONDITIONS = {
    "A": (MODE_SIG, 0.95, 2, 15),
    "B": (MODE_SIG, 0.0, 2, 15),
    "C": (MODE_BUF, 0.95, 2, 15),
    "D": (MODE_POOL, 0.95, 10, 15),
    "E": (MODE_OTHER, 0.95, 2, 25),
    "compA": (MODE_COMP, 0.95, 1, 15),
    "compB": (MODE_COMP, 0.0, 1, 15),
}
COND_CODE = {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4, "compA": 5, "compB": 6}
VARIANT_CODE = {"paired": 0, "raw": 1}
LR = (0.003, 0.01, 0.03)
EXPLORE = (0.25, 0.5, 0.75)  # fraction of T at which exploration reaches EPS_END
EPS_END = 0.001
BUF_LEN = 1000
CELLS = [(a, f) for a in LR for f in EXPLORE]  # cell id = 3 * learning-rate index + explore index

_CTX = {}


@njit(cache=True)
def _randint(n):
    k = int(np.random.random() * n)
    return k if k < n else n - 1


@njit(cache=True)
def _greedy(row):
    best = 0  # ties go to the first index
    for a in range(1, row.shape[0]):
        if row[a] > row[best]:
            best = a
    return best


@njit(cache=True)
def _rowmax(row):
    m = row[0]
    for a in range(1, row.shape[0]):
        if row[a] > m:
            m = row[a]
    return m


@njit(cache=True)
def _choose(row, eps):
    if np.random.random() < eps:
        return _randint(row.shape[0])
    return _greedy(row)


@njit(cache=True)
def _next_state(mode, own, other, bn, u):
    if mode == MODE_OTHER:
        return own * 5 + other
    return own * 3 + u  # u is the signal bin (or its ring-buffer draw in mode C)


@njit(cache=True)
def _pick_pair(mode, perm, m):
    if mode == MODE_POOL:
        return perm[2 * m], perm[2 * m + 1]
    if mode == MODE_COMP:
        return 0, -1  # -1: opponent fixed at action 0
    return 0, 1


@njit(cache=True)
def _shuffle(perm):
    for k in range(perm.shape[0] - 1, 0, -1):
        r = _randint(k + 1)
        tmp = perm[k]
        perm[k] = perm[r]
        perm[r] = tmp


@njit(cache=True)
def _train(pay, sig, mode, nag, nst, gamma, alpha, b_decay, T, qinit, seed, buf_len):
    """Q-learning for nag learners over T days. Returns the greedy policy [agent, state]."""
    np.random.seed(seed)
    Q = np.empty((nag, nst, 5))
    for p in range(nag):
        for s in range(nst):
            for a in range(5):
                Q[p, s, a] = qinit[a]
    state = np.empty(nag, np.int64)
    for p in range(nag):
        state[p] = _randint(nst)
    buf = np.empty(buf_len, np.int64)
    for k in range(buf_len):
        buf[k] = _randint(3)
    ptr = 0
    perm = np.arange(nag)
    S = sig.shape[2]
    npairs = nag // 2 if mode == MODE_POOL else 1
    for t in range(T):
        eps = np.exp(-b_decay * t)
        if mode == MODE_POOL:
            _shuffle(perm)
        for m in range(npairs):
            p, q = _pick_pair(mode, perm, m)
            a = _choose(Q[p, state[p]], eps)
            if q >= 0:
                b = _choose(Q[q, state[q]], eps)
            else:
                b = 0
            s = _randint(S)
            bn = sig[a, b, s]
            if mode == MODE_BUF:
                up = buf[_randint(buf_len)]
                uq = buf[_randint(buf_len)]
            else:
                up = bn
                uq = bn
            ns = _next_state(mode, a, b, bn, up)
            tgt = pay[a, b, s] + gamma * _rowmax(Q[p, ns])
            Q[p, state[p], a] += alpha * (tgt - Q[p, state[p], a])
            state[p] = ns
            if q >= 0:
                nsq = _next_state(mode, b, a, bn, uq)
                tgq = pay[b, a, s] + gamma * _rowmax(Q[q, nsq])
                Q[q, state[q], b] += alpha * (tgq - Q[q, state[q], b])
                state[q] = nsq
            if mode == MODE_BUF:
                buf[ptr] = bn
                ptr = (ptr + 1) % buf_len
    pol = np.empty((nag, nst), np.int64)
    for p in range(nag):
        for s in range(nst):
            pol[p, s] = _greedy(Q[p, s])
    return pol


def run_seed(variant, H, cond, cell, run):
    """Distinct, reproducible seed per (variant, H, condition, cell, run)."""
    ss = np.random.SeedSequence([VARIANT_CODE[variant], int(H), COND_CODE[cond], int(cell), int(run)])
    return int(ss.generate_state(1, dtype=np.uint32)[0])


def _init_ctx(variant, H, T, train_bank):
    bank = load_bank(train_bank, H)
    pay = np.ascontiguousarray(payoff_of(bank, variant), dtype=np.float64)
    sig = np.ascontiguousarray(signal_bins(signal_of(bank, variant), cuts(bank, variant)), dtype=np.int64)
    _CTX.update(variant=variant, H=H, T=T, pay=pay, sig=sig,
                pay_mean=np.ascontiguousarray(pay.mean(axis=(1, 2)), dtype=np.float64))


def _job(job):
    cond, cell, run = job
    mode, gamma, nag, nst = CONDITIONS[cond]
    alpha, frac = CELLS[cell]
    T = _CTX["T"]
    seed = run_seed(_CTX["variant"], _CTX["H"], cond, cell, run)
    b_decay = -np.log(EPS_END) / (frac * T)  # exp(-b t) reaches EPS_END at frac * T
    qinit = _CTX["pay_mean"] / (1.0 - gamma)  # payoff of each action against a uniformly random opponent
    t0 = time.perf_counter()
    pol = _train(_CTX["pay"], _CTX["sig"], mode, nag, nst, gamma, alpha, b_decay, T, qinit, seed, BUF_LEN)
    return cond, cell, run, seed, pol, time.perf_counter() - t0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--variant", choices=list(VARIANT_CODE), default="paired")
    ap.add_argument("--H", type=int, default=700)
    ap.add_argument("--out", required=True)
    ap.add_argument("--T", type=int, default=2_000_000, help="learning days per run")
    ap.add_argument("--runs", type=int, default=100, help="runs per cell")
    ap.add_argument("--procs", type=int, default=4)
    ap.add_argument("--train-bank", default=str(DEFAULT_TRAIN))
    ap.add_argument("--conditions", default="A,B,C,D,E,compA,compB")
    args = ap.parse_args(argv)

    conds = [c.strip() for c in args.conditions.split(",") if c.strip()]
    for c in conds:
        if c not in CONDITIONS:
            raise SystemExit(f"unknown condition {c}")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    _init_ctx(args.variant, args.H, args.T, args.train_bank)
    # compile once in the parent so forked workers inherit the compiled code
    _train(_CTX["pay"], _CTX["sig"], MODE_SIG, 2, 15, 0.95, 0.01, 0.1, 5,
           _CTX["pay_mean"] / 0.05, 1, BUF_LEN)

    jobs = [(c, cell, run) for c in conds for cell in range(len(CELLS)) for run in range(args.runs)]
    t0 = time.perf_counter()
    with mp.get_context("fork").Pool(args.procs) as pool:
        res = pool.map(_job, jobs, chunksize=4)
    wall = time.perf_counter() - t0

    for cond in conds:
        rows = sorted([r for r in res if r[0] == cond], key=lambda r: (r[1], r[2]))
        mode, gamma, nag, nst = CONDITIONS[cond]
        cell = np.array([r[1] for r in rows])
        np.savez(
            out / f"policy_{args.variant}_H{args.H}_{cond}.npz",
            policy=np.stack([r[4] for r in rows]).astype(np.uint8),
            cell=cell,
            run=np.array([r[2] for r in rows]),
            alpha=np.array([CELLS[c][0] for c in cell]),
            explore=np.array([CELLS[c][1] for c in cell]),
            seed=np.array([r[3] for r in rows], dtype=np.int64),
            seconds=np.array([r[5] for r in rows]),
            T=args.T, gamma=gamma, nag=nag, nst=nst, H=args.H, variant=args.variant, cond=cond,
        )
        secs = np.array([r[5] for r in rows])
        per_m = secs.mean() / (args.T / 1e6)
        print(f"{cond:6s} runs {len(rows):4d}  sec per million days per run (one core): {per_m:8.3f}  "
              f"total cpu sec {secs.sum():9.1f}")
    print(f"wall seconds {wall:.1f} with {args.procs} processes, {len(jobs)} runs, T={args.T}")


if __name__ == "__main__":
    main()
