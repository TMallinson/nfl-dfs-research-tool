"""`dfs` command-line entry point."""

from __future__ import annotations

from pathlib import Path

import typer

app = typer.Typer(help="NFL DFS research lab", no_args_is_help=True)
contest_app = typer.Typer(help="DK contest-standings CSVs", no_args_is_help=True)
app.add_typer(contest_app, name="contest")
ingest_app = typer.Typer(help="Raw-layer downloads + staging", no_args_is_help=True)
app.add_typer(ingest_app, name="ingest")


@contest_app.command("ingest")
def contest_ingest(
    files: list[Path],
    season: int = typer.Option(..., help="NFL season, e.g. 2026"),
    week: int = typer.Option(..., help="NFL week of the main slate"),
    snapshot: str | None = typer.Option(None, help="nflverse snapshot date (YYYY-MM-DD); default today"),
    markdown_out: Path | None = typer.Option(None, help="also write the markdown report here"),
) -> None:
    """Parse, resolve, validate and store contest-standings CSVs; print validation + construction."""
    from dfs.contest.pipeline import run
    from dfs.contest.report import markdown

    slate, results = run(files, season, week, snapshot)
    typer.echo(
        f"slate {season} W{week}: {slate.games.height} games, {slate.players.height} players, "
        f"salaries: {slate.salary_source or 'NONE'}"
    )
    for r in results:
        typer.echo("\n".join(r.validation.lines()))
        typer.echo(f"run_id {r.run_id}\n")
    md = markdown(results, season, week, slate.salary_source)
    typer.echo(md)
    if markdown_out:
        markdown_out.write_text(md)
        typer.echo(f"wrote {markdown_out}")


@ingest_app.command("hist-salaries")
def ingest_hist_salaries(
    download: bool = typer.Option(True, help="fetch anything not yet cached (GitHub repos, RotoGuru)"),
) -> None:
    """Build dk_salary_hist (main-slate DK salaries by season/week) from cached/fetched public sources."""
    import polars as pl

    from dfs.ingest import hist_salaries, rotoguru
    from dfs.staging.hist_salaries import build, persist

    if download:
        hist_salaries.download_all()
        rotoguru.download()
    hist, report = build()
    run_id = persist(hist)
    cov = (
        hist.group_by("season", "source")
        .agg(pl.col("week").n_unique().alias("weeks"), pl.len().alias("rows"))
        .sort("season", "source")
    )
    typer.echo(report.group_by("kind").agg(pl.len().alias("files")).sort("kind"))
    typer.echo(cov)
    typer.echo(f"dk_salary_hist: {hist.height:,} rows, run_id {run_id}")


@ingest_app.command("nflverse")
def ingest_nflverse(
    first: int = typer.Option(2014, help="first season"),
    last: int | None = typer.Option(None, help="last season (default: current)"),
    refresh: bool = typer.Option(
        False, help="re-download the CURRENT season (completed seasons never refetch)"
    ),
) -> None:
    """Cache nflverse datasets in the raw layer (never re-fetches a cached completed season)."""
    from dfs.ingest import nflverse
    from dfs.ingest.weekly import WEEKLY_DATASETS

    cur = nflverse.current_season()
    for y in range(first, (last or cur) + 1):
        for ds in WEEKLY_DATASETS:
            df = nflverse.load(ds, y, refresh=refresh and y == cur)
            typer.echo(f"{y} {ds}: {df.height:,}")
    for ds in ("ff_playerids", "players"):
        typer.echo(f"{ds}: {nflverse.load(ds, refresh=refresh).height:,}")


@ingest_app.command("sleeper")
def ingest_sleeper(
    season: int = typer.Option(None, help="One season (default: 2018 to the current season)"),
    week: int = typer.Option(None, help="One week (with --season)"),
    live: bool = typer.Option(False, help="Take a NEW snapshot of this week (Sunday morning, before lock)"),
) -> None:
    """Sleeper/Rotowire weekly projections (free public API, cached; DECISIONS #63) -> sleeper_projection."""
    import polars as pl

    from dfs.ingest import sleeper

    if live:
        if season is None or week is None:
            raise typer.BadParameter("--live needs --season and --week")
        p = sleeper.download(season, week, live=True)
        d = sleeper.week_frame(season, week)
        typer.echo(f"{p.name}: {d.filter(pl.col('slp_dk') > 0).height} players projected")
        return
    from dfs.ingest.nflverse import current_season

    last = current_season()
    seasons = range(season, season + 1) if season else range(sleeper.FIRST_SEASON, last + 1)
    weeks = range(week, week + 1) if week else range(1, 19)
    d = sleeper.load_all(seasons, weeks, log=typer.echo)
    n = sleeper.persist(d)
    typer.echo(f"sleeper_projection: {n:,} rows, {d.filter(pl.col('slp_dk') > 0).height:,} with a projection")


