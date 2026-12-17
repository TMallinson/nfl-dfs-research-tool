"""As-of player-week and team-week features (golden rule 1: nothing from week t or later).

Every feature for (season, week t) is computed from games strictly before t, via exponentially decayed sums
over each player's / team's history and `join_asof(..., allow_exact_matches=False)`. Same-week inputs used:
  * Vegas lines for week t (nflverse ~closing proxy before 2026 W15; ESPN pre-lock snapshots after; DECISIONS #34)
  * the week-t official injury report (dated ~2 days before kickoff; DECISIONS #40)
  * the week-t roster (ACT + INA players = the candidate population; roster status itself is NOT a feature)
Labels (played, y) are attached separately and never feed features.

Decay: weight multiplies by D_WEEK per elapsed week in-season and by D_SEASON across an offseason. Rates are
shrunk to as-of league position priors with pseudo-counts K_* (empirical Bayes). Constants are fixed a priori,
not tuned on the test seasons (DECISIONS #41).
"""

from __future__ import annotations

from dataclasses import dataclass

import duckdb
import numpy as np
import polars as pl

from dfs.core.paths import WAREHOUSE
from dfs.ingest import nflverse

D_WEEK = 0.5 ** (1 / 6)  # half-life 6 weeks
D_SEASON = 0.5  # previous season's evidence is halved at each new season
FAM = {"QB": "QB", "RB": "RB", "FB": "RB", "WR": "WR", "TE": "TE"}
FAMS = ["QB", "RB", "WR", "TE"]

# pseudo-counts (in the denominator's units) and fallback priors used before any league history exists
K = {
    "tgt_share": 35.0,
    "car_share": 25.0,
    "att_share": 35.0,
    "catch": 20.0,
    "ypt": 30.0,
    "rec_td": 60.0,
    "ypc": 40.0,
    "rush_td": 80.0,
    "ypa": 100.0,
    "pass_td": 200.0,
    "int": 200.0,
    "dk": 2.0,
    "snap": 2.0,
    "rz": 3.0,
    "team": 3.0,
    "def": 4.0,
}

PLAYER_SUM_COLS = [
    "n",
    "targets",
    "team_pa",
    "carries",
    "team_ra",
    "receptions",
    "rec_yds",
    "rec_td",
    "air",
    "rush_yds",
    "rush_td",
    "att",
    "pass_yds",
    "pass_td",
    "ints",
    "dk",
    "snap_pct",
    "rz_tgt",
    "rz_car",
    "i10_car",
    "fum",
]
TEAM_SUM_COLS = [
    "n",
    "pass_att",
    "rush_att",
    "plays",
    "dropbacks",
    "points_for",
    "points_against",
    "np_pass",
    "np_plays",
    "epa_sum",
    "rz_plays",
    "dst_dk",
    "def_sacks",
    "def_ints",
    "def_fum",
    "def_td",
    "off_dst_allowed",
    "off_sacks_taken",
    "off_giveaways",
]


@dataclass
class Inputs:
    pg: pl.DataFrame  # player_game (REG)
    tg: pl.DataFrame  # team_game (REG)
    ros: pl.DataFrame  # weekly rosters (REG): season, week, team, player_id, position, status
    snaps: pl.DataFrame  # season, week, player_id, offense_snaps
    inj: pl.DataFrame  # season, week, player_id, report_status, practice_status


def gw(season: pl.Expr | str = "season", week: pl.Expr | str = "week") -> pl.Expr:
    s = pl.col(season) if isinstance(season, str) else season
    w = pl.col(week) if isinstance(week, str) else week
    return (s.cast(pl.Int64) * 100 + w.cast(pl.Int64)).alias("gw")


