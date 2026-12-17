"""DraftKings NFL Classic scoring, computed from nflverse player/team stats.

Rules live in DK_CLASSIC (versioned). Changing them requires the user's approval (CLAUDE.md rule 6).
Verified empirically against RotoGuru DK points (2014-2021) and DK contest FPTS (2026 W13):
see docs/RESEARCH.md section C and tests/test_scoring.py.
"""

from __future__ import annotations

import polars as pl

DK_CLASSIC = {
    "version": "dk-nfl-classic-2026-12",
    "pass_td": 4.0,
    "pass_yd": 0.04,
    "pass_300_bonus": 3.0,
    "int_thrown": -1.0,
    "rush_yd": 0.1,
    "rush_100_bonus": 3.0,
    "rec_yd": 0.1,
    "rec_100_bonus": 3.0,
    "reception": 1.0,
    "rush_td": 6.0,
    "rec_td": 6.0,
    "return_td": 6.0,
    "fumble_lost": -1.0,
    "two_pt": 2.0,
    "off_fumble_rec_td": 6.0,
    "dst_sack": 1.0,
    "dst_int": 2.0,
    "dst_fumble_rec": 2.0,
    "dst_td": 6.0,
    "dst_safety": 2.0,
    "dst_blocked_kick": 2.0,
    "dst_2pt_return": 2.0,
    # (upper bound inclusive, points)
    "dst_pa_tiers": ((0, 10.0), (6, 7.0), (13, 4.0), (20, 1.0), (27, 0.0), (34, -1.0), (10**9, -4.0)),
}


def _c(name: str) -> pl.Expr:
    return pl.col(name).fill_null(0)


def offense_points(ps: pl.DataFrame, rules: dict = DK_CLASSIC) -> pl.DataFrame:
    """Add dk_points to an nflverse player_stats frame (one row per player-game)."""
    r = rules
    fumbles_lost = _c("fumbles_lost_total")  # DK counts every lost fumble, incl. on kick/punt returns
    two_pt = _c("passing_2pt_conversions") + _c("rushing_2pt_conversions") + _c("receiving_2pt_conversions")
    pts = (
        r["pass_td"] * _c("passing_tds")
        + r["pass_yd"] * _c("passing_yards")
        + r["pass_300_bonus"] * (_c("passing_yards") >= 300).cast(pl.Float64)
        + r["int_thrown"] * _c("passing_interceptions")
        + r["rush_yd"] * _c("rushing_yards")
        + r["rush_100_bonus"] * (_c("rushing_yards") >= 100).cast(pl.Float64)
        + r["rec_yd"] * _c("receiving_yards")
        + r["rec_100_bonus"] * (_c("receiving_yards") >= 100).cast(pl.Float64)
        + r["reception"] * _c("receptions")
        + r["rush_td"] * _c("rushing_tds")
        + r["rec_td"] * _c("receiving_tds")
        + r["return_td"] * _c("special_teams_tds")
        + r["off_fumble_rec_td"] * _c("fumble_recovery_tds")
        + r["fumble_lost"] * fumbles_lost
        + r["two_pt"] * two_pt
    )
    return ps.with_columns(pts.round(2).alias("dk_points"))


def pa_points(points_allowed: pl.Expr, rules: dict = DK_CLASSIC) -> pl.Expr:
    expr = None
    for hi, pts in reversed(rules["dst_pa_tiers"]):
        expr = (
            pl.lit(pts) if expr is None else pl.when(points_allowed <= hi).then(pl.lit(pts)).otherwise(expr)
        )
    return expr


ST_PLAYS = ("punt", "kickoff", "field_goal", "extra_point")


