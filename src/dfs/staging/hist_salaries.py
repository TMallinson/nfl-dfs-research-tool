"""Stage historical DK salaries into one main-slate table: dk_salary_hist.

Per (season, week) the best available source wins:
  1. a DKSalaries.csv whose games == the nflverse main slate          (source_kind = dk_csv_main)
  2. a DKSalaries.csv that contains the main slate plus other games   (dk_csv_superset, rows filtered)
  3. RotoGuru "all week" salaries filtered to main-slate teams          (rotoguru)
Showdown files (CPT/MVP roster positions) and partial slates are never used.
Season/week are derived from Game Info dates matched to nflverse schedules, never from file names.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import duckdb
import polars as pl

from dfs.core.paths import RAW, WAREHOUSE, new_run_id, utcnow_iso
from dfs.ingest import nflverse, rotoguru
from dfs.ingest.dk_salaries import read_dk_salaries_csv
from dfs.staging.slate import main_slate_games

# pool_complete=False: RotoGuru lists only players who played, so inactive/late-scratched players are missing
# (a mild hindsight leak for slate-pool back-tests; salaries themselves match DK exactly, see DATA_SOURCES.md).
OUT_COLS = [
    "season",
    "week",
    "name",
    "dk_pos",
    "team",
    "opp",
    "salary",
    "dk_id",
    "dk_points",
    "source",
    "source_kind",
    "source_file",
    "pool_complete",
]


def classify_file(path: Path, sched: pl.DataFrame) -> dict:
    df = read_dk_salaries_csv(path)
    info: dict = {"path": path, "rows": df.height, "df": df}
    if df["roster_positions"].str.contains("CPT|MVP").any():
        return info | {"kind": "showdown"}
    games = df.filter(pl.col("game_date").is_not_null()).select("game_key", "game_date").unique()
    if games.is_empty():
        return info | {"kind": "unknown"}
    m = games.join(
        sched.select(
            pl.format("{}@{}", "away_team", "home_team").alias("game_key"),
            pl.col("gameday").alias("game_date"),
            "season",
            "week",
        ),
        on=["game_key", "game_date"],
        how="left",
    )
    if m["week"].null_count() == m.height:
        return info | {"kind": "unmatched"}
    season, week = Counter(zip(m["season"], m["week"], strict=True)).most_common(1)[0][0]
    main = set(main_slate_games(season, week)["game_key"])
    have = set(games["game_key"])
    if not main:
        return info | {"kind": "no_main_slate", "season": season, "week": week}  # playoffs etc.
    kind = (
        "dk_csv_main"
        if have == main
        else "dk_csv_superset"
        if have > main
        else "partial"
        if have < main
        else "other"
    )
    return info | {
        "kind": kind,
        "season": season,
        "week": week,
        "n_games": len(have),
        "n_main": len(main),
        "main_games": main,
    }


def _schedules(seasons) -> pl.DataFrame:
    return pl.concat([nflverse.load("schedules", s) for s in seasons], how="vertical_relaxed")


def github_files() -> list[Path]:
    return sorted(p for p in (RAW / "github").rglob("*.csv") if p.is_file())


def build(include_rotoguru: bool = True) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Return (dk_salary_hist, file_report)."""
    files = github_files()
    sched = _schedules(range(2014, 2026))
    infos = [classify_file(p, sched) for p in files]
    report = pl.DataFrame(
        [
            {
                k: (str(v) if k == "path" else v)
                for k, v in i.items()
                if k in ("path", "rows", "kind", "season", "week", "n_games", "n_main")
            }
            for i in infos
        ]
    )
    picked: dict[tuple[int, int], dict] = {}
    rank = {"dk_csv_main": 0, "dk_csv_superset": 1}
    for i in infos:
        if i["kind"] in rank:
            key = (i["season"], i["week"])
            if key not in picked or rank[i["kind"]] < rank[picked[key]["kind"]]:
                picked[key] = i
    parts = []
    for (season, week), i in sorted(picked.items()):
        src = "tidyDK" if "tidyDK" in str(i["path"]) else "pureslurp"
        df = i["df"].filter(pl.col("game_key").is_in(list(i["main_games"])))
        parts.append(
            df.select(
                pl.lit(season).alias("season"),
                pl.lit(week).alias("week"),
                "name",
                "dk_pos",
                "team",
                "opp",
                "salary",
                "dk_id",
                pl.lit(None, pl.Float64).alias("dk_points"),
                pl.lit(src).alias("source"),
                pl.lit(i["kind"]).alias("source_kind"),
                pl.lit(str(i["path"].relative_to(RAW))).alias("source_file"),
            )
        )
    if include_rotoguru:
        rg = rotoguru.load_all()
        for (season, week), g in rg.group_by(["season", "week"], maintain_order=True):
            if (season, week) in picked:
                continue
            main = main_slate_games(season, week)
            teams = set(main["away_team"]) | set(main["home_team"])
            opp_of = dict(zip(main["away_team"], main["home_team"], strict=True)) | dict(
                zip(main["home_team"], main["away_team"], strict=True)
            )
            g = g.with_columns(
                pl.col("team").replace_strict(opp_of, default=None).alias("opp")
            )  # RG has "-" opps
            parts.append(
                g.filter(pl.col("team").is_in(list(teams))).select(
                    pl.col("season").cast(pl.Int64),
                    pl.col("week").cast(pl.Int64),
                    "name",
                    "dk_pos",
                    "team",
                    "opp",
                    "salary",
                    pl.lit(None, pl.Int64).alias("dk_id"),
                    "dk_points",
                    pl.lit("rotoguru").alias("source"),
                    pl.lit("rotoguru").alias("source_kind"),
                    pl.lit(f"rotoguru/dk/{season}_w{week:02d}.html").alias("source_file"),
                )
            )
    hist = (
        pl.concat(
            [
                p.with_columns(
                    pl.col("season").cast(pl.Int64),
                    pl.col("week").cast(pl.Int64),
                    (pl.col("source") != "rotoguru").alias("pool_complete"),
                )
                for p in parts
            ]
        ).select(OUT_COLS)
        if parts
        else pl.DataFrame()
    )
    return hist, report


def persist(hist: pl.DataFrame) -> str:
    run_id = new_run_id("dk_salary_hist")
    con = duckdb.connect(str(WAREHOUSE))
    try:
        con.begin()
        con.register(
            "_h",
            hist.with_columns(
                pl.lit(run_id).alias("run_id"), pl.lit(utcnow_iso()).alias("built_at")
            ).to_arrow(),
        )
        con.execute("CREATE OR REPLACE TABLE dk_salary_hist AS SELECT * FROM _h")
        con.commit()
    finally:
        con.close()
    return run_id
