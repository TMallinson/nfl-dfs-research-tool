"""Front-ends for the slate simulator: historical weeks (from the projection back-test) and live weeks
(from `dfs project`), plus storage: sims in data/sims/<run_id>.npz, summaries in sim_player, runs in sim_run."""

from __future__ import annotations

import json

import duckdb
import numpy as np
import polars as pl

from dfs.core.paths import DATA, WAREHOUSE, new_run_id, utcnow_iso
from dfs.models import projections as P
from dfs.sim.copula import Templates, build_templates
from dfs.sim.engine import SimResult, simulate

SIM_DIR = DATA / "sims"
K_GAMES: int | None = None  # template conditioning; None = all earlier games (chosen in Phase 4 validation)


def _latest_oos(c: duckdb.DuckDBPyConnection) -> pl.DataFrame:
    return c.sql(
        "SELECT * FROM projection_oos WHERE model = 'M1' AND run_id = (SELECT max(run_id) FROM projection_oos)"
    ).pl()


def _team_game(c: duckdb.DuckDBPyConnection) -> pl.DataFrame:
    return c.sql(
        "SELECT season, week, game_id, team, opp, is_home, spread_line, total_line, plays "
        "FROM team_game WHERE game_type = 'REG'"
    ).pl()


CONS_POOL_MIN = 20_000


def _consensus_pool(c, t: int) -> pl.DataFrame | None:
    """Played rows of the consensus table before week t, with outcomes: (gw, pos, mu_active=mu_cons, y)."""
    from dfs.backtest.consensus import POOL_FROM

    d = c.sql(
        "SELECT o.gw, o.pos, k.mu_cons AS mu_active, o.y FROM projection_consensus k "
        "JOIN projection_oos o USING (season, week, player_id) "
        "WHERE o.model = 'M1' AND o.played = 1 AND o.y IS NOT NULL AND k.season >= ? AND o.gw < ? "
        "AND o.run_id = (SELECT max(run_id) FROM projection_oos)",
        params=[POOL_FROM, t],
    ).pl()
    return d if d.height >= CONS_POOL_MIN else None


def inputs(
    season: int, week: int, source: str = "auto", lock: bool = False
) -> tuple[pl.DataFrame, P.NearestOutcomes, Templates, dict]:
    """Players, marginal pools and copula templates for a week, all from data before that week."""
    t = season * 100 + week
    with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
        oos = _latest_oos(c)
        tg = _team_game(c)
        tabs = {r[0] for r in c.execute("SHOW TABLES").fetchall()}
        live = None
        if "player_projection" in tabs:
            live = c.sql(
                "SELECT * FROM player_projection WHERE season = ? AND week = ? "
                "AND run_id = (SELECT max(run_id) FROM player_projection WHERE season = ? AND week = ?)",
                params=[season, week, season, week],
            ).pl()
    hist = oos.filter(pl.col("gw") == t)
    cons_pool = None
    if source == "auto":
        source = "live" if live is not None and live.height and hist.height == 0 else "historical"
    if source == "live":
        if live is None or live.height == 0:
            raise RuntimeError(f"no stored projections for {season} W{week}: run `dfs project` first")
        players = live.with_columns((2 * pl.col("implied") - pl.col("team_spread")).alias("total_line"))
        proj_run = live["run_id"][0]
    else:
        if hist.height == 0:
            raise RuntimeError(f"{season} W{week} is not in the projection back-test")
        tgx = tg.select(
            "season",
            "week",
            "team",
            "opp",
            "is_home",
            "total_line",
            pl.when(pl.col("is_home"))
            .then(pl.col("spread_line"))
            .otherwise(-pl.col("spread_line"))
            .alias("team_spread"),
        )
        players = hist.join(tgx, on=["season", "week", "team"], how="inner")
        proj_run = hist["run_id"][0]
        if lock:
            # game-day actives/inactives (DECISIONS #54) + consensus with Sleeper (#63), as known at lock
            with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
                tabs = {r[0] for r in c.execute("SHOW TABLES").fetchall()}
                if "projection_consensus" in tabs:
                    lk = c.sql(
                        "SELECT player_id, p_lock, mu_cons AS mu_lock FROM projection_consensus "
                        "WHERE season = ? AND week = ?",
                        params=[season, week],
                    ).pl()
                    cons_pool = _consensus_pool(c, t) if lk.height else None
                if "projection_consensus" not in tabs or not lk.height:  # weeks before the consensus (< 2018)
                    lk = c.sql(
                        "SELECT player_id, p_lock, mu_lock FROM projection_lock WHERE season = ? AND week = ?",
                        params=[season, week],
                    ).pl()
            players = (
                players.join(lk, on="player_id", how="left")
                .with_columns(
                    pl.coalesce("p_lock", "p_play").alias("p_play"),
                    pl.coalesce("mu_lock", "mu_active").alias("mu_active"),
                )
                .with_columns((pl.col("p_play") * pl.col("mu_active")).alias("mean"))
                .drop("p_lock", "mu_lock")
            )
    pool = oos.filter((pl.col("gw") < t) & (pl.col("played") == 1))
    if lock and cons_pool is not None:
        pool = cons_pool  # consensus means are sharper than M1's: use their own earlier errors (#63)
    pools = P.NearestOutcomes(pool["pos"].to_numpy(), pool["mu_active"].to_numpy(), pool["y"].to_numpy())
    templates = build_templates(oos.filter((pl.col("season") >= 2016) & (pl.col("gw") < t)), tg)
    return players, pools, templates, {"source": source, "projection_run_id": proj_run}


