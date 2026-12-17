"""Pre-lock Vegas lines snapshots from ESPN's (unofficial, undocumented) scoreboard endpoint.

Why: nflverse schedule lines are ~closing and have no timestamp (DECISIONS #27). From 2026 W15 on we capture our own
lines with an exact `available_at`, so back-tests can use only what was known before lock.

Each call is ONE request and writes a new timestamped raw file (a snapshot is new data, never a re-fetch):
  data/raw/espn/<YYYY-MM-DD>/scoreboard_<season>_w<week>_<HHMMSSZ>.json (+ .meta.json)
Politeness: one request per call, generic UA, >=1 s spacing (core.http), no retries on 4xx/429.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import polars as pl

from dfs.core.http import fetch
from dfs.core.paths import RAW
from dfs.core.teams import norm_team

URL = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard?seasontype={st}&week={week}&dates={season}"

LINE_COLS = {
    "season": pl.Int32,
    "week": pl.Int32,
    "espn_event_id": pl.Utf8,
    "kickoff_utc": pl.Utf8,
    "home_team": pl.Utf8,
    "away_team": pl.Utf8,
    "provider": pl.Utf8,
    "details": pl.Utf8,
    "spread_home": pl.Float64,
    "total_line": pl.Float64,
    "home_moneyline": pl.Int64,
    "away_moneyline": pl.Int64,
    "spread_home_open": pl.Float64,
    "total_open": pl.Float64,
    "home_moneyline_open": pl.Int64,
    "away_moneyline_open": pl.Int64,
    "status": pl.Utf8,
    "available_at": pl.Utf8,
    "source_file": pl.Utf8,
}


def snapshot(season: int, week: int, seasontype: int = 2, now: datetime | None = None) -> Path:
    now = now or datetime.now(UTC)
    dest = (
        RAW
        / "espn"
        / now.strftime("%Y-%m-%d")
        / f"scoreboard_{season}_w{week:02d}_{now.strftime('%H%M%SZ')}.json"
    )
    return fetch(URL.format(st=seasontype, week=week, season=season), dest)


def _num(x) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _neg(x: float | None) -> float | None:
    return -x if x is not None else None


def _odds(v) -> int | None:
    """American odds string -> int; 'OFF'/blank -> None; 'EVEN' -> 100."""
    if v in (None, "", "OFF"):
        return None
    if v == "EVEN":
        return 100
    try:
        return int(str(v).replace("+", ""))
    except ValueError:
        return None


def _line(v) -> float | None:
    """'-14.5' / '+3' / 'o42.5' / 'u42.5' -> float."""
    return _num(str(v).lstrip("ou")) if v not in (None, "", "OFF") else None


def _get(d: dict, *path):
    for k in path:
        d = d.get(k) if isinstance(d, dict) else None
    return d


def parse(path: Path) -> pl.DataFrame:
    """One row per game. spread_home is from the HOME team's view, nflverse sign (positive = home favoured)."""
    meta_p = Path(str(path) + ".meta.json")
    fetched = json.loads(meta_p.read_text())["fetched_at"] if meta_p.exists() else None
    d = json.loads(Path(path).read_text())
    season = (d.get("season") or {}).get("year")
    week = (d.get("week") or {}).get("number")
    rows = []
    for ev in d.get("events", []):
        comp = (ev.get("competitions") or [{}])[0]
        teams = {c.get("homeAway"): norm_team(c["team"]["abbreviation"]) for c in comp.get("competitors", [])}
        odds = (comp.get("odds") or [None])[0] or {}
        # ESPN "spread" is from the home team's perspective with the betting sign (negative = home favoured)
        sp = _num(odds.get("spread"))
        rows.append(
            {
                "season": season,
                "week": week,
                "espn_event_id": str(ev.get("id")),
                "kickoff_utc": ev.get("date"),
                "home_team": teams.get("home"),
                "away_team": teams.get("away"),
                "provider": (odds.get("provider") or {}).get("name"),
                "details": odds.get("details"),
                "spread_home": -sp if sp is not None else None,
                "total_line": _num(odds.get("overUnder")),
                "home_moneyline": _odds(_get(odds, "moneyline", "home", "close", "odds")),
                "away_moneyline": _odds(_get(odds, "moneyline", "away", "close", "odds")),
                "spread_home_open": _neg(_line(_get(odds, "pointSpread", "home", "open", "line"))),
                "total_open": _line(_get(odds, "total", "over", "open", "line")),
                "home_moneyline_open": _odds(_get(odds, "moneyline", "home", "open", "odds")),
                "away_moneyline_open": _odds(_get(odds, "moneyline", "away", "open", "odds")),
                "status": ((comp.get("status") or ev.get("status") or {}).get("type") or {}).get("name"),
                "available_at": fetched,
                "source_file": str(path),
            }
        )
    return pl.DataFrame(rows, schema=LINE_COLS)


def all_snapshots() -> pl.DataFrame:
    files = sorted((RAW / "espn").glob("*/scoreboard_*.json"))
    parts = [parse(p) for p in files if not p.name.endswith(".meta.json")]
    return pl.concat(parts) if parts else pl.DataFrame(schema=LINE_COLS)


def prelock_lines(snaps: pl.DataFrame) -> pl.DataFrame:
    """Latest snapshot per game taken strictly before that game's kickoff, with a line present."""
    s = snaps.filter(pl.col("total_line").is_not_null() & (pl.col("available_at") < pl.col("kickoff_utc")))
    return s.sort("available_at").group_by("espn_event_id").last()
