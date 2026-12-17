"""Warehouse marts built from the cached raw layer (nflverse + user files + salary history).

Every table carries `available_at` (UTC): the earliest time the row's information existed. Features in later
phases may only use rows with available_at < slate lock (CLAUDE.md golden rule 1). Conventions (DECISIONS #34):
  game.lines_available_at   = kickoff (nflverse lines are ~closing; using them pre-lock is a flagged proxy)
  game.weather_available_at = kickoff (observed game-day weather, not a forecast)
  player_game / team_game   = kickoff + 4h (box score exists after the game)
  injury_report             = date_modified of the report
  slate_player              = salary_available_at: unknown for archives (null); DK releases ~5 days pre-lock
"""

from __future__ import annotations

import polars as pl

from dfs.core.names import name_key
from dfs.core.scoring import dst_points, offense_points
from dfs.ingest import nflverse
from dfs.staging.slate import OFFENSE_POS, main_slate_expr

GAME_END_LAG = pl.duration(hours=4)


def _kickoff_utc() -> pl.Expr:
    return (
        pl.concat_str([pl.col("gameday"), pl.col("gametime")], separator=" ")
        .str.to_datetime("%Y-%m-%d %H:%M", strict=False)
        .dt.replace_time_zone("America/New_York", ambiguous="earliest")
        .dt.convert_time_zone("UTC")
    )


def build_game(seasons: list[int]) -> pl.DataFrame:
    s = pl.concat([nflverse.load("schedules", y) for y in seasons], how="diagonal_relaxed")
    return s.select(
        "game_id",
        "season",
        "game_type",
        "week",
        "gameday",
        "weekday",
        "gametime",
        _kickoff_utc().alias("kickoff_utc"),
        "away_team",
        "home_team",
        "away_score",
        "home_score",
        "result",
        "total",
        "overtime",
        "location",
        "spread_line",
        "total_line",
        "away_moneyline",
        "home_moneyline",
        "away_spread_odds",
        "home_spread_odds",
        "over_odds",
        "under_odds",
        ((pl.col("total_line") + pl.col("spread_line")) / 2).alias("home_implied"),
        ((pl.col("total_line") - pl.col("spread_line")) / 2).alias("away_implied"),
        "div_game",
        "roof",
        "surface",
        "temp",
        "wind",
        "away_rest",
        "home_rest",
        "stadium_id",
        "stadium",
        "away_qb_id",
        "home_qb_id",
        pl.lit(main_slate_expr(s)).alias("is_main_slate"),
        pl.lit("nflverse_schedule_closing_unverified").alias("lines_kind"),
        _kickoff_utc().alias("lines_available_at"),
        pl.lit("observed").alias("weather_kind"),
        _kickoff_utc().alias("weather_available_at"),
    )


def _team_long(game: pl.DataFrame) -> pl.DataFrame:
    """game -> one row per (game, team) with opp, home flag, implied totals."""
    cols = [
        "game_id",
        "season",
        "week",
        "game_type",
        "kickoff_utc",
        "is_main_slate",
        "spread_line",
        "total_line",
    ]
    home = game.select(
        *cols,
        pl.col("home_team").alias("team"),
        pl.col("away_team").alias("opp"),
        pl.lit(True).alias("is_home"),
        pl.col("home_implied").alias("implied"),
        pl.col("home_score").alias("points_for"),
        pl.col("away_score").alias("points_against"),
    )
    away = game.select(
        *cols,
        pl.col("away_team").alias("team"),
        pl.col("home_team").alias("opp"),
        pl.lit(False).alias("is_home"),
        pl.col("away_implied").alias("implied"),
        pl.col("away_score").alias("points_for"),
        pl.col("home_score").alias("points_against"),
    )
    return pl.concat([home, away])


