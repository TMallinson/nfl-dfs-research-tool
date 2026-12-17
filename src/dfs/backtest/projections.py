"""Walk-forward projection back-test: for every week t, fit on weeks < t, predict week t, score it.

Outputs one row per (player-week or DST-week, model) with the mean, a few quantiles, CRPS, randomised PIT and
interval hits. Conditional distributions use only OUT-OF-SAMPLE predictions from earlier weeks (pools grow as
the loop advances), so no week is scored with anything fitted on its own outcomes.
"""

from __future__ import annotations

import time

import numpy as np
import polars as pl

from dfs.backtest.metrics import crps, interval_hit, pit
from dfs.models import projections as P

KEEP_Q = {
    "q05": 0.05,
    "q10": 0.10,
    "q25": 0.25,
    "q50": 0.50,
    "q75": 0.75,
    "q85": 0.85,
    "q90": 0.90,
    "q95": 0.95,
    "q99": 0.99,
}
MIN_POOL = 200


def _qidx(t: float) -> int:
    return int(np.argmin(abs(P.TAUS - t)))


def score_rows(
    meta: pl.DataFrame,
    model: str,
    mean: np.ndarray,
    q: np.ndarray,
    y: np.ndarray,
    rng: np.random.Generator,
    extra: dict | None = None,
) -> pl.DataFrame:
    ok = ~np.isnan(q).any(axis=1)
    cols = {
        "model": [model] * len(y),
        "mean": mean,
        "y": y,
        "crps": np.where(ok, crps(y, np.nan_to_num(q)), np.nan),
        "pit": np.where(ok, pit(y, np.nan_to_num(q), rng), np.nan),
        "hit80": np.where(ok, interval_hit(y, q, 0.10, 0.90), np.nan),
        "hit50": np.where(ok, interval_hit(y, q, 0.25, 0.75), np.nan),
    } | {k: q[:, _qidx(t)] for k, t in KEEP_Q.items()}
    for k, v in (extra or {}).items():
        cols[k] = v
    return pl.concat([meta, pl.DataFrame(cols)], how="horizontal")


