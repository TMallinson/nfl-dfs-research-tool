"""Walk-forward (by season) evaluation of the lock-time news layer, and the stored lock projections."""

from __future__ import annotations

import duckdb
import polars as pl

from dfs.backtest.metrics import crps
from dfs.core.paths import WAREHOUSE
from dfs.ingest import nflverse
from dfs.models import projections as P
from dfs.models.news import NewsModel


def status_frame(seasons) -> pl.DataFrame:
    return (
        pl.concat(
            [
                nflverse.load("rosters_weekly", s).select(
                    pl.col("season").cast(pl.Int32),
                    pl.col("week").cast(pl.Int32),
                    pl.col("gsis_id").alias("player_id"),
                    "status",
                )
                for s in seasons
            ]
        )
        .filter(pl.col("status").is_in(["ACT", "INA"]))
        .unique(["season", "week", "player_id"])
    )


def run(first_eval: int = 2017, log=print) -> pl.DataFrame:
    with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
        oos = c.sql(
            "SELECT season, week, gw, player_id, team, pos, played, inj_out, p_play, mu_active, mean, y "
            "FROM projection_oos WHERE model = 'M1' AND pos <> 'DST' AND season >= 2016 "
            "AND run_id = (SELECT max(run_id) FROM projection_oos)"
        ).pl()
        pool = c.sql(
            "SELECT gw, pos, mu_active, y FROM projection_oos WHERE model = 'M1' AND played = 1 "
            "AND run_id = (SELECT max(run_id) FROM projection_oos)"
        ).pl()
    d = oos.join(status_frame(range(2016, 2027)), on=["season", "week", "player_id"], how="left")
    out = []
    for s in range(first_eval, int(d["season"].max()) + 1):
        m = NewsModel().fit(d.filter(pl.col("season") < s))
        out.append(m.apply(d.filter(pl.col("season") == s)))
        log(
            f"{s}: alpha={ {k: round(v, 2) for k, v in m.alpha.items()} } act={ {k: tuple(round(x, 2) for x in v) for k, v in m.act.items()} }"
        )
    r = pl.concat(out)
    # CRPS of Friday vs lock distributions (same NearestOutcomes pools, earlier weeks only)
    rows = []
    for gw in sorted(r["gw"].unique().to_list()):
        hist = pool.filter(pl.col("gw") < gw)
        no = P.NearestOutcomes(hist["pos"].to_numpy(), hist["mu_active"].to_numpy(), hist["y"].to_numpy())
        w = r.filter(pl.col("gw") == gw)
        pos, y = w["pos"].to_numpy(), w["y"].to_numpy()
        qf = P.mixture_quantiles(w["p_play"].to_numpy(), no.quantiles(pos, w["mu_active"].to_numpy()))
        ql = P.mixture_quantiles(w["p_lock"].to_numpy(), no.quantiles(pos, w["mu_lock"].to_numpy()))
        rows.append(
            w.with_columns(pl.Series("crps_friday", crps(y, qf)), pl.Series("crps_lock", crps(y, ql)))
        )
    return pl.concat(rows)


def persist(r: pl.DataFrame) -> None:
    keep = r.select("season", "week", "player_id", "team", "pos", "status", "p_lock", "mu_lock", "mean_lock")
    with duckdb.connect(str(WAREHOUSE)) as c:
        c.register("_d", keep.to_arrow())
        c.execute("CREATE OR REPLACE TABLE projection_lock AS SELECT * FROM _d")
