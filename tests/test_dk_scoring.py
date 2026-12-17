"""DK Classic scoring: unit tests on synthetic box scores + real-data checks.

Real-data checks (skipped if the cache/warehouse is missing):
* 2026 W13 + W14: our points == DK's own FPTS (contest player block) for >= 99% of drafted players.
* 2020 W1-4: offense matches RotoGuru DK points exactly for >= 99%.
"""

from pathlib import Path

import polars as pl
import pytest

from dfs.core.paths import RAW, WAREHOUSE
from dfs.core.scoring import DK_CLASSIC, dst_points, offense_points, pa_points

STAT_COLS = [
    "passing_tds",
    "passing_yards",
    "passing_interceptions",
    "rushing_yards",
    "rushing_tds",
    "receiving_yards",
    "receiving_tds",
    "receptions",
    "special_teams_tds",
    "fumble_recovery_tds",
    "fumbles_lost_total",
    "passing_2pt_conversions",
    "rushing_2pt_conversions",
    "receiving_2pt_conversions",
]


def _off(**kw) -> float:
    row = {c: [kw.get(c, 0)] for c in STAT_COLS}
    return offense_points(pl.DataFrame(row))["dk_points"][0]


@pytest.mark.parametrize(
    "stats,expected",
    [
        ({"passing_yards": 299, "passing_tds": 2, "passing_interceptions": 1}, 11.96 + 8 - 1),
        ({"passing_yards": 300}, 12 + 3),
        ({"rushing_yards": 99}, 9.9),
        ({"rushing_yards": 100, "rushing_tds": 1}, 10 + 3 + 6),
        ({"receiving_yards": 100, "receptions": 7, "receiving_tds": 2}, 10 + 3 + 7 + 12),
        ({"special_teams_tds": 1}, 6),  # kick/punt return TD scores for the player
        ({"fumbles_lost_total": 2}, -2),  # includes fumbles lost on returns
        ({"rushing_2pt_conversions": 1, "passing_2pt_conversions": 1}, 4),
        ({"fumble_recovery_tds": 1}, 6),
        ({}, 0),
    ],
)
def test_offense_points(stats, expected):
    assert _off(**stats) == pytest.approx(expected)


@pytest.mark.parametrize(
    "pa,pts",
    [
        (0, 10),
        (1, 7),
        (6, 7),
        (7, 4),
        (13, 4),
        (14, 1),
        (20, 1),
        (21, 0),
        (27, 0),
        (28, -1),
        (34, -1),
        (35, -4),
        (60, -4),
    ],
)
def test_pa_tiers(pa, pts):
    assert pl.select(pa_points(pl.lit(pa))).item() == pts


def test_rules_version_pinned():
    # Changing DK scoring needs the user's approval (CLAUDE.md rule 6) -> bump version + docs/DECISIONS.md.
    assert DK_CLASSIC["version"] == "dk-nfl-classic-2026-12"


def _pbp(plays):
    base = {
        "game_id": "G",
        "season": 2026,
        "week": 1,
        "season_type": "REG",
        "home_team": "AAA",
        "away_team": "BBB",
        "posteam": None,
        "defteam": None,
        "play_type": "pass",
        "touchdown": 0,
        "td_team": None,
        "sack": 0,
        "interception": 0,
        "safety": 0,
        "punt_blocked": 0,
        "field_goal_result": None,
        "extra_point_result": None,
        "defensive_two_point_conv": 0,
        "defensive_extra_point_conv": 0,
        "fumbled_1_team": None,
        "fumble_recovery_1_team": None,
        "fumble_recovery_2_team": None,
    }
    return pl.DataFrame([base | p for p in plays])