def climatology(pos_hist: np.ndarray, y_hist: np.ndarray, pos: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    q = np.full((len(pos), len(P.TAUS)), np.nan)
    m = np.full(len(pos), np.nan)
    for p in np.unique(pos):
        h = y_hist[pos_hist == p]
        if len(h) >= MIN_POOL:
            q[pos == p] = np.quantile(h, P.TAUS)
            m[pos == p] = h.mean()
    return m, q


def _pool_q(pool: dict, pos: np.ndarray, mu: np.ndarray) -> np.ndarray:
    if not pool["pos"]:
        return np.full((len(mu), len(P.TAUS)), np.nan)
    pp, pm, py = (np.concatenate(pool[k]) for k in ("pos", "mu", "y"))
    q = P.NearestOutcomes(pp, pm, py).quantiles(pos, mu)
    counts = {p: (pp == p).sum() for p in np.unique(pos)}
    q[np.array([counts.get(p, 0) < MIN_POOL for p in pos])] = np.nan
    return q


def _push(pool: dict, pos, mu, y) -> None:
    pool["pos"].append(np.asarray(pos))
    pool["mu"].append(np.asarray(mu, dtype=float))
    pool["y"].append(np.asarray(y, dtype=float))


def walk_forward(
    pw: pl.DataFrame,
    tw: pl.DataFrame,
    dst: pl.DataFrame,
    start_gw: int = 201501,
    end_gw: int | None = None,
    seed: int = 20261215,
    log=print,
) -> pl.DataFrame:
    rng = np.random.default_rng(seed)
    pw = pw.with_columns(pl.col("fam").replace_strict(P.POS_CODE).alias("pos_code"))
    weeks = sorted(
        w for w in pw["gw"].unique().to_list() if w >= start_gw and (end_gw is None or w <= end_gw)
    )
    pools = {k: {"pos": [], "mu": [], "y": []} for k in ("M1", "B1", "S", "DST", "DST_B1", "DST_RAW")}
    cal_hist = {k: [] for k in ("role", "p", "mu", "played", "y")}
    out, t0 = [], time.time()
    for n, t in enumerate(weeks):
        coef = P.fit_team_volume(tw.filter((pl.col("gw") < t) & pl.col("game_done")))
        tr = P.add_structural(P.add_team_volume(pw.filter((pl.col("gw") < t) & pl.col("game_done")), coef))
        te = P.add_structural(P.add_team_volume(pw.filter((pl.col("gw") == t) & pl.col("game_done")), coef))
        clf, reg = P.fit_play(tr, seed), P.fit_points(tr, seed)
        Xte = P._X(te, P.PLAYER_FEATURES)
        p_raw = clf.predict_proba(Xte)[:, 1]
        mu_raw = reg.predict(Xte)
        roles = P.depth_role(te.with_columns(pl.Series("_s", p_raw * mu_raw)), "_s").to_numpy()
        if cal_hist["role"]:
            cal = P.RoleCalibrator(*(np.concatenate(cal_hist[k]) for k in ("role", "p", "mu", "played", "y")))
            p_play, mu_a = cal.apply(roles, p_raw, mu_raw)
        else:
            p_play, mu_a = p_raw, mu_raw
        pos, y = te["fam"].to_numpy(), te["y"].to_numpy()
        avail = 1.0 - te["inj_out"].to_numpy()
        # B1 = plain fantasy points per game played (0 with no history), zeroed if ruled Out
        b1 = np.where(te["n_eff"].to_numpy() > 0.01, te["dk_pg"].to_numpy(), 0.0) * avail
        s_tot = np.clip(te["s_active"].fill_null(0).to_numpy(), 0, None) * avail
        meta = te.select(
            "season",
            "week",
            "gw",
            "player_id",
            "team",
            pl.col("fam").alias("pos"),
            "played",
            "inj_out",
            "inj_q",
            "dk_pg",
        )
        # distributions from earlier out-of-sample predictions only
        q_m1 = P.mixture_quantiles(p_play, _pool_q(pools["M1"], pos, mu_a))
        m0, q0 = climatology(tr["fam"].to_numpy(), tr["y"].to_numpy(), pos)
        out += [
            score_rows(
                meta,
                "M1",
                p_play * mu_a,
                q_m1,
                y,
                rng,
                {"p_play": p_play, "mu_active": mu_a, "p_raw": p_raw, "mu_raw": mu_raw, "role": roles},
            ),
            score_rows(meta, "B1", b1, _pool_q(pools["B1"], pos, b1), y, rng),
            score_rows(meta, "S", s_tot, _pool_q(pools["S"], pos, s_tot), y, rng),
            score_rows(meta, "B0", m0, q0, y, rng),
        ]
        played = te["played"].to_numpy() == 1
        for k, v in (("role", roles), ("p", p_raw), ("mu", mu_raw), ("played", played.astype(int)), ("y", y)):
            cal_hist[k].append(np.asarray(v))
        _push(pools["M1"], pos[played], mu_a[played], y[played])
        _push(pools["B1"], pos, b1, y)
        _push(pools["S"], pos, s_tot, y)

        # DST
        dtr = dst.filter((pl.col("gw") < t) & pl.col("y").is_not_null() & pl.col("game_done"))
        dte = dst.filter((pl.col("gw") == t) & pl.col("game_done"))
        if dte.height and dtr.height > 300:
            mu_raw = P.fit_dst(dtr, seed).predict(P._X(dte, P.DST_FEATURES))
            if pools["DST_RAW"]["mu"]:
                a, b = P.dst_calibration(
                    np.concatenate(pools["DST_RAW"]["mu"]), np.concatenate(pools["DST_RAW"]["y"])
                )
            else:
                a, b = 0.0, 1.0
            mu_d = a + b * mu_raw
            b1_d = dte["d_dst_pg"].to_numpy()
            yd = dte["y"].fill_null(0).to_numpy()
            dpos = np.array(["DST"] * dte.height)
            dmeta = dte.select(
                "season",
                "week",
                "gw",
                pl.col("team").alias("player_id"),
                "team",
                pl.lit("DST").alias("pos"),
                pl.lit(1, pl.Int8).alias("played"),
                pl.lit(0, pl.Int8).alias("inj_out"),
                pl.lit(0, pl.Int8).alias("inj_q"),
                pl.col("d_dst_pg").alias("dk_pg"),
            )
            md0, qd0 = climatology(np.array(["DST"] * dtr.height), dtr["y"].to_numpy(), dpos)
            out += [
                score_rows(
                    dmeta,
                    "M1",
                    mu_d,
                    _pool_q(pools["DST"], dpos, mu_d),
                    yd,
                    rng,
                    {"p_play": np.ones(len(yd)), "mu_active": mu_d, "mu_raw": mu_raw},
                ),
                score_rows(dmeta, "B1", b1_d, _pool_q(pools["DST_B1"], dpos, b1_d), yd, rng),
                score_rows(dmeta, "B0", md0, qd0, yd, rng),
            ]
            _push(pools["DST"], dpos, mu_d, yd)
            _push(pools["DST_RAW"], dpos, mu_raw, yd)
            _push(pools["DST_B1"], dpos, b1_d, yd)
        if n % 17 == 0:
            log(f"{t}: {n + 1}/{len(weeks)} weeks, {time.time() - t0:.0f}s")
    return pl.concat(out, how="diagonal_relaxed")


# ------------------------------------------------------------------------------------------ slate stage
def slate_stage(
    oos: pl.DataFrame, slate_rows: pl.DataFrame, seed: int = 20261215, min_prior: int = 8
) -> pl.DataFrame:
    """Score models on real DK slate pools (pool_complete slates) and fit the salary models walk-forward.

    slate_rows: slate_id, season, week, player_id, dk_pos, salary, actual_dk_points. Pool players with no
    projection (not on an active roster, e.g. on IR) get a point mass at 0 from every model.
    """
    rng = np.random.default_rng(seed)
    sr = slate_rows.with_columns(pl.col("dk_pos").alias("pos"), pl.col("actual_dk_points").alias("y_slate"))
    base = sr.select("slate_id", "season", "week", "player_id", "pos", "salary", "y_slate")
    out = []
    for model in ("M1", "B1", "S", "B0"):
        m = oos.filter(pl.col("model") == model).select(
            "season",
            "week",
            "player_id",
            "mean",
            "p_play",
            *KEEP_Q.keys(),
            "crps",
            "pit",
            "hit80",
            "hit50",
            "y",
        )
        base_m = base.filter(pl.col("pos") != "DST") if model == "S" else base  # S has no DST model
        j = base_m.join(m, on=["season", "week", "player_id"], how="left")
        missing = j["mean"].is_null()
        zero = {c: pl.when(missing).then(0.0).otherwise(pl.col(c)).alias(c) for c in ["mean", *KEEP_Q]}
        j = j.with_columns(list(zero.values()))
        yv = j["y_slate"].to_numpy()
        # rescore point-mass rows against the slate's own actual points
        j = j.with_columns(
            pl.when(missing).then(pl.Series(2 * np.abs(yv) * 0.5)).otherwise("crps").alias("crps"),
            # point mass at 0: PIT ~ U(0,1) if y == 0, else 1 (y above the whole forecast)
            pl.when(missing)
            .then(pl.Series(np.where(yv == 0, rng.random(len(yv)), np.where(yv > 0, 1.0, 0.0))))
            .otherwise("pit")
            .alias("pit"),
            pl.when(missing).then(pl.Series(yv == 0).cast(pl.Float64)).otherwise("hit80").alias("hit80"),
            pl.when(missing).then(pl.Series(yv == 0).cast(pl.Float64)).otherwise("hit50").alias("hit50"),
            pl.lit(model).alias("model"),
            missing.alias("unprojected"),
        )
        out.append(j)
    m1 = out[0]
    # salary models: walk-forward over slates, per position ridge, distributions from earlier slates' OOS preds
    slates = m1.select("slate_id", "season", "week").unique().sort("season", "week")["slate_id"].to_list()
    pools = {k: {"pos": [], "mu": [], "y": []} for k in ("M2", "B2")}
    sal_out = []
    for i, sid in enumerate(slates):
        prior = m1.filter(pl.col("slate_id").is_in(slates[:i]))
        cur = m1.filter(pl.col("slate_id") == sid)
        if i < min_prior:
            continue
        mu = {"M2": np.full(cur.height, np.nan), "B2": np.full(cur.height, np.nan)}
        for p in cur["pos"].unique().to_list():
            tr, idx = prior.filter(pl.col("pos") == p), (cur["pos"] == p).to_numpy()
            c = cur.filter(pl.col("pos") == p)
            ytr = tr["y_slate"].to_numpy().astype(float)
            X2 = np.column_stack([np.ones(tr.height), tr["mean"].to_numpy(), tr["salary"].to_numpy() / 1000])
            Xb = X2[:, [0, 2]]
            c2 = np.column_stack([np.ones(c.height), c["mean"].to_numpy(), c["salary"].to_numpy() / 1000])
            mu["M2"][idx] = c2 @ P.ridge(X2, ytr)
            mu["B2"][idx] = c2[:, [0, 2]] @ P.ridge(Xb, ytr)
        pos, yv = cur["pos"].to_numpy(), cur["y_slate"].to_numpy().astype(float)
        meta = cur.select("slate_id", "season", "week", "player_id", "pos", "salary", "unprojected")
        for k in ("M2", "B2"):
            pp = pools[k]
            if pp["pos"]:
                hp, hm, hy = (np.concatenate(pp[x]) for x in ("pos", "mu", "y"))
                q = P.NearestOutcomes(hp, hm, hy, k=min(P.KNN_K, max(50, len(hy) // 20))).quantiles(
                    pos, mu[k]
                )
            else:
                q = np.full((len(yv), len(P.TAUS)), np.nan)
            sal_out.append(score_rows(meta, k, mu[k], q, yv, rng))
            _push(pp, pos, mu[k], yv)
    res = pl.concat(out, how="diagonal_relaxed").drop("y").rename({"y_slate": "y"})
    return pl.concat([res, pl.concat(sal_out, how="diagonal_relaxed")], how="diagonal_relaxed")


# ------------------------------------------------------------------------------------------ orchestration
def slate_rows() -> pl.DataFrame:
    """Real DK main-slate pools with every salaried player (pool_complete), for slate-level scoring."""
    import duckdb

    from dfs.core.paths import WAREHOUSE

    with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
        return c.sql(
            "SELECT slate_id, season, week, player_id, dk_pos, salary, actual_dk_points FROM slate_player "
            "WHERE pool_complete AND player_id IS NOT NULL AND actual_dk_points IS NOT NULL"
        ).pl()


def persist(oos: pl.DataFrame, slate_res: pl.DataFrame, meta: dict) -> str:
    import json

    import duckdb

    from dfs.core.paths import WAREHOUSE, new_run_id, utcnow_iso
    from dfs.staging.build import code_version

    run_id = new_run_id("projbt")
    with duckdb.connect(str(WAREHOUSE)) as c:
        c.begin()
        for name, df in (("projection_oos", oos), ("projection_slate_oos", slate_res)):
            c.register("_d", df.with_columns(pl.lit(run_id).alias("run_id")).to_arrow())
            c.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM _d")
            c.unregister("_d")
        c.execute("""CREATE TABLE IF NOT EXISTS run_registry (run_id VARCHAR PRIMARY KEY, kind VARCHAR,
            created_at VARCHAR, code_version VARCHAR, data_snapshot VARCHAR, seed BIGINT, params JSON)""")
        snap = c.execute(
            "SELECT data_snapshot FROM run_registry WHERE kind = 'marts' ORDER BY run_id DESC LIMIT 1"
        ).fetchone()
        c.execute(
            "INSERT INTO run_registry VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                run_id,
                "projection_backtest",
                utcnow_iso(),
                code_version(),
                snap[0] if snap else None,
                meta.get("seed"),
                json.dumps(meta),
            ],
        )
        c.commit()
    return run_id


def run_backtest(
    start_gw: int = 201501, seed: int = 20261215, log=print
) -> tuple[pl.DataFrame, pl.DataFrame, str]:
    from dfs.features.build import build_player_week, build_team_week, dst_frame, load_inputs

    inp = load_inputs()
    tw = build_team_week(inp)
    pw = build_player_week(inp, tw)
    oos = walk_forward(pw, tw, dst_frame(tw), start_gw=start_gw, seed=seed, log=log)
    sres = slate_stage(oos, slate_rows(), seed=seed)
    meta = {
        "model_version": P.MODEL_VERSION,
        "seed": seed,
        "start_gw": start_gw,
        "gbm": P.GBM,
        "gbm_dst": P.GBM_DST,
        "knn_k": P.KNN_K,
        "features": P.PLAYER_FEATURES,
        "dst_features": P.DST_FEATURES,
    }
    return oos, sres, persist(oos, sres, meta)