def load_inputs(seasons: list[int] | None = None) -> Inputs:
    with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
        pg = c.sql("SELECT * FROM player_game WHERE season_type = 'REG'").pl()
        tg = c.sql("SELECT * FROM team_game WHERE game_type = 'REG'").pl()
        inj = c.sql(
            "SELECT season, week, gsis_id AS player_id, report_status, practice_status FROM injury_report "
            "WHERE game_type = 'REG' AND gsis_id IS NOT NULL"
        ).pl()
    seasons = seasons or sorted(tg["season"].unique().to_list())
    ids = nflverse.load("ff_playerids").select("pfr_id", "gsis_id").drop_nulls().unique("pfr_id")
    ros, sn = [], []
    for y in seasons:
        r = nflverse.load("rosters_weekly", y)
        r = r.filter((pl.col("game_type") == "REG") if "game_type" in r.columns else pl.lit(True))
        ros.append(
            r.select("season", "week", "team", pl.col("gsis_id").alias("player_id"), "position", "status")
        )
        s = nflverse.load("snap_counts", y).filter(pl.col("game_type") == "REG")
        s = s.join(ids, left_on="pfr_player_id", right_on="pfr_id", how="inner")
        sn.append(s.select("season", "week", pl.col("gsis_id").alias("player_id"), "offense_snaps"))
    i32 = [pl.col("season").cast(pl.Int32), pl.col("week").cast(pl.Int32)]
    return Inputs(
        pg=pg.filter(pl.col("season").is_in(seasons)),
        tg=tg.filter(pl.col("season").is_in(seasons)),
        ros=pl.concat(ros, how="vertical_relaxed")
        .with_columns(i32)
        .filter(pl.col("player_id").is_not_null()),
        snaps=pl.concat(sn, how="vertical_relaxed")
        .with_columns(i32)
        .group_by("season", "week", "player_id")
        .agg(pl.col("offense_snaps").max()),
        inj=inj.with_columns(i32)
        .filter(pl.col("season").is_in(seasons))
        .unique(["season", "week", "player_id"]),
    )


# --------------------------------------------------------------------------------------------- decayed sums
def decayed_sums(df: pl.DataFrame, key: str, cols: list[str]) -> pl.DataFrame:
    """df sorted by (key, gw). Adds S_<col>: exponentially decayed running sums INCLUDING the row's own game."""
    keys = df[key].to_numpy()
    season = df["season"].to_numpy()
    week = df["week"].to_numpy()
    X = df.select([pl.col(c).cast(pl.Float64).fill_null(0.0) for c in cols]).to_numpy()
    S = np.empty_like(X)
    for i in range(len(X)):
        if i and keys[i] == keys[i - 1]:
            f = D_SEASON if season[i] != season[i - 1] else D_WEEK ** (week[i] - week[i - 1])
            S[i] = X[i] + f * S[i - 1]
        else:
            S[i] = X[i]
    return df.with_columns([pl.Series(f"S_{c}", S[:, j]) for j, c in enumerate(cols)])


def _asof(cand: pl.DataFrame, hist: pl.DataFrame, by: str, cols: list[str], prefix: str = "") -> pl.DataFrame:
    """Attach the latest history state strictly before each candidate's week, decayed forward to that week."""
    h = hist.select(by, "gw", pl.col("season").alias("_hs"), pl.col("week").alias("_hw"), *cols).sort("gw")
    out = cand.sort("gw").join_asof(h, on="gw", by=by, strategy="backward", allow_exact_matches=False)
    f = (
        pl.when(pl.col("_hs").is_null())
        .then(None)
        .when(pl.col("_hs") != pl.col("season"))
        .then(pl.lit(D_SEASON))
        .otherwise(pl.lit(D_WEEK).pow(pl.col("week") - pl.col("_hw")))
    )
    out = out.with_columns(f.alias("_f"))
    out = out.with_columns([(pl.col(c) * pl.col("_f")).alias(prefix + c) for c in cols if c.startswith("S_")])
    if prefix:
        out = out.drop([c for c in cols if c.startswith("S_")])
    return out.with_columns(
        pl.when(pl.col("_hs") == pl.col("season"))
        .then(pl.col("week") - pl.col("_hw"))
        .otherwise(None)
        .alias(f"{prefix}weeks_since_last")
    ).drop("_hs", "_hw", "_f")


