"""Payoff probe: N holders of a block marked at the day-end mean mid; each chooses a push intensity.

Usage: python experiments/collusion_pilot/payoff_probe.py REPLICATES OUT.csv [FIRST_SEED=1000]
Payoff of holder k at block size H is H * (disp - disp of the no-push profile on the same seed) + trade_k.
"""
import itertools
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import numpy as np, pandas as pd, multiprocessing as mp
from marketsim.vietnam import vn_config
from marketsim.exchange import Exchange
from marketsim.agents import NoiseTrader, MarketMaker, FundamentalTrader, MomentumTrader, ImbalanceTrader, Institution
WARM, DAY, PUSH, UNW, L = 200, 240, 40, 120, 10
def run(args):
    acts, seed = args
    cfg = vn_config(); rng = np.random.default_rng(seed)
    ex = Exchange(start_price=cfg.start_price, policy=cfg.policy)
    ch = lambda: np.random.default_rng(rng.integers(2**63))
    ag = []
    for cls, n, kw in [(NoiseTrader, cfg.n_noise, {}), (MarketMaker, cfg.n_mm, dict(imb_sens=cfg.mm_imb_sens, activity=cfg.mm_activity)),
                       (FundamentalTrader, cfg.n_fund, {}), (MomentumTrader, cfg.n_mom, dict(activity=cfg.mom_activity, thr=cfg.mom_thr)),
                       (ImbalanceTrader, cfg.n_imb, {}), (Institution, cfg.n_inst, {})]:
        for _ in range(n): ag.append(cls(len(ag), ch(), **kw))
    base = len(ag); N = len(acts); prng = [ch() for _ in acts]
    order = np.arange(base + N); close = WARM + DAY
    for t in range(close + UNW + 20):
        ex.fund += rng.normal(0, cfg.fund_sigma)
        if rng.random() < cfg.jump_prob: ex.fund += rng.normal(0, cfg.jump_sigma)
        rng.shuffle(order)
        for i in order:
            if i < base: ag[i].step(ex); continue
            k = i - base
            if close - PUSH <= t < close and acts[k] > 0:
                q = int(prng[k].poisson(acts[k]))
                if q: ex.market(i, 1, q)
            elif t >= close and ex.inv[i] > 0:
                q = int(np.ceil(ex.inv[i] / max(1, close + UNW - t)))
                ex.market(i, -1, q)
        ex.end_step()
    m = ex.mids
    disp = np.mean(m[close - L:close]) - m[close - PUSH - 1]
    return dict(seed=seed, acts=acts, disp=disp, trade=[ex.cash[base + k] + ex.inv[base + k] * m[-1] for k in range(N)],
                left=[ex.inv[base + k] for k in range(N)])
if __name__ == "__main__":
    A = [0, 1, 2, 4, 8]; N = 2; R = int(sys.argv[1]); S0 = int(sys.argv[3]) if len(sys.argv) > 3 else 1000
    t0 = time.time()
    prof = [p for p in itertools.combinations_with_replacement(A, N)]
    jobs = [(p, S0 + s) for s in range(R) for p in prof]
    with mp.Pool(4) as pool: res = pool.map(run, jobs, chunksize=4)
    el = time.time() - t0
    print("jobs", len(jobs), "sec", round(el, 1), "cpu-sec/job", round(4 * el / len(jobs), 2))
    pd.DataFrame([{"seed": r["seed"], "a0": r["acts"][0], "a1": r["acts"][1], "disp": r["disp"],
                   "trade0": r["trade"][0], "trade1": r["trade"][1]} for r in res]).to_csv(sys.argv[2], index=False)
