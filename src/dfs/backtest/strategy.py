"""Strategy back-test against REAL fields (DECISIONS #62).

For every slate with a real contest field, pick lineups with pre-lock information only (walk-forward projections,
lock-time news, walk-forward ownership, simulated fields), then score them against many random subsamples of
the real field at a target contest size with a real SE payout template. A subsample of M - k real entries + our k
entries is a realistic contest of size M; averaging over subsamples removes subsampling noise but not the slate's
outcome, so uncertainty is reported by bootstrapping over slates.
"""

from __future__ import annotations

from dataclasses import dataclass

import duckdb
import numpy as np
import polars as pl

from dfs.backtest.contest_replay import FieldConfig, build_fields, contest_fee, real_entries
from dfs.contest.ev import ContestSim, Payouts, lineup_points
from dfs.core.paths import WAREHOUSE
from dfs.field.pool import slate_pool
from dfs.field.sim import Field
from dfs.optimize.lineup import LineupBuilder, Pool
from dfs.optimize.portfolio import candidates, greedy_portfolio, sim_points
from dfs.sim.run import run as run_sim

SE_TEMPLATE = 198612488  # 2026 W14 $125K Red Zone [Single Entry], $50, 2,839 entries (stored payout table)


@dataclass
class Scenario:
    name: str
    size: int
    entries: int  # our entries (1 = SE)
    fee: float = 20.0


SCENARIOS = (Scenario("SE-1000", 1000, 1), Scenario("SE-4000", 4000, 1), Scenario("3max-2000", 2000, 3))


def realized(ours: np.ndarray, real: np.ndarray, pay: Payouts, R: int = 300, seed: int = 0) -> np.ndarray:
    """ours: (k,) actual scores of lineups entered TOGETHER; real: actual scores of the real field.
    Returns (R,) total payout of our k entries over R random contests of M - k real entries + ours."""
    rng = np.random.default_rng(seed)
    k, M = len(ours), pay.size
    x = np.round(ours, 2)
    out = np.zeros(R)
    for r in range(R):
        f = np.sort(np.round(rng.choice(real, M - k, replace=len(real) < M - k), 2))
        hi = len(f) - np.searchsorted(f, x, side="right")
        eq = np.searchsorted(f, x, side="right") - np.searchsorted(f, x, side="left")
        own_above = (x[None, :] > x[:, None]).sum(1)
        own_eq = (x[None, :] == x[:, None]).sum(1) - 1
        a, t = hi + own_above, eq + own_eq
        out[r] = ((pay.C(a + t + 1.0) - pay.C(a.astype(float))) / (t + 1)).sum()
    return out


def realized_single(
    scores: np.ndarray, real: np.ndarray, pay: Payouts, R: int = 300, seed: int = 0
) -> np.ndarray:
    """(K,) mean payout of each lineup entered ALONE (vectorised over lineups)."""
    rng = np.random.default_rng(seed)
    M = pay.size
    x = np.round(scores, 2)
    acc = np.zeros(len(x))
    for _ in range(R):
        f = np.sort(np.round(rng.choice(real, M - 1, replace=len(real) < M - 1), 2))
        right = np.searchsorted(f, x, side="right")
        a = (len(f) - right).astype(float)
        t = (right - np.searchsorted(f, x, side="left")).astype(float)
        acc += (pay.C(a + t + 1) - pay.C(a)) / (t + 1)
    return acc / R


def _real_contest(season: int, week: int) -> int:
    """The real field to replay against: 2020 = the 3-max nickel; 2026 = the largest SE contest."""
    with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
        q = (
            "SELECT contest_id FROM contest WHERE season = ? AND week = ? AND observed_max_entries_per_user <= 3 "
            "ORDER BY entries DESC LIMIT 1"
        )
        return c.sql(q, params=[season, week]).fetchall()[0][0]


