"""`dfs ingest week`: pick up the user's weekly DK exports, refresh current-season nflverse data, rebuild marts.

Contest -> week assignment: a contest's `<id>_contest.json` start time is matched to the NFL week whose REG-season
games fall on that ET calendar date (DECISIONS #35). Contest CSVs without a JSON are assigned to the --week given
on the command line, but only if they are not already in the warehouse (never silently re-labelled).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb
import polars as pl

from dfs.core.paths import USER, WAREHOUSE
from dfs.ingest import nflverse
from dfs.ingest.dk_contest_json import read_contest_json

WEEKLY_DATASETS = [
    "schedules",
    "player_stats",
    "team_stats",
    "pbp",
    "rosters_weekly",
    "snap_counts",
    "injuries",
]
ET = ZoneInfo("America/New_York")
CSV_RE = re.compile(r"contest-standings-(\d+)\.csv$")


@dataclass
class WeekPlan:
    season: int
    week: int
    salary_file: Path | None
    contests: dict[int, list[Path]] = field(default_factory=dict)  # week -> standings CSVs
    skipped: list[str] = field(default_factory=list)


def contest_week(start_utc: str, sched: pl.DataFrame) -> tuple[int, int] | None:
    """DK contestStartTime (UTC ISO) -> (season, week) of the REG games played that ET day."""
    t = datetime.strptime(start_utc[:19], "%Y-%m-%dT%H:%M:%S").replace(
        tzinfo=UTC
    )  # DK: ...T18:00:00.0000000Z
    day = t.astimezone(ET).date().isoformat()
    hit = (
        sched.filter((pl.col("gameday") == day) & (pl.col("game_type") == "REG"))
        .select("season", "week")
        .unique()
    )
    return (int(hit["season"][0]), int(hit["week"][0])) if hit.height == 1 else None


def _known_contests() -> set[int]:
    if not WAREHOUSE.exists():
        return set()
    with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
        tabs = {r[0] for r in c.execute("SHOW TABLES").fetchall()}
        return (
            {r[0] for r in c.execute("SELECT contest_id FROM contest").fetchall()}
            if "contest" in tabs
            else set()
        )


def plan_week(season: int, week: int) -> WeekPlan:
    sal = USER / "salaries" / f"{season}_w{week}_main.csv"
    plan = WeekPlan(season, week, sal if sal.exists() else None)
    sched = nflverse.load("schedules", season)
    known = _known_contests()
    for csv in sorted((USER / "contests").glob("contest-standings-*.csv")):
        m = CSV_RE.search(csv.name)
        if not m:
            continue
        cid = int(m.group(1))
        if csv.stat().st_size == 0:
            plan.skipped.append(f"{csv.name}: 0 bytes (DK keeps standings ~10 days)")
            continue
        js = csv.parent / f"{cid}_contest.json"
        if js.exists():
            wk = contest_week(read_contest_json(js)["contest_start_utc"], sched)
            if wk is None or wk[0] != season:
                plan.skipped.append(f"{csv.name}: contest date is not a {season} REG week")
                continue
            if wk[1] != week and cid in known:
                continue  # another week's contest, already stored
            plan.contests.setdefault(wk[1], []).append(csv)
        elif cid in known:
            continue
        else:
            plan.skipped.append(
                f"{csv.name}: no {cid}_contest.json, assumed W{week} (save the JSON to be sure)"
            )
            plan.contests.setdefault(week, []).append(csv)
    return plan


def refresh_nflverse(season: int, log=print) -> None:
    for ds in WEEKLY_DATASETS:
        df = nflverse.load(ds, season, refresh=True)
        log(f"nflverse {ds} {season}: {df.height:,} rows")
