"""Live (pre-lock) projections for an upcoming week, using the same models as the walk-forward back-test.

Week-t inputs that may not exist yet are handled conservatively:
  * roster: nflverse weekly roster for week t if published, else each team's latest roster (ACT/INA -> candidate)
  * lines: latest ESPN pre-lock snapshot for the game if we have one (DECISIONS #34), else nflverse schedule lines
  * injuries: nflverse week-t report if published, else none (every player treated as healthy: CHECK NEWS)
Distributions use the out-of-sample (mu, y) history stored by the latest projection back-test run.
"""

from __future__ import annotations

from dataclasses import replace

import duckdb
import numpy as np
import polars as pl

from dfs.core.paths import WAREHOUSE, new_run_id, utcnow_iso
from dfs.features import build as F
from dfs.models import projections as P


def _live_inputs(inp: F.Inputs, season: int, week: int) -> tuple[F.Inputs, dict]:
    notes = {}
    has = inp.ros.filter((pl.col("season") == season) & (pl.col("week") == week)).height > 0
    if not has:
        prior = inp.ros.filter((pl.col("season") == season) & (pl.col("week") < week))
        last = prior.group_by("team").agg(pl.col("week").max().alias("_w"))
        carry = prior.join(last, on="team").filter(pl.col("week") == pl.col("_w")).drop("_w")
        carry = carry.with_columns(pl.lit(week, pl.Int32).alias("week"))
        inp = replace(inp, ros=pl.concat([inp.ros, carry], how="vertical_relaxed"))
        notes["roster"] = f"week {week} roster not published: carried forward each team's latest roster"
    if inp.inj.filter((pl.col("season") == season) & (pl.col("week") == week)).height == 0:
        notes["injuries"] = f"no week {week} injury report yet: everyone treated as healthy"
    # ESPN pre-lock lines override nflverse lines for this week where available
    try:
        from dfs.ingest import espn_lines

        snaps = espn_lines.all_snapshots().filter((pl.col("season") == season) & (pl.col("week") == week))
        pre = espn_lines.prelock_lines(snaps)
    except Exception:  # noqa: BLE001
        pre = pl.DataFrame()
    if pre.height:
        home = pre.select(
            pl.col("home_team").alias("team"), "spread_home", "total_line", pl.lit(True).alias("_h")
        )
        away = pre.select(
            pl.col("away_team").alias("team"), "spread_home", "total_line", pl.lit(False).alias("_h")
        )
        ln = pl.concat([home, away]).rename({"total_line": "_tot", "spread_home": "_sp"})
        tg = (
            inp.tg.join(ln, on="team", how="left")
            .with_columns(
                pl.when(
                    (pl.col("season") == season) & (pl.col("week") == week) & pl.col("_tot").is_not_null()
                )
                .then(pl.col("_tot"))
                .otherwise(pl.col("total_line"))
                .alias("total_line"),
                pl.when((pl.col("season") == season) & (pl.col("week") == week) & pl.col("_sp").is_not_null())
                .then(pl.col("_sp"))
                .otherwise(pl.col("spread_line"))
                .alias("spread_line"),
            )
            .with_columns(
                pl.when(
                    (pl.col("season") == season) & (pl.col("week") == week) & pl.col("_tot").is_not_null()
                )
                .then(
                    pl.when(pl.col("is_home"))
                    .then((pl.col("total_line") + pl.col("spread_line")) / 2)
                    .otherwise((pl.col("total_line") - pl.col("spread_line")) / 2)
                )
                .otherwise(pl.col("implied"))
                .alias("implied"),
            )
            .drop("_tot", "_sp", "_h")
        )
        inp = replace(inp, tg=tg)
        notes["lines"] = f"ESPN pre-lock snapshot ({pre['available_at'].max()}) for {pre.height} games"
    else:
        notes["lines"] = "nflverse schedule lines (no ESPN snapshot for this week)"
    return inp, notes