@ingest_app.command("lines")
def ingest_lines(
    season: int = typer.Option(..., help="NFL season"),
    week: int = typer.Option(..., help="NFL week"),
) -> None:
    """Snapshot current Vegas lines from ESPN (ONE request; stored with available_at = fetch time).
    Run it a few times before Sunday lock (e.g. Thu, Sat, Sun 11:30 ET) so W15+ has leak-free lines."""
    from dfs.ingest import espn_lines

    p = espn_lines.snapshot(season, week)
    df = espn_lines.parse(p)
    have = df.filter(df["total_line"].is_not_null()).height
    typer.echo(f"{p.name}: {df.height} games, {have} with lines")
    typer.echo(df.select("away_team", "home_team", "details", "spread_home", "total_line", "kickoff_utc"))


@ingest_app.command("week")
def ingest_week(
    season: int = typer.Option(..., help="NFL season, e.g. 2026"),
    week: int = typer.Option(..., help="NFL week of the main slate"),
    refresh: bool = typer.Option(True, help="refresh current-season nflverse data first"),
) -> None:
    """Weekly pickup: refresh nflverse, ingest this week's contest CSVs (+ any new ones), rebuild all marts."""
    from dfs.contest.pipeline import run
    from dfs.ingest.weekly import plan_week, refresh_nflverse
    from dfs.staging.build import build_all

    if refresh:
        refresh_nflverse(season, log=typer.echo)
    plan = plan_week(season, week)
    typer.echo(
        f"salaries: {
            plan.salary_file
            or f'MISSING -> save DKSalaries.csv as data/user/salaries/{season}_w{week}_main.csv'
        }"
    )
    for s in plan.skipped:
        typer.echo(f"note: {s}")
    for wk, files in sorted(plan.contests.items()):
        _, results = run(files, season, wk, None)
        for r in results:
            v = r.validation
            typer.echo(
                f"contest {v.contest_id} W{wk}: {v.entries:,} entries, unresolved {len(v.unresolved)}, "
                f"own max diff {v.own_max_abs_diff_pp:.3f}pp"
            )
    out = build_all(log=typer.echo)
    typer.echo(f"marts run_id {out['run_id']}")


backtest_app = typer.Typer(help="Walk-forward back-tests", no_args_is_help=True)
app.add_typer(backtest_app, name="backtest")


@app.command()
def features() -> None:
    """Build the as-of player-week and team-week feature tables and store them in the warehouse."""
    import duckdb

    from dfs.core.paths import WAREHOUSE
    from dfs.features.build import build_player_week, build_team_week, load_inputs

    inp = load_inputs()
    tw = build_team_week(inp)
    pw = build_player_week(inp, tw)
    with duckdb.connect(str(WAREHOUSE)) as c:
        for name, df in (("player_week_features", pw), ("team_week_features", tw)):
            c.register("_d", df.to_arrow())
            c.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM _d")
            c.unregister("_d")
    typer.echo(f"player_week_features {pw.height:,} rows; team_week_features {tw.height:,} rows")


@backtest_app.command("projections")
def backtest_projections(
    start: int = typer.Option(2015, help="first season predicted (earlier seasons are training only)"),
    seed: int = typer.Option(20261215),
) -> None:
    """Walk-forward projection back-test (train on weeks < t, predict t) for every week; store + summarise."""
    import polars as pl

    from dfs.backtest.projections import run_backtest
    from dfs.backtest.report import summarize, to_md

    oos, sres, run_id = run_backtest(start_gw=start * 100 + 1, seed=seed, log=typer.echo)
    ev = oos.filter(pl.col("season") >= start + 1)
    typer.echo(to_md(summarize(ev, ["pos"])))
    typer.echo(f"run_id {run_id}")


