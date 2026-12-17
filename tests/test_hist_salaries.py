from pathlib import Path

import pytest

from dfs.ingest.dk_salaries import parse_game_info
from dfs.ingest.rotoguru import _first_last, parse


def test_parse_game_info():
    g = parse_game_info("LV@CAR 09/13/2020 01:00PM ET", "CAR")
    assert g == {
        "opp": "LV",
        "game_key": "LV@CAR",
        "is_home": True,
        "game_date": "2020-09-13",
        "game_time": "13:00",
    }
    assert parse_game_info("BUF@NE 12/06/2026 04:25PM ET", "BUF")["game_time"] == "16:25"
    assert parse_game_info("KC@LAR 11/19/2018 08:15PM ET", "KC")["opp"] == "LA"
    assert parse_game_info("Postponed", "PIT")["game_key"] is None
    assert parse_game_info("", "PIT")["game_key"] is None


def test_rotoguru_names():
    assert _first_last("Fitzpatrick, Ryan") == "Ryan Fitzpatrick"
    assert _first_last("Smith Jr., Odell") == "Odell Smith Jr."


def test_rotoguru_parse(tmp_path: Path):
    p = tmp_path / "x.html"
    p.write_text(
        "<html><pre>Week;Year;GID;Name;Pos;Team;h/a;Oppt;DK points;DK salary\n"
        "1;2018;1242;Fitzpatrick, Ryan;QB;tam;a;nor;45.28;5000\n"
        "1;2018;7001;Buccaneers;Def;tam;a;nor;3;2500\n"
        "1;2018;9;Nobody, Some;WR;lvr;h;sdg;;\n</pre></html>"
    )
    df = parse(p)
    assert df.height == 2  # blank salary row dropped
    r = df.row(0, named=True)
    assert (r["name"], r["team"], r["opp"], r["salary"], r["dk_points"], r["is_home"]) == (
        "Ryan Fitzpatrick",
        "TB",
        "NO",
        5000,
        45.28,
        False,
    )
    assert df.row(1, named=True)["dk_pos"] == "DST" and df.row(1, named=True)["name"] == "TB"


# 2024 W5: London NYJ-MIN (9:30) and SNF are excluded -> 10 main-slate games
@pytest.mark.parametrize("season,week,n", [(2026, 13, 11), (2024, 5, 10)])
def test_main_slate_excludes_london(season, week, n):
    pytest.importorskip("nflreadpy")
    from dfs.staging.slate import main_slate_games

    try:
        g = main_slate_games(season, week)
    except Exception as e:
        pytest.skip(f"schedules unavailable: {e}")
    assert g.height == n
    assert (g["gametime"] >= "13:00").all()
