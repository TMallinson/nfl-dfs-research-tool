"""Sleeper public API: weekly player projections (Rotowire), 2018+ (DECISIONS #63).

https://api.sleeper.app/projections/nfl/<season>/<week>?season_type=regular&position[]=...
Free, read-only, no auth; robots.txt allows all; Sleeper asks for < 1000 calls/minute (we do <= 1/s, cached,
never re-fetched). Historical weeks return the provider's LAST projection for that week. It has no timestamp,
so for games after the main-slate lock it may include news from after lock (same caveat as nflverse closing
lines, DECISIONS #27). Projected stat lines are converted to DK Classic points (means, without the 300/100-yard
bonuses, which a mean stat line cannot express; the stacking model absorbs the scale).
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import polars as pl

from dfs.core.http import fetch
from dfs.core.paths import DATA
from dfs.core.scoring import DK_CLASSIC
from dfs.core.teams import norm_team

URL = (
    "https://api.sleeper.app/projections/nfl/{season}/{week}?season_type=regular"
    "&position[]=QB&position[]=RB&position[]=WR&position[]=TE&position[]=DEF"
)
RAW = DATA / "raw" / "sleeper"
FIRST_SEASON = 2018


def _cached(season: int, week: int) -> Path | None:
    """Latest cached file for the week: date folder, then a live snapshot's UTC time, sort last."""
    hits = sorted(
        list(RAW.glob(f"*/projections_{season}_w{week}.json"))
        + [
            p for p in RAW.glob(f"*/projections_{season}_w{week}_*.json") if not p.name.endswith(".meta.json")
        ],
        key=lambda p: (p.parent.name, p.name),
    )
    return hits[-1] if hits else None


def download(season: int, week: int, today: date | None = None, live: bool = False) -> Path:
    """Cached GET; a completed week is never re-fetched. live=True takes a NEW timestamped snapshot of the
    current week (run it on Sunday morning, after the 90-minute inactives, so zeros for scratches are in)."""
    if live:
        from datetime import UTC, datetime

        now = datetime.now(UTC)
        dest = RAW / now.date().isoformat() / f"projections_{season}_w{week}_{now:%H%M%SZ}.json"
        return fetch(URL.format(season=season, week=week), dest)
    p = _cached(season, week)
    if p is not None:
        return p
    d = (today or date.today()).isoformat()
    return fetch(URL.format(season=season, week=week), RAW / d / f"projections_{season}_w{week}.json")


def week_frame(season: int, week: int) -> pl.DataFrame | None:
    """Parsed + id-mapped projections from the latest cached file for one week (None if never fetched)."""
    p = _cached(season, week)
    return map_ids(parse(p, season, week)).drop_nulls("player_id") if p is not None else None


def _s(st: dict, k: str) -> float:
    v = st.get(k)
    return float(v) if v is not None else 0.0


def dk_points(st: dict, pos: str, r: dict = DK_CLASSIC) -> float:
    if pos == "DEF":
        pa = st.get("pts_allow")
        tier = 0.0
        if pa is not None:
            for ub, pts in r["dst_pa_tiers"]:
                if float(pa) <= ub:
                    tier = pts
                    break
        return (
            r["dst_sack"] * _s(st, "sack")
            + r["dst_int"] * _s(st, "int")
            + r["dst_fumble_rec"] * _s(st, "fum_rec")
            + r["dst_td"] * (_s(st, "def_td") + _s(st, "def_kr_td") + _s(st, "def_pr_td") + _s(st, "st_td"))
            + r["dst_safety"] * _s(st, "safe")
            + r["dst_blocked_kick"] * _s(st, "blk_kick")
            + tier
        )
    return (
        r["pass_yd"] * _s(st, "pass_yd")
        + r["pass_td"] * _s(st, "pass_td")
        + r["int_thrown"] * _s(st, "pass_int")
        + r["rush_yd"] * _s(st, "rush_yd")
        + r["rush_td"] * _s(st, "rush_td")
        + r["reception"] * _s(st, "rec")
        + r["rec_yd"] * _s(st, "rec_yd")
        + r["rec_td"] * _s(st, "rec_td")
        + r["fumble_lost"] * _s(st, "fum_lost")
        + r["two_pt"] * (_s(st, "pass_2pt") + _s(st, "rush_2pt") + _s(st, "rec_2pt"))
    )


def parse(path: Path, season: int, week: int) -> pl.DataFrame:
    rows = []
    for r in json.loads(Path(path).read_text()):
        st = r.get("stats") or {}
        pos = (r.get("player") or {}).get("position")
        if not st or pos not in ("QB", "RB", "WR", "TE", "DEF"):
            continue
        rows.append(
            {
                "season": season,
                "week": week,
                "sleeper_id": str(r["player_id"]),
                "pos": "DST" if pos == "DEF" else pos,
                "team": norm_team(r.get("team")),
                "opp": norm_team(r.get("opponent")),
                "slp_dk": dk_points(st, pos),
                "slp_ppr": float(st.get("pts_ppr") or 0.0),
                "slp_gp": float(st.get("gp") or 0.0),
                "slp_tgt": float(st.get("rec_tgt") or 0.0),
                "slp_rush_att": float(st.get("rush_att") or 0.0),
                "slp_pass_att": float(st.get("pass_att") or 0.0),
            }
        )
    schema = {
        "season": pl.Int32,
        "week": pl.Int32,
        "sleeper_id": pl.Utf8,
        "pos": pl.Utf8,
        "team": pl.Utf8,
        "opp": pl.Utf8,
    } | {k: pl.Float64 for k in ("slp_dk", "slp_ppr", "slp_gp", "slp_tgt", "slp_rush_att", "slp_pass_att")}
    return pl.DataFrame(rows, schema=schema)


def map_ids(df: pl.DataFrame) -> pl.DataFrame:
    """sleeper_id -> gsis_id via the nflverse ff_playerids crosswalk; DST keeps the team abbreviation."""
    from dfs.ingest import nflverse

    x = (
        nflverse.load("ff_playerids")
        .select(pl.col("sleeper_id").cast(pl.Utf8), "gsis_id")
        .drop_nulls()
        .unique("sleeper_id")
    )
    out = df.join(x, on="sleeper_id", how="left")
    return out.with_columns(
        pl.when(pl.col("pos") == "DST").then(pl.col("team")).otherwise(pl.col("gsis_id")).alias("player_id")
    ).drop("gsis_id")


def load_all(seasons: range, weeks: range = range(1, 19), log=print) -> pl.DataFrame:
    frames = []
    for s in seasons:
        for w in weeks:
            if s < 2021 and w > 17:
                continue
            try:
                p = download(s, w)
            except Exception as e:  # noqa: BLE001 - a missing future week is fine
                log(f"sleeper {s} W{w}: {e}")
                continue
            d = parse(p, s, w)
            if d.height:
                frames.append(d)
    return map_ids(pl.concat(frames))


def persist(df: pl.DataFrame) -> int:
    """Table sleeper_projection. available_at is unknown (no timestamp): treated as each game's kickoff."""
    import duckdb

    from dfs.core.paths import WAREHOUSE

    keep = df.drop_nulls("player_id").unique(["season", "week", "player_id"], keep="first")
    with duckdb.connect(str(WAREHOUSE)) as c:
        c.register("_d", keep.to_arrow())
        c.execute("CREATE OR REPLACE TABLE sleeper_projection AS SELECT * FROM _d")
    return keep.height