@app.command()
def project(
    season: int = typer.Option(..., help="NFL season"),
    week: int = typer.Option(..., help="upcoming NFL week"),
    top: int = typer.Option(12, help="rows per position to print"),
) -> None:
    """Pre-lock projections (full distributions) for an upcoming week; stored in player_projection."""
    import polars as pl

    from dfs.models.live import project_week

    out, run = project_week(season, week)
    for k, v in run["notes"].items():
        typer.echo(f"{k}: {v}")
    with pl.Config(tbl_rows=top, tbl_cols=-1, tbl_width_chars=200, tbl_hide_dataframe_shape=True):
        for pos in ("QB", "RB", "WR", "TE", "DST"):
            d = out.filter(pl.col("pos") == pos).head(top)
            typer.echo(
                d.select("name", "team", "opp", "p_play", "mean", "q10", "q50", "q90", "q99").with_columns(
                    pl.col(pl.Float64).exclude("p_play").round(1), pl.col("p_play").round(2)
                )
            )
    typer.echo(f"run_id {run['run_id']}  ({out.height} players)")


@app.command()
def sim(
    season: int = typer.Option(..., help="NFL season"),
    week: int = typer.Option(..., help="NFL week"),
    n: int = typer.Option(10_000, help="number of joint simulations"),
    seed: int = typer.Option(20261215),
    source: str = typer.Option("auto", help="live (from `dfs project`), historical (back-test) or auto"),
    top: int = typer.Option(10, help="rows per position to print"),
) -> None:
    """Joint slate simulation (correlated DK points for every player); stored under data/sims + sim_player."""
    import polars as pl

    from dfs.sim.run import run

    res = run(season, week, n=n, seed=seed, source=source)
    m = res.meta
    typer.echo(
        f"{m['run_id']}: {m['n']:,} sims x {res.points.shape[1]} players, source={m['source']}, "
        f"{m['templates']} template games, projection run {m['projection_run_id']}"
    )
    names = res.players.select(
        "player_id", (pl.col("name") if "name" in res.players.columns else pl.col("player_id")).alias("name")
    )
    s = res.summary().join(names, on="player_id").with_columns(pl.col(pl.Float32).cast(pl.Float64))
    with pl.Config(tbl_rows=top, tbl_cols=-1, tbl_width_chars=200, tbl_hide_dataframe_shape=True):
        for pos in ("QB", "RB", "WR", "TE", "DST"):
            d = s.filter(pl.col("pos") == pos).sort("sim_mean", descending=True).head(top)
            typer.echo(
                d.select("name", "team", "opp", "sim_mean", "p50", "p85", "p95", "p99").with_columns(
                    pl.col(pl.Float64).round(1)
                )
            )


@app.command()
def own(
    season: int = typer.Option(..., help="NFL season"),
    week: int = typer.Option(..., help="NFL week"),
    source: str = typer.Option("auto", help="live (from `dfs project`), historical (back-test) or auto"),
    top: int = typer.Option(10, help="rows per position to print"),
) -> None:
    """Projected ownership by contest type (SE / HS / MME), fit on every earlier stored contest."""
    import polars as pl

    from dfs.ownership.run import predict, save

    out, meta = predict(season, week, source)
    save(out, meta)
    typer.echo(
        f"{meta['run_id']}: source={meta['source']}, {meta['n_contests']} training contests, tau={meta['tau']}"
    )
    with pl.Config(tbl_rows=top, tbl_cols=-1, tbl_width_chars=200, tbl_hide_dataframe_shape=True):
        for pos in ("QB", "RB", "WR", "TE", "DST"):
            d = out.filter(pl.col("dk_pos") == pos).sort("own_se", descending=True).head(top)
            typer.echo(
                d.select("name", "team", "salary", pl.col("proj").round(1), "own_se", "own_hs", "own_mme")
            )
    sums = out.select(pl.col("own_se", "own_hs", "own_mme").sum()).row(0)
    typer.echo(f"totals SE/HS/MME: {sums} (roster math: 900 each)")


@backtest_app.command("ownership")
def backtest_ownership(min_train_slates: int = typer.Option(3)) -> None:
    """Walk-forward ownership back-test (each slate predicted from earlier slates only); stored as ownership_oos."""
    import duckdb
    import polars as pl

    from dfs.backtest.ownership import summarize, walk_forward
    from dfs.core.paths import WAREHOUSE

    d = walk_forward(min_train_slates, log=typer.echo)
    with duckdb.connect(str(WAREHOUSE)) as c:
        c.register("_d", d.to_arrow())
        c.execute("CREATE OR REPLACE TABLE ownership_oos AS SELECT * FROM _d")
    d = d.with_columns(pl.col("slate_id").str.slice(0, 4).alias("season"))
    with pl.Config(tbl_rows=40, tbl_cols=-1, tbl_width_chars=220, float_precision=2):
        typer.echo(summarize(d, ["season", "segment"]))