PBP_COLS = [
    "game_id",
    "season",
    "week",
    "season_type",
    "posteam",
    "defteam",
    "play_type",
    "pass_attempt",
    "rush_attempt",
    "qb_dropback",
    "wp",
    "qtr",
    "yardline_100",
    "epa",
    "success",
    "receiver_player_id",
    "rusher_player_id",
    "passer_player_id",
    "half_seconds_remaining",
    "game_seconds_remaining",
    "touchdown",
    "td_team",
    "sack",
    "interception",
    "safety",
    "punt_blocked",
    "field_goal_result",
    "extra_point_result",
    "defensive_two_point_conv",
    "defensive_extra_point_conv",
    "fumbled_1_team",
    "fumble_recovery_1_team",
    "fumble_recovery_2_team",
    "home_team",
    "away_team",
]


def _pbp(season: int) -> pl.DataFrame:
    p = nflverse.load("pbp", season)
    return p.select([c for c in PBP_COLS if c in p.columns])


def build_team_game(seasons: list[int], game: pl.DataFrame) -> pl.DataFrame:
    parts = []
    for y in seasons:
        p = _pbp(y)
        off = p.filter(pl.col("play_type").is_in(["pass", "run"]) & pl.col("posteam").is_not_null())
        neutral = (pl.col("wp").is_between(0.2, 0.8)) & (pl.col("qtr") <= 3)
        agg = off.group_by("game_id", pl.col("posteam").alias("team")).agg(
            pl.len().alias("plays"),
            pl.col("qb_dropback").sum().alias("dropbacks"),
            pl.col("pass_attempt").sum().alias("pass_att"),
            pl.col("rush_attempt").sum().alias("rush_att"),
            pl.col("qb_dropback").filter(neutral).mean().alias("neutral_pass_rate"),
            neutral.sum().alias("neutral_plays"),
            (pl.col("yardline_100") <= 20).sum().alias("rz_plays"),
            pl.col("epa").mean().alias("epa_per_play"),
            pl.col("success").mean().alias("success_rate"),
        )
        dst = dst_points(nflverse.load("pbp", y), nflverse.load("schedules", y)).select(
            "game_id",
            "team",
            pl.col("dk_points").alias("dst_dk_points"),
            pl.col("points_allowed").alias("dst_points_allowed"),
            "sacks",
            "ints",
            "fum_rec",
            "dst_tds",
            "safeties",
            "blocks",
        )
        parts.append(agg.join(dst, on=["game_id", "team"], how="full", coalesce=True))
    tg = pl.concat(parts, how="diagonal_relaxed")
    return (
        _team_long(game)
        .join(tg, on=["game_id", "team"], how="left")
        .with_columns((pl.col("kickoff_utc") + GAME_END_LAG).alias("available_at"))
    )


PS_KEEP = [
    "season",
    "week",
    "season_type",
    "game_id",
    "player_id",
    "player_display_name",
    "position",
    "team",
    "opponent_team",
    "completions",
    "attempts",
    "passing_yards",
    "passing_tds",
    "passing_interceptions",
    "sacks_suffered",
    "passing_air_yards",
    "carries",
    "rushing_yards",
    "rushing_tds",
    "receptions",
    "targets",
    "receiving_yards",
    "receiving_tds",
    "receiving_air_yards",
    "receiving_yards_after_catch",
    "target_share",
    "air_yards_share",
    "wopr",
    "special_teams_tds",
    "fumbles_lost_total",
    "passing_2pt_conversions",
    "rushing_2pt_conversions",
    "receiving_2pt_conversions",
    "dk_points",
]