def test_dst_pick_six_excluded_from_pa_but_return_td_counts():
    plays = [
        # AAA throws a pick-six to BBB: +2 INT +6 TD for BBB; NOT in AAA's points allowed
        {"posteam": "AAA", "defteam": "BBB", "interception": 1, "touchdown": 1, "td_team": "BBB"},
        # BBB punt returned for TD by AAA (posteam = punting team): AAA DST +6; counts in BBB's PA
        {"posteam": "BBB", "defteam": "AAA", "play_type": "punt", "touchdown": 1, "td_team": "AAA"},
        # AAA sacks BBB, forces fumble, recovers
        {
            "posteam": "BBB",
            "defteam": "AAA",
            "sack": 1,
            "fumbled_1_team": "BBB",
            "fumble_recovery_1_team": "AAA",
        },
        # AAA blocks a BBB field goal
        {"posteam": "BBB", "defteam": "AAA", "play_type": "field_goal", "field_goal_result": "blocked"},
    ]
    sched = pl.DataFrame({"game_id": ["G"], "home_team": ["AAA"], "home_score": [7], "away_score": [7]})
    d = {r["team"]: r for r in dst_points(_pbp(plays), sched).iter_rows(named=True)}
    # AAA: sack 1 + fum rec 2 + ST TD 6 + block 2; PA = 7 - 6 (pick-six off its offense) = 1 -> +7
    assert d["AAA"]["points_allowed"] == 1 and d["AAA"]["dk_points"] == 1 + 2 + 6 + 2 + 7
    # BBB: INT 2 + TD 6; PA = 7 (the punt-return TD counts against BBB's special teams) -> +4
    assert d["BBB"]["points_allowed"] == 7 and d["BBB"]["dk_points"] == 2 + 6 + 4


@pytest.mark.skipif(
    not WAREHOUSE.exists() or not list((RAW / "nflverse").glob("*/pbp_2026.parquet")),
    reason="needs warehouse + cached 2026 nflverse",
)
@pytest.mark.parametrize("week", [13, 14])
def test_matches_dk_official_fpts_2026(week):
    import duckdb

    from dfs.ingest import nflverse

    with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
        dk = c.sql(
            "select o.player_id, max(o.fpts) fpts from contest_ownership o join contest using (contest_id) "
            f"where o.fpts is not null and o.player_id is not null and season = 2026 and week = {week} "
            "group by o.player_id"
        ).pl()
    if dk.height == 0:
        pytest.skip(f"no 2026 W{week} contest ingested")
    ps = offense_points(
        nflverse.load("player_stats", 2026).filter(
            (pl.col("week") == week) & (pl.col("season_type") == "REG")
        )
    )
    d = dst_points(
        nflverse.load("pbp", 2026).filter(pl.col("week") == week), nflverse.load("schedules", 2026)
    )
    ours = pl.concat(
        [
            ps.select("player_id", pl.col("dk_points").alias("ours")),
            d.select(pl.col("team").alias("player_id"), pl.col("dk_points").alias("ours")),
        ]
    )
    j = dk.join(ours, on="player_id", how="left").with_columns(pl.col("ours").fill_null(0.0))
    exact = ((j["ours"] - j["fpts"]).abs() < 0.011).mean()
    assert j.height >= 200 and exact >= 0.99, f"exact={exact:.4f} on {j.height}"


@pytest.mark.skipif(not Path(RAW / "rotoguru/dk/2020_w01.html").exists(), reason="needs cached RotoGuru")
def test_offense_matches_rotoguru_2020():
    from dfs.core.names import name_key
    from dfs.ingest import nflverse, rotoguru

    nk = lambda c: pl.col(c).map_elements(name_key, return_dtype=pl.Utf8)  # noqa: E731
    r = pl.concat([rotoguru.parse(rotoguru.path_for(2020, w)) for w in range(1, 5)])
    r = r.filter(pl.col("dk_pos") != "DST").with_columns(nk("name").alias("k"), pl.col("week").cast(pl.Int64))
    ps = offense_points(nflverse.load("player_stats", 2020).filter(pl.col("season_type") == "REG"))
    ps = ps.with_columns(nk("player_display_name").alias("k"), pl.col("week").cast(pl.Int64))
    j = r.join(ps.select("week", "team", "k", pl.col("dk_points").alias("ours")), on=["week", "team", "k"])
    exact = ((j["ours"] - j["dk_points"]).abs() < 0.011).mean()
    assert j.height > 1000 and exact >= 0.99, f"exact={exact:.4f} on {j.height}"