@backtest_app.command("strategy")
def backtest_strategy(
    slates: str = typer.Option(
        "2020:5,6,8,9,10,11,12,14,15,16,17;2026:13,14",
        help="season:week,week;season:week (slates with real fields)",
    ),
    n_sims: int = typer.Option(6000),
    seed: int = typer.Option(7),
) -> None:
    """Strategy replay vs REAL fields (pre-lock picks, real-field subsamples, SE payout template); slate bootstrap."""
    import duckdb
    import polars as pl

    from dfs.backtest.strategy import slate, slate_bootstrap
    from dfs.core.paths import WAREHOUSE

    todo = [
        (int(s), int(w)) for part in slates.split(";") for s, ws in [part.split(":")] for w in ws.split(",")
    ]
    picks, cals = [], []
    for season, week in todo:
        p, c = slate(season, week, seed=seed, n_sims=n_sims, log=typer.echo)
        picks.append(p)
        cals.append(c)
        with duckdb.connect(str(WAREHOUSE)) as con:  # persist as we go (the run is long)
            con.register("_p", pl.concat(picks).to_arrow())
            con.execute("CREATE OR REPLACE TABLE strategy_backtest AS SELECT * FROM _p")
            con.register("_c", pl.concat(cals).to_arrow())
            con.execute("CREATE OR REPLACE TABLE strategy_ev_calibration AS SELECT * FROM _c")
    d = pl.concat(picks)
    with pl.Config(tbl_rows=-1, tbl_cols=-1, tbl_width_chars=200, float_precision=3):
        typer.echo(slate_bootstrap(d, "realized_mean", ["scenario", "strategy"]))
        typer.echo(
            slate_bootstrap(d, "pred_ev", ["scenario", "strategy"])
            .select("scenario", "strategy", "roi")
            .rename({"roi": "pred_roi"})
        )


@backtest_app.command("leverage")
def backtest_leverage(
    slates: str = typer.Option(
        "2020:5,6,8,9,10,11,12,14,15,16,17;2026:13,14",
        help="season:week,week;season:week (slates with real fields)",
    ),
    n_sims: int = typer.Option(6000),
    seed: int = typer.Option(7),
) -> None:
    """Does the ownership/leverage part of EV predict real-field payouts? (DECISIONS #64); stores leverage_candidates."""
    import duckdb
    import polars as pl

    from dfs.backtest.leverage import save_pseudo, slate
    from dfs.core.paths import WAREHOUSE

    todo = [
        (int(s), int(w)) for part in slates.split(";") for s, ws in [part.split(":")] for w in ws.split(",")
    ]
    frames = []
    for season, week in todo:
        d, pseudo = slate(season, week, seed=seed, n_sims=n_sims, log=typer.echo)
        save_pseudo(season, week, pseudo)
        frames.append(d)
        with duckdb.connect(str(WAREHOUSE)) as con:  # persist as we go (the run is long)
            con.register("_d", pl.concat(frames).to_arrow())
            con.execute("CREATE OR REPLACE TABLE leverage_candidates AS SELECT * FROM _d")


@backtest_app.command("leverage-report")
def backtest_leverage_report(seed: int = typer.Option(0)) -> None:
    """Analyse leverage_candidates: real-field slopes and rankings next to the model's own n-slate expectation."""
    import duckdb
    import polars as pl

    from dfs.backtest.leverage import analyze
    from dfs.core.paths import WAREHOUSE

    with duckdb.connect(str(WAREHOUSE), read_only=True) as con:
        d = con.sql("SELECT * FROM leverage_candidates").pl()
    out = analyze(d, seed=seed)
    with pl.Config(tbl_rows=-1, tbl_cols=-1, tbl_width_chars=250, float_precision=3):
        for name, t in out.items():
            typer.echo(f"\n== {name}")
            typer.echo(t)


@backtest_app.command("strength-report")
def backtest_strength_report(seed: int = typer.Option(0)) -> None:
    """Field strength instead of the info shift (DECISIONS #65): EV level, implied strength, ranking, slopes."""
    import duckdb
    import polars as pl

    from dfs.backtest.leverage import analyze_strength
    from dfs.core.paths import WAREHOUSE

    with duckdb.connect(str(WAREHOUSE), read_only=True) as con:
        d = con.sql("SELECT * FROM leverage_candidates").pl()
    out = analyze_strength(d, seed=seed)
    with pl.Config(tbl_rows=-1, tbl_cols=-1, tbl_width_chars=250, float_precision=3):
        for name, t in out.items():
            typer.echo(f"\n== {name}")
            typer.echo(t)


