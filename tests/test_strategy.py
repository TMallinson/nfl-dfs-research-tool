"""Realized-payout scoring against real-field subsamples."""

from __future__ import annotations

import numpy as np
import pytest

from dfs.backtest.strategy import realized, realized_single
from dfs.contest.ev import Payouts


def _pay(M=200, fee=10.0):
    prize = np.zeros(M)
    prize[:40] = np.linspace(80, 12, 40)
    return Payouts(M, fee, prize * (M * fee * 0.85) / prize.sum())


def test_ties_dominance_and_single_equals_portfolio_of_one():
    pay = _pay()
    real = np.full(5000, 120.0)
    assert realized(np.array([120.0]), real, pay, R=5).mean() == pytest.approx(pay.prize.sum() / pay.size)
    assert realized(np.array([200.0]), real, pay, R=5).mean() == pytest.approx(pay.prize[0])
    rng = np.random.default_rng(1)
    real = rng.normal(130, 20, 20000)
    s = np.array([150.0, 110.0, 175.0])
    single = realized_single(s, real, pay, R=200, seed=3)
    for i in range(3):
        assert realized(s[i : i + 1], real, pay, R=200, seed=3).mean() == pytest.approx(single[i])


def test_random_real_entry_earns_the_average_payout():
    pay = _pay()
    rng = np.random.default_rng(2)
    real = np.round(rng.gamma(30, 4.3, 30000), 2)
    ours = rng.choice(real, 30000)
    got = realized_single(ours, real, pay, R=40, seed=4).mean()
    assert got == pytest.approx(pay.prize.sum() / pay.size, rel=0.05)
    two = realized(np.array([150.0, 150.0]), np.full(1000, 100.0), pay, R=3).mean()
    assert two == pytest.approx(pay.prize[:2].sum())  # our two tied entries split ranks 1-2
