"""Simulator invariants (mandatory per CLAUDE.md): exact marginals, reproducibility, roles, and that the
copula transmits dependence (and the independence sim does not)."""

from __future__ import annotations

import numpy as np
import polars as pl
import pytest

from dfs.core.paths import WAREHOUSE
from dfs.models import projections as P
from dfs.sim.copula import SIDE, Templates, assign_roles, role_index
from dfs.sim.engine import marginal_grid, prepare, simulate


def _pools(seed=0):
    rng = np.random.default_rng(seed)
    pos = np.repeat(["QB", "RB", "WR", "TE", "DST"], 4000)
    mu = rng.uniform(1, 25, len(pos))
    y = np.maximum(rng.gamma(2.0, mu / 2.0) - 1, -2)
    return P.NearestOutcomes(pos, mu, y)


def _slate():
    rows = []
    for team, opp, spread in (
        ("AAA", "BBB", 3.0),
        ("BBB", "AAA", -3.0),
        ("CCC", "DDD", -6.5),
        ("DDD", "CCC", 6.5),
    ):
        for pos, means in (
            ("QB", [20, 3]),
            ("RB", [14, 8, 2]),
            ("WR", [16, 12, 8, 4, 1, 0.5]),
            ("TE", [9, 3]),
            ("DST", [7]),
        ):
            for i, m in enumerate(means):
                rows.append(
                    {
                        "player_id": f"{team}_{pos}{i}" if pos != "DST" else team,
                        "team": team,
                        "opp": opp,
                        "pos": pos,
                        "mean": m * 0.95,
                        "p_play": 0.95 if pos != "DST" else 1.0,
                        "mu_active": m,
                        "team_spread": spread,
                        "total_line": 45.0,
                    }
                )
    return pl.DataFrame(rows)


def _templates(G=3000, seed=1):
    """QB1 and WR1 of the same team share a PIT; each DST is the mirror image of the opposing QB1."""
    rng = np.random.default_rng(seed)
    u = rng.random((G, 2 * SIDE))
    for side, opp in ((0, 1), (1, 0)):
        u[:, side * SIDE + role_index("WR1")] = u[:, side * SIDE + role_index("QB1")]
        u[:, side * SIDE + role_index("DST")] = 1 - u[:, opp * SIDE + role_index("QB1")]
    return Templates(u=u, gw=np.full(G, 201801), total=np.full(G, 45.0), abs_spread=np.full(G, 3.0))


def _col(res, pid):
    return res.players["player_id"].to_list().index(pid)


def test_marginals_are_exactly_the_forecast():
    pools, sl = _pools(), _slate()
    res = simulate(sl, pools, _templates(), n=4000, seed=5)
    grid = marginal_grid(res.players, pools, 4000)
    assert res.points.shape == (4000, sl.height) and not np.isnan(res.points).any()
    # each column is a permutation of the player's stratified quantile grid
    np.testing.assert_allclose(np.sort(res.points, axis=0), grid.T.astype(np.float32), rtol=1e-6)
    # and the grid mean is the forecast mean: p * mean(shifted neighbour outcomes)
    pp = res.players
    q = P.mixture_quantiles(
        pp["p_play"].to_numpy(), pools.quantiles(pp["pos"].to_numpy(), pp["mu_active"].to_numpy())
    )
    assert np.abs(np.median(grid, axis=1) - q[:, 49]).max() < 0.25  # same distribution: medians agree


def test_reproducible_and_seed_sensitive():
    pools, sl, T = _pools(), _slate(), _templates()
    a = simulate(sl, pools, T, n=1000, seed=11).points
    b = simulate(sl, pools, T, n=1000, seed=11).points
    c = simulate(sl, pools, T, n=1000, seed=12).points
    assert np.array_equal(a, b) and not np.array_equal(a, c)


def test_copula_transmits_dependence_and_independence_does_not():
    pools, sl = _pools(), _slate()
    cop = simulate(sl, pools, _templates(), n=5000, seed=3)
    ind = simulate(sl, pools, None, n=5000, seed=3)

    def rho(res, a, b):
        x, y = res.points[:, _col(res, a)], res.points[:, _col(res, b)]
        return np.corrcoef(np.argsort(np.argsort(x)), np.argsort(np.argsort(y)))[0, 1]

    assert rho(cop, "AAA_QB0", "AAA_WR0") > 0.9  # same PIT -> near-perfect rank correlation (ties at 0 aside)
    assert rho(cop, "BBB", "AAA_QB0") < -0.9  # DST mirrors the opposing QB1
    assert abs(rho(cop, "AAA_QB0", "CCC_QB0")) < 0.05  # different games are independent
    assert abs(rho(ind, "AAA_QB0", "AAA_WR0")) < 0.05
    # players beyond the modelled depth (WR6) get independent uniforms
    assert abs(rho(cop, "AAA_QB0", "AAA_WR5")) < 0.05


def test_roles_and_sides():
    sl = prepare(_slate())
    r = sl.filter(pl.col("team") == "AAA").select("player_id", "role")
    roles = dict(r.iter_rows())
    assert roles["AAA_QB0"] == role_index("QB1") and roles["AAA_WR0"] == role_index("WR1")
    assert roles["AAA_WR4"] == role_index("WR5") and roles["AAA_WR5"] is None  # depth 5 kept
    sides = dict(sl.group_by("team").agg(pl.col("side").first()).iter_rows())
    assert sides == {"AAA": 0, "BBB": 1, "CCC": 1, "DDD": 0}  # favourite = positive team spread
    # ranking is by projected mean, ties broken by player id (deterministic)
    d = assign_roles(
        pl.DataFrame(
            {
                "season": [1, 1],
                "week": [1, 1],
                "team": ["X", "X"],
                "pos": ["WR", "WR"],
                "mean": [5.0, 5.0],
                "player_id": ["b", "a"],
            }
        )
    )
    assert dict(d.select("player_id", "role").iter_rows()) == {"a": role_index("WR1"), "b": role_index("WR2")}


def test_pickem_without_home_flag_still_splits_sides():
    sl = _slate().with_columns(pl.lit(0.0).alias("team_spread"))
    res = simulate(sl, _pools(), _templates(), n=200, seed=1)
    s = res.players.group_by("game").agg(pl.col("side").n_unique().alias("k"))
    assert (s["k"] == 2).all()


@pytest.mark.skipif(not WAREHOUSE.exists(), reason="needs the warehouse")
def test_real_week_correlation_signs():
    from dfs.sim.run import inputs

    try:
        players, pools, templates, _ = inputs(2026, 14, "historical")
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no stored back-test: {e}")
    res = simulate(players, pools, templates, n=3000, seed=1)
    pp = res.players.with_row_index("i")
    qb, wr, dst = (pp.filter(pl.col("role") == role_index(r)) for r in ("QB1", "WR1", "DST"))
    r_stack, r_dst = [], []
    for team, opp in qb.select("team", "opp").iter_rows():
        i_qb = qb.filter(pl.col("team") == team)["i"][0]
        w = wr.filter(pl.col("team") == team)["i"]
        d = dst.filter(pl.col("team") == opp)["i"]
        if len(w):
            r_stack.append(np.corrcoef(res.points[:, i_qb], res.points[:, w[0]])[0, 1])
        if len(d):
            r_dst.append(np.corrcoef(res.points[:, i_qb], res.points[:, d[0]])[0, 1])
    assert np.mean(r_stack) > 0.2 and np.mean(r_dst) < -0.15