@backtest_app.command("strength-breakeven")
def backtest_strength_breakeven(
    season: int = typer.Option(2026), weeks: str = typer.Option("13,14"), n_sims: int = typer.Option(10_000)
) -> None:
    """Break-even field strength of each real contest (DECISIONS #66); stores field_strength_breakeven."""
    import duckdb
    import polars as pl

    from dfs.backtest.contest_replay import FieldConfig
    from dfs.backtest.strength import breakeven
    from dfs.core.db import append
    from dfs.core.paths import WAREHOUSE

    wk = [int(w) for w in weeks.split(",")]
    d = pl.concat([breakeven(season, w, n_sims=n_sims, log=typer.echo) for w in wk])
    with duckdb.connect(str(WAREHOUSE)) as con:
        exists = con.sql(
            "SELECT count(*) FROM information_schema.tables WHERE table_name = 'field_strength_breakeven'"
        ).fetchall()[0][0]
        if exists:  # replace this season/week's rows; keep the others
            for w in wk:
                con.execute("DELETE FROM field_strength_breakeven WHERE season = ? AND week = ?", [season, w])
        append(con, "field_strength_breakeven", d)
    cfg = FieldConfig()
    per_slate = d.group_by("week").agg(pl.col("breakeven_strength").mean()).sort("week")
    with pl.Config(tbl_rows=-1, tbl_width_chars=200, float_precision=2):
        typer.echo(
            d.select(
                "week",
                pl.col("contest").str.slice(0, 34),
                "segment",
                "fee",
                "entries",
                "real_roi",
                "breakeven_strength",
            )
        )
        typer.echo(per_slate)
    typer.echo(
        f"mean over slates {per_slate['breakeven_strength'].mean():.1f} pts; "
        f"configured: {cfg.strength_high} for fee >= ${cfg.strength_fee_cut:g}, {cfg.strength_low} below"
    )


@backtest_app.command("consensus")
def backtest_consensus() -> None:
    """Walk-forward blend of our lock projection with Sleeper's (DECISIONS #63); stores projection_consensus."""
    import numpy as np
    import polars as pl

    from dfs.backtest import consensus as K
    from dfs.core.paths import new_run_id

    r = K.walk_forward(K.frame(), log=typer.echo)
    sc = K.score(r).filter(pl.col("season") >= 2020)
    run_id = new_run_id("cons")
    K.persist(r, run_id)
    for pos in ["ALL", "QB", "RB", "WR", "TE", "DST"]:
        g = sc if pos == "ALL" else sc.filter(pl.col("pos") == pos)
        d = g["crps_cons"].sum() / g["crps_lock"].sum() - 1
        typer.echo(
            f"{pos:>3}: n={g.height:,} CRPS lock {g['crps_lock'].mean():.3f} -> consensus {g['crps_cons'].mean():.3f} "
            f"({d:+.1%}); 80% cover {g['hit80_cons'].mean():.3f}; >p90 {np.mean(g['gt90_cons'].to_numpy()):.3f}"
        )
    typer.echo(f"projection_consensus: {r.height:,} rows ({run_id})")


@backtest_app.command("news")
def backtest_news() -> None:
    """Walk-forward test of the lock-time news layer (game-day inactives); stores projection_lock."""
    from dfs.backtest.news import persist, run

    r = run(log=typer.echo)
    persist(r)
    typer.echo(
        f"projection_lock: {r.height:,} rows; CRPS Friday {r['crps_friday'].mean():.3f} -> lock {r['crps_lock'].mean():.3f}"
    )