def dst_events(pbp: pl.DataFrame) -> pl.DataFrame:
    """Per (game_id, team) DST counting stats from nflverse play-by-play.

    * dst_tds: TDs scored by the team when NOT on offense (INT/fumble returns, punt/kick/blocked-kick returns,
      ST fumble recoveries).
    * tds_off_offense / saf_off_offense: TDs and safeties the OPPONENT scored while this team's offense was on
      the field (non-special-teams plays where this team is posteam). DK excludes these from points allowed.
    """
    f = lambda c: pl.col(c).fill_null(0)  # noqa: E731
    p = pbp.filter(pl.col("season_type") == "REG") if "season_type" in pbp.columns else pbp
    p = p.with_columns(
        (
            (f("touchdown") == 1)
            & pl.col("td_team").is_not_null()
            & ((pl.col("td_team") != pl.col("posteam")) | pl.col("play_type").is_in(ST_PLAYS))
        ).alias("nonoff_td")
    )
    blocked = lambda c: (pl.col(c) == "blocked").fill_null(False).cast(pl.Int32)  # noqa: E731
    defn = (
        p.filter(pl.col("defteam").is_not_null())
        .group_by("game_id", pl.col("defteam").alias("team"))
        .agg(
            f("sack").sum().alias("sacks"),
            f("interception").sum().alias("ints"),
            f("safety").sum().alias("safeties"),
            (f("punt_blocked") + blocked("field_goal_result") + blocked("extra_point_result"))
            .sum()
            .alias("blocks"),
            (f("defensive_two_point_conv") + f("defensive_extra_point_conv")).sum().alias("def_2pt"),
        )
    )
    rec = (
        pl.concat(
            [
                p.filter(
                    pl.col(f"fumble_recovery_{i}_team").is_not_null()
                    & (pl.col(f"fumble_recovery_{i}_team") != pl.col("fumbled_1_team"))
                ).select("game_id", pl.col(f"fumble_recovery_{i}_team").alias("team"))
                for i in (1, 2)
            ]
        )
        .group_by("game_id", "team")
        .len("fum_rec")
    )
    tds = p.filter("nonoff_td").group_by("game_id", pl.col("td_team").alias("team")).len("dst_tds")
    offp = p.filter(~pl.col("play_type").is_in(ST_PLAYS) & pl.col("posteam").is_not_null())
    off_tds = (
        offp.filter("nonoff_td").group_by("game_id", pl.col("posteam").alias("team")).len("tds_off_offense")
    )
    off_saf = (
        offp.filter(f("safety") == 1)
        .group_by("game_id", pl.col("posteam").alias("team"))
        .len("saf_off_offense")
    )
    g = p.select("game_id", "season", "week", "home_team", "away_team").unique()
    teams = pl.concat(
        [
            g.select(
                "game_id",
                "season",
                "week",
                pl.col("home_team").alias("team"),
                pl.col("away_team").alias("opp"),
            ),
            g.select(
                "game_id",
                "season",
                "week",
                pl.col("away_team").alias("team"),
                pl.col("home_team").alias("opp"),
            ),
        ]
    )
    out = teams
    for t in (defn, rec, tds, off_tds, off_saf):
        out = out.join(t, on=["game_id", "team"], how="left")
    cnt = [
        "sacks",
        "ints",
        "safeties",
        "blocks",
        "def_2pt",
        "fum_rec",
        "dst_tds",
        "tds_off_offense",
        "saf_off_offense",
    ]
    return out.with_columns(pl.col(c).fill_null(0).cast(pl.Int64) for c in cnt)


def dst_points(pbp: pl.DataFrame, sched: pl.DataFrame, rules: dict = DK_CLASSIC) -> pl.DataFrame:
    """DK DST points per team-game. PA = opponent final score − 6×TDs and − 2×safeties scored off this team's
    offense (pick-sixes, offensive fumble returns). Return TDs against this team's special teams DO count.

    Chosen empirically: 97-98% exact vs RotoGuru DK points 2015-2021 (docs/RESEARCH.md §C, DECISIONS #25).
    """
    r = rules
    e = dst_events(pbp)
    sc = sched.select("game_id", "home_team", "home_score", "away_score")
    e = e.join(sc, on="game_id", how="left").with_columns(
        pl.when(pl.col("team") == pl.col("home_team"))
        .then("away_score")
        .otherwise("home_score")
        .alias("opp_score")
    )
    pa = (pl.col("opp_score") - 6 * pl.col("tds_off_offense") - 2 * pl.col("saf_off_offense")).clip(
        lower_bound=0
    )
    pts = (
        r["dst_sack"] * pl.col("sacks")
        + r["dst_int"] * pl.col("ints")
        + r["dst_fumble_rec"] * pl.col("fum_rec")
        + r["dst_td"] * pl.col("dst_tds")
        + r["dst_safety"] * pl.col("safeties")
        + r["dst_blocked_kick"] * pl.col("blocks")
        + r["dst_2pt_return"] * pl.col("def_2pt")
        + pa_points(pa, rules)
    )
    return e.drop("home_team").with_columns(pa.alias("points_allowed"), pts.round(2).alias("dk_points"))
