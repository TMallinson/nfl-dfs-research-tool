"""Walk-forward (by season) evaluation of the consensus layer (DECISIONS #63) and the stored consensus table.

Fit on seasons [2018, s), apply to season s. 2018 has no training data and keeps our lock projection. CRPS uses
the same NearestOutcomes pools (earlier weeks' out-of-sample M1 outcomes) for both variants, so the comparison
isolates the mean.
"""

from __future__ import annotations

import duckdb
import numpy as np
import polars as pl

from dfs.backtest.metrics import crps, interval_hit
from dfs.core.paths import WAREHOUSE
from dfs.models import projections as P
from dfs.models.consensus import MODEL_VERSION, Consensus

FIRST = 2018


def frame() -> pl.DataFrame:
    with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
        d = c.sql(
            """
            SELECT o.season, o.week, o.gw, o.player_id, o.team, o.pos, o.played, o.y, o.p_play, o.mu_active,
                   coalesce(l.p_lock, o.p_play) AS p_lock, coalesce(l.mu_lock, o.mu_active) AS mu_lock,
                   l.status, s.slp_dk
            FROM projection_oos o
            LEFT JOIN projection_lock l USING (season, week, player_id)
            LEFT JOIN sleeper_projection s USING (season, week, player_id)
            WHERE o.model = 'M1' AND o.season >= ? AND o.run_id = (SELECT max(run_id) FROM projection_oos)
            """,
            params=[FIRST],
        ).pl()
    # Sleeper lists inactive / deep-bench players with no stats: an explicit 0 where we also have ~0 is not "missing"
    return d.with_columns((pl.col("p_lock") * pl.col("mu_lock")).alias("our_mean"))


def walk_forward(d: pl.DataFrame, log=print) -> pl.DataFrame:
    out = [Consensus().apply(d.filter(pl.col("season") == FIRST))]
    for s in range(FIRST + 1, int(d["season"].max()) + 1):
        m = Consensus().fit(d.filter(pl.col("season") < s))
        out.append(m.apply(d.filter(pl.col("season") == s)))
        log(f"{s}: " + ", ".join(f"{p} our {b[1]:.2f} slp {b[2]:.2f}" for p, b in m.coef.items()))
    return pl.concat(out)


POOL_FROM = 2019  # consensus out-of-sample history starts here (2018 is the identity warm-up)


def cons_pool(r: pl.DataFrame) -> pl.DataFrame:
    """Out-of-sample (mu_cons, y) of played rows: the conditional-outcome pool for consensus means."""
    return r.filter(
        (pl.col("season") >= POOL_FROM) & (pl.col("played") == 1) & pl.col("y").is_not_null()
    ).select("gw", "pos", pl.col("mu_cons").alias("mu_active"), "y")


def score(r: pl.DataFrame, own_pool: bool = True) -> pl.DataFrame:
    """CRPS of lock vs consensus. own_pool: consensus distributions come from the consensus's own earlier
    out-of-sample errors (it is sharper than M1, so M1's pools make it too wide); else from M1's pools."""
    with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
        pool = c.sql(
            "SELECT gw, pos, mu_active, y FROM projection_oos WHERE model = 'M1' AND played = 1 "
            "AND run_id = (SELECT max(run_id) FROM projection_oos)"
        ).pl()
    cpool = cons_pool(r)
    rows = []
    r = r.filter(pl.col("y").is_not_null())
    for gw in sorted(r["gw"].unique().to_list()):
        hist = pool.filter(pl.col("gw") < gw)
        no = P.NearestOutcomes(hist["pos"].to_numpy(), hist["mu_active"].to_numpy(), hist["y"].to_numpy())
        ch = cpool.filter(pl.col("gw") < gw)
        nc = (
            P.NearestOutcomes(ch["pos"].to_numpy(), ch["mu_active"].to_numpy(), ch["y"].to_numpy())
            if own_pool and ch.height >= 20_000
            else no
        )
        w = r.filter(pl.col("gw") == gw)
        pos, y, p = w["pos"].to_numpy(), w["y"].to_numpy(), w["p_lock"].to_numpy()
        ql = P.mixture_quantiles(p, no.quantiles(pos, w["mu_lock"].to_numpy()))
        qc = P.mixture_quantiles(p, nc.quantiles(pos, w["mu_cons"].to_numpy()))
        ok = ~(np.isnan(ql).any(1) | np.isnan(qc).any(1))
        i10, i90 = int(np.argmin(abs(P.TAUS - 0.1))), int(np.argmin(abs(P.TAUS - 0.9)))
        rows.append(
            w.filter(pl.Series(ok)).with_columns(
                pl.Series("crps_lock", crps(y[ok], ql[ok])),
                pl.Series("crps_cons", crps(y[ok], qc[ok])),
                pl.Series("hit80_cons", interval_hit(y[ok], qc[ok], 0.10, 0.90)),
                pl.Series("hit80_lock", interval_hit(y[ok], ql[ok], 0.10, 0.90)),
                pl.Series("gt90_cons", y[ok] > qc[ok][:, i90]),
                pl.Series("lt10_cons", y[ok] < qc[ok][:, i10]),
            )
        )
    return pl.concat(rows)


def persist(r: pl.DataFrame, run_id: str) -> None:
    keep = r.select(
        "season", "week", "player_id", "team", "pos", "p_lock", "mu_lock", "slp_dk", "mean_cons", "mu_cons"
    ).with_columns(pl.lit(run_id).alias("run_id"), pl.lit(MODEL_VERSION).alias("model_version"))
    with duckdb.connect(str(WAREHOUSE)) as c:
        c.register("_d", keep.to_arrow())
        c.execute("CREATE OR REPLACE TABLE projection_consensus AS SELECT * FROM _d")


def fit_history(before_gw: int) -> tuple[Consensus, pl.DataFrame | None]:
    """Consensus fitted on every stored week before `before_gw`, plus its outcome pool (for live use)."""
    with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
        d = c.sql(
            "SELECT k.season, k.week, o.gw, k.pos, k.p_lock * k.mu_lock AS our_mean, k.slp_dk, o.y, o.played, "
            "k.mu_cons FROM projection_consensus k JOIN projection_oos o USING (season, week, player_id) "
            "WHERE o.model = 'M1' AND o.gw < ? AND o.run_id = (SELECT max(run_id) FROM projection_oos)",
            params=[before_gw],
        ).pl()
    return Consensus().fit(d), cons_pool(d)
