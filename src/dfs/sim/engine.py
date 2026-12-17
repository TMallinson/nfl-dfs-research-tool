"""Joint slate simulation: calibrated Phase 3 marginals + empirical role copula (Schaake shuffle).

For each simulation and each game, draw one historical template game (copula.py). Each player takes the
PIT of the player who held his role (favourite/underdog side, e.g. WR2) in that game; players beyond the
modelled depth, or roles empty in the template, get an independent uniform. The PITs are then turned into
ranks across simulations and each player's n draws are his own forecast quantiles at levels (i+0.5)/n,
reordered by those ranks. Result:
  * every player's marginal is exactly his Phase 3 forecast (stratified, so sample means are exact);
  * the rank dependence between players is that of real games, including tail dependence.
Games are independent of each other (checked in the Phase 4 validation).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import polars as pl

from dfs.models import projections as P
from dfs.sim.copula import SIDE, Templates, assign_roles, favourite_side

SIM_VERSION = "sim-v1-2026-12-15"


@dataclass
class SimResult:
    points: np.ndarray  # (n_sims, n_players) float32 DK points
    players: pl.DataFrame  # one row per column of `points` (same order), with role/side/game
    meta: dict = field(default_factory=dict)

    def summary(self) -> pl.DataFrame:
        x = self.points
        qs = {"p10": 10, "p25": 25, "p50": 50, "p75": 75, "p85": 85, "p90": 90, "p95": 95, "p99": 99}
        q = np.percentile(x, list(qs.values()), axis=0)
        return self.players.select("player_id", "team", "opp", "pos").with_columns(
            pl.Series("sim_mean", x.mean(0)),
            pl.Series("sim_sd", x.std(0)),
            *[pl.Series(k, q[i]) for i, k in enumerate(qs)],
        )


def marginal_grid(players: pl.DataFrame, pools: P.NearestOutcomes, n: int) -> np.ndarray:
    """(n_players, n) quantiles of each player's forecast at levels (i+0.5)/n, ascending."""
    levels = (np.arange(n) + 0.5) / n
    qa = pools.quantiles(players["pos"].to_numpy(), players["mu_active"].to_numpy().astype(float), levels)
    p = players["p_play"].fill_null(1.0).to_numpy().astype(float)
    qa = np.where(np.isnan(qa), 0.0, qa)
    return P.mixture_quantiles(p, qa, levels)


def prepare(players: pl.DataFrame) -> pl.DataFrame:
    """Add game key, favourite side and role. Needs player_id, team, opp, pos, mean, team_spread."""
    if "is_home" not in players.columns:
        players = players.with_columns(pl.lit(False).alias("is_home"))
    return (
        assign_roles(players, key=("team",))
        .with_columns(
            pl.min_horizontal("team", "opp").alias("_t1"),
            favourite_side(pl.col("team_spread").fill_null(0.0), pl.col("is_home").fill_null(False)).alias(
                "side"
            ),
        )
        .with_columns(pl.concat_str("_t1", pl.max_horizontal("team", "opp"), separator="-").alias("game"))
        .drop("_t1")
    )


def _side_fix(players: pl.DataFrame) -> pl.DataFrame:
    """Both teams of a game must be on different sides (e.g. both spreads 0 and no home flag)."""
    g = players.group_by("game", "team").agg(pl.col("side").first()).sort("game", "team")
    bad = g.group_by("game").agg(pl.col("side").n_unique().alias("k")).filter(pl.col("k") < 2)["game"]
    if bad.len() == 0:
        return players
    first = (
        g.filter(pl.col("game").is_in(bad.implode()))
        .group_by("game")
        .agg(pl.col("team").first().alias("_fav"))
    )
    return (
        players.join(first, on="game", how="left", maintain_order="left")
        .with_columns(
            pl.when(pl.col("_fav").is_null())
            .then(pl.col("side"))
            .otherwise((pl.col("team") != pl.col("_fav")).cast(pl.Int32))
            .alias("side")
        )
        .drop("_fav")
    )


def simulate(
    players: pl.DataFrame,
    pools: P.NearestOutcomes,
    templates: Templates | None,
    n: int = 10_000,
    seed: int = 20261215,
    k_games: int | None = None,
) -> SimResult:
    """players: one row per player (incl. DST rows with pos 'DST', player_id = team) with
    player_id, team, opp, pos, mean, p_play, mu_active, team_spread[, is_home, total_line].
    templates=None gives the independence simulation (same marginals, no correlation) for comparison.
    k_games: if set, draw templates only from the k historical games nearest in (total, |spread|)."""
    rng = np.random.default_rng(seed)
    pl_ = _side_fix(prepare(players))
    grid = marginal_grid(pl_, pools, n).astype(np.float32)
    n_p = pl_.height
    u = rng.random((n, n_p))
    if templates is not None and len(templates):
        game = pl_["game"].to_numpy()
        col = (pl_["side"] * SIDE + pl_["role"]).fill_null(-1).to_numpy()  # -1: no modelled role
        tot = pl_["total_line"].to_numpy() if "total_line" in pl_.columns else np.full(n_p, np.nan)
        spr = np.abs(pl_["team_spread"].fill_null(0.0).to_numpy().astype(float))
        for g in np.unique(game):
            idx = np.where(game == g)[0]
            if k_games and k_games < len(templates) and not np.isnan(tot[idx[0]]):
                d = ((templates.total - tot[idx[0]]) / 4.0) ** 2 + (
                    (templates.abs_spread - spr[idx[0]]) / 3.0
                ) ** 2
                pool = np.argsort(d, kind="stable")[:k_games]
                pick = pool[rng.integers(0, len(pool), n)]
            else:
                pick = rng.integers(0, len(templates), n)
            tu = templates.u[pick]  # (n, 2*SIDE)
            for j in idx:
                if col[j] >= 0:
                    v = tu[:, col[j]]
                    ok = ~np.isnan(v)
                    u[ok, j] = v[ok]
    u += rng.random(u.shape) * 1e-9  # break ties from repeated templates at random
    ranks = np.argsort(np.argsort(u, axis=0, kind="stable"), axis=0, kind="stable")
    pts = np.take_along_axis(grid.T, ranks, axis=0)
    meta = {
        "sim_version": SIM_VERSION,
        "n": n,
        "seed": seed,
        "copula": templates is not None,
        "templates": len(templates) if templates is not None else 0,
        "k_games": k_games,
    }
    return SimResult(points=pts.astype(np.float32), players=pl_, meta=meta)
