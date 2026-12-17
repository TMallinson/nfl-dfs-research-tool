"""Phase 3: leakage guards, scoring-rule maths, and distribution invariants."""

from __future__ import annotations

import math

import numpy as np
import polars as pl
import pytest

from dfs.backtest.metrics import cluster_bootstrap, crps, interval_hit, pit
from dfs.core.paths import WAREHOUSE
from dfs.models import projections as P

# ------------------------------------------------------------------------------------------ scoring rules


def _normal_q(mu: float, sd: float) -> np.ndarray:
    from statistics import NormalDist

    return np.array([NormalDist(mu, sd).inv_cdf(t) for t in P.TAUS])


def test_crps_matches_closed_form_for_normal():
    # CRPS(N(0,1), y=0) = 2*phi(0) - 1/sqrt(pi) = 0.23370
    q = _normal_q(0, 1)[None, :]
    assert crps(np.array([0.0]), q)[0] == pytest.approx(
        2 / math.sqrt(2 * math.pi) - 1 / math.sqrt(math.pi), rel=0.03
    )


def test_crps_of_point_forecast_is_absolute_error():
    q = np.full((1, len(P.TAUS)), 3.0)
    assert crps(np.array([7.0]), q)[0] == pytest.approx(4.0)


def test_pit_uniform_and_coverage_when_calibrated():
    rng = np.random.default_rng(1)
    y = rng.normal(size=20000)
    q = np.tile(_normal_q(0, 1), (len(y), 1))
    u = pit(y, q, rng)
    hist = np.histogram(u, bins=10, range=(0, 1))[0] / len(u)
    assert np.abs(hist - 0.1).max() < 0.01
    assert interval_hit(y, q, 0.1, 0.9).mean() == pytest.approx(0.8, abs=0.01)


def test_pit_handles_point_mass_at_zero():
    rng = np.random.default_rng(2)
    y = np.where(rng.random(20000) < 0.4, 0.0, rng.exponential(5, 20000))  # 40% zeros
    q = np.tile(np.quantile(y, P.TAUS), (len(y), 1))
    hist = np.histogram(pit(y, q, rng), bins=10, range=(0, 1))[0] / len(y)
    assert np.abs(hist - 0.1).max() < 0.02


def test_cluster_bootstrap_brackets_mean():
    rng = np.random.default_rng(3)
    v = rng.normal(1.0, 1.0, 5000)
    lo, hi = cluster_bootstrap(v, np.repeat(np.arange(100), 50))
    assert lo < 1.0 < hi and hi - lo < 0.2


# ------------------------------------------------------------------------------------------ distributions


def test_mixture_quantiles_edges_and_monotone():
    qa = np.tile(np.linspace(2, 30, len(P.TAUS)), (3, 1))
    out = P.mixture_quantiles(np.array([1.0, 0.0, 0.6]), qa)
    assert np.allclose(out[0], qa[0], atol=0.3)  # p=1 -> active distribution
    assert np.allclose(out[1], 0.0)  # p=0 -> all zeros
    assert (out[2][P.TAUS <= 0.4] == 0).all() and (out[2][P.TAUS > 0.41] > 0).all()
    assert (np.diff(out, axis=1) >= -1e-9).all()


def test_mixture_mean_close_to_p_times_mu():
    rng = np.random.default_rng(4)
    a = rng.gamma(2.0, 6.0, 200000)
    qa = np.quantile(a, P.TAUS)[None, :]
    m = P.mixture_quantiles(np.array([0.7]), qa)
    assert m.mean() == pytest.approx(0.7 * a.mean(), rel=0.03)


def test_nearest_outcomes_tracks_mu_and_is_monotone():
    rng = np.random.default_rng(5)
    mu = rng.uniform(0, 30, 20000)
    y = mu + rng.normal(0, 3, len(mu))
    no = P.NearestOutcomes(np.array(["WR"] * len(mu)), mu, y)
    q = no.quantiles(np.array(["WR", "WR"]), np.array([5.0, 25.0]))
    assert q[0, 49] == pytest.approx(5.0, abs=0.6) and q[1, 49] == pytest.approx(25.0, abs=0.6)
    assert (np.diff(q, axis=1) >= 0).all()


