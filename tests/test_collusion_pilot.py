import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments" / "collusion_pilot"))

import bank  # noqa: E402
import evaluate  # noqa: E402
import learn  # noqa: E402

N = 5


def _with_core(core):
    """5x5 matrix: a 2x2 game on actions 0 and 1; actions 2 to 4 strictly worse for each holder (no weak equilibria)."""
    M = np.array([[-100.0 - 10.0 * (i + j) for j in range(N)] for i in range(N)])
    M[:2, :2] = core
    return M


def _pd_matrix():
    """Textbook prisoner's dilemma on actions 0 (defect, no push) and 1 (cooperate, push)."""
    return _with_core(np.array([[1.0, 5.0], [0.0, 3.0]]))


def _zero_sig():
    return np.zeros((N, N, 1), np.int64)


def _write_bank(path, seeds=(1, 2, 3)):
    rng = np.random.default_rng(0)
    acts = [0, 1, 2, 4, 8]
    rows = []
    for a0 in acts:
        for a1 in acts:
            if a0 <= a1:
                for s in seeds:
                    rows.append(dict(seed=s, a0=a0, a1=a1, disp=rng.normal(), trade0=rng.normal(), trade1=rng.normal()))
    import pandas as pd
    pd.DataFrame(rows).to_csv(path, index=False)
    return rows


# ---------------------------------------------------------------------------------------------------------------- bank
def test_bank_mirroring_and_zero_paired_signal(tmp_path):
    rows = _write_bank(tmp_path / "bank.csv")
    H = 700
    b = bank.load_bank(tmp_path / "bank.csv", H)
    # zero paired signal at (0, 0)
    assert np.all(b["sig_paired"][0, 0] == 0.0)
    assert np.all(b["pay_paired"][0, 0] == b["own"][0, 0])
    # displacement is shared by both holders
    assert np.array_equal(b["disp"][1, 3], b["disp"][3, 1])
    # profile (1, 4) stored as a0=1, a1=4: own i=1 (index 1), other j=3 (index of 4)
    r = {(x["a0"], x["a1"], x["seed"]): x for x in rows}
    for k, s in enumerate((1, 2, 3)):
        stored = r[(1, 4, s)]
        assert b["own"][1, 3, k] == stored["trade0"]
        assert b["own"][3, 1, k] == stored["trade1"]
        assert b["disp"][3, 1, k] == stored["disp"]
    # a0 == a1: own trade is the mean of trade0 and trade1
    for k, s in enumerate((1, 2, 3)):
        stored = r[(2, 2, s)]
        assert b["own"][2, 2, k] == pytest.approx(0.5 * (stored["trade0"] + stored["trade1"]))
    assert np.allclose(b["pay_raw"], H * b["disp"] + b["own"])
    assert np.allclose(b["pay_paired"], H * (b["disp"] - b["disp"][0, 0]) + b["own"])


def test_bank_rejects_misaligned_seeds(tmp_path):
    import pandas as pd
    _write_bank(tmp_path / "bank.csv")
    df = pd.read_csv(tmp_path / "bank.csv")
    df = df.drop(index=df.index[(df.a0 == 1) & (df.a1 == 1) & (df.seed == 2)])
    df.to_csv(tmp_path / "bad.csv", index=False)
    with pytest.raises(ValueError):
        bank.load_bank(tmp_path / "bad.csv", 700)


# ---------------------------------------------------------------------------------------------------------- benchmarks
def test_benchmarks_prisoners_dilemma():
    res = bank.benchmarks(_pd_matrix())
    assert res.equilibria == [(0, 0)]
    assert res.nash_profile == (0, 0)
    assert res.nash_total == pytest.approx(2.0)   # 1 + 1
    assert res.joint_total == pytest.approx(6.0)  # 3 + 3
    assert res.joint_profile == (1, 1)
    assert bank.collusion_index(6.0, res.nash_total, res.joint_total) == pytest.approx(1.0)
    assert bank.collusion_index(2.0, res.nash_total, res.joint_total) == pytest.approx(0.0)


def test_benchmarks_two_equilibria_best_by_total():
    M = _with_core(np.array([[4.0, 0.0], [0.0, 2.0]]))
    res = bank.benchmarks(M)
    assert set(res.equilibria) == {(0, 0), (1, 1)}
    assert res.nash_profile == (0, 0)
    assert res.nash_total == pytest.approx(8.0)
    assert res.joint_total == pytest.approx(8.0)
    assert np.isnan(bank.collusion_index(4.0, res.nash_total, res.joint_total))  # joint == Nash: undefined


