"""Break-even field strength per real contest (DECISIONS #66).

A real field as a whole must realize the prize pool, about -rake. The strength at which our predicted ROI of ALL
its real entries equals their realized ROI is a direct, payout-weighted estimate of how much the real field knows
beyond our projections. Recompute it each week from the standings CSVs.
"""

from __future__ import annotations

import numpy as np
import polars as pl

GRID = (0.0, 2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 15.0, 20.0)
MAX_ENTRIES = 5000  # the leave-one-out realized payout is O(n^2)


def implied(grid: np.ndarray, pred: np.ndarray, real: float) -> float:
    """Strength at which the (decreasing) predicted-ROI curve crosses the realized ROI; clipped to the grid."""
    return float(np.interp(real, pred[::-1], grid[::-1]))


def breakeven(season: int, week: int, n_sims: int = 10_000, seed: int = 7, log=print) -> pl.DataFrame:
    from dfs.backtest.contest_replay import (
        FieldConfig,
        build_fields,
        contests_for,
        real_entries,
        realized_payout,
    )
    from dfs.contest.ev import ContestSim, Payouts
    from dfs.field.pool import slate_pool
    from dfs.field.sim import Field
    from dfs.optimize.portfolio import sim_points
    from dfs.sim.run import run as run_sim

    pool, _ = slate_pool(season, week, "historical")
    res = run_sim(season, week, n=n_sims, seed=seed + 1, source="historical", persist=False, lock=True)
    pts = sim_points(pool, res.players, res.points)
    grid = np.array(GRID)
    fields, rows = {}, []
    for ct in contests_for(season, week).iter_rows(named=True):
        seg = ct["segment"] if ct["segment"] in ("SE", "HS", "MME") else "SE"
        lu, rp, _ = real_entries(ct["contest_id"], pool)
        if not len(rp) or len(rp) > MAX_ENTRIES:
            log(f"  skip {ct['contest_name'][:40]} ({len(rp)} entries)")
            continue
        if seg not in fields:
            fields[seg] = build_fields(pool, seg, FieldConfig(), seed)
        pay = Payouts.from_contest(ct["contest_id"])
        cost = pay.fee * len(rp)
        real = sum(realized_payout(s, np.delete(rp, i), pay) for i, s in enumerate(rp)) / cost - 1
        pred = np.array(
            [
                ContestSim(
                    pts,
                    [Field(f.lineups, f.pool, f.params, f.seed, f.weights, None, s) for f in fields[seg]],
                    pay,
                )
                .evaluate(lu)
                .ev.sum()
                / cost
                - 1
                for s in grid
            ]
        )
        rows.append(
            {
                "season": season,
                "week": week,
                "contest_id": ct["contest_id"],
                "contest": ct["contest_name"],
                "segment": seg,
                "fee": pay.fee,
                "entries": len(rp),
                "real_roi": real,
                "pred_roi_at_0": pred[0],
                "breakeven_strength": implied(grid, pred, real),
            }
        )
        log(
            f"  {ct['contest_name'][:40]:40s} {seg} ${pay.fee:g}: break-even strength {rows[-1]['breakeven_strength']:.1f}"
        )
    return pl.DataFrame(rows)