# ------------------------------------------------------------------------------------------ leakage (real data)


@pytest.fixture(scope="module")
def inputs():
    if not WAREHOUSE.exists():
        pytest.skip("no warehouse")
    from dfs.features.build import load_inputs

    try:
        return load_inputs([2022, 2023])
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"inputs unavailable: {e}")


OUTCOME_PG = [
    "targets",
    "receptions",
    "receiving_yards",
    "receiving_tds",
    "carries",
    "rushing_yards",
    "rushing_tds",
    "attempts",
    "passing_yards",
    "passing_tds",
    "passing_interceptions",
    "dk_points",
    "offense_snaps",
    "offense_pct",
    "rz_targets",
    "rz_carries",
    "i10_carries",
    "receiving_air_yards",
]
OUTCOME_TG = [
    "pass_att",
    "rush_att",
    "plays",
    "dropbacks",
    "points_for",
    "points_against",
    "dst_dk_points",
    "sacks",
    "ints",
    "fum_rec",
    "dst_tds",
    "epa_per_play",
    "neutral_pass_rate",
]


def _poison(inp, from_gw: int):
    """Scramble every OUTCOME of week >= from_gw (lines, rosters, injury reports untouched)."""
    from dataclasses import replace

    rng = np.random.default_rng(0)

    def scr(df, cols):
        fut = (df["season"] * 100 + df["week"]) >= from_gw
        return df.with_columns(
            [
                pl.when(pl.Series(fut))
                .then(pl.Series(rng.random(df.height) * 50))
                .otherwise(pl.col(c))
                .alias(c)
                for c in cols
                if c in df.columns
            ]
        )

    return replace(inp, pg=scr(inp.pg, OUTCOME_PG), tg=scr(inp.tg, OUTCOME_TG))


def test_week_t_features_ignore_week_t_and_later_outcomes(inputs):
    from dfs.features.build import build_player_week, build_team_week

    t = 202308
    a = build_player_week(inputs, build_team_week(inputs)).filter(pl.col("gw") == t)
    poisoned = _poison(inputs, t)
    b = build_player_week(poisoned, build_team_week(poisoned)).filter(pl.col("gw") == t)
    feats = [c for c in P.PLAYER_FEATURES if c in a.columns]
    assert a.height == b.height > 400
    a, b = a.sort("player_id").select(feats), b.sort("player_id").select(feats)
    _assert_same(a, b, feats)


def _assert_same(a: pl.DataFrame, b: pl.DataFrame, cols: list[str]) -> None:
    for c in cols:
        x, y = a[c].cast(pl.Float64).to_numpy(), b[c].cast(pl.Float64).to_numpy()
        assert np.array_equal(np.isnan(x), np.isnan(y)), c
        m = ~np.isnan(x)
        assert np.allclose(x[m], y[m], rtol=1e-9, atol=1e-12), (
            c
        )  # sums over teams: order-dependent rounding only


def test_team_week_features_ignore_week_t_outcomes(inputs):
    from dfs.features.build import build_team_week, dst_frame

    t = 202308
    ta, tb = build_team_week(inputs), build_team_week(_poison(inputs, t))
    cols = [
        "t_pa_pg",
        "t_ra_pg",
        "t_pts_pg",
        "t_epa_play",
        "d_dst_pg",
        "d_sacks_pg",
        "o_dst_allowed_pg",
        "implied",
    ]
    _assert_same(ta.filter(pl.col("gw") == t).sort("team"), tb.filter(pl.col("gw") == t).sort("team"), cols)
    dcols = [c for c in P.DST_FEATURES]
    _assert_same(
        dst_frame(ta).filter(pl.col("gw") == t).sort("team"),
        dst_frame(tb).filter(pl.col("gw") == t).sort("team"),
        dcols,
    )


