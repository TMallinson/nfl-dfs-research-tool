"""Contest EV engine invariants: tie splitting, dominance, scaling, portfolio accounting."""

from __future__ import annotations

import numpy as np
import pytest

from dfs.contest.ev import Payouts, evaluate, lineup_points, portfolio_payout


def _payouts(M=100, fee=10.0, rake=0.15):
    prize = np.zeros(M)
    paid = M // 5
    w = 1 / np.arange(1, paid + 1)
    prize[:paid] = M * fee * (1 - rake) * w / w.sum()
    return Payouts(M, fee, prize)


def _setup(S=500, P=40, seed=0):
    rng = np.random.default_rng(seed)
    pts = rng.gamma(2.0, 5.0, size=(S, P)).astype(np.float32)
    field = np.array([rng.choice(P, 9, replace=False) for _ in range(200)])
    return rng, pts, field


def test_full_duplicate_gets_average_payout():
    _, pts, field = _setup()
    pay = _payouts()
    same = np.repeat(field[:1], 200, axis=0)  # the whole field plays our lineup
    r = evaluate(pts, field[:1], [same], pay)
    assert r.ev[0] == pytest.approx(pay.prize.sum() / pay.size, rel=1e-9)
    assert r.roi[0] == pytest.approx(-0.15, abs=1e-9)
    assert r.dupes[0] == pytest.approx(pay.size - 1)


def test_dominant_lineup_wins_every_sim():
    _, pts, field = _setup()
    pts = np.concatenate([pts, np.full((pts.shape[0], 9), 100.0, np.float32)], axis=1)
    best = np.arange(pts.shape[1] - 9, pts.shape[1])[None, :]
    pay = _payouts()
    r = evaluate(pts, best, [field, field[::-1]], pay)
    assert r.ev[0] == pytest.approx(pay.prize[0])
    assert r.p_win[0] == 1.0 and r.p_cash[0] == 1.0


def test_ev_is_average_of_field_split_and_consistent_with_rank():
    rng, pts, field = _setup()
    pay = _payouts()
    cand = field[:5]
    r = evaluate(pts, cand, [field], pay)
    # brute force for sim 0 with exact field (M - 1 = 199 others when N = 200 -> scale 0.995)
    X = lineup_points(pts[:1], cand)[0]
    F = lineup_points(pts[:1], field)[0]
    for k in range(5):
        a = (X[k] < F).sum() * (pay.size - 1) / 200
        t = (X[k] == F).sum() * (pay.size - 1) / 200
        exp = (pay.C(np.array([a + t + 1]))[0] - pay.C(np.array([a]))[0]) / (t + 1)
        assert r.payout_sims[0, k] == pytest.approx(exp)
    assert (r.ev >= 0).all() and r.ev.mean() < pay.fee  # rake


def test_scaled_payouts_keep_shape_and_pool():
    pay = _payouts(M=100)
    big = pay.scaled(1000, fee=20.0)
    assert big.prize.sum() == pytest.approx(pay.prize.sum() * 1000 * 20 / (100 * 10))
    # the top decile of ranks takes the same share of the prize pool at both sizes
    assert big.prize[:100].sum() / big.prize.sum() == pytest.approx(pay.prize[:10].sum() / pay.prize.sum())
    assert (np.diff(big.prize) <= 1e-9).all()  # non-increasing


def test_portfolio_of_one_equals_single_and_entries_compete():
    _, pts, field = _setup()
    pay = _payouts()
    one = portfolio_payout(pts, field[:1], [field], pay)
    single = evaluate(pts, field[:1], [field], pay).payout_sims[:, 0]
    assert one.mean() == pytest.approx(single.mean(), rel=0.02)  # scale (M-1)/N in both
    two = portfolio_payout(pts, np.repeat(field[:1], 2, axis=0), [field], pay)
    assert two.mean() <= 2 * one.mean() + 1e-9  # identical entries split with each other


def test_integer_weights_equal_duplicated_field():
    rng, pts, field = _setup()
    pay = _payouts()
    w = rng.integers(1, 4, len(field)).astype(float)
    expanded = np.repeat(field, w.astype(int), axis=0)
    cand = field[:6]
    a = evaluate(pts, cand, [(field, w)], pay)
    b = evaluate(pts, cand, [expanded], pay)
    # the weighted field is rescaled to N = len(field) entries, so compare with the same M scaling
    assert np.allclose(a.payout_sims, b.payout_sims, atol=1e-9)
    assert np.allclose(a.dupes, b.dupes)


def test_reweight_hits_feasible_targets():
    import polars as pl

    from dfs.field.sim import Field

    rng = np.random.default_rng(3)
    P = 30
    lus = np.array([np.sort(rng.choice(P, 9, replace=False)) for _ in range(3000)])
    f = Field(
        lus,
        pl.DataFrame(
            {
                "player_id": [str(i) for i in range(P)],
                "name": "x",
                "dk_pos": "WR",
                "team": "A",
                "salary": 5000,
            }
        ),
    )
    base = f.ownership()["sim_own"].to_numpy()
    target = base * np.exp(0.4 * rng.standard_normal(P))
    target *= 900 / target.sum()
    g = f.reweight(target, iters=2000, tol=0.02)
    assert np.abs(g.ownership()["sim_own"].to_numpy() - target).max() < 0.5
    assert g.weights.mean() == pytest.approx(1.0)


def test_contest_sim_matches_functional_api():
    from dfs.contest.ev import ContestSim

    rng, pts, field = _setup()
    pay = _payouts()
    w = rng.random(len(field)) + 0.5
    fields = [(field, w), field[::-1]]
    cs = ContestSim(pts, fields, pay, tail=False)
    a, b = cs.evaluate(field[:8]), evaluate(pts, field[:8], fields, pay)
    assert np.allclose(a.payout_sims, b.payout_sims) and np.allclose(a.dupes, b.dupes)
    assert np.allclose(cs.portfolio(field[:3]), portfolio_payout(pts, field[:3], fields, pay))


def test_tail_extrapolation_restores_win_rate_when_field_is_a_sample():
    from dfs.contest.ev import ContestSim

    rng = np.random.default_rng(9)
    S, P = 3000, 200
    pts = rng.gamma(2.0, 5.0, size=(S, P)).astype(np.float32)
    N, M = 300, 3000  # the field sample stands for 10x as many entries
    field = np.array([rng.choice(P, 9, replace=False) for _ in range(N)])
    probe = np.array([rng.choice(P, 9, replace=False) for _ in range(400)])  # lineups like the field's
    prize = np.zeros(M)
    prize[0] = 1.0
    pay = Payouts(M, 1.0, prize)
    no_tail = ContestSim(pts, [field], pay, tail=False).evaluate(probe).p_win.mean()
    with_tail = ContestSim(pts, [field], pay).evaluate(probe).p_win.mean()
    assert no_tail > 5 / M  # beating a 300-lineup sample is ~1/N, not 1/M
    assert 0.3 / M < with_tail < 2.5 / M
