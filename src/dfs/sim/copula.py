"""Empirical role copula: the joint dependence of DK points within an NFL game, learned from history.

Every historical player-week has an out-of-sample PIT u = F_t(y), the rank of the realised score inside the
calibrated Phase 3 forecast made before the game. Within one game, the vector of PITs of
(QB1, QB2, RB1-3, WR1-5, TE1-2, DST) of the favourite and of the underdog is one draw from the copula of
those roles. Roles are ranked by the pre-game projected mean, the same way for history and for a new slate.

A "template" is one historical game's 26-vector of PITs (NaN where a role was empty). The simulator gives
each new game a template per simulation, so dependence (QB-WR stacks, bring-backs, DST vs the opposing
offence, RB1 vs RB2 cannibalisation, shootouts, tail dependence) is copied from real games, not modelled.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import polars as pl

ROLES: dict[str, int] = {"QB": 2, "RB": 3, "WR": 5, "TE": 2, "DST": 1}
ROLE_NAMES: list[str] = [p if p == "DST" else f"{p}{i + 1}" for p, k in ROLES.items() for i in range(k)]
SIDE = len(ROLE_NAMES)  # columns per team; template width is 2 * SIDE (favourite first)
_OFFSET = {}
_o = 0
for _p, _k in ROLES.items():
    _OFFSET[_p] = _o
    _o += _k


def role_index(name: str, opp: bool = False) -> int:
    """Column of a role in a template: role_index('WR1'), role_index('QB1', opp=True)."""
    return ROLE_NAMES.index(name) + (SIDE if opp else 0)


def assign_roles(df: pl.DataFrame, key: tuple[str, ...] = ("season", "week", "team")) -> pl.DataFrame:
    """Add `role` (0..SIDE-1, null beyond the depth kept): rank by projected mean within team and position."""
    rk = (
        pl.struct(-pl.col("mean"), pl.col("player_id")).rank("ordinal").over([*key, "pos"]).cast(pl.Int32) - 1
    )
    depth = pl.col("pos").replace_strict(ROLES, default=0, return_dtype=pl.Int32)
    off = pl.col("pos").replace_strict(_OFFSET, default=0, return_dtype=pl.Int32)
    return df.with_columns(pl.when(rk < depth).then(off + rk).otherwise(None).alias("role"))


def favourite_side(team_spread: pl.Expr, is_home: pl.Expr) -> pl.Expr:
    """0 for the favourite (positive team spread; home team on a pick'em), 1 for the underdog."""
    return pl.when((team_spread > 0) | ((team_spread == 0) & is_home)).then(0).otherwise(1).cast(pl.Int32)


@dataclass
class Templates:
    u: np.ndarray  # (G, 2*SIDE) PITs, NaN where empty
    gw: np.ndarray  # season*100+week of each template game
    total: np.ndarray  # Vegas total
    abs_spread: np.ndarray

    def before(self, gw: int) -> Templates:
        m = self.gw < gw
        return Templates(self.u[m], self.gw[m], self.total[m], self.abs_spread[m])

    def __len__(self) -> int:
        return len(self.gw)


def build_templates(oos_m1: pl.DataFrame, team_game: pl.DataFrame) -> Templates:
    """oos_m1: projection_oos rows of model M1 (season, week, gw, player_id, team, pos, mean, pit).
    team_game: the mart (season, week, game_id, team, is_home, spread_line, total_line, plays)."""
    tg = team_game.filter(pl.col("plays").is_not_null()).select(
        "season",
        "week",
        "team",
        "game_id",
        "total_line",
        favourite_side(
            pl.when(pl.col("is_home")).then(pl.col("spread_line")).otherwise(-pl.col("spread_line")),
            pl.col("is_home"),
        ).alias("side"),
        pl.col("spread_line").abs().alias("abs_spread"),
    )
    d = assign_roles(oos_m1.filter(pl.col("pit").is_not_null())).filter(pl.col("role").is_not_null())
    d = d.join(tg, on=["season", "week", "team"], how="inner").with_columns(
        (pl.col("side") * SIDE + pl.col("role")).alias("col")
    )
    games = (
        d.group_by("game_id")
        .agg(
            pl.col("gw").first(),
            pl.col("total_line").first(),
            pl.col("abs_spread").first(),
            pl.col("side").n_unique().alias("sides"),
        )
        .filter(pl.col("sides") == 2)
        .sort("gw", "game_id")
        .with_row_index("g")
    )
    d = d.join(games.select("game_id", "g"), on="game_id", how="inner")
    u = np.full((games.height, 2 * SIDE), np.nan)
    u[d["g"].to_numpy(), d["col"].to_numpy()] = d["pit"].to_numpy()
    return Templates(
        u=u,
        gw=games["gw"].to_numpy(),
        total=games["total_line"].fill_null(44.0).to_numpy().astype(float),
        abs_spread=games["abs_spread"].fill_null(3.0).to_numpy().astype(float),
    )