def slate(
    season: int, week: int, seed: int = 7, n_sims: int = 6000, R: int = 300, log=print
) -> tuple[pl.DataFrame, pl.DataFrame]:
    pool, _ = slate_pool(season, week, "historical")
    if "own_few" in pool.columns and pool["own_se"].null_count() == pool.height:
        pool = pool.with_columns(
            pl.col("own_few").alias("own_se")
        )  # 2020: the 3-max model is the closest to SE
    res = run_sim(season, week, n=n_sims, seed=seed, source="historical", persist=False, lock=True)
    pts = sim_points(pool, res.players, res.points)
    res_h = run_sim(season, week, n=n_sims, seed=seed + 1, source="historical", persist=False, lock=True)
    pts_h = sim_points(pool, res_h.players, res_h.points)
    cid = _real_contest(season, week)
    # strength follows the REAL field being replayed (2020 nickel: fee unknown = low stakes), not the template fee
    fields = build_fields(pool, "SE", FieldConfig(), seed, fee=contest_fee(cid))
    no_info = [Field(f.lineups, f.pool, f.params, f.seed, f.weights, None) for f in fields]
    cands = candidates(pool, pts, n=1500, seed=seed)
    act = pool["actual_dk_points"].fill_null(0.0).to_numpy()
    _, real_pts, _ = real_entries(cid, pool)
    real_pts = np.asarray(real_pts, float)
    X = lineup_points(pts, cands)
    # baselines that need no field: best mean projection (MILP) and best p90 among candidates
    b = LineupBuilder(Pool.from_df(pool))
    proj_opt = np.sort(b.solve(pool["proj"].to_numpy()))
    template = Payouts.from_contest(SE_TEMPLATE)
    picks, cal = [], []
    for sc in SCENARIOS:
        pay = template.scaled(sc.size, sc.fee)
        cs, cs_h, cs_ni = (
            ContestSim(pts, fields, pay),
            ContestSim(pts_h, fields, pay),
            ContestSim(pts, no_info, pay),
        )
        ev = cs.evaluate(cands).ev
        ev_h = cs_h.evaluate(cands).ev
        strategies: dict[str, np.ndarray] = {}
        if sc.entries == 1:
            strategies["ev_max"] = cands[[int(np.argmax(ev))]]
            strategies["ev_max_no_info"] = cands[[int(np.argmax(cs_ni.evaluate(cands).ev))]]
            strategies["proj_max"] = proj_opt[None, :]
            strategies["p90_max"] = cands[[int(np.argmax(np.quantile(X, 0.9, axis=0)))]]
            strategies["mean_max_cand"] = cands[[int(np.argmax(X.mean(0)))]]
            # candidate-level calibration: predicted (holdout) EV vs realized payout, every candidate alone
            rz = realized_single(act[cands].sum(1), real_pts, pay, R=max(50, R // 3), seed=seed)
            cal.append(
                pl.DataFrame(
                    {
                        "season": season,
                        "week": week,
                        "scenario": sc.name,
                        "pred_ev": ev_h,
                        "realized": rz,
                        "fee": pay.fee,
                        "mean": X.mean(0),
                    }
                )
            )
        else:
            chosen, _ = greedy_portfolio(cs, cands, sc.entries)
            strategies["ev_greedy"] = cands[chosen]
            order = np.argsort(-X.mean(0))
            top, sets = [], []
            for j in order:  # top-k by mean with the same overlap rule
                if all(len(set(cands[j]) & s) <= 6 for s in sets):
                    top.append(j)
                    sets.append(set(cands[j]))
                if len(top) == sc.entries:
                    break
            strategies["mean_topk"] = cands[top]
        for name, lu in strategies.items():
            r = realized(act[lu].sum(1), real_pts, pay, R=R, seed=seed)
            pred = float(cs_h.portfolio(lu).mean())
            picks.append(
                {
                    "season": season,
                    "week": week,
                    "scenario": sc.name,
                    "strategy": name,
                    "k": len(lu),
                    "fee": pay.fee,
                    "size": pay.size,
                    "pred_ev": pred,
                    "realized_mean": float(r.mean()),
                    "p_any_cash": float((r > 0).mean()),
                    "actual_best": float(act[lu].sum(1).max()),
                    "mean_proj": float(lineup_points(pts, lu).mean()),
                    "real_contest": cid,
                }
            )
        log(
            f"{season} W{week} {sc.name}: "
            + ", ".join(
                f"{p['strategy']} {p['realized_mean'] / (p['fee'] * p['k']) - 1:+.0%} (pred {p['pred_ev'] / (p['fee'] * p['k']) - 1:+.0%})"
                for p in picks
                if p["scenario"] == sc.name and p["week"] == week and p["season"] == season
            )
        )
    return pl.DataFrame(picks), pl.concat(cal)


def slate_bootstrap(d: pl.DataFrame, value: str, by: list[str], n: int = 5000, seed: int = 0) -> pl.DataFrame:
    """ROI with a 95% CI from resampling slates (the unit of independent outcomes)."""
    rng = np.random.default_rng(seed)
    out = []
    for key, g in d.group_by(by, maintain_order=True):
        g = g.with_columns((pl.col("season") * 100 + pl.col("week")).alias("gw"))
        per = g.group_by("gw").agg(pl.col(value).sum(), (pl.col("fee") * pl.col("k")).sum().alias("cost"))
        v, c = per[value].to_numpy(), per["cost"].to_numpy()
        idx = rng.integers(0, len(v), size=(n, len(v)))
        boot = v[idx].sum(1) / c[idx].sum(1) - 1
        out.append(
            dict(zip(by, key, strict=True))
            | {
                "slates": len(v),
                "roi": v.sum() / c.sum() - 1,
                "lo": float(np.quantile(boot, 0.025)),
                "hi": float(np.quantile(boot, 0.975)),
                "slates_won": int((v > c).sum()),
            }
        )
    return pl.DataFrame(out)
