"""Fit the ownership model on every stored contest and predict SE / HS / MME ownership for one slate."""

from __future__ import annotations

import json

import duckdb
import numpy as np
import polars as pl

from dfs.core.paths import WAREHOUSE, new_run_id, utcnow_iso
from dfs.ownership.data import flex_by_segment, load_all, pool_frame
from dfs.ownership.model import FEATURES, MODEL_VERSION, OwnershipModel

OUT_SEGMENTS = {"own_se": "SE", "own_hs": "HS", "own_mme": "MME"}


def fit_all(before_gw: int | None = None) -> OwnershipModel:
    cs, _pools, ct, fl = load_all()
    if before_gw is not None:  # no leakage when predicting a past slate
        ok = set(ct.filter(pl.col("gw") < before_gw)["contest_id"].to_list())
        cs = [c for c in cs if c.contest_id in ok]
    return OwnershipModel().fit(cs, flex_by_segment(fl, {c.contest_id for c in cs}))


def predict(season: int, week: int, source: str = "auto") -> tuple[pl.DataFrame, dict]:
    gw = season * 100 + week
    with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
        live_run = c.execute(
            "SELECT max(run_id) FROM player_projection WHERE season = ? AND week = ?", [season, week]
        ).fetchall()[0][0]
        if source == "auto":
            source = "live" if live_run else "historical"
        proj = None
        if source == "live":
            if not live_run:
                raise SystemExit(f"no `dfs project` run for {season} W{week}")
            proj = c.sql(
                "SELECT player_id, mean AS proj, p_play FROM player_projection WHERE run_id = ?",
                params=[live_run],
            ).pl()
        pool = pool_frame(c, season, week, proj)
    if pool.height == 0:
        raise SystemExit(
            f"no salaried DK pool for {season} W{week}: save DKSalaries.csv and run `dfs ingest week`"
        )
    model = fit_all(before_gw=gw)
    X, pos = pool.select(FEATURES).to_numpy().astype(float), pool["dk_pos"].to_numpy()
    out = pool.select(
        "slate_id", "season", "week", "player_id", "name", "dk_pos", "team", "salary", "proj"
    ).with_columns([pl.Series(k, np.round(model.predict(X, pos, s), 2)) for k, s in OUT_SEGMENTS.items()])
    meta = {
        "run_id": new_run_id("own"),
        "created_at": utcnow_iso(),
        "season": season,
        "week": week,
        "source": source,
        "projection_run_id": live_run if source == "live" else "projection_oos+lock+consensus",
        "model_version": MODEL_VERSION,
        "n_contests": model.n_contests,
        "beta": dict(zip(FEATURES, np.round(model.beta, 4).tolist(), strict=True)),
        "tau": {k: round(v, 3) for k, v in model.tau.items()},
        "flex": model.flex,
    }
    return out.with_columns(pl.lit(meta["run_id"]).alias("run_id")), meta


def save(out: pl.DataFrame, meta: dict) -> None:
    from dfs.staging.build import code_version

    with duckdb.connect(str(WAREHOUSE)) as c:
        c.register("_o", out.to_arrow())
        c.execute("CREATE TABLE IF NOT EXISTS ownership_projection AS SELECT * FROM _o WHERE false")
        c.execute("INSERT INTO ownership_projection BY NAME SELECT * FROM _o")
        c.execute("""CREATE TABLE IF NOT EXISTS run_registry (run_id VARCHAR PRIMARY KEY, kind VARCHAR,
            created_at VARCHAR, code_version VARCHAR, data_snapshot VARCHAR, seed BIGINT, params JSON)""")
        c.execute(
            "INSERT INTO run_registry VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                meta["run_id"],
                "ownership",
                meta["created_at"],
                code_version(),
                meta["projection_run_id"],
                None,
                json.dumps(meta),
            ],
        )
