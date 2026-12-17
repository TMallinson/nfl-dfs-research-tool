"""Scoring rules for distributional forecasts given on a quantile grid."""

from __future__ import annotations

import numpy as np

from dfs.models.projections import TAUS


def pinball(y: np.ndarray, q: np.ndarray, taus: np.ndarray = TAUS) -> np.ndarray:
    """(n, m) pinball losses."""
    d = y[:, None] - q
    return np.maximum(taus[None, :] * d, (taus[None, :] - 1) * d)


def crps(y: np.ndarray, q: np.ndarray, taus: np.ndarray = TAUS) -> np.ndarray:
    """CRPS ~= 2 * mean_tau pinball_tau (quantile decomposition; 99 levels)."""
    return 2.0 * pinball(y, q, taus).mean(axis=1)


def pit(y: np.ndarray, q: np.ndarray, rng: np.random.Generator, taus: np.ndarray = TAUS) -> np.ndarray:
    """Randomised PIT on a quantile grid. With k quantiles below y and e equal to y, F(y-) and F(y) bracket
    [k, k+e+1]/(m+1); draw uniformly inside (handles DK's point masses at 0)."""
    m1 = len(taus) + 1
    below = (q < y[:, None]).sum(axis=1)
    equal = (q == y[:, None]).sum(axis=1)
    return np.clip((below + rng.random(len(y)) * (equal + 1)) / m1, 0.0, 1.0)


def interval_hit(
    y: np.ndarray, q: np.ndarray, lo_tau: float, hi_tau: float, taus: np.ndarray = TAUS
) -> np.ndarray:
    i, j = int(np.argmin(abs(taus - lo_tau))), int(np.argmin(abs(taus - hi_tau)))
    return (y >= q[:, i]) & (y <= q[:, j])


def cluster_bootstrap(
    values: np.ndarray, clusters: np.ndarray, n: int = 2000, seed: int = 0
) -> tuple[float, float]:
    """95% CI of the mean of `values`, resampling whole clusters (slates/weeks)."""
    rng = np.random.default_rng(seed)
    u, inv = np.unique(clusters, return_inverse=True)
    sums = np.bincount(inv, weights=values, minlength=len(u))
    cnts = np.bincount(inv, minlength=len(u))
    draws = rng.integers(0, len(u), size=(n, len(u)))
    means = sums[draws].sum(axis=1) / cnts[draws].sum(axis=1)
    return float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))