def _league_prior(
    hist: pl.DataFrame, cand: pl.DataFrame, by: str, num: str, den: str, name: str, fallback: float
) -> pl.DataFrame:
    """As-of league ratio sum(num)/sum(den) over all history rows strictly before the candidate's week."""
    g = hist.group_by(by, "gw").agg(pl.col(num).sum().alias("_n"), pl.col(den).sum().alias("_d")).sort("gw")
    g = g.with_columns(pl.col("_n").cum_sum().over(by), pl.col("_d").cum_sum().over(by))
    g = g.with_columns((pl.col("_n") / pl.col("_d")).alias(name)).select(by, "gw", name)
    out = cand.sort("gw").join_asof(g, on="gw", by=by, strategy="backward", allow_exact_matches=False)
    return out.with_columns(pl.col(name).fill_null(fallback).fill_nan(fallback))


def _shrink(s_num: str, s_den: str, prior: str, k: float) -> pl.Expr:
    return (pl.col(s_num).fill_null(0) + k * pl.col(prior)) / (pl.col(s_den).fill_null(0) + k)


# --------------------------------------------------------------------------------------------- team-week
def team_history(tg: pl.DataFrame) -> pl.DataFrame:
    opp = tg.select(
        "game_id",
        pl.col("team").alias("opp"),
        pl.col("dst_dk_points").alias("off_dst_allowed"),
        pl.col("sacks").alias("off_sacks_taken"),
        (pl.col("ints").fill_null(0) + pl.col("fum_rec").fill_null(0)).alias("off_giveaways"),
    )
    h = tg.join(opp, on=["game_id", "opp"], how="left").filter(pl.col("plays").is_not_null())
    h = h.with_columns(
        pl.lit(1.0).alias("n"),
        (pl.col("neutral_pass_rate") * pl.col("neutral_plays")).alias("np_pass"),
        pl.col("neutral_plays").alias("np_plays"),
        (pl.col("epa_per_play") * pl.col("plays")).alias("epa_sum"),
        pl.col("dst_dk_points").alias("dst_dk"),
        pl.col("sacks").alias("def_sacks"),
        pl.col("ints").alias("def_ints"),
        pl.col("fum_rec").alias("def_fum"),
        pl.col("dst_tds").alias("def_td"),
        gw(),
    ).sort("team", "gw")
    return decayed_sums(h, "team", TEAM_SUM_COLS)


def _vegas(tg: pl.DataFrame) -> pl.DataFrame:
    return tg.select(
        "season",
        "week",
        "team",
        "opp",
        "game_id",
        "kickoff_utc",
        "is_home",
        "implied",
        "total_line",
        pl.when(pl.col("is_home"))
        .then(pl.col("spread_line"))
        .otherwise(-pl.col("spread_line"))
        .alias("team_spread"),
        pl.col("plays").is_not_null().alias("game_done"),  # False for scheduled / unfinished games
    )


