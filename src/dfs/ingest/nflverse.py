"""Cached nflverse loaders (via nflreadpy).

Every download is written once to data/raw/nflverse/<snapshot_date>/<dataset>_<season>.parquet
with a .meta.json sidecar. Never-refetch policy (docs/DECISIONS.md #33):
* completed seasons (< current_season()) are immutable: ANY cached snapshot is reused;
* the current season / season-less datasets: the latest cached snapshot is reused unless refresh=True, which
  fetches today's snapshot once (a later call the same day reads it back);
* snapshot_date pins an exact snapshot (reproducible runs); a past snapshot is never refetched.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date

import polars as pl

from dfs.core.paths import RAW, utcnow_iso
from dfs.core.teams import _ALIASES

# nflverse keeps historical abbreviations in old seasons (STL, OAK, SD); we canonicalize to current franchises
# ON READ (the raw cache stays untouched). See docs/DECISIONS.md #22.
TEAM_COLS = (
    "away_team",
    "home_team",
    "team",
    "recent_team",
    "opponent_team",
    "posteam",
    "defteam",
    "club_code",
)


def normalize_teams(df: pl.DataFrame) -> pl.DataFrame:
    cols = [c for c in TEAM_COLS if c in df.columns and df.schema[c] == pl.Utf8]
    return df.with_columns(pl.col(c).replace(_ALIASES) for c in cols) if cols else df


_LOADERS: dict[str, str] = {
    "schedules": "load_schedules",
    "rosters": "load_rosters",
    "rosters_weekly": "load_rosters_weekly",
    "player_stats": "load_player_stats",
    "team_stats": "load_team_stats",
    "pbp": "load_pbp",
    "snap_counts": "load_snap_counts",
    "injuries": "load_injuries",
    "ff_playerids": "load_ff_playerids",
    "ff_opportunity": "load_ff_opportunity",
    "depth_charts": "load_depth_charts",
    "players": "load_players",
    "ftn_charting": "load_ftn_charting",
}


def current_season(today: date | None = None) -> int:
    t = today or date.today()
    return t.year if t.month >= 3 else t.year - 1


def cached_snapshots(dataset: str, season: int | None = None) -> list[str]:
    stem = f"{dataset}_{season}" if season is not None else dataset
    return sorted(p.parent.name for p in (RAW / "nflverse").glob(f"*/{stem}.parquet"))


def load(
    dataset: str, season: int | None = None, snapshot_date: str | None = None, refresh: bool = False
) -> pl.DataFrame:
    stem = f"{dataset}_{season}" if season is not None else dataset
    today = date.today().isoformat()
    if snapshot_date is None:
        have = cached_snapshots(dataset, season)
        # completed seasons are immutable; current season: latest snapshot unless refresh
        snapshot_date = have[-1] if have and not refresh else today
    path = RAW / "nflverse" / snapshot_date / f"{stem}.parquet"
    if path.exists():
        return normalize_teams(pl.read_parquet(path))
    if snapshot_date != today:
        raise FileNotFoundError(f"no cached snapshot {path}; cannot refetch a past snapshot")
    d = path.parent
    import nflreadpy as nfl

    fn: Callable = getattr(nfl, _LOADERS[dataset])
    df = fn([season]) if season is not None else fn()
    d.mkdir(parents=True, exist_ok=True)
    df.write_parquet(path)
    meta = {
        "dataset": dataset,
        "season": season,
        "fetched_at": utcnow_iso(),
        "rows": df.height,
        "source": f"nflreadpy.{_LOADERS[dataset]}",
        "licence": "nflverse data CC-BY 4.0",
    }
    path.with_suffix(".meta.json").write_text(json.dumps(meta, indent=2))
    return normalize_teams(df)
