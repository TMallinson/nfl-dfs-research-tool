"""Player-ID crosswalk (DK / RotoGuru names -> nflverse gsis_id). Mandatory per CLAUDE.md."""

from __future__ import annotations

import duckdb
import polars as pl
import pytest

from dfs.core.paths import WAREHOUSE
from dfs.staging.idmap import drop_conflicts, map_week

CANDS = pl.DataFrame(
    {
        "gsis_id": ["G1", "G2", "G3", "G4", "G5", "G6", "G7"],
        "team": ["PIT", "PIT", "KC", "TEN", "NO", "TB", "TB"],
        "fam": ["WR", "WR", "WR", "WR", "TE", "RB", "QB"],
        "last_key": ["johnson", "johnson", "brown", "westbrookikhine", "hill", "white", "mayfield"],
        "key": [
            "diontae johnson",
            "anthony johnson",
            "marquise brown",
            "nick westbrookikhine",
            "taysom hill",
            "rachaad white",
            "baker mayfield",
        ],
    }
)


def _rows(*rows):
    return pl.DataFrame(rows, schema=["name", "dk_pos", "team"], orient="row")


def test_exact_and_suffix_and_punctuation():
    out = map_week(_rows(("Diontae Johnson", "WR", "PIT"), ("Rachaad White Jr.", "RB", "TB")), CANDS, "x", {})
    assert out["gsis_id"].to_list() == ["G1", "G6"]
    assert out["method"].to_list() == ["team_key_pos", "team_key_pos"]


def test_same_last_name_never_crosses_first_initial():
    # Anthony Johnson must not fall through to Diontae (bug seen in 2021 W2 before the initial check)
    out = map_week(_rows(("Anthony Johnson", "WR", "PIT"), ("Andre Johnson", "WR", "PIT")), CANDS, "x", {})
    assert out["gsis_id"].to_list() == ["G2", None]


def test_stale_team_label_uses_week_wide_unique_match():
    out = map_week(_rows(("Baker Mayfield", "QB", "CLE")), CANDS, "x", {})  # traded / old team in source
    assert out["gsis_id"][0] == "G7" and out["method"][0] == "week_key_pos"


def test_position_mismatch_same_team():
    out = map_week(_rows(("Taysom Hill", "QB", "NO")), CANDS, "x", {})  # DK QB, nflverse TE
    assert out["gsis_id"][0] == "G5" and out["method"][0] == "team_key"


def test_dst_and_overrides():
    ov = {("Hollywood Brown", None): "G3", ("Nick Westbrook", "rotoguru"): "G4"}
    out = map_week(
        _rows(("Chiefs ", "DST", "KC"), ("Hollywood Brown", "WR", "KC"), ("Nick Westbrook", "WR", "TEN")),
        CANDS,
        "rotoguru",
        ov,
    )
    assert out["gsis_id"].to_list() == ["KC", "G3", "G4"]
    assert out["method"].to_list() == ["dst", "override", "override"]


def test_unknown_player_stays_unmapped():
    out = map_week(_rows(("Zzyzx Nobody", "WR", "PIT")), CANDS, "x", {})
    assert out["gsis_id"][0] is None and out["method"][0] is None


def test_drop_conflicts_keeps_best_method():
    m = pl.DataFrame(
        {
            "season": [2021] * 3,
            "week": [2] * 3,
            "source": ["s"] * 3,
            "name": ["Rod Smith", "Rodney Smith", "X"],
            "dk_pos": ["RB", "RB", "RB"],
            "gsis_id": ["G9", "G9", "G8"],
            "method": ["team_last_pos", "team_key_pos", "team_key_pos"],
        }
    )
    out = drop_conflicts(m)
    assert out["gsis_id"].to_list() == [None, "G9", "G8"]
    assert out["method"][0] == "conflict"


# ---- real warehouse (skips when the marts have not been built) --------------------------------------------------


@pytest.fixture(scope="module")
def con():
    if not WAREHOUSE.exists():
        pytest.skip("no warehouse")
    c = duckdb.connect(str(WAREHOUSE), read_only=True)
    if "slate_player" not in {r[0] for r in c.execute("SHOW TABLES").fetchall()}:
        pytest.skip("marts not built (run `dfs build`)")
    yield c
    c.close()


def test_resolution_rate_and_no_unmapped_expensive_players(con):
    unmapped, n, max_sal = con.execute(
        "SELECT sum((player_id IS NULL)::int), count(*), max(salary) FILTER (WHERE player_id IS NULL) FROM slate_player"
    ).fetchone()
    assert unmapped / n < 0.01
    assert (max_sal or 0) <= 5000  # only fringe min-salary players may stay unmapped


def test_one_salary_row_per_player_per_slate(con):
    dups = con.execute(
        "SELECT count(*) FROM (SELECT slate_id, source, player_id FROM slate_player WHERE player_id IS NOT NULL "
        "GROUP BY ALL HAVING count(*) > 1)"
    ).fetchone()[0]
    assert dups == 0


def test_mapped_points_agree_with_rotoguru(con):
    agree = con.execute(
        "SELECT avg((abs(actual_dk_points - dk_points) < 0.011)::int) FROM slate_player "
        "WHERE source = 'rotoguru' AND dk_pos <> 'DST' AND season >= 2015"
    ).fetchone()[0]
    assert agree >= 0.99


def test_w13_contest_players_all_in_slate_with_dk_fpts(con):
    n, agree, miss = con.execute(
        """SELECT count(*), sum((abs(s.actual_dk_points - o.fpts) < 0.011)::int), sum((s.player_id IS NULL)::int)
           FROM (SELECT DISTINCT player_id, fpts FROM player_ownership WHERE slate_id = '2026_w13_main') o
           LEFT JOIN slate_player s ON s.slate_id = '2026_w13_main' AND s.player_id = o.player_id"""
    ).fetchone()
    if n == 0:
        pytest.skip("no W13 contest ingested")
    assert miss == 0 and agree >= n - 1  # 1 known DST discrepancy (ARI, DECISIONS #25)