def build_team_week(inp: Inputs) -> pl.DataFrame:
    """One row per (team, REG week with a game): as-of offense/defense state + week-t Vegas + labels."""
    th = team_history(inp.tg)
    s_cols = [f"S_{c}" for c in TEAM_SUM_COLS]
    cand = _vegas(inp.tg).with_columns(gw())
    x = _asof(cand, th, "team", s_cols)
    lg = th.with_columns(pl.lit("ALL").alias("_all"))
    c2 = x.with_columns(pl.lit("ALL").alias("_all"))
    for num, den, name, fb in [
        ("pass_att", "n", "lg_pa", 34.0),
        ("rush_att", "n", "lg_ra", 27.0),
        ("points_for", "n", "lg_pts", 22.5),
        ("dst_dk", "n", "lg_dst", 6.5),
        ("def_sacks", "n", "lg_sacks", 2.4),
        ("off_giveaways", "n", "lg_give", 1.4),
    ]:
        c2 = _league_prior(lg, c2, "_all", num, den, name, fb)
    k = K["team"]
    c2 = c2.with_columns(
        _shrink("S_pass_att", "S_n", "lg_pa", k).alias("t_pa_pg"),
        _shrink("S_rush_att", "S_n", "lg_ra", k).alias("t_ra_pg"),
        _shrink("S_points_for", "S_n", "lg_pts", k).alias("t_pts_pg"),
        _shrink("S_points_against", "S_n", "lg_pts", k).alias("t_pa_allowed_pg"),
        (pl.col("S_np_pass") / pl.col("S_np_plays")).alias("t_neutral_pass_rate"),
        (pl.col("S_epa_sum") / pl.col("S_plays")).alias("t_epa_play"),
        _shrink("S_dst_dk", "S_n", "lg_dst", k).alias("d_dst_pg"),
        _shrink("S_def_sacks", "S_n", "lg_sacks", k).alias("d_sacks_pg"),
        (
            (pl.col("S_def_ints").fill_null(0) + pl.col("S_def_fum").fill_null(0) + k * pl.col("lg_give"))
            / (pl.col("S_n").fill_null(0) + k)
        ).alias("d_take_pg"),
        _shrink("S_off_dst_allowed", "S_n", "lg_dst", k).alias("o_dst_allowed_pg"),
        _shrink("S_off_sacks_taken", "S_n", "lg_sacks", k).alias("o_sacks_taken_pg"),
        _shrink("S_off_giveaways", "S_n", "lg_give", k).alias("o_give_pg"),
        pl.col("S_n").fill_null(0).alias("t_n_eff"),
    ).drop("_all")
    lab = inp.tg.select("season", "week", "team", "pass_att", "rush_att", "points_for", "dst_dk_points")
    return c2.join(lab, on=["season", "week", "team"], how="left").sort("gw", "team")


def dst_frame(tw: pl.DataFrame) -> pl.DataFrame:
    """DST rows: own-defense state + opponent-offense state + Vegas; y = DST DK points."""
    opp = tw.select(
        "season",
        "week",
        pl.col("team").alias("opp"),
        pl.col("implied").alias("opp_implied"),
        "o_dst_allowed_pg",
        "o_sacks_taken_pg",
        "o_give_pg",
        pl.col("t_pts_pg").alias("opp_pts_pg"),
        pl.col("t_epa_play").alias("opp_epa_play"),
    )
    return tw.select(
        "season",
        "week",
        "gw",
        "game_done",
        "team",
        "opp",
        "game_id",
        "kickoff_utc",
        "is_home",
        "implied",
        "team_spread",
        "total_line",
        "d_dst_pg",
        "d_sacks_pg",
        "d_take_pg",
        "t_pa_allowed_pg",
        "t_n_eff",
        pl.col("dst_dk_points").alias("y"),
    ).join(opp, on=["season", "week", "opp"], how="left")