@app.command()
def optimize(
    season: int = typer.Option(..., help="NFL season"),
    week: int = typer.Option(..., help="NFL week"),
    contest_type: str = typer.Option("SE", help="SE, HS or MME (field model)"),
    entries: int = typer.Option(1, help="our entries (1 = SE pick; 3/5 = greedy portfolio)"),
    size: int = typer.Option(1000, help="contest entries"),
    fee: float = typer.Option(20.0, help="buy-in ($)"),
    contest_id: int = typer.Option(None, help="use this stored contest's payout table instead of a template"),
    n_sims: int = typer.Option(10_000),
    seed: int = typer.Option(20261215),
    source: str = typer.Option("auto", help="live (from `dfs project` + `dfs own`) or historical"),
) -> None:
    """Our best lineup(s) by contest EV vs a simulated field (stored in optimize_lineup)."""
    import polars as pl

    from dfs.optimize.run import optimize as run_opt

    out, info = run_opt(season, week, contest_type, entries, size, fee, contest_id, n_sims, seed, source)
    typer.echo(
        f"{info['run_id']}: {contest_type} {info['size']:,} entries x ${info['fee']:g} ({info['payouts']}); "
        f"{info['n_candidates']} candidates, {n_sims:,} sims, source={info['source']}"
    )
    with pl.Config(
        tbl_rows=-1, tbl_cols=-1, tbl_width_chars=250, fmt_str_lengths=200, tbl_hide_dataframe_shape=True
    ):
        typer.echo(
            out.drop("player_ids").with_columns(
                pl.col("mean", "ev", "ev_rank", "dupes").round(2),
                (pl.col("roi", "p_cash", "p_top1", "p_win") * 100).round(2),
            )
        )
    typer.echo(
        f"portfolio EV ${info['portfolio_ev']:.2f}  ROI {info['portfolio_roi']:+.1%}  (model estimate, not a promise)"
    )
    if not info.get("rank_with_info", True):
        typer.echo("lineups chosen and reported against the same field (strength mode, DECISIONS #65)")


@app.command("late-swap")
def late_swap_cmd(
    season: int = typer.Option(...),
    week: int = typer.Option(...),
    lineup: str = typer.Option(..., help="comma-separated: your 9 players (names, gsis ids or DST team)"),
    now: str = typer.Option(None, help="ISO time (UTC) to evaluate at; default = now"),
    contest_type: str = typer.Option("SE"),
    size: int = typer.Option(1000),
    fee: float = typer.Option(20.0),
    contest_id: int = typer.Option(None),
    use_actuals: bool = typer.Option(False, help="back-test: condition on final points of finished games"),
    seed: int = typer.Option(20261215),
    source: str = typer.Option("auto"),
) -> None:
    """Re-optimise the players whose games have not started, given everything locked so far."""
    from datetime import datetime

    from dfs.optimize.run import swap

    t = datetime.fromisoformat(now) if now else None
    r = swap(
        season,
        week,
        lineup.split(","),
        t,
        contest_type,
        size,
        fee,
        contest_id,
        use_actuals,
        seed=seed,
        source=source,
    )
    typer.echo(
        f"{r['started']} pool players are in games that have started: yours stay, the rest are unavailable"
    )
    typer.echo(f"current EV ${r['current_ev']:.2f}: {', '.join(r['current'])}")
    if r["swaps_in"]:
        typer.echo(
            f"best EV ${r['new_ev']:.2f}: OUT {', '.join(r['swaps_out'])}  IN {', '.join(r['swaps_in'])}"
        )
    else:
        typer.echo("no swap improves EV")


@backtest_app.command("contests")
def backtest_contests(
    season: int = typer.Option(2026), weeks: str = typer.Option("13,14"), n_sims: int = typer.Option(10_000)
) -> None:
    """Replay the stored real contests: pre-lock picks scored against the real field and payouts."""
    import duckdb
    import polars as pl

    from dfs.backtest.contest_replay import replay_week
    from dfs.core.paths import WAREHOUSE

    res, cal = [], []
    for w in [int(x) for x in weeks.split(",")]:
        r, c, _, _ = replay_week(season, w, n_sims=n_sims, log=typer.echo)
        res.append(r.with_columns(pl.lit(w).alias("week")))
        if c is not None:
            cal.append(c.with_columns(pl.lit(w).alias("week")))
    r = pl.concat(res)
    with duckdb.connect(str(WAREHOUSE)) as con:
        con.register("_r", r.to_arrow())
        con.execute("CREATE OR REPLACE TABLE contest_replay AS SELECT * FROM _r")
        if cal:
            con.register("_c", pl.concat(cal).to_arrow())
            con.execute("CREATE OR REPLACE TABLE contest_ev_calibration AS SELECT * FROM _c")
    typer.echo(
        f"total: fees ${(r['fee'] * r['k']).sum():,.0f}, predicted EV ${r['pred_ev'].sum():,.0f}, "
        f"realized ${r['realized'].sum():,.0f}  ({r.height} contests, {r['week'].n_unique()} slates)"
    )


@app.command()
def build() -> None:
    """Rebuild all warehouse marts from the cached raw layer (no downloads)."""
    from dfs.staging.build import build_all

    out = build_all(log=typer.echo)
    typer.echo(f"run_id {out['run_id']}")


@app.command()
def version() -> None:
    typer.echo("dfs 0.1.0")
