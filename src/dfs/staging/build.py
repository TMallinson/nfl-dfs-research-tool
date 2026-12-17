"""Build all warehouse marts in one transaction and record the run (golden rule 2: reproducible numbers)."""

from __future__ import annotations

import json
import re
import subprocess
from importlib.metadata import version

import duckdb
import polars as pl

from dfs.core.paths import ROOT, USER, WAREHOUSE, new_run_id, utcnow_iso
from dfs.ingest import nflverse
from dfs.staging import marts
from dfs.staging.idmap import map_salary_history

SEASONS = list(range(2014, nflverse.current_season() + 1))
USER_SAL = re.compile(r"^(\d{4})_w(\d{1,2})_main(?:\.csv|_draftables\.json)$")


def code_version() -> str:
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True
        )
        dirty = subprocess.run(
            ["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True
        ).stdout
        tag = sha.stdout.strip() if sha.returncode == 0 else "no-commits"
        return f"dfs {version('dfs')} git:{tag}{'+dirty' if dirty.strip() else ''}"
    except Exception:  # noqa: BLE001
        return f"dfs {version('dfs')}"


def _snapshots(datasets: list[str], seasons: list[int]) -> dict:
    return {
        ds: {str(y): (nflverse.cached_snapshots(ds, y) or [None])[-1] for y in seasons} for ds in datasets
    } | {"ff_playerids": (nflverse.cached_snapshots("ff_playerids") or [None])[-1]}


def user_salary_files() -> list[tuple[int, int, object]]:
    out = []
    for p in sorted((USER / "salaries").glob("*")):
        m = USER_SAL.match(p.name)
        if m:
            out.append((int(m.group(1)), int(m.group(2)), p))
    return out


def _write(con, name: str, df: pl.DataFrame, run_id: str) -> None:
    df = df.with_columns(pl.lit(run_id).alias("run_id"))
    con.register("_df", df.to_arrow())
    con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM _df")
    con.unregister("_df")


def build_all(seasons: list[int] | None = None, log=print) -> dict:
    seasons = seasons or SEASONS
    run_id = new_run_id("marts")
    log(f"run {run_id}: seasons {seasons[0]}-{seasons[-1]}")
    game = marts.build_game(seasons)
    log(f"game {game.height:,}")
    tg = marts.build_team_game(seasons, game)
    log(f"team_game {tg.height:,}")
    pg = marts.build_player_game(seasons, game)
    log(f"player_game {pg.height:,}")
    inj = marts.build_injury_report(seasons)
    log(f"injury_report {inj.height:,}")

    with duckdb.connect(str(WAREHOUSE)) as con:
        tabs = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
        hist = con.sql("SELECT * FROM dk_salary_hist").pl() if "dk_salary_hist" in tabs else None
        own = marts.build_player_ownership(con)
    sal_parts = []
    if hist is not None:
        sal_parts.append(map_salary_history(hist.filter(pl.col("season").is_in(seasons))))
    user_files = user_salary_files()
    for y, w, p in user_files:
        if y in seasons:
            sal_parts.append(marts.map_user_salaries(y, w, p))
    sal = pl.concat(sal_parts, how="diagonal_relaxed") if sal_parts else None
    sp = marts.build_slate_player(sal, game, pg, tg) if sal is not None else None
    slate = marts.build_slate(sp, game) if sp is not None else None
    if sp is not None:
        log(
            f"slate_player {sp.height:,} rows in {slate.height} slates; unmapped {sp['player_id'].is_null().sum():,}"
        )

    tables = {"game": game, "team_game": tg, "player_game": pg, "injury_report": inj}
    if sal is not None:
        tables |= {
            "player_map": sal.select(
                "source", "season", "week", "name", "team", "dk_pos", "dk_id", "gsis_id", "method", "score"
            ),
            "slate_player": sp,
            "slate": slate,
        }
    if own is not None:
        tables["player_ownership"] = own
    params = {
        "seasons": seasons,
        "nflverse_snapshots": _snapshots(
            ["schedules", "player_stats", "pbp", "snap_counts", "rosters_weekly", "injuries"], seasons
        ),
        "user_salary_files": [str(p) for _, _, p in user_files],
        "rows": {k: v.height for k, v in tables.items()},
    }
    with duckdb.connect(str(WAREHOUSE)) as con:
        con.begin()
        try:
            for name, df in tables.items():
                _write(con, name, df, run_id)
            con.execute("""CREATE TABLE IF NOT EXISTS run_registry (run_id VARCHAR PRIMARY KEY, kind VARCHAR,
                created_at VARCHAR, code_version VARCHAR, data_snapshot VARCHAR, seed BIGINT, params JSON)""")
            con.execute(
                "INSERT INTO run_registry VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    run_id,
                    "marts",
                    utcnow_iso(),
                    code_version(),
                    json.dumps(params["nflverse_snapshots"]),
                    None,
                    json.dumps(params),
                ],
            )
            con.commit()
        except Exception:
            con.rollback()
            raise
    log(f"wrote {', '.join(tables)}")
    return {"run_id": run_id, **params}