def build_player_game(seasons: list[int], game: pl.DataFrame) -> pl.DataFrame:
    ids = (
        nflverse.load("ff_playerids")
        .select(pl.col("pfr_id"), pl.col("gsis_id"))
        .drop_nulls()
        .unique("pfr_id")
    )
    parts = []
    for y in seasons:
        ps = offense_points(nflverse.load("player_stats", y))
        ps = ps.filter(pl.col("position").is_in(OFFENSE_POS)).select([c for c in PS_KEEP if c in ps.columns])
        sn = nflverse.load("snap_counts", y).join(
            ids, left_on="pfr_player_id", right_on="pfr_id", how="inner"
        )
        sn = sn.select(
            "game_id", pl.col("gsis_id").alias("player_id"), "offense_snaps", "offense_pct", "st_snaps"
        )
        sn = sn.unique(["game_id", "player_id"])
        p = _pbp(y)
        rz = pl.col("yardline_100") <= 20
        tgt = (
            p.filter((pl.col("pass_attempt") == 1) & pl.col("receiver_player_id").is_not_null())
            .group_by("game_id", pl.col("receiver_player_id").alias("player_id"))
            .agg(rz.sum().alias("rz_targets"), (pl.col("yardline_100") <= 10).sum().alias("i10_targets"))
        )
        car = (
            p.filter((pl.col("rush_attempt") == 1) & pl.col("rusher_player_id").is_not_null())
            .group_by("game_id", pl.col("rusher_player_id").alias("player_id"))
            .agg(
                rz.sum().alias("rz_carries"),
                (pl.col("yardline_100") <= 10).sum().alias("i10_carries"),
                (pl.col("yardline_100") <= 5).sum().alias("i5_carries"),
            )
        )
        pas = (
            p.filter((pl.col("pass_attempt") == 1) & pl.col("passer_player_id").is_not_null())
            .group_by("game_id", pl.col("passer_player_id").alias("player_id"))
            .agg(rz.sum().alias("rz_pass_att"))
        )
        x = ps
        for t in (sn, tgt, car, pas):
            x = x.join(t, on=["game_id", "player_id"], how="left")
        parts.append(x)
    pg = pl.concat(parts, how="diagonal_relaxed")
    return pg.join(
        game.select("game_id", "kickoff_utc", "is_main_slate"), on="game_id", how="left"
    ).with_columns((pl.col("kickoff_utc") + GAME_END_LAG).alias("available_at"))


def build_injury_report(seasons: list[int]) -> pl.DataFrame:
    inj = pl.concat([nflverse.load("injuries", y) for y in seasons], how="diagonal_relaxed")
    return inj.select(
        "season",
        "game_type",
        "week",
        "team",
        "gsis_id",
        "position",
        "full_name",
        "report_status",
        "report_primary_injury",
        "practice_status",
        "practice_primary_injury",
        pl.col("date_modified").cast(pl.Datetime("us", "UTC"), strict=False).alias("available_at"),
    )


def build_slate_player(
    sal: pl.DataFrame, game: pl.DataFrame, pg: pl.DataFrame, tg: pl.DataFrame
) -> pl.DataFrame:
    """sal: mapped salary rows (season, week, name, dk_pos, team, salary, dk_id, source, pool_complete, gsis_id,
    method). Adds slate_id, game_id, opp, actual DK points (0 for resolved players with no stat row)."""
    tl = _team_long(game.filter("is_main_slate")).select(
        "season", "week", "team", "opp", "game_id", "kickoff_utc"
    )
    x = sal.with_columns(pl.col("season").cast(pl.Int32), pl.col("week").cast(pl.Int32)).drop(
        "opp", strict=False
    )
    x = x.join(
        tl.with_columns(pl.col("season").cast(pl.Int32), pl.col("week").cast(pl.Int32)),
        on=["season", "week", "team"],
        how="left",
    )
    x = x.with_columns(
        pl.when(pl.col("dk_pos") == "DST")
        .then(pl.col("team"))
        .otherwise(pl.col("gsis_id"))
        .alias("player_id"),
        pl.format("{}_w{}_main", "season", pl.col("week").cast(pl.Utf8).str.zfill(2)).alias("slate_id"),
    )
    off = pg.select("game_id", "player_id", pl.col("dk_points").alias("_pts"))
    dst = tg.select("game_id", pl.col("team").alias("player_id"), pl.col("dst_dk_points").alias("_pts"))
    pts = pl.concat([off, dst]).unique(["game_id", "player_id"])
    x = x.join(pts, on=["game_id", "player_id"], how="left")
    played = pl.col("game_id").is_not_null() & pl.col("player_id").is_not_null()
    return x.with_columns(
        pl.when(pl.col("_pts").is_not_null())
        .then("_pts")
        .when(played)
        .then(0.0)
        .otherwise(None)
        .alias("actual_dk_points"),
        pl.lit(None, pl.Datetime("us", "UTC")).alias("salary_available_at"),
    ).drop("_pts")