def run(
    season: int,
    week: int,
    n: int = 10_000,
    seed: int = 20261215,
    source: str = "auto",
    persist: bool = True,
    lock: bool = False,
):
    players, pools, templates, info = inputs(season, week, source, lock)
    info["lock"] = lock
    res = simulate(players, pools, templates, n=n, seed=seed, k_games=K_GAMES)
    res.meta.update(info, season=season, week=week, run_id=new_run_id("sim"), created_at=utcnow_iso())
    if persist:
        save(res)
    return res


def save(res: SimResult) -> None:
    from dfs.staging.build import code_version

    m = res.meta
    SIM_DIR.mkdir(parents=True, exist_ok=True)
    path = SIM_DIR / f"{m['run_id']}.npz"
    np.savez_compressed(path, points=res.points, player_id=res.players["player_id"].to_numpy().astype(str))
    summ = res.summary().with_columns(
        pl.lit(m["run_id"]).alias("run_id"),
        pl.lit(m["season"]).alias("season"),
        pl.lit(m["week"]).alias("week"),
    )
    with duckdb.connect(str(WAREHOUSE)) as c:
        c.begin()
        c.register("_s", summ.to_arrow())
        c.execute("CREATE TABLE IF NOT EXISTS sim_player AS SELECT * FROM _s WHERE false")
        c.execute("INSERT INTO sim_player BY NAME SELECT * FROM _s")
        c.execute("""CREATE TABLE IF NOT EXISTS sim_run (run_id VARCHAR PRIMARY KEY, season INT, week INT,
            source VARCHAR, projection_run_id VARCHAR, n INT, seed BIGINT, sim_version VARCHAR, templates INT,
            k_games INT, path VARCHAR, created_at VARCHAR)""")
        c.execute(
            "INSERT INTO sim_run VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                m["run_id"],
                m["season"],
                m["week"],
                m["source"],
                m["projection_run_id"],
                m["n"],
                m["seed"],
                m["sim_version"],
                m["templates"],
                m["k_games"],
                str(path.relative_to(DATA.parent)),
                m["created_at"],
            ],
        )
        c.execute("""CREATE TABLE IF NOT EXISTS run_registry (run_id VARCHAR PRIMARY KEY, kind VARCHAR,
            created_at VARCHAR, code_version VARCHAR, data_snapshot VARCHAR, seed BIGINT, params JSON)""")
        c.execute(
            "INSERT INTO run_registry VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                m["run_id"],
                "sim",
                m["created_at"],
                code_version(),
                m["projection_run_id"],
                m["seed"],
                json.dumps(m),
            ],
        )
        c.commit()


def load(run_id: str) -> tuple[np.ndarray, np.ndarray]:
    z = np.load(SIM_DIR / f"{run_id}.npz")
    return z["points"], z["player_id"]
