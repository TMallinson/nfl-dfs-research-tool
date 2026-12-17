"""End-to-end: pool -> joint sims -> simulated fields -> payouts -> our lineups (SE pick / k-max portfolio)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import duckdb
import numpy as np
import polars as pl

from dfs.backtest.contest_replay import FieldConfig, build_fields, field_strength, for_contest
from dfs.contest.ev import ContestSim, Payouts
from dfs.core.paths import WAREHOUSE, new_run_id, utcnow_iso
from dfs.field.pool import slate_pool
from dfs.optimize.portfolio import (
    RANK_WITH_INFO,
    candidates,
    condition_on_results,
    greedy_portfolio,
    late_swap,
    ranking_sim,
    sim_points,
)
from dfs.ownership.model import segment
from dfs.sim.run import run as run_sim


def payout_template(seg: str, size: int, fee: float, contest_id: int | None = None) -> tuple[Payouts, str]:
    """Payouts of a stored contest (by id), else the stored contest of the same segment closest in size,
    rescaled to (size, fee)."""
    if contest_id is not None:
        p = Payouts.from_contest(contest_id)
        return p, f"contest {contest_id}"
    with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
        ct = c.sql(
            "SELECT contest_id, entries, entry_fee, coalesce(max_entries_per_user, observed_max_entries_per_user) m "
            "FROM contest WHERE contest_id IN (SELECT DISTINCT contest_id FROM contest_payout)"
        ).fetchall()
    same = [r for r in ct if segment(r[2], r[3]) == seg] or ct
    best = min(same, key=lambda r: abs(np.log(r[1] / size)))
    return Payouts.from_contest(best[0]).scaled(size, fee), f"contest {best[0]} rescaled to {size} x ${fee:g}"


def prepare(
    season: int, week: int, seg: str, n_sims: int, seed: int, source: str, cfg: FieldConfig | None = None
):
    pool, meta = slate_pool(season, week, source)
    src = meta["source"]
    res = run_sim(season, week, n=n_sims, seed=seed, source=src, persist=False, lock=(src == "historical"))
    pts = sim_points(pool, res.players, res.points)
    fields = build_fields(pool, seg, cfg or FieldConfig(), seed)
    return pool, pts, fields, meta


def optimize(
    season: int,
    week: int,
    seg: str = "SE",
    entries: int = 1,
    size: int = 1000,
    fee: float = 20.0,
    contest_id: int | None = None,
    n_sims: int = 10_000,
    seed: int = 20261215,
    source: str = "auto",
    max_overlap: int = 6,
    persist: bool = True,
) -> tuple[pl.DataFrame, dict]:
    pool, pts, fields, meta = prepare(season, week, seg, n_sims, seed, source)
    pay, pay_src = payout_template(seg, size, fee, contest_id)
    fields = for_contest(fields, FieldConfig(), pay.fee, seed)  # field strength by stakes (DECISIONS #66)
    cs_rank = ranking_sim(ContestSim(pts, fields, pay), fields)  # choose (DECISIONS #64, #65) ...
    cands = candidates(pool, pts, n=1500, seed=seed)
    chosen, evs = greedy_portfolio(cs_rank, cands, entries, max_overlap=max_overlap)
    # report on independent sims (the selection used the first set)
    res_h = run_sim(
        season,
        week,
        n=n_sims,
        seed=seed + 1,
        source=meta["source"],
        persist=False,
        lock=(meta["source"] == "historical"),
    )
    pts_h = sim_points(pool, res_h.players, res_h.points)
    cs_h = ContestSim(pts_h, fields, pay)  # ... and report with the field's information edge
    r = cs_h.evaluate(cands[chosen])
    ev_rank = ranking_sim(cs_h, fields).evaluate(cands[chosen]).ev
    evs = evs[:-1] + [float(cs_h.portfolio(cands[chosen]).mean())] if evs else evs
    names = pool["name"].to_list()
    salary = pool["salary"].to_numpy()
    out = pl.DataFrame(
        {
            "entry": np.arange(1, len(chosen) + 1),
            "lineup": [", ".join(names[i] for i in cands[j]) for j in chosen],
            "player_ids": [",".join(pool["player_id"][cands[j].tolist()].to_list()) for j in chosen],
            "salary": [int(salary[cands[j]].sum()) for j in chosen],
            "mean": r.mean_score,
            "ev": r.ev,
            "roi": r.roi,
            "ev_rank": ev_rank,  # the EV the choice was based on (no information edge)
            "p_cash": r.p_cash,
            "p_top1": r.p_top1,
            "p_win": r.p_win,
            "dupes": r.dupes,
        }
    )
    info = {
        "run_id": new_run_id("opt"),
        "created_at": utcnow_iso(),
        "season": season,
        "week": week,
        "segment": seg,
        "entries": entries,
        "size": pay.size,
        "fee": pay.fee,
        "payouts": pay_src,
        "portfolio_ev": evs[-1] if evs else None,
        "portfolio_roi": (evs[-1] / (pay.fee * len(chosen)) - 1) if evs else None,
        "n_candidates": int(len(cands)),
        "rank_with_info": RANK_WITH_INFO,
        "field_strength": field_strength(FieldConfig(), pay.fee),
        "n_sims": n_sims,
        "seed": seed,
        **{k: v for k, v in meta.items()},
    }
    if persist:
        save(out, info)
    return out, info


def save(out: pl.DataFrame, info: dict) -> None:
    from dfs.core.db import append
    from dfs.staging.build import code_version

    d = out.with_columns(pl.lit(info["run_id"]).alias("run_id"))
    with duckdb.connect(str(WAREHOUSE)) as c:
        append(c, "optimize_lineup", d)
        c.execute("""CREATE TABLE IF NOT EXISTS run_registry (run_id VARCHAR PRIMARY KEY, kind VARCHAR,
            created_at VARCHAR, code_version VARCHAR, data_snapshot VARCHAR, seed BIGINT, params JSON)""")
        c.execute(
            "INSERT INTO run_registry VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                info["run_id"],
                "optimize",
                info["created_at"],
                code_version(),
                info.get("projection_run_id"),
                info["seed"],
                json.dumps(info, default=str),
            ],
        )


def resolve_lineup(pool: pl.DataFrame, names: list[str]) -> np.ndarray:
    from dfs.core.names import name_key
    from dfs.core.teams import dst_name_to_team

    key = {name_key(n): i for i, n in enumerate(pool["name"].to_list())}
    key.update(
        {p: i for i, p in enumerate(pool["player_id"].to_list())}
    )  # gsis ids and DST team abbreviations
    idx = []
    for n in names:
        n = n.strip()
        i = key.get(n, key.get(name_key(n), key.get(dst_name_to_team(n) or "")))
        if i is None:
            raise SystemExit(f"not in the pool: {n!r}")
        idx.append(i)
    return np.array(idx)


def swap(
    season: int,
    week: int,
    lineup: list[str],
    now: datetime | None = None,
    seg: str = "SE",
    size: int = 1000,
    fee: float = 20.0,
    contest_id: int | None = None,
    use_actuals: bool = False,
    n_sims: int = 10_000,
    seed: int = 20261215,
    source: str = "auto",
):
    """Late swap: players whose game has kicked off by `now` are fixed; with use_actuals (back-tests) the
    games that have finished are conditioned on their final DK points."""
    pool, pts, fields, meta = prepare(season, week, seg, n_sims, seed, source)
    now = now or datetime.now(UTC)
    ko = pool["kickoff_utc"].to_list()
    started = np.array([k is not None and k.astimezone(UTC) <= now for k in ko])
    if use_actuals:
        done = np.array([k is not None and (now - k.astimezone(UTC)).total_seconds() > 4 * 3600 for k in ko])
        final = {
            p: float(v)
            for p, v, d in zip(pool["player_id"], pool["actual_dk_points"].fill_null(0.0), done, strict=True)
            if d
        }
        pts = condition_on_results(pts, pool, final)
    pay, _ = payout_template(seg, size, fee, contest_id)
    fields = for_contest(fields, FieldConfig(), pay.fee, seed)  # field strength by stakes (DECISIONS #66)
    cs = ContestSim(pts, fields, pay)
    cur = resolve_lineup(pool, lineup)
    cs_rank = ranking_sim(cs, fields)
    new, _, r_cur = late_swap(cs, pool, cur, started, seed=seed, cs_rank=cs_rank)
    names = pool["name"].to_list()
    new_ev = float(cs.evaluate(new[None, :]).ev[0])
    return {
        "started": int(started.sum()),
        "current": [names[i] for i in np.sort(cur)],
        "current_ev": float(r_cur.ev[0]),
        "new": [names[i] for i in new],
        "new_ev": new_ev,
        "swaps_out": sorted(set(names[i] for i in cur) - set(names[i] for i in new)),
        "swaps_in": sorted(set(names[i] for i in new) - set(names[i] for i in cur)),
    }
