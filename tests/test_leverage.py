from __future__ import annotations

import numpy as np
import polars as pl

import dfs.backtest.leverage as lev


def test_slopes_recover_coefficients_under_slate_fixed_effects():
    rng = np.random.default_rng(0)
    parts = []
    for s in range(6):
        a, b = rng.normal(size=400), rng.normal(size=400)
        parts.append((a, b, 10.0 * s + 0.7 * a - 2.0 * b + rng.normal(0, 0.05, 400)))
    assert np.allclose(lev.slopes(parts), [0.7, -2.0], atol=0.02)


def test_analyze_finds_unit_slopes_when_reality_follows_the_model(monkeypatch):
    rng = np.random.default_rng(1)
    frames, pseudo = [], {}
    for w in range(1, 7):
        K = 300
        mean = rng.normal(120, 6, K)
        sd = rng.normal(25, 2, K)
        own = rng.normal(15, 2, K)
        fee = 20.0
        cols = {"season": 2020, "week": w, "cand": np.arange(K), "fade": rng.choice(lev.FADES, K)}
        cols |= {"mean": mean, "sd": sd, "p90": mean + 1.28 * sd, "p99": mean + 2.3 * sd, "own_pred": own}
        pz = {}
        for sc in lev.SE_SCEN:
            ev0 = fee * (1 + 0.1 * (mean - 120) / 6)
            ev = ev0 - fee * 0.15 * (own - 15) / 2  # the field part: low ownership adds EV
            truth = rng.normal(0, fee, (400, K)) + ev
            cols |= {f"ev000_{sc.name}": ev0, f"ev075_{sc.name}": (ev0 + ev) / 2, f"ev150_{sc.name}": ev}
            cols |= {f"fee_{sc.name}": fee, f"real_{sc.name}": truth[:200].mean(0), f"dupes_{sc.name}": 0.0}
            pz[sc.name] = truth[200:]
        frames.append(pl.DataFrame(cols))
        pseudo[(2020, w)] = pz
    monkeypatch.setattr(lev, "load_pseudo", lambda s, w: pseudo[(s, w)])
    out = lev.analyze(pl.concat(frames), n_boot=100, n_pseudo=50)
    sl = out["slopes"].filter(pl.col("spec") == "points part / field part of EV")
    assert np.allclose(sl["real"].to_numpy(), 1.0, atol=0.1)
    assert np.allclose(sl["model"].to_numpy(), 1.0, atol=0.1)
    own = out["slopes"].filter(
        (pl.col("spec") == "points part / lineup log-own (resid)") & (pl.col("term") == "own")
    )
    assert (own["real"] < 0).all()  # more lineup ownership, less payout (by construction)
    top = out["top"].filter(pl.col("rank_by") == "ev")
    assert (top["minus_mean"] > 0).all()


def test_ev_strength_interpolates_on_the_grid_and_clips():
    g = pl.DataFrame({f"evs{int(x):02d}_s": [100.0 - 2 * x] for x in lev.STRENGTH})
    assert np.isclose(lev.ev_strength(g, "s", 3.0)[0], 94.0)
    assert np.isclose(lev.ev_strength(g, "s", 99.0)[0], 100.0 - 2 * lev.STRENGTH[-1])
    assert np.allclose(lev.loo_mean(np.array([1.0, 2.0, 6.0])), [4.0, 3.5, 1.5])


def test_analyze_strength_recovers_the_true_field_strength(monkeypatch):
    rng = np.random.default_rng(2)
    true_delta, fee, K = 6.0, 20.0, 300
    frames, pseudo = [], {}

    def evs(zm, own, dl):  # stronger field -> less EV, more so for chalky lineups
        return fee * (1 + 0.1 * zm) * np.exp(-0.06 * dl) - fee * 0.01 * dl * (own - 15)

    for w in range(1, 9):
        mean, sd, own = rng.normal(120, 6, K), rng.normal(25, 2, K), rng.normal(15, 2, K)
        zm = (mean - 120) / 6
        cols = {"season": 2020, "week": w, "cand": np.arange(K), "fade": rng.choice(lev.FADES, K)}
        cols |= {"mean": mean, "sd": sd, "p90": mean + 1.28 * sd, "p99": mean + 2.3 * sd}
        cols |= {k: true_delta + rng.normal(0, 0.3) for k in lev.GAPS}
        pz = {}
        for sc in lev.SE_SCEN:
            s = sc.name
            cols |= {f"evs{int(x):02d}_{s}": evs(zm, own, x) for x in lev.STRENGTH}
            cols |= {f"ev150_{s}": evs(zm, own, 0.0) + 2.0, f"fee_{s}": fee}
            cols[f"real_{s}"] = evs(zm, own, true_delta) + rng.normal(0, fee, (200, K)).mean(0)
            pz[f"{s}_str"] = evs(zm, own, lev.PSEUDO_STRENGTH) + rng.normal(0, fee, (200, K))
        frames.append(pl.DataFrame(cols))
        pseudo[(2020, w)] = pz
    monkeypatch.setattr(lev, "load_pseudo", lambda s, w: pseudo[(s, w)])
    out = lev.analyze_strength(pl.concat(frames), n_boot=100, n_pseudo=30)
    imp = out["implied"].filter(pl.col("slates") == "all")
    assert np.allclose(imp["implied_strength"].to_numpy(), true_delta, atol=1.0)
    lv = out["level"].filter(pl.col("slates") == "all")
    loo = lv.filter(pl.col("rule") == "LOO gap_mean")
    assert np.allclose(loo["pred_roi"].to_numpy(), loo["real_roi"].to_numpy(), atol=0.05)
    s0 = lv.filter(pl.col("rule") == "strength 0")
    assert (s0["pred_roi"] > s0["real_roi"] + 0.1).all()  # ignoring field strength overstates EV
    sl = out["slopes"].filter(pl.col("rule") == "LOO gap_mean")
    assert np.allclose(sl["real"].to_numpy(), 1.0, atol=0.15)
    assert np.allclose(sl["model"].to_numpy(), 1.0, atol=0.15)
    assert out["deltas"].height == 8


def test_breakeven_strength_interpolates_the_decreasing_curve():
    from dfs.backtest.strength import implied

    grid = np.array([0.0, 2.0, 4.0, 6.0])
    pred = np.array([0.40, 0.20, 0.00, -0.20])
    assert np.isclose(implied(grid, pred, -0.10), 5.0)
    assert np.isclose(implied(grid, pred, 0.30), 1.0)
    assert implied(grid, pred, -0.90) == 6.0 and implied(grid, pred, 0.90) == 0.0  # clipped to the grid
