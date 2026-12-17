"""Consensus layer: blend our lock-time projection with an independent public projection (DECISIONS #63).

Sleeper's (Rotowire) projections carry pre-game knowledge our box-score model lacks: chiefly who STARTS, which
for QBs is most of the gain, plus role and injury news. Its errors are only partly correlated with ours
(r = 0.48 QB, about 0.73 others), so a linear stack beats both. Per position:

    mean = a + b * our_mean + c * slp + d * miss + e * miss * our_mean      (least squares, earlier data only)

`miss` = Sleeper has no projection for the player. P(play) stays the lock layer's (game-day actives); points if
active = mean / P(play). Rows where both sources say about 0 are left alone (the intercept would otherwise give
every deep backup a few points).
"""

from __future__ import annotations

import numpy as np
import polars as pl

MODEL_VERSION = "cons-v1-2026-12-15"
POSITIONS = ("QB", "RB", "WR", "TE", "DST")
MIN_ROWS = 500
ACTIVE_EPS = 0.5


def _X(our: np.ndarray, slp: np.ndarray, miss: np.ndarray) -> np.ndarray:
    return np.column_stack([np.ones(len(our)), our, slp, miss, miss * our])


class Consensus:
    def __init__(self) -> None:
        self.coef: dict[str, np.ndarray] = {}
        self.n: dict[str, int] = {}

    @staticmethod
    def _cols(d: pl.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        miss = d["slp_dk"].is_null().to_numpy().astype(float)
        return (
            d["our_mean"].to_numpy().astype(float),
            d["slp_dk"].fill_null(0.0).to_numpy().astype(float),
            miss,
        )

    def fit(self, d: pl.DataFrame) -> Consensus:
        """d: pos, our_mean, slp_dk (null = missing), y. Rows with y null are ignored."""
        d = d.filter(pl.col("y").is_not_null())
        d = d.filter((pl.col("our_mean") >= ACTIVE_EPS) | (pl.col("slp_dk").fill_null(0.0) >= ACTIVE_EPS))
        for p in POSITIONS:
            g = d.filter(pl.col("pos") == p)
            if g.height < MIN_ROWS or g["slp_dk"].is_not_null().sum() < MIN_ROWS:
                continue
            our, slp, miss = self._cols(g)
            self.coef[p] = np.linalg.lstsq(_X(our, slp, miss), g["y"].to_numpy().astype(float), rcond=None)[0]
            self.n[p] = g.height
        return self

    def predict(self, d: pl.DataFrame) -> np.ndarray:
        """Blended mean; identity (our_mean) where no coefficients exist or both sources say ~0."""
        our, slp, miss = self._cols(d)
        out = our.copy()
        pos = d["pos"].to_numpy()
        live = (our >= ACTIVE_EPS) | (slp >= ACTIVE_EPS)
        for p, b in self.coef.items():
            m = (pos == p) & live
            if m.any():
                out[m] = _X(our[m], slp[m], miss[m]) @ b
        return np.clip(out, 0.0, None)

    def apply(self, d: pl.DataFrame) -> pl.DataFrame:
        """Adds mean_cons and mu_cons (points if active) given p_lock / mu_lock (our lock-time two parts)."""
        mean = self.predict(d)
        p = d["p_lock"].to_numpy().astype(float)
        mu_lock = d["mu_lock"].to_numpy().astype(float)
        mu = np.where(p > 0.05, mean / np.maximum(p, 0.05), mu_lock)
        return d.with_columns(pl.Series("mean_cons", mean), pl.Series("mu_cons", np.clip(mu, 0.0, 60.0)))


def lock_projection(c, season: int, week: int) -> pl.DataFrame:
    """Best pre-lock mean per player for a historical week: consensus (#63) > lock news (#54) > Friday M1.
    Returns player_id, proj, p_play."""
    tabs = {r[0] for r in c.execute("SHOW TABLES").fetchall()}
    cons = "projection_consensus" in tabs
    return c.sql(
        "SELECT o.player_id, "
        + (
            "coalesce(k.mean_cons, l.mean_lock, o.mean) AS proj, coalesce(k.p_lock, l.p_lock, o.p_play) AS p_play "
            if cons
            else "coalesce(l.mean_lock, o.mean) AS proj, coalesce(l.p_lock, o.p_play) AS p_play "
        )
        + "FROM projection_oos o LEFT JOIN projection_lock l USING (season, week, player_id) "
        + ("LEFT JOIN projection_consensus k USING (season, week, player_id) " if cons else "")
        + "WHERE o.model = 'M1' AND o.season = ? AND o.week = ? "
        "AND o.run_id = (SELECT max(run_id) FROM projection_oos)",
        params=[season, week],
    ).pl()
