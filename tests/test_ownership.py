"""Ownership model invariants: roster math, caps, segment rules, and that the fit recovers known parameters."""

from __future__ import annotations

import numpy as np
import pytest

from dfs.ownership.model import (
    FEATURES,
    POSITIONS,
    Contest,
    OwnershipModel,
    cap_and_renormalise,
    segment,
    totals,
)


def _pool(rng, n_per=(20, 40, 60, 25, 16)):
    pos = np.concatenate([[p] * k for p, k in zip(POSITIONS, n_per, strict=True)])
    X = rng.normal(size=(len(pos), len(FEATURES)))
    return pos, X


def test_predictions_respect_roster_math_and_caps():
    rng = np.random.default_rng(0)
    pos, X = _pool(rng)
    m = OwnershipModel(beta=rng.normal(size=len(FEATURES)) * 3)  # very concentrated -> caps bind
    for seg in ("SE", "MME"):
        own = m.predict(X, pos, seg)
        T = totals(m.flex[seg])
        assert own.sum() == pytest.approx(900.0)
        for p in POSITIONS:
            assert own[pos == p].sum() == pytest.approx(T[p])
        assert own[pos == "QB"].sum() == pytest.approx(100.0) and own[pos == "DST"].sum() == pytest.approx(
            100.0
        )
        assert own.max() <= 100.0 + 1e-9 and own.min() >= 0.0


def test_cap_and_renormalise():
    x = np.array([150.0, 30.0, 20.0])
    out = cap_and_renormalise(x, [np.arange(3)], [200.0])
    assert out[0] == pytest.approx(100.0) and out.sum() == pytest.approx(200.0)
    assert out[1] / out[2] == pytest.approx(1.5)  # excess shared in proportion


def test_segments():
    assert segment(50, 1) == "SE" and segment(100, 1) == "SE"  # $100 SE behaves like $50 SE (DECISIONS #53)
    assert segment(444, 75) == "HS" and segment(5300, 1) == "HS" and segment(555, 5) == "HS"
    assert segment(25, 150) == "MME" and segment(None, 150) == "MME"
    assert segment(None, 3) == "FEW"


def test_fit_recovers_parameters():
    rng = np.random.default_rng(1)
    true = OwnershipModel(beta=np.array([1.2, 0.6, 0.0, 0.3, 0.0, 0.0, 0.4, 0.0]))
    true.tau = {"SE": 1.0, "HS": 1.0, "MME": 0.7, "FEW": 1.0}
    cs = []
    for k in range(30):
        pos, X = _pool(rng)
        seg = "SE" if k % 2 else "MME"
        own = true.predict(X, pos, seg)
        groups = [np.where(pos == p)[0] for p in POSITIONS]
        cs.append(Contest(k, f"s{k}", seg, 5000, X, own, groups, list(pos)))
    m = OwnershipModel(l2=1e-4).fit(cs, {s: true.flex[s] for s in ("SE", "MME")})
    scale = m.tau["SE"] / true.tau["SE"]  # beta and tau are identified only up to a common scale
    assert np.allclose(m.beta * scale, true.beta, atol=0.05)
    assert m.tau["MME"] / m.tau["SE"] == pytest.approx(0.7, abs=0.03)