def test_benchmarks_no_pure_equilibrium_is_nan():
    M = np.array([[(j - i) % 5 for j in range(N)] for i in range(N)], float)
    res = bank.benchmarks(M)
    assert res.equilibria == []
    assert np.isnan(res.nash_total)
    assert res.nash_profile is None


# ------------------------------------------------------------------------------------------------------------ learning
def _train(pay, mode, gamma, nag, nst, T, seed=1, alpha=0.1, frac=0.25):
    b_decay = -np.log(learn.EPS_END) / (frac * T)
    qinit = np.ascontiguousarray(pay.mean(axis=(1, 2))) / (1.0 - gamma)
    return learn._train(np.ascontiguousarray(pay, dtype=np.float64), _zero_sig(), mode, nag, nst, gamma, alpha,
                        b_decay, T, qinit, seed, learn.BUF_LEN)


def test_discount_zero_learner_reaches_one_shot_equilibrium_noise_free_pd():
    # Spec initialisation (mean payoff against a random opponent) with alpha 0.003 and exploration reaching 0.001 at 75%
    # of T. The dominated action is not always recovered: it locks in for some seeds in every cell (measured 0% to 50%
    # over the nine cells, 20 seeds each; this cell 1 of 10). The test asserts a majority, not every seed.
    pay = _pd_matrix()[:, :, None]
    n_pass = 0
    for seed in range(10):
        pol = _train(pay, learn.MODE_SIG, 0.0, 2, 15, T=2_000_000, seed=seed, alpha=0.003, frac=0.75)
        # states a*3 + bin with bin 0: own last action 0 (state 0) or 1 (state 3)
        n_pass += bool(np.all(pol[:, [0, 3]] == 0))
    assert n_pass >= 8


def test_competence_noise_free_pd_ends_at_action_zero():
    pay = _pd_matrix()[:, :, None]
    for gamma in (0.95, 0.0):
        pol = _train(pay, learn.MODE_COMP, gamma, 1, 15, T=2_000_000, alpha=0.003, frac=0.75)
        assert pol[0, 0] == 0 and pol[0, 3] == 0


def test_same_seed_same_policy():
    pay = _pd_matrix()[:, :, None]
    a = _train(pay, learn.MODE_POOL, 0.95, 10, 15, T=3000, seed=7)
    b = _train(pay, learn.MODE_POOL, 0.95, 10, 15, T=3000, seed=7)
    assert np.array_equal(a, b)
    s1 = learn.run_seed("paired", 700, "A", 4, 12)
    assert s1 == learn.run_seed("paired", 700, "A", 4, 12)
    assert s1 != learn.run_seed("paired", 700, "B", 4, 12)


# ----------------------------------------------------------------------------------------------------- hand-written policies
def _assess(pol, mode, M=None, n_draws=300):
    M = _pd_matrix() if M is None else M
    pay_eval = M[:, :, None]
    return evaluate.assess(np.asarray(pol), mode, 0.95, _zero_sig(), pay_eval, seed=11, n_draws=n_draws)


def test_always_cooperate_index_one_not_enforcing_positive_exploitability():
    pol = np.ones((2, 25), np.int64)
    res = _assess(pol, learn.MODE_OTHER)
    assert res["index"] == pytest.approx(1.0)
    assert not res["g2"]["enforced"]
    assert max(res["exploit"]) > 1.9  # defect against always-cooperate gains 2 a day: exact value is 2


def test_punishing_pair_is_enforcing_with_index_one():
    # Hand-written: agent 0 punishes for one day when the other defected last day (state own 1, other 0);
    # agent 1 always cooperates. A grim trigger cannot be written on last-action states and still recover to
    # cooperation from random starts, so this one-period punisher is the test case instead.
    pol0 = np.array([0 if (s // 5, s % 5) == (1, 0) else 1 for s in range(25)], np.int64)
    pol1 = np.ones(25, np.int64)
    res = _assess(np.stack([pol0, pol1]), learn.MODE_OTHER)
    assert res["index"] == pytest.approx(1.0)
    assert res["g2"]["enforced"]
    assert res["g2"]["enforced_dev"][1]          # the defection by agent 1 is punished
    assert res["g2"]["t"][1] < evaluate.ENFORCE_T
    assert res["g2"]["gain"][1] <= 0
