"""Ownership training/prediction frames: DK pool + pre-lock features + observed ownership per contest."""

from __future__ import annotations

import duckdb
import numpy as np
import polars as pl

from dfs.core.paths import WAREHOUSE
from dfs.ownership.model import FEATURES, POSITIONS, Contest, features, segment


def _history(c: duckdb.DuckDBPyConnection) -> pl.DataFrame:
    """Per player (and DST team) and week: FPPG over the last 8 games played and last game's DK points,
    strictly before that week (as-of; regular season)."""
    pg = c.sql(
        "SELECT player_id, season*100+week AS gw, dk_points FROM player_game "
        "WHERE season_type = 'REG' AND offense_snaps > 0 "
        "UNION ALL SELECT team AS player_id, season*100+week AS gw, dst_dk_points FROM team_game "
        "WHERE game_type = 'REG' AND dst_dk_points IS NOT NULL"
    ).pl()
    return pg.sort("player_id", "gw").with_columns(
        pl.col("dk_points").rolling_mean(8, min_samples=1).over("player_id").alias("fppg"),
        pl.col("dk_points").alias("last_pts"),
    )


def pool_frame(
    c: duckdb.DuckDBPyConnection, season: int, week: int, proj: pl.DataFrame | None = None
) -> pl.DataFrame:
    """The salaried DK main-slate pool with features. `proj` (player_id, proj, p_play) overrides the stored
    back-test projections (used live)."""
    gw = season * 100 + week
    sp = (
        c.sql(
            "SELECT slate_id, season, week, player_id, name, dk_pos, team, salary, actual_dk_points FROM slate_player "
            "WHERE season = ? AND week = ? AND salary IS NOT NULL AND player_id IS NOT NULL AND dk_pos IS NOT NULL",
            params=[season, week],
        )
        .pl()
        .unique("player_id")
    )
    if proj is None:
        # lock-time projections (game-day actives/inactives, DECISIONS #54) where available, else Friday's
        from dfs.models.consensus import lock_projection

        proj = lock_projection(c, season, week)
    imp = c.sql(
        "SELECT team, implied FROM team_game WHERE season = ? AND week = ?", params=[season, week]
    ).pl()
    h = (
        _history(c)
        .filter(pl.col("gw") < gw)
        .sort("gw")
        .group_by("player_id")
        .agg(pl.col("fppg").last(), pl.col("last_pts").last())
    )
    d = (
        sp.join(proj, on="player_id", how="left")
        .join(imp, on="team", how="left")
        .join(h, on="player_id", how="left")
        .filter(pl.col("dk_pos").is_in(POSITIONS))
    )
    return features(d)


def contests(c: duckdb.DuckDBPyConnection) -> pl.DataFrame:
    return (
        c.sql(
            "SELECT contest_id, season, week, entries, entry_fee, max_entries_per_user, observed_max_entries_per_user, "
            "contest_name FROM contest ORDER BY season, week, contest_id"
        )
        .pl()
        .with_columns(
            pl.struct("entry_fee", "max_entries_per_user", "observed_max_entries_per_user", "entries")
            .map_elements(
                lambda r: segment(
                    r["entry_fee"],
                    r["max_entries_per_user"] or r["observed_max_entries_per_user"],
                    r["entries"],
                ),
                return_dtype=pl.Utf8,
            )
            .alias("segment"),
            (pl.col("season") * 100 + pl.col("week")).alias("gw"),
        )
    )


def load_all() -> tuple[list[Contest], dict[str, pl.DataFrame], pl.DataFrame, pl.DataFrame]:
    """All contests as model inputs, the pool frame per slate, the contest table and FLEX shares per contest."""
    with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
        ct = contests(c)
        own = c.sql("SELECT contest_id, player_id, own_pct, own_flex_pct FROM player_ownership").pl()
        pools = {}
        out, skipped = [], []
        for (season, week), g in ct.group_by(["season", "week"], maintain_order=True):
            p = pool_frame(c, season, week)
            if p.height == 0:
                continue
            pools[f"{season}_w{week:02d}_main"] = p
            pos = p["dk_pos"].to_numpy()
            X = p.select(FEATURES).to_numpy().astype(float)
            groups = [np.where(pos == q)[0] for q in POSITIONS if (pos == q).any()]
            for r in g.iter_rows(named=True):
                o = (
                    p.select("player_id")
                    .join(own.filter(pl.col("contest_id") == r["contest_id"]), on="player_id", how="left")[
                        "own_pct"
                    ]
                    .fill_null(0.0)
                    .to_numpy()
                )
                if (
                    o.sum() < 0.97 * 900
                ):  # pool misses players the field could draft (2020 W7: SEA-ARI missing)
                    skipped.append((r["contest_id"], f"{season}_w{week:02d}", round(float(o.sum()), 1)))
                    continue
                out.append(
                    Contest(
                        r["contest_id"],
                        f"{season}_w{week:02d}_main",
                        r["segment"],
                        r["entries"],
                        X,
                        o,
                        groups,
                        list(pos),
                    )
                )
        sp_pos = c.sql("SELECT DISTINCT season, week, player_id, dk_pos FROM slate_player").pl()
    fl = (
        own.join(ct.select("contest_id", "season", "week", "segment"), on="contest_id")
        .join(sp_pos.unique(["season", "week", "player_id"]), on=["player_id", "season", "week"], how="left")
        .group_by("contest_id", "segment", "dk_pos")
        .agg((pl.col("own_flex_pct").sum() / 100).alias("flex_share"))
        .filter(pl.col("dk_pos").is_in(["RB", "WR", "TE"]))
    )
    if skipped:
        print(f"ownership: skipped {len(skipped)} contests whose pool covers <97% of 900%: {skipped}")
    return out, pools, ct, fl


def flex_by_segment(fl: pl.DataFrame, contest_ids: set[int]) -> dict[str, dict[str, float]]:
    d = fl.filter(pl.col("contest_id").is_in(list(contest_ids)))
    out = {}
    for (s,), g in d.group_by(["segment"]):
        m = g.group_by("dk_pos").agg(pl.col("flex_share").mean())
        v = dict(m.iter_rows())
        tot = sum(v.values()) or 1.0
        out[s] = {k: v.get(k, 0.0) / tot for k in ("RB", "WR", "TE")}
    return out