def test_walk_forward_predictions_ignore_future_labels(inputs):
    from dfs.backtest.projections import walk_forward
    from dfs.features.build import build_player_week, build_team_week, dst_frame

    t = 202310
    tw = build_team_week(inputs)
    pw = build_player_week(inputs, tw)
    a = walk_forward(pw, tw, dst_frame(tw), start_gw=t, end_gw=t, log=lambda *_: None)
    pw2 = pw.with_columns(
        pl.when(pl.col("gw") >= t).then(99.0).otherwise(pl.col("y")).alias("y"),
        pl.when(pl.col("gw") >= t).then(1).otherwise(pl.col("played")).alias("played"),
    )
    b = walk_forward(pw2, tw, dst_frame(tw), start_gw=t, end_gw=t, log=lambda *_: None)
    ka, kb = (x.filter(pl.col("model") == "M1").sort("player_id")["mean"] for x in (a, b))
    assert ka.len() > 400 and np.allclose(ka.to_numpy(), kb.to_numpy())


def test_summary_coverage_uses_pit_with_point_mass():
    """With many exact zeros, interval coverage must come from the randomised PIT (inclusive bounds over-cover)."""
    from dfs.backtest.report import summarize

    rng = np.random.default_rng(3)
    n = 20_000
    zero = rng.random(n) < 0.4
    y = np.where(zero, 0.0, rng.gamma(2.0, 5.0, n))
    draws = np.where(rng.random((n, 400)) < 0.4, 0.0, rng.gamma(2.0, 5.0, (n, 400)))
    q = np.quantile(draws, P.TAUS, axis=1).T
    d = pl.DataFrame(
        {
            "pos": ["WR"] * n,
            "model": ["M1"] * n,
            "y": y,
            "mean": draws.mean(1),
            "crps": np.ones(n),
            "pit": pit(y, q, rng),
            "q10": q[:, 9],
            "q50": q[:, 49],
            "q90": q[:, 89],
            "hit80": ((y >= q[:, 9]) & (y <= q[:, 89])).astype(float),
            "hit50": np.ones(n),
        }
    )
    s = summarize(d, ["pos"]).row(0, named=True)
    assert (
        abs(s["cov80"] - 0.80) < 0.02 and abs(s["cov50"] - 0.50) < 0.02 and abs(s["below_p50"] - 0.5) < 0.02
    )


def test_role_calibrator_undoes_depth_compression_and_is_identity_when_calibrated():
    rng = np.random.default_rng(4)
    n = 6000
    role = np.repeat(["RB1", "RB3"], n // 2)
    true_p = np.where(role == "RB1", 0.98, 0.60)
    p_raw = np.where(role == "RB1", 0.93, 0.70) + rng.normal(0, 0.01, n)  # compressed toward the middle
    played = (rng.random(n) < true_p).astype(int)
    true_mu = np.where(role == "RB1", 15.0, 3.0)
    mu_raw = np.where(role == "RB1", 14.0, 3.6) * np.ones(n)
    y = np.where(played == 1, rng.gamma(4.0, true_mu / 4.0), 0.0)
    cal = P.RoleCalibrator(role, p_raw, mu_raw, played, y)
    p2, mu2 = cal.apply(role, p_raw, mu_raw)
    for r in ("RB1", "RB3"):
        m = role == r
        assert abs(p2[m].mean() - played[m].mean()) < 0.005
        assert abs(mu2[m].mean() - y[m & (played == 1)].mean()) < 0.05
    # unseen roles and already-calibrated inputs are left alone
    p3, mu3 = cal.apply(np.array(["WR9"]), np.array([0.5]), np.array([7.0]))
    assert p3[0] == pytest.approx(0.5) and mu3[0] == 7.0
    ok = P.RoleCalibrator(role, true_p, true_mu, played, y)
    p4, _ = ok.apply(role, true_p, true_mu)
    assert np.abs(p4 - true_p).max() < 0.02
