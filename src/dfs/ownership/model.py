"""Ownership model: low-parameter softmax within position, per contest segment (DECISIONS #53).

    own_i = T_pos(seg) * softmax_{j in pos}(tau_seg * beta . x_j)

* x: pre-lock features only (our projection, value, salary, Vegas implied team total, FPPG, last game,
  P(play)), standardised with fixed constants so coefficients are comparable across slates.
* beta is shared by every position and segment (8 numbers); tau_seg (one per segment) sets how concentrated
  the field is. Segments (from the Phase 5 noise-floor analysis): SE (any buy-in), HS ($300+ multi-entry or
  small field), MME (20+ max), FEW (2020 3-max "nickel", unknown buy-in).
* T_pos: roster math. QB = DST = 100; RB/WR/TE = base slots (200/300/100) + the segment's FLEX share of 100.
  Totals therefore sum to 900 and QB to exactly 100. A player's ownership is capped at 100%, with the excess
  redistributed inside his position.
Fit: maximise the multinomial log-likelihood of each contest's observed position shares (fractional counts),
each contest weighted by entries / (entries + 1000), with a small L2 penalty.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import polars as pl
from scipy.optimize import minimize

MODEL_VERSION = "own-v1-2026-12-15"
POSITIONS = ("QB", "RB", "WR", "TE", "DST")
BASE_SLOTS = {"QB": 100.0, "RB": 200.0, "WR": 300.0, "TE": 100.0, "DST": 100.0}
SEGMENTS = ("SE", "HS", "MME", "FEW")
FEATURES = ("log_proj", "value", "log_salary", "implied", "fppg", "last_pts", "p_play", "proj_rank")
# fixed standardisation (centre, scale) so coefficients mean the same on every slate
_STD = {
    "log_proj": (2.0, 0.8),
    "value": (2.0, 0.8),
    "log_salary": (8.6, 0.35),
    "implied": (23.0, 4.0),
    "fppg": (10.0, 6.0),
    "last_pts": (10.0, 8.0),
    "p_play": (0.9, 0.2),
    "proj_rank": (0.0, 1.0),
}
DEFAULT_FLEX = {"RB": 0.30, "WR": 0.55, "TE": 0.15}


def segment(entry_fee: float | None, max_entries: int | None, entries: int | None = None) -> str:
    m = max_entries or 1
    if entry_fee is not None and entry_fee >= 300:
        return "HS"
    if m >= 20:
        return "MME"
    if m == 1:
        return "SE"
    return "FEW"


def features(df: pl.DataFrame) -> pl.DataFrame:
    """df: one row per pool player with dk_pos, salary, proj (mean DK pts), p_play, implied, fppg, last_pts."""
    d = df.with_columns(
        pl.col("proj").fill_null(0.0).clip(0.0, None).alias("proj"),
        pl.col("p_play").fill_null(1.0),
        pl.col("implied").fill_null(22.0),
        pl.col("fppg").fill_null(0.0),
        pl.col("last_pts").fill_null(0.0),
    ).with_columns(
        (pl.col("proj") + 0.5).log().alias("log_proj"),
        (pl.col("proj") / (pl.col("salary") / 1000)).alias("value"),
        pl.col("salary").cast(pl.Float64).log().alias("log_salary"),
        # 1 for the top projection at the position on the slate, then 1/rank: the crowd piles onto the best few
        (1.0 / pl.col("proj").rank("ordinal", descending=True).over("dk_pos")).alias("proj_rank"),
    )
    return d.with_columns([((pl.col(f) - c) / s).alias(f) for f, (c, s) in _STD.items()])


def totals(flex: dict[str, float]) -> dict[str, float]:
    t = dict(BASE_SLOTS)
    for p, share in flex.items():
        t[p] += 100.0 * share
    return t


def _shares(eta: np.ndarray, groups: list[np.ndarray]) -> np.ndarray:
    out = np.empty_like(eta)
    for g in groups:
        z = eta[g] - eta[g].max()
        e = np.exp(z)
        out[g] = e / e.sum()
    return out


def cap_and_renormalise(own: np.ndarray, groups: list[np.ndarray], total: list[float]) -> np.ndarray:
    """Cap each player at 100% and push the excess to the others in his position, preserving the total."""
    own = own.copy()
    for g, t in zip(groups, total, strict=True):
        x = own[g]
        for _ in range(20):
            over = x > 100.0
            if not over.any():
                break
            excess = (x[over] - 100.0).sum()
            x[over] = 100.0
            free = ~over & (x < 100.0)
            if not free.any():
                break
            x[free] += excess * x[free] / x[free].sum()
        own[g] = x * (t / x.sum()) if x.sum() > 0 else x
    return own


@dataclass
class Contest:
    """One contest on one slate: pool features (n, k), observed ownership (n,), position groups."""

    contest_id: int
    slate_id: str
    segment: str
    entries: int
    X: np.ndarray
    own: np.ndarray
    groups: list[np.ndarray]
    pos: list[str]


@dataclass
class OwnershipModel:
    beta: np.ndarray = field(default_factory=lambda: np.zeros(len(FEATURES)))
    tau: dict[str, float] = field(default_factory=lambda: dict.fromkeys(SEGMENTS, 1.0))
    flex: dict[str, dict[str, float]] = field(
        default_factory=lambda: {s: dict(DEFAULT_FLEX) for s in SEGMENTS}
    )
    l2: float = 0.05
    n_contests: int = 0

    def fit(
        self, contests: list[Contest], flex_obs: dict[str, dict[str, float]] | None = None
    ) -> OwnershipModel:
        segs = sorted({c.segment for c in contests})
        k = len(FEATURES)

        def unpack(th):
            beta = th[:k]
            tau = {s: float(np.exp(th[k + i])) for i, s in enumerate(segs)}
            return beta, tau

        def nll(th):
            beta, tau = unpack(th)
            tot, grad = 0.0, np.zeros_like(th)
            for c in contests:
                w = c.entries / (c.entries + 1000.0)
                t = tau[c.segment]
                base = c.X @ beta
                eta = t * base
                for g in c.groups:
                    y = c.own[g]
                    s_y = y.sum()
                    if s_y <= 0:
                        continue
                    yy = y / s_y
                    z = eta[g] - eta[g].max()
                    p = np.exp(z) / np.exp(z).sum()
                    tot -= w * float(yy @ np.log(p + 1e-12))
                    r = (yy - p) * w  # d(-ll)/d eta = -(yy - p)
                    grad[:k] -= t * (r @ c.X[g])
                    grad[k + segs.index(c.segment)] -= float(r @ base[g]) * t
            tot += self.l2 * float(th[:k] @ th[:k])
            grad[:k] += 2 * self.l2 * th[:k]
            return tot, grad

        th0 = np.concatenate([self.beta, np.zeros(len(segs))])
        res = minimize(nll, th0, jac=True, method="L-BFGS-B")
        self.beta, tau = unpack(res.x)
        self.tau = {s: tau.get(s, float(np.mean(list(tau.values())))) for s in SEGMENTS}
        if flex_obs:
            self.flex = {s: flex_obs.get(s, flex_obs.get("SE", dict(DEFAULT_FLEX))) for s in SEGMENTS}
        self.n_contests = len(contests)
        return self

    def predict(self, X: np.ndarray, pos: np.ndarray, seg: str) -> np.ndarray:
        groups = [np.where(pos == p)[0] for p in POSITIONS if (pos == p).any()]
        T = totals(self.flex[seg])
        sh = _shares(self.tau[seg] * (X @ self.beta), groups)
        own = np.zeros(len(pos))
        for g in groups:
            own[g] = sh[g] * T[pos[g[0]]]
        return cap_and_renormalise(own, groups, [T[pos[g[0]]] for g in groups])
