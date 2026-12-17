"""Our lineups: candidate generation, SE pick, 3/5-max greedy portfolio, late swap (DECISIONS #58).

* Candidates: noisy optimizer on OUR projections with a GPP objective (mean blended with the sim's p90),
  diverse construction rules. Their only job is to cover the good region; the EV engine decides.
* SE: the single highest-EV candidate against the simulated field of that contest.
* k-max: greedy on the exact joint payout E[sum of our payouts] (our entries compete with each other too),
  with a max-overlap rule (Hunter, Vielma & Zaman 2016 style marginal gain).
* Late swap: players in started games are fixed (ours in, everyone else's out); games are simulated
  independently (DECISIONS #51), so conditioning on completed games = replacing those players' sims by their
  final points.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from dfs.contest.ev import ContestSim, EVResult
from dfs.field.sim import FieldParams, simulate_field
from dfs.optimize.lineup import LineupBuilder, Pool

GPP_STACK = (0.0, 0.35, 0.50, 0.15)

# DECISIONS #64: the field's information edge (#59 outcome shift) sets the ROI LEVEL correctly but, as a
# per-player shift tied to the field's ownership tilt, it ranks contrarian lineups in the wrong direction on real
# fields (slope -2.2 [-3.6, -0.5] vs +1 expected). So lineups are RANKED against fields without the shift, and
# every reported EV/ROI still uses the info-aware fields.
# DECISIONS #65: the default field now carries its edge as a STRENGTH (pts added to every field lineup), which
# without_info() keeps, so ranking and reporting use the same fields; this switch matters only in "shift" mode.
RANK_WITH_INFO = False


def ranking_fields(fields: list) -> list:
    """The fields used to choose lineups (see RANK_WITH_INFO)."""
    return list(fields) if RANK_WITH_INFO else [f.without_info() for f in fields]


def separate_ranking(fields: list) -> bool:
    """Whether choosing needs its own ContestSim: only when some field carries a #59 outcome shift. In strength
    mode (#65) the ranking fields equal the reporting fields, and a second sim would only double the memory."""
    return not RANK_WITH_INFO and any(getattr(f, "shift", None) is not None for f in fields)


def ranking_sim(cs, fields: list):
    """`cs` itself when the ranking fields equal its fields, else a ContestSim on the ranking fields."""
    from dfs.contest.ev import ContestSim

    return ContestSim(cs.points, ranking_fields(fields), cs.payouts) if separate_ranking(fields) else cs


def sim_points(pool: pl.DataFrame, sim_players: pl.DataFrame, points: np.ndarray) -> np.ndarray:
    """(S, pool rows) points aligned to the pool; players the sim doesn't cover score 0."""
    pos = {p: i for i, p in enumerate(sim_players["player_id"].to_list())}
    idx = np.array([pos.get(p, -1) for p in pool["player_id"].to_list()])
    out = np.zeros((points.shape[0], pool.height), dtype=np.float32)
    ok = idx >= 0
    out[:, ok] = points[:, idx[ok]]
    return out


def gpp_score(points: np.ndarray, ceiling_weight: float = 0.5, q: float = 0.9) -> np.ndarray:
    return (1 - ceiling_weight) * points.mean(0) + ceiling_weight * np.quantile(points, q, axis=0)


def candidates(
    pool: pl.DataFrame,
    points: np.ndarray,
    n: int = 1500,
    seed: int = 0,
    sigma: float = 0.2,
    tilt: np.ndarray | None = None,
) -> np.ndarray:
    """n unique candidate lineups: half from the mean, half from a mean/p90 blend, varied stack rules.
    tilt: optional per-player points added to both objectives (e.g. an ownership fade)."""
    out = []
    add = 0.0 if tilt is None else np.asarray(tilt, float)
    for i, cw in enumerate((0.0, 0.5)):
        d = pool.with_columns(pl.Series("proj", gpp_score(points, cw).astype(float) + add))
        p = FieldParams(
            segment="SE",
            sigma=sigma,
            stack_p=GPP_STACK,
            bring_back=0.5,
            no_vs_dst=1.0,
            flex_p=None,
            flex_te=0.15,
        )
        out.append(simulate_field(d, n // 2, p, seed=seed + i).lineups)
    lu = np.unique(np.sort(np.vstack(out), axis=1), axis=0)
    return lu


def pick_se(cs: ContestSim, cands: np.ndarray) -> tuple[int, EVResult]:
    r = cs.evaluate(cands)
    return int(np.argmax(r.ev)), r


def greedy_portfolio(
    cs: ContestSim, cands: np.ndarray, k: int, max_overlap: int = 6, shortlist: int = 300
) -> tuple[list[int], list[float]]:
    """Indices into cands of k lineups chosen by marginal joint EV; returns the running portfolio EV too."""
    r = cs.evaluate(cands)
    short = np.argsort(-r.ev)[:shortlist]
    chosen: list[int] = [int(short[0])]
    evs = [float(r.ev[short[0]])]
    sets = [set(cands[short[0]].tolist())]
    for _ in range(1, k):
        best, best_ev = None, -np.inf
        for j in short:
            if j in chosen or any(len(s & set(cands[j].tolist())) > max_overlap for s in sets):
                continue
            ev = float(cs.portfolio(cands[chosen + [int(j)]]).mean())
            if ev > best_ev:
                best, best_ev = int(j), ev
        if best is None:
            break
        chosen.append(best)
        evs.append(best_ev)
        sets.append(set(cands[best].tolist()))
    return chosen, evs


def condition_on_results(points: np.ndarray, pool: pl.DataFrame, final: dict[str, float]) -> np.ndarray:
    """Replace the sims of players whose games are complete by their final DK points (player_id -> points)."""
    pts = points.copy()
    ids = pool["player_id"].to_list()
    for i, pid in enumerate(ids):
        if pid in final:
            pts[:, i] = final[pid]
    return pts


def late_swap(
    cs: ContestSim,
    pool: pl.DataFrame,
    current: np.ndarray,
    started: np.ndarray,
    n: int = 300,
    seed: int = 0,
    sigma: float = 0.2,
    cs_rank: ContestSim | None = None,
) -> tuple[np.ndarray, EVResult, EVResult]:
    """Best swap of the current lineup (pool row indices) given a boolean mask of players whose games have
    started. The choice is made on cs_rank (default cs); EVs are reported on cs.
    Returns (new lineup, EV results of all considered lineups, the current lineup's EV result)."""
    keep = np.array([i for i in current if started[i]], dtype=int)
    out_mask = started.copy()
    out_mask[keep] = False
    b = LineupBuilder(Pool.from_df(pool))
    base = gpp_score(cs.points, 0.5)
    rng = np.random.default_rng(seed)
    lus = [np.sort(current)]
    for _ in range(n):
        s = base * np.exp(sigma * rng.standard_normal(len(base)))
        idx = b.solve(s, lock_in=keep, lock_out=np.where(out_mask)[0], no_vs_dst=True)
        if idx is not None:
            lus.append(np.sort(idx))
    lus = np.unique(np.vstack(lus), axis=0)
    rank = (cs_rank or cs).evaluate(lus).ev
    best = int(np.argmax(rank))
    r = cs.evaluate(lus)
    cur = cs.evaluate(np.sort(current)[None, :])
    return lus[best], r, cur