# --------------------------------------------------------------------------------------------- player-week
def player_history(inp: Inputs) -> pl.DataFrame:
    pg = inp.pg.join(
        inp.tg.select(
            "game_id", "team", pl.col("pass_att").alias("team_pa"), pl.col("rush_att").alias("team_ra")
        ),
        on=["game_id", "team"],
        how="left",
    )
    pg = pg.filter(
        (pl.col("offense_snaps").fill_null(0) > 0)
        | (
            (
                pl.col("attempts").fill_null(0)
                + pl.col("carries").fill_null(0)
                + pl.col("targets").fill_null(0)
            )
            > 0
        )
    )
    h = (
        pg.with_columns(
            pl.lit(1.0).alias("n"),
            pl.col("position").replace_strict(FAM, default=None).alias("fam"),
            pl.col("receiving_yards").alias("rec_yds"),
            pl.col("receiving_tds").alias("rec_td"),
            pl.col("receiving_air_yards").alias("air"),
            pl.col("rushing_yards").alias("rush_yds"),
            pl.col("rushing_tds").alias("rush_td"),
            pl.col("attempts").alias("att"),
            pl.col("passing_yards").alias("pass_yds"),
            pl.col("passing_tds").alias("pass_td"),
            pl.col("passing_interceptions").alias("ints"),
            pl.col("dk_points").alias("dk"),
            pl.col("offense_pct").alias("snap_pct"),
            pl.col("rz_targets").alias("rz_tgt"),
            pl.col("rz_carries").alias("rz_car"),
            pl.col("i10_carries").alias("i10_car"),
            pl.col("fumbles_lost_total").alias("fum"),
            gw(),
        )
        .filter(pl.col("fam").is_not_null())
        .sort("player_id", "gw")
    )
    h = decayed_sums(h, "player_id", PLAYER_SUM_COLS)
    return h.with_columns(
        (pl.col("targets") / pl.col("team_pa")).alias("last_tgt_share"),
        (pl.col("carries") / pl.col("team_ra")).alias("last_car_share"),
        pl.col("snap_pct").alias("last_snap_pct"),
        pl.col("dk").alias("last_dk"),
        pl.int_range(pl.len()).over("player_id", "season").alias("_gs"),  # games before this one, this season
    )


def candidates(inp: Inputs) -> pl.DataFrame:
    """Players on an active / game-day-inactive roster in a week their team plays."""
    r = inp.ros.filter(pl.col("status").is_in(["ACT", "INA"]))
    r = r.with_columns(pl.col("position").replace_strict(FAM, default=None).alias("fam")).filter(
        pl.col("fam").is_not_null()
    )
    r = r.unique(["season", "week", "player_id"], keep="first")
    return r.select("season", "week", "player_id", "team", "fam").join(
        _vegas(inp.tg), on=["season", "week", "team"], how="inner"
    )


PRIORS = [  # (num, den, prior name, fallback) per position family
    ("targets", "team_pa", "p_tgt_share", 0.08),
    ("carries", "team_ra", "p_car_share", 0.1),
    ("att", "team_pa", "p_att_share", 0.5),
    ("receptions", "targets", "p_catch", 0.64),
    ("rec_yds", "targets", "p_ypt", 7.3),
    ("rec_td", "targets", "p_rec_td", 0.045),
    ("rush_yds", "carries", "p_ypc", 4.2),
    ("rush_td", "carries", "p_rush_td", 0.03),
    ("pass_yds", "att", "p_ypa", 6.8),
    ("pass_td", "att", "p_pass_td", 0.042),
    ("ints", "att", "p_int", 0.025),
    ("dk", "n", "p_dk", 5.0),
    ("snap_pct", "n", "p_snap", 0.45),
    ("rz_tgt", "n", "p_rz_tgt", 0.4),
    ("rz_car", "n", "p_rz_car", 0.5),
    ("i10_car", "n", "p_i10_car", 0.2),
]


