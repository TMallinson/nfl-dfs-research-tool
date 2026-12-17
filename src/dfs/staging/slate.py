"""Build a slate player list (teams, opponents, games, optional DK salaries) for a season/week.

Teams/opponents/games come from nflverse schedules + weekly rosters (free, CC-BY).
Salaries come only from user exports in data/user/salaries/ (DKSalaries.csv or saved draftables JSON).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import polars as pl

from dfs.core.names import name_key
from dfs.core.paths import RAW, USER
from dfs.ingest import nflverse
from dfs.ingest.dk_salaries import read_dk_salaries_csv, read_draftables_json

# DK lists long snappers as TE (seen 2026 W13), so LS is kept and treated as TE-eligible.
OFFENSE_POS = ("QB", "RB", "WR", "TE", "FB", "LS")


MAIN_START, MAIN_END = "13:00", "17:00"


def main_slate_expr(sched: pl.DataFrame) -> pl.Series:
    """Boolean per schedule row: is the game on DK's Classic main slate?

    Main = REG games kicking off 13:00-16:59 ET on the Saturday or Sunday of that week with MORE such games
    (ties -> Sunday). Usually Sunday; on Christmas-Sunday weeks (2016 W16, 2022 W16) DK's main slate was
    Saturday 24 Dec (DECISIONS #36). Excludes 9:30am international games, TNF/SNF/MNF.
    """
    cand = (
        (pl.col("game_type") == "REG")
        & pl.col("weekday").is_in(["Saturday", "Sunday"])
        & (pl.col("gametime") >= MAIN_START)
        & (pl.col("gametime") < MAIN_END)
    )
    s = sched.with_columns(cand.alias("_c"))
    best = (
        s.filter("_c")
        .group_by("season", "week", "weekday")
        .len()
        .sort(["len", pl.col("weekday") == "Sunday"], descending=True)
        .group_by("season", "week", maintain_order=True)
        .first()
        .select("season", "week", pl.col("weekday").alias("_main_day"))
    )
    out = s.join(best, on=["season", "week"], how="left").with_columns(
        (pl.col("_c") & (pl.col("weekday") == pl.col("_main_day"))).fill_null(False).alias("_m")
    )
    return out["_m"]


@dataclass
class Slate:
    season: int
    week: int
    games: pl.DataFrame  # game_id, game_key, away_team, home_team, gameday, gametime, spread_line, total_line
    players: pl.DataFrame  # player_id, name, key, pos, team, opp, game_key, is_home, salary(nullable), dk_id
    salary_source: str | None


def main_slate_games(season: int, week: int, snapshot_date: str | None = None) -> pl.DataFrame:
    """DK Classic 'main' slate games for one week (rule: main_slate_expr; verified vs 2022-24 DK files)."""
    s = nflverse.load("schedules", season, snapshot_date)
    s = s.filter(pl.col("week") == week)
    g = s.filter(main_slate_expr(s))
    return g.select(
        "game_id",
        pl.format("{}@{}", "away_team", "home_team").alias("game_key"),
        "away_team",
        "home_team",
        "gameday",
        "gametime",
        "spread_line",
        "total_line",
        "away_score",
        "home_score",
    ).sort("gametime", "game_id")


def _team_frame(games: pl.DataFrame) -> pl.DataFrame:
    away = games.select(
        pl.col("away_team").alias("team"),
        pl.col("home_team").alias("opp"),
        "game_key",
        pl.lit(False).alias("is_home"),
    )
    home = games.select(
        pl.col("home_team").alias("team"),
        pl.col("away_team").alias("opp"),
        "game_key",
        pl.lit(True).alias("is_home"),
    )
    return pl.concat([away, home])


def _salary_file(season: int, week: int) -> Path | None:
    d = USER / "salaries"
    for cand in (d / f"{season}_w{week}_main.csv", d / f"{season}_w{week}_main_draftables.json"):
        if cand.exists():
            return cand
    # historical full DK pools cached from tidyDK (2020, MIT; DATA_SOURCES.md), used to parse 2020 contests
    hits = sorted(
        RAW.glob(f"github/Dmunslow__tidyDK/*/data/salaries/DKSalaries_NFL{season}_Week_{week:02d}_ms.csv")
    )
    return hits[-1] if hits else None


def build_slate(season: int, week: int, snapshot_date: str | None = None) -> Slate:
    games = main_slate_games(season, week, snapshot_date)
    teams = _team_frame(games)
    ros = nflverse.load("rosters_weekly", season, snapshot_date)
    ros = ros.filter((pl.col("week") == week) & pl.col("position").is_in(OFFENSE_POS))
    players = (
        ros.select(
            pl.col("gsis_id").alias("player_id"),
            pl.col("full_name").alias("name"),
            pl.col("position").alias("pos"),
            "team",
            "status",
        )
        .unique(subset=["player_id"], keep="first")
        .join(teams, on="team", how="inner")
    )
    dst = teams.select(
        pl.col("team").alias("player_id"),
        pl.col("team").alias("name"),
        pl.lit("DST").alias("pos"),
        "team",
        pl.lit("ACT").alias("status"),
        "opp",
        "game_key",
        "is_home",
    )
    players = pl.concat([players, dst], how="vertical_relaxed").with_columns(
        pl.col("name").map_elements(name_key, return_dtype=pl.Utf8).alias("key")
    )

    sal_path = _salary_file(season, week)
    salary_source = None
    if sal_path is not None:
        sal = read_dk_salaries_csv(sal_path) if sal_path.suffix == ".csv" else read_draftables_json(sal_path)
        # map DK salary rows to gsis_id with the shared crosswalk (nicknames, DK positions, overrides; DECISIONS #37)
        from dfs.staging.idmap import drop_conflicts, map_week, week_candidates

        all_ros = nflverse.load("rosters_weekly", season, snapshot_date)
        try:  # pre-lock there is no stat row for this week yet: rosters alone are the candidates
            stats = nflverse.load("player_stats", season, snapshot_date)
        except FileNotFoundError:
            stats = None
        if stats is None or "player_id" not in stats.columns:
            stats = pl.DataFrame(
                schema={
                    "player_id": pl.Utf8,
                    "player_display_name": pl.Utf8,
                    "position": pl.Utf8,
                    "team": pl.Utf8,
                    "week": pl.Int32,
                }
            )
        cands = week_candidates(season, week, all_ros, stats)
        m = drop_conflicts(
            map_week(
                sal.select("name", "dk_pos", "team").with_columns(
                    pl.lit(season).alias("season"), pl.lit(week).alias("week"), pl.lit("user").alias("source")
                ),
                cands,
                "user",
            )
        )
        sal = pl.concat([sal, m.select("gsis_id")], how="horizontal").with_columns(
            pl.when(pl.col("dk_pos") == "DST")
            .then(pl.col("team"))
            .otherwise(pl.col("gsis_id"))
            .alias("player_id")
        )
        players = players.join(
            sal.filter(pl.col("player_id").is_not_null())
            .unique("player_id", keep="first")
            .select("player_id", "salary", "dk_id", "dk_pos", pl.col("name").alias("dk_name")),
            on="player_id",
            how="left",
        )
        salary_source = str(sal_path)
    else:
        players = players.with_columns(
            pl.lit(None, pl.Int64).alias("salary"),
            pl.lit(None, pl.Int64).alias("dk_id"),
            pl.lit(None, pl.Utf8).alias("dk_pos"),
            pl.lit(None, pl.Utf8).alias("dk_name"),
        )
    return Slate(season, week, games, players, salary_source)