def _pools(t: int) -> dict:
    with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
        tabs = {r[0] for r in c.execute("SHOW TABLES").fetchall()}
        if "projection_oos" not in tabs:
            raise RuntimeError("no projection back-test stored: run `dfs backtest projections` first")
        d = c.sql(
            "SELECT pos, mu_active, coalesce(mu_raw, mu_active) AS mu_raw, y FROM projection_oos "
            "WHERE model = 'M1' AND gw < ? AND played = 1 "
            "AND run_id = (SELECT max(run_id) FROM projection_oos)",
            params=[t],
        ).pl()
    out = {}
    for name, f in (("player", pl.col("pos") != "DST"), ("dst", pl.col("pos") == "DST")):
        x = d.filter(f)
        out[name] = (x["pos"].to_numpy(), x["mu_active"].to_numpy(), x["y"].to_numpy())
    with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
        rc = c.sql(
            "SELECT role, p_raw, mu_raw, played, y FROM projection_oos WHERE model = 'M1' AND pos <> 'DST' "
            "AND gw < ? AND role IS NOT NULL AND run_id = (SELECT max(run_id) FROM projection_oos)",
            params=[t],
        ).pl()
    out["role_cal"] = tuple(rc[k].to_numpy() for k in ("role", "p_raw", "mu_raw", "played", "y"))
    dd = d.filter(pl.col("pos") == "DST")
    out["dst_cal"] = P.dst_calibration(dd["mu_raw"].to_numpy(), dd["y"].to_numpy())
    return out


def project_week(
    season: int, week: int, seed: int = 20261215, persist: bool = True
) -> tuple[pl.DataFrame, dict]:
    t = season * 100 + week
    inp, notes = _live_inputs(F.load_inputs(), season, week)
    tw = F.build_team_week(inp)
    pw = F.build_player_week(inp, tw).with_columns(pl.col("fam").replace_strict(P.POS_CODE).alias("pos_code"))
    done = pl.col("game_done")
    coef = P.fit_team_volume(tw.filter((pl.col("gw") < t) & done))
    tr = P.add_structural(P.add_team_volume(pw.filter((pl.col("gw") < t) & done), coef))
    te = P.add_structural(P.add_team_volume(pw.filter((pl.col("gw") == t) & ~done), coef))
    if te.height == 0:
        raise RuntimeError(f"no unplayed games found for {season} W{week}")
    X = P._X(te, P.PLAYER_FEATURES)
    p_raw = P.fit_play(tr, seed).predict_proba(X)[:, 1]
    mu_raw = P.fit_points(tr, seed).predict(X)
    pools = _pools(t)
    roles = P.depth_role(te.with_columns(pl.Series("_s", p_raw * mu_raw)), "_s").to_numpy()
    p_play, mu_a = P.RoleCalibrator(*pools["role_cal"]).apply(roles, p_raw, mu_raw)
    q = P.mixture_quantiles(p_play, P.NearestOutcomes(*pools["player"]).quantiles(te["fam"].to_numpy(), mu_a))
    names = (
        inp.ros.filter((pl.col("season") == season) & (pl.col("week") == week))
        .select("player_id", pl.col("position").alias("nfl_pos"))
        .unique("player_id")
    )
    from dfs.ingest import nflverse

    pn = nflverse.load("players").select(
        pl.col("gsis_id").alias("player_id"), pl.col("display_name").alias("name")
    )
    players = (
        te.select(
            "season",
            "week",
            "player_id",
            "team",
            "opp",
            pl.col("fam").alias("pos"),
            "inj_q",
            "inj_doubtful",
            "inj_out",
            "implied",
            "team_spread",
        )
        .with_columns(
            pl.Series("p_play", p_play),
            pl.Series("mu_active", mu_a),
            pl.Series("mean", p_play * mu_a),
            *[pl.Series(k, q[:, int(np.argmin(abs(P.TAUS - v)))]) for k, v in _QS.items()],
        )
        .join(pn, on="player_id", how="left")
        .join(names, on="player_id", how="left")
    )

    dst = F.dst_frame(tw)
    dtr, dte = (
        dst.filter((pl.col("gw") < t) & done & pl.col("y").is_not_null()),
        dst.filter((pl.col("gw") == t) & ~done),
    )
    a, b = pools["dst_cal"]
    mu_d = a + b * P.fit_dst(dtr, seed).predict(P._X(dte, P.DST_FEATURES))
    qd = P.NearestOutcomes(*pools["dst"]).quantiles(np.array(["DST"] * dte.height), mu_d)
    dsts = dte.select(
        "season",
        "week",
        pl.col("team").alias("player_id"),
        "team",
        "opp",
        pl.lit("DST").alias("pos"),
        "implied",
        "team_spread",
    ).with_columns(
        pl.lit(1.0).alias("p_play"),
        pl.Series("mu_active", mu_d),
        pl.Series("mean", mu_d),
        *[pl.Series(k, qd[:, int(np.argmin(abs(P.TAUS - v)))]) for k, v in _QS.items()],
        pl.col("team").alias("name"),
    )
    out = pl.concat([players, dsts], how="diagonal_relaxed")
    out, cons_note = _consensus(out, season, week, t)
    notes["consensus"] = cons_note
    out = out.sort("mean", descending=True)
    run = {
        "run_id": new_run_id("proj"),
        "kind": "projection_live",
        "season": season,
        "week": week,
        "model_version": P.MODEL_VERSION,
        "seed": seed,
        "notes": notes,
        "created_at": utcnow_iso(),
    }
    if persist:
        _persist(out.with_columns(pl.lit(run["run_id"]).alias("run_id")), run)
    return out, run