def build_player_week(inp: Inputs, tw: pl.DataFrame | None = None) -> pl.DataFrame:
    h = player_history(inp)
    cand = candidates(inp).with_columns(gw())
    s_cols = [f"S_{c}" for c in PLAYER_SUM_COLS]
    raw_last = ["last_tgt_share", "last_car_share", "last_snap_pct", "last_dk", "_gs"]
    x = _asof(cand, h, "player_id", s_cols + raw_last)
    x = x.with_columns(
        pl.when(pl.col("weeks_since_last").is_not_null())
        .then(pl.col("_gs") + 1)
        .otherwise(0)
        .alias("games_season")
    ).drop("_gs")
    for num, den, name, fb in PRIORS:
        x = _league_prior(h, x, "fam", num, den, name, fb)
    sh = _shrink
    x = x.with_columns(
        sh("S_targets", "S_team_pa", "p_tgt_share", K["tgt_share"]).alias("tgt_share"),
        sh("S_carries", "S_team_ra", "p_car_share", K["car_share"]).alias("car_share"),
        sh("S_att", "S_team_pa", "p_att_share", K["att_share"]).alias("att_share"),
        sh("S_receptions", "S_targets", "p_catch", K["catch"]).alias("catch_rate"),
        sh("S_rec_yds", "S_targets", "p_ypt", K["ypt"]).alias("ypt"),
        sh("S_rec_td", "S_targets", "p_rec_td", K["rec_td"]).alias("rec_td_rate"),
        sh("S_rush_yds", "S_carries", "p_ypc", K["ypc"]).alias("ypc"),
        sh("S_rush_td", "S_carries", "p_rush_td", K["rush_td"]).alias("rush_td_rate"),
        sh("S_pass_yds", "S_att", "p_ypa", K["ypa"]).alias("ypa"),
        sh("S_pass_td", "S_att", "p_pass_td", K["pass_td"]).alias("pass_td_rate"),
        sh("S_ints", "S_att", "p_int", K["int"]).alias("int_rate"),
        sh("S_dk", "S_n", "p_dk", K["dk"]).alias("dk_pg"),
        sh("S_snap_pct", "S_n", "p_snap", K["snap"]).alias("snap_pg"),
        sh("S_rz_tgt", "S_n", "p_rz_tgt", K["rz"]).alias("rz_tgt_pg"),
        sh("S_rz_car", "S_n", "p_rz_car", K["rz"]).alias("rz_car_pg"),
        sh("S_i10_car", "S_n", "p_i10_car", K["rz"]).alias("i10_car_pg"),
        (pl.col("S_air").fill_null(0) / (pl.col("S_targets").fill_null(0) + 5)).alias("adot"),
        pl.col("S_n").fill_null(0).alias("n_eff"),
        (pl.col("S_fum").fill_null(0) / (pl.col("S_n").fill_null(0) + 5)).alias("fum_pg"),
    )
    # week-t injury report (official, pre-lock)
    inj = inp.inj.select(
        "season",
        "week",
        "player_id",
        (pl.col("report_status") == "Out").cast(pl.Int8).alias("inj_out"),
        (pl.col("report_status") == "Doubtful").cast(pl.Int8).alias("inj_doubtful"),
        (pl.col("report_status") == "Questionable").cast(pl.Int8).alias("inj_q"),
        pl.col("practice_status")
        .str.contains("(?i)did not|DNP")
        .fill_null(False)
        .cast(pl.Int8)
        .alias("prac_dnp"),
        pl.col("practice_status")
        .str.contains("(?i)limited")
        .fill_null(False)
        .cast(pl.Int8)
        .alias("prac_limited"),
    )
    x = x.join(inj, on=["season", "week", "player_id"], how="left").with_columns(
        [pl.col(c).fill_null(0) for c in ["inj_out", "inj_doubtful", "inj_q", "prac_dnp", "prac_limited"]]
    )
    # availability-normalised shares: a player's share of what his AVAILABLE teammates have historically had
    avail = (1 - pl.col("inj_out")).cast(pl.Float64)
    tw_key = ["season", "week", "team"]
    x = x.with_columns(
        (pl.col("tgt_share") * avail * (pl.col("fam") != "QB")).sum().over(tw_key).alias("team_tgt_avail"),
        (pl.col("car_share") * avail).sum().over(tw_key).alias("team_car_avail"),
        (pl.col("att_share") * avail * (pl.col("fam") == "QB")).sum().over(tw_key).alias("team_att_avail"),
        (
            pl.col("tgt_share")
            * (pl.col("inj_out") + pl.col("inj_doubtful")).clip(0, 1)
            * (pl.col("fam") != "QB")
        )
        .sum()
        .over(tw_key)
        .alias("vacated_tgt"),
        (pl.col("car_share") * (pl.col("inj_out") + pl.col("inj_doubtful")).clip(0, 1))
        .sum()
        .over(tw_key)
        .alias("vacated_car"),
    ).with_columns(
        pl.when(pl.col("fam") == "QB")
        .then(0.0)
        .otherwise(pl.col("tgt_share") / pl.col("team_tgt_avail").clip(0.5, None))
        .alias("tgt_share_n"),
        (pl.col("car_share") / pl.col("team_car_avail").clip(0.5, None)).alias("car_share_n"),
        pl.when(pl.col("fam") == "QB")
        .then(pl.col("att_share") / pl.col("team_att_avail").clip(0.5, None))
        .otherwise(0.0)
        .alias("att_share_n"),
        pl.col("att_share").rank("min", descending=True).over([*tw_key, "fam"]).alias("depth_att"),
        pl.col("snap_pg").rank("min", descending=True).over([*tw_key, "fam"]).alias("depth_snap"),
    )
    # opponent defence: DK points allowed to this position family (as-of, shrunk)
    x = x.join(_defense_allowed(h, cand), on=["season", "week", "opp", "fam"], how="left")
    tw = build_team_week(inp) if tw is None else tw
    x = x.join(
        tw.select(
            "season", "week", "team", "t_pa_pg", "t_ra_pg", "t_pts_pg", "t_neutral_pass_rate", "t_epa_play"
        ),
        on=["season", "week", "team"],
        how="left",
    ).join(
        tw.select(
            "season",
            "week",
            pl.col("team").alias("opp"),
            pl.col("t_pa_allowed_pg").alias("opp_pts_allowed_pg"),
        ),
        on=["season", "week", "opp"],
        how="left",
    )
    return attach_labels(x.drop(s_cols), inp).sort("gw", "team", "player_id")


