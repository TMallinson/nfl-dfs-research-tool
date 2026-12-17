"""One slate's DK pool with everything Phase 6 needs: salary, position, team/opp/game, kickoff, our projection,
the ownership prior (by segment), and actual DK points when known. Leakage-safe for historical slates:
projections come from projection_oos/projection_lock (walk-forward) and ownership from ownership_oos."""

from __future__ import annotations

import duckdb
import polars as pl

from dfs.core.paths import WAREHOUSE

SEGS = ("SE", "HS", "MME")


def slate_pool(season: int, week: int, source: str = "auto") -> tuple[pl.DataFrame, dict]:
    with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
        sp = (
            c.sql(
                "SELECT slate_id, player_id, name, dk_pos, team, opp, game_id, kickoff_utc, salary, dk_id, "
                "actual_dk_points FROM slate_player WHERE season = ? AND week = ? AND salary IS NOT NULL "
                "AND player_id IS NOT NULL AND dk_pos IS NOT NULL",
                params=[season, week],
            )
            .pl()
            .unique("player_id", keep="first")
        )
        if sp.height == 0:
            raise SystemExit(f"no salaried DK pool for {season} W{week}")
        live_proj = c.sql(
            "SELECT max(run_id) FROM player_projection WHERE season = ? AND week = ?", params=[season, week]
        ).fetchall()[0][0]
        if source == "auto":
            source = "live" if live_proj else "historical"
        meta = {"source": source}
        if source == "live":
            proj = c.sql(
                "SELECT player_id, mean AS proj, p_play FROM player_projection WHERE run_id = ?",
                params=[live_proj],
            ).pl()
            meta["projection_run_id"] = live_proj
            own_run = c.sql(
                "SELECT max(run_id) FROM ownership_projection WHERE season = ? AND week = ?",
                params=[season, week],
            ).fetchall()[0][0]
            own = (
                c.sql(
                    "SELECT player_id, own_se, own_hs, own_mme FROM ownership_projection WHERE run_id = ?",
                    params=[own_run],
                ).pl()
                if own_run
                else None
            )
            meta["ownership_run_id"] = own_run
        else:
            from dfs.models.consensus import lock_projection

            proj = lock_projection(c, season, week)
            meta["projection_run_id"] = "projection_oos+lock+consensus"
            has_oos = c.sql(
                "SELECT count(*) FROM information_schema.tables WHERE table_name = 'ownership_oos'"
            ).fetchall()[0][0]
            own = None
            if has_oos:
                o = c.sql(
                    "SELECT seg_used, player_id, avg(pred) AS pred FROM ownership_oos WHERE model = 'M' "
                    "AND slate_id = ? GROUP BY ALL",
                    params=[f"{season}_w{week:02d}_main"],
                ).pl()
                if o.height:
                    own = o.pivot(on="seg_used", index="player_id", values="pred")
                    own = own.rename({s: f"own_{s.lower()}" for s in own.columns if s != "player_id"})
            meta["ownership_run_id"] = "ownership_oos" if own is not None else None
    df = sp.join(proj, on="player_id", how="left").with_columns(pl.col("proj").fill_null(0.0))
    if own is not None:
        df = df.join(own, on="player_id", how="left")
    for s in SEGS:
        col = f"own_{s.lower()}"
        if col not in df.columns:
            df = df.with_columns(pl.lit(None, dtype=pl.Float64).alias(col))
    # a segment the walk-forward model had not seen yet was predicted with SE parameters (ownership_oos.seg_used)
    for s in ("HS", "MME"):
        col = f"own_{s.lower()}"
        if df[col].null_count() == df.height:
            df = df.with_columns(pl.col("own_se").alias(col))
    # a fixed row order: everything downstream indexes players by pool row (fields, candidates, the field cache key),
    # and DuckDB/polars joins do not guarantee order, so without this the same seed gave different runs
    return df.sort("player_id"), meta