def _consensus(out: pl.DataFrame, season: int, week: int, t: int) -> tuple[pl.DataFrame, str]:
    """Blend with the latest Sleeper snapshot for the week (DECISIONS #63); recompute quantiles from the
    consensus's own error history. No snapshot -> unchanged (run `dfs ingest sleeper --live` first)."""
    from dfs.backtest.consensus import fit_history
    from dfs.ingest import sleeper

    slp = sleeper.week_frame(season, week)
    if slp is None:
        return out, "no Sleeper snapshot: model-only projections"
    model, pool = fit_history(t)
    d = out.join(slp.select("player_id", "slp_dk"), on="player_id", how="left").with_columns(
        pl.col("p_play").alias("p_lock"),
        pl.col("mu_active").alias("mu_lock"),
        pl.col("mean").alias("our_mean"),
    )
    d = model.apply(d)
    if pool is not None:
        no = P.NearestOutcomes(pool["pos"].to_numpy(), pool["mu_active"].to_numpy(), pool["y"].to_numpy())
        q = P.mixture_quantiles(
            d["p_play"].to_numpy(), no.quantiles(d["pos"].to_numpy(), d["mu_cons"].to_numpy())
        )
        d = d.with_columns(*[pl.Series(k, q[:, int(np.argmin(abs(P.TAUS - v)))]) for k, v in _QS.items()])
    d = d.with_columns(
        pl.col("mean").alias("mean_model"),
        pl.col("mean_cons").alias("mean"),
        pl.col("mu_cons").alias("mu_active"),
    ).drop("p_lock", "mu_lock", "our_mean", "mean_cons", "mu_cons")
    return d, f"consensus with Sleeper ({d['slp_dk'].is_not_null().sum()} players matched)"


_QS = {"q10": 0.10, "q25": 0.25, "q50": 0.50, "q75": 0.75, "q85": 0.85, "q90": 0.90, "q95": 0.95, "q99": 0.99}


def _persist(df: pl.DataFrame, run: dict) -> None:
    import json

    from dfs.core.db import append
    from dfs.staging.build import code_version

    with duckdb.connect(str(WAREHOUSE)) as c:
        append(c, "player_projection", df)  # new columns (e.g. consensus slp_dk) are added
        c.execute("""CREATE TABLE IF NOT EXISTS run_registry (run_id VARCHAR PRIMARY KEY, kind VARCHAR,
            created_at VARCHAR, code_version VARCHAR, data_snapshot VARCHAR, seed BIGINT, params JSON)""")
        c.execute(
            "INSERT INTO run_registry VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                run["run_id"],
                run["kind"],
                run["created_at"],
                code_version(),
                json.dumps(run["notes"]),
                run["seed"],
                json.dumps(run),
            ],
        )