def build_slate(sp: pl.DataFrame, game: pl.DataFrame) -> pl.DataFrame:
    g = (
        game.filter("is_main_slate")
        .group_by("season", "week")
        .agg(pl.len().alias("n_games"), pl.col("kickoff_utc").min().alias("lock_utc"))
    )
    s = sp.group_by("slate_id", "season", "week").agg(
        pl.len().alias("n_players"),
        pl.col("source").unique().sort().str.join("+").alias("salary_sources"),
        pl.col("pool_complete").all().alias("pool_complete"),
        pl.col("player_id").is_null().mean().alias("unmapped_share"),
    )
    return s.join(
        g.with_columns(pl.col("season").cast(pl.Int32), pl.col("week").cast(pl.Int32)),
        on=["season", "week"],
        how="left",
    ).sort("season", "week")


def map_user_salaries(season: int, week: int, path) -> pl.DataFrame:
    """User DKSalaries export for one week -> same shape as dk_salary_hist + mapping."""
    from dfs.ingest.dk_salaries import read_dk_salaries_csv, read_draftables_json
    from dfs.staging.idmap import drop_conflicts, map_week, week_candidates

    sal = read_dk_salaries_csv(path) if str(path).endswith(".csv") else read_draftables_json(path)
    rows = sal.select(
        pl.lit(season).alias("season"),
        pl.lit(week).alias("week"),
        "name",
        "dk_pos",
        "team",
        "salary",
        "dk_id",
        pl.lit(None, pl.Float64).alias("dk_points"),
        pl.lit("user").alias("source"),
        pl.lit("dk_csv_main").alias("source_kind"),
        pl.lit(str(path)).alias("source_file"),
        pl.lit(True).alias("pool_complete"),
    )
    cands = week_candidates(
        season, week, nflverse.load("rosters_weekly", season), nflverse.load("player_stats", season)
    )
    return drop_conflicts(map_week(rows, cands, "user"))


def build_player_ownership(con) -> pl.DataFrame | None:
    tabs = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
    if not {"contest_ownership", "contest"} <= tabs:
        return None
    return con.sql("""
        SELECT o.contest_id, c.season, c.week,
               printf('%d_w%02d_main', c.season, c.week) AS slate_id,
               o.player_id, any_value(o.name) AS name,
               100 * sum(o.cnt) / any_value(c.entries) AS own_pct,
               100 * sum(CASE WHEN o.slot = 'FLEX' THEN o.cnt ELSE 0 END) / any_value(c.entries) AS own_flex_pct,
               max(o.fpts) AS fpts, any_value(c.field_type) AS field_type, any_value(c.stakes_tier) AS stakes_tier,
               any_value(c.entries) AS entries, any_value(c.contest_size) AS contest_size,
               any_value(c.entry_fee) AS entry_fee
        FROM contest_ownership o JOIN contest c USING (contest_id)
        WHERE o.player_id IS NOT NULL AND o.cnt > 0
        GROUP BY o.contest_id, c.season, c.week, o.player_id
    """).pl()


def name_keys(df: pl.DataFrame, col: str = "name") -> pl.DataFrame:
    return df.with_columns(pl.col(col).map_elements(name_key, return_dtype=pl.Utf8).alias("key"))