def _defense_allowed(h: pl.DataFrame, cand: pl.DataFrame) -> pl.DataFrame:
    g = (
        h.group_by("game_id", "season", "week", pl.col("opponent_team").alias("opp"), "fam")
        .agg(pl.col("dk").sum().alias("allowed"))
        .with_columns(pl.lit(1.0).alias("n"), gw())
        .sort("opp", "fam", "gw")
        .with_columns(pl.concat_str(["opp", "fam"], separator="|").alias("_k"))
    )
    g = decayed_sums(g.sort("_k", "gw"), "_k", ["allowed", "n"])
    keys = (
        cand.select("season", "week", "gw", "opp", "fam")
        .unique()
        .with_columns(pl.concat_str(["opp", "fam"], separator="|").alias("_k"))
    )
    x = _asof(keys, g, "_k", ["S_allowed", "S_n"])
    lg = g.with_columns(pl.lit(1.0).alias("_one"))
    x = _league_prior(lg, x, "fam", "allowed", "n", "lg_allowed", 15.0)
    k = K["def"]
    return x.select(
        "season",
        "week",
        "opp",
        "fam",
        _shrink("S_allowed", "S_n", "lg_allowed", k).alias("opp_allowed_pos"),
        (_shrink("S_allowed", "S_n", "lg_allowed", k) / pl.col("lg_allowed")).alias("opp_allowed_rel"),
    )


def attach_labels(x: pl.DataFrame, inp: Inputs) -> pl.DataFrame:
    """played = offensive snaps > 0 (or any offensive stat); y = DK points (0 if no stat row)."""
    y = inp.pg.select(
        "season",
        "week",
        "player_id",
        pl.col("dk_points").alias("y"),
        (
            (
                pl.col("attempts").fill_null(0)
                + pl.col("carries").fill_null(0)
                + pl.col("targets").fill_null(0)
            )
            > 0
        ).alias("_stat"),
    ).unique(["season", "week", "player_id"])
    sn = inp.snaps.select("season", "week", "player_id", (pl.col("offense_snaps") > 0).alias("_snap"))
    x = x.join(y, on=["season", "week", "player_id"], how="left").join(
        sn, on=["season", "week", "player_id"], how="left"
    )
    return x.with_columns(
        (pl.col("_snap").fill_null(False) | pl.col("_stat").fill_null(False)).cast(pl.Int8).alias("played"),
        pl.col("y").fill_null(0.0),
    ).drop("_stat", "_snap")
