"""DraftKings salary sources -> one common slate-player schema.

Sources (all user-exported; we never script against DK — see docs/DECISIONS.md 2026-12-13):
  * DKSalaries.csv (lobby "Export to CSV")
  * draftables JSON saved by the user from their browser

Common schema (SLATE_SCHEMA): dk_id, name, dk_pos, roster_positions, salary, team, opp, game_key, is_home,
game_date (YYYY-MM-DD), game_time (24h ET "13:00"). Game fields are null for "Postponed"/blank Game Info.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import polars as pl

from dfs.core.teams import norm_team

SLATE_SCHEMA = {
    "dk_id": pl.Int64,
    "name": pl.Utf8,
    "dk_pos": pl.Utf8,
    "roster_positions": pl.Utf8,
    "salary": pl.Int64,
    "team": pl.Utf8,
    "opp": pl.Utf8,
    "game_key": pl.Utf8,
    "is_home": pl.Boolean,
    "game_date": pl.Utf8,
    "game_time": pl.Utf8,
}

_GAME_RE = re.compile(
    r"^(?P<away>[A-Z]{2,3})@(?P<home>[A-Z]{2,3})"
    r"(?:\s+(?P<m>\d\d)/(?P<d>\d\d)/(?P<y>\d{4})\s+(?P<hh>\d\d):(?P<mm>\d\d)(?P<ap>[AP]M))?"
)


def parse_game_info(game_info: str | None, team: str) -> dict:
    """'LV@CAR 09/13/2020 01:00PM ET' -> opp, game_key, is_home, game_date, game_time (24h ET)."""
    m = _GAME_RE.match((game_info or "").strip())
    if not m:
        return {"opp": None, "game_key": None, "is_home": None, "game_date": None, "game_time": None}
    away, home = norm_team(m["away"]), norm_team(m["home"])
    date = time = None
    if m["y"]:
        date = f"{m['y']}-{m['m']}-{m['d']}"
        h = int(m["hh"]) % 12 + (12 if m["ap"] == "PM" else 0)
        time = f"{h:02d}:{m['mm']}"
    return {
        "opp": home if team == away else away,
        "game_key": f"{away}@{home}",
        "is_home": team == home,
        "game_date": date,
        "game_time": time,
    }


def _roster_positions(raw: str | None, pos: str) -> str:
    """Post-lock exports write Roster Position as "/"; infer the Classic slots from the position."""
    raw = (raw or "").strip()
    if any(ch.isalpha() for ch in raw):
        return raw
    return f"{pos}/FLEX" if pos in ("RB", "WR", "TE") else pos


def read_dk_salaries_csv(path: Path) -> pl.DataFrame:
    df = pl.read_csv(path, infer_schema_length=0)
    rows = []
    for r in df.iter_rows(named=True):
        if not (r.get("ID") or "").strip():  # some saved files carry trailing ",,,,,,,,0" padding rows
            continue
        if (r.get("TeamAbbrev") or "").strip().upper() in ("", "FA"):  # free agents listed without a game
            continue
        team = norm_team(r["TeamAbbrev"])
        g = parse_game_info(r.get("Game Info"), team)
        rows.append(
            {
                "dk_id": int(r["ID"]),
                "name": r["Name"].strip(),
                "dk_pos": r["Position"],
                "roster_positions": _roster_positions(r.get("Roster Position"), r["Position"]),
                "salary": int(r["Salary"]),
                "team": team,
                **g,
            }
        )
    return pl.DataFrame(rows, schema=SLATE_SCHEMA)


def read_draftables_json(path: Path) -> pl.DataFrame:
    """Parse a user-saved api.draftkings.com draftgroups/.../draftables response.

    NOTE: written against the publicly documented response shape; verify on the first real file.
    """
    data = json.loads(Path(path).read_text())
    comps = {c["competitionId"]: c for c in data.get("competitions", [])}
    seen: set[int] = set()
    rows = []
    for d in data["draftables"]:
        pid = d["playerId"] if d["position"] != "DST" else d["playerDkId"]
        # Classic draftables can repeat a player once per roster slot: keep one row per player.
        if pid in seen or d.get("isDisabled"):
            continue
        seen.add(pid)
        team = norm_team(d["teamAbbreviation"])
        comp = comps.get(d.get("competition", {}).get("competitionId"))
        game_key = opp = is_home = None
        if comp:
            away, home = (
                norm_team(comp["awayTeam"]["teamAbbreviation"]),
                norm_team(comp["homeTeam"]["teamAbbreviation"]),
            )
            game_key, opp, is_home = f"{away}@{home}", (home if team == away else away), team == home
        rows.append(
            {
                "dk_id": int(d["draftableId"]),
                "name": d["displayName"].strip(),
                "dk_pos": d["position"],
                "roster_positions": d["position"],
                "salary": int(d["salary"]),
                "team": team,
                "opp": opp,
                "game_key": game_key,
                "is_home": is_home,
                "_pid": pid,
            }
        )
    df = pl.DataFrame(rows).drop("_pid")
    return df.select(list(SLATE_SCHEMA)).cast(SLATE_SCHEMA)  # type: ignore[arg-type]
