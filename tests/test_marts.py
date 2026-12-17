"""Marts, lines snapshots and the weekly contest->week assignment."""

from __future__ import annotations

import json

import duckdb
import polars as pl
import pytest

from dfs.core.paths import WAREHOUSE
from dfs.ingest import espn_lines
from dfs.ingest.weekly import contest_week


def test_contest_week_uses_et_calendar_day():
    sched = pl.DataFrame(
        {
            "season": [2026, 2026],
            "week": [13, 14],
            "game_type": ["REG", "REG"],
            "gameday": ["2026-12-06", "2026-12-13"],
        }
    )
    assert contest_week("2026-12-06T18:00:00.0000000Z", sched) == (2026, 13)
    # 00:30 UTC Monday is still Sunday evening in ET
    assert contest_week("2026-12-14T00:30:00.0000000Z", sched) == (2026, 14)
    assert contest_week("2026-12-09T18:00:00.0000000Z", sched) is None


def _espn(tmp_path, odds):
    d = {
        "season": {"year": 2026},
        "week": {"number": 15},
        "events": [
            {
                "id": "1",
                "date": "2026-12-20T18:00Z",
                "competitions": [
                    {
                        "competitors": [
                            {"homeAway": "home", "team": {"abbreviation": "WSH"}},
                            {"homeAway": "away", "team": {"abbreviation": "ATL"}},
                        ],
                        "odds": [odds],
                        "status": {"type": {"name": "STATUS_SCHEDULED"}},
                    }
                ],
            }
        ],
    }
    p = tmp_path / "scoreboard_2026_w15_120000Z.json"
    p.write_text(json.dumps(d))
    (tmp_path / (p.name + ".meta.json")).write_text(json.dumps({"fetched_at": "2026-12-17T12:00:00+00:00"}))
    return p


def test_espn_parse_sign_and_team_codes(tmp_path):
    odds = {
        "provider": {"name": "DraftKings"},
        "details": "WSH -5.5",
        "spread": -5.5,
        "overUnder": 46.5,
        "moneyline": {
            "home": {"close": {"odds": "-238"}, "open": {"odds": "-185"}},
            "away": {"close": {"odds": "OFF"}, "open": {"odds": "+154"}},
        },
        "pointSpread": {"home": {"open": {"line": "-3.5"}}},
        "total": {"over": {"open": {"line": "o47.5"}}},
    }
    r = espn_lines.parse(_espn(tmp_path, odds)).row(0, named=True)
    assert r["home_team"] == "WAS" and r["away_team"] == "ATL"  # WSH normalised
    assert r["spread_home"] == 5.5 and r["spread_home_open"] == 3.5  # nflverse sign: + = home favoured
    assert r["total_line"] == 46.5 and r["total_open"] == 47.5
    assert r["home_moneyline"] == -238 and r["away_moneyline"] is None and r["away_moneyline_open"] == 154
    assert r["available_at"] == "2026-12-17T12:00:00+00:00"


def test_prelock_lines_never_use_post_kickoff_snapshots():
    snaps = pl.DataFrame(
        {
            "espn_event_id": ["1", "1", "1"],
            "kickoff_utc": ["2026-12-20T18:00Z"] * 3,
            "available_at": [
                "2026-12-17T12:00:00+00:00",
                "2026-12-20T17:30:00+00:00",
                "2026-12-20T18:05:00+00:00",
            ],
            "total_line": [45.5, 46.5, 48.0],
        }
    )
    # ISO strings compare lexically; kickoff has no seconds -> "...T18:00Z" > "...T17:30:00+00:00"
    out = espn_lines.prelock_lines(snaps)
    assert out["total_line"].to_list() == [46.5]


@pytest.fixture(scope="module")
def con():
    if not WAREHOUSE.exists():
        pytest.skip("no warehouse")
    c = duckdb.connect(str(WAREHOUSE), read_only=True)
    if "game" not in {r[0] for r in c.execute("SHOW TABLES").fetchall()}:
        pytest.skip("marts not built")
    yield c
    c.close()


def test_implied_totals_and_spread_sign(con):
    chk, fav_margin = con.execute(
        "SELECT max(abs(home_implied + away_implied - total_line)), "
        "avg(home_score - away_score) FILTER (WHERE spread_line >= 7) FROM game WHERE result IS NOT NULL"
    ).fetchone()
    assert chk < 1e-9
    assert fav_margin > 4  # spread_line > 0 means the HOME team is favoured


def test_main_slate_games_and_lock(con):
    bad = con.execute(
        "SELECT count(*) FROM slate WHERE n_games IS NULL OR n_games < 2 OR lock_utc IS NULL"
    ).fetchone()[0]
    assert bad == 0
    n = con.execute("SELECT count(*) FROM slate_player WHERE game_id IS NULL").fetchone()[0]
    assert n == 0  # every salary row belongs to a main-slate game


def test_every_row_has_available_at_and_run_id(con):
    for t in ("team_game", "player_game"):
        nulls = con.execute(
            f"SELECT count(*) FROM {t} WHERE available_at IS NULL AND kickoff_utc IS NOT NULL"
        ).fetchone()[0]
        assert nulls == 0, t
    late = con.execute("SELECT count(*) FROM player_game WHERE available_at <= kickoff_utc").fetchone()[0]
    assert late == 0
    runs = con.execute("SELECT count(DISTINCT run_id) FROM slate_player").fetchone()[0]
    reg = con.execute(
        "SELECT count(*) FROM run_registry WHERE run_id = (SELECT any_value(run_id) FROM slate_player)"
    ).fetchone()[0]
    assert runs == 1 and reg == 1


def test_dst_one_per_team_per_slate(con):
    bad = con.execute(
        "SELECT count(*) FROM (SELECT slate_id, source, team FROM slate_player WHERE dk_pos = 'DST' "
        "GROUP BY ALL HAVING count(*) <> 1)"
    ).fetchone()[0]
    assert bad == 0
