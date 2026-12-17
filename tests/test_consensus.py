"""Sleeper stat-line scoring and the consensus blend (DECISIONS #63)."""

from __future__ import annotations

import numpy as np
import polars as pl
import pytest

from dfs.ingest.sleeper import dk_points
from dfs.models.consensus import Consensus


def test_sleeper_stat_line_to_dk_points():
    qb = {"pass_yd": 250, "pass_td": 2, "pass_int": 1, "rush_yd": 20, "rush_td": 0.5, "fum_lost": 0.2}
    assert dk_points(qb, "QB") == pytest.approx(10 + 8 - 1 + 2 + 3 - 0.2)
    wr = {"rec": 5, "rec_yd": 70, "rec_td": 0.5, "rec_2pt": 0.1}
    assert dk_points(wr, "WR") == pytest.approx(5 + 7 + 3 + 0.2)
    dst = {"sack": 2.5, "int": 1, "fum_rec": 0.5, "def_td": 0.2, "safe": 0.05, "pts_allow": 17.2}
    assert dk_points(dst, "DEF") == pytest.approx(2.5 + 2 + 1 + 1.2 + 0.1 + 1.0)  # 14-20 allowed -> +1
    assert dk_points({}, "RB") == 0.0


def _synthetic(n=6000, seed=0):
    rng = np.random.default_rng(seed)
    truth = rng.gamma(3.0, 4.0, n)
    our = truth + rng.normal(0, 4, n)
    slp = truth + rng.normal(0, 4, n)
    y = truth + rng.normal(0, 6, n)
    slp_col = pl.Series("slp_dk", slp).set(pl.Series(rng.random(n) < 0.05), None)  # 5% missing
    return pl.DataFrame({"pos": ["WR"] * n, "our_mean": np.clip(our, 0, None), "y": y}).with_columns(slp_col)


def test_blend_beats_both_sources_and_weights_them_equally():
    tr, te = _synthetic(seed=1), _synthetic(seed=2)
    m = Consensus().fit(tr)
    b = m.coef["WR"]
    assert abs(b[1] - b[2]) < 0.1  # equally noisy sources -> equal weights
    pred = m.predict(te)
    y, our, slp = te["y"].to_numpy(), te["our_mean"].to_numpy(), te["slp_dk"].to_numpy()
    ok = ~np.isnan(slp)
    mse = lambda p: np.mean((y[ok] - p[ok]) ** 2)  # noqa: E731
    assert mse(pred) < mse(our) and mse(pred) < mse(slp)


def test_identity_when_unfitted_or_both_zero_and_inactives_keep_lock():
    d = pl.DataFrame(
        {
            "pos": ["RB", "RB", "TE"],
            "our_mean": [8.0, 0.0, 6.0],
            "slp_dk": [10.0, 0.1, None],
            "p_lock": [0.9, 0.0, 1.0],
            "mu_lock": [8.9, 0.0, 6.0],
        }
    )
    assert np.allclose(Consensus().predict(d), [8.0, 0.0, 6.0])
    m = Consensus()
    m.coef = {"RB": np.array([1.0, 0.5, 0.5, 0.0, 0.0]), "TE": np.array([0.0, 1.0, 0.0, -1.0, 0.1])}
    out = m.apply(d)
    assert out["mean_cons"].to_list() == pytest.approx([10.0, 0.0, 5.6])  # row 2: both ~0 -> untouched
    assert out["mu_cons"].to_list() == pytest.approx([10.0 / 0.9, 0.0, 5.6])  # p_lock 0 keeps mu_lock


def test_cached_picks_latest_live_snapshot_not_its_meta_sidecar(tmp_path, monkeypatch):
    import dfs.ingest.sleeper as slp

    monkeypatch.setattr(slp, "RAW", tmp_path)
    for folder, name in [
        ("2026-12-15", "projections_2026_w15.json"),
        ("2026-12-16", "projections_2026_w15_055516Z.json"),
        ("2026-12-16", "projections_2026_w15_055516Z.json.meta.json"),
        ("2026-12-16", "projections_2026_w15_051000Z.json"),
    ]:
        (tmp_path / folder).mkdir(exist_ok=True)
        (tmp_path / folder / name).write_text("[]")
    assert slp._cached(2026, 15).name == "projections_2026_w15_055516Z.json"
