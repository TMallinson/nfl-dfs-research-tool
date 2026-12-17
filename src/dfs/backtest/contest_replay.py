"""Replay real DK contests: build the pre-lock contest simulation, pick our lineups, score them against the
REAL field with actual points, and check the EV engine's calibration on the real entries."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass

import duckdb
import numpy as np
import polars as pl

from dfs.contest.ev import ContestSim, Payouts
from dfs.core.paths import DATA, WAREHOUSE
from dfs.field.pool import slate_pool
from dfs.field.sim import Field, FieldParams, simulate_field, simulate_own_field
from dfs.optimize.portfolio import candidates, greedy_portfolio, ranking_sim, sim_points
from dfs.ownership.model import segment
from dfs.sim.run import run as run_sim

FIELD_CACHE = DATA / "sims" / "fields"


@dataclass
class FieldConfig:
    """DECISIONS #56/#59."""

    sigma: float = 0.12
    w_soft: float = (
        0.75  # target ownership = w * softmax model + (1 - w) * the optimizer field's own marginals
    )
    sigma_own: float = (
        0.8  # SD of log(actual own / predicted own) beyond sampling noise (2020+2026: 0.76-0.97)
    )
    info_pts: float = 1.5  # "shift" mode: pts per log-unit of ownership surprise (2020: 2.1, 2026: 1.1)
    gen_tilt: float = (
        0.3  # how much of the public view the generator sees (coverage only; targets do the rest)
    )
    replicates: int = 4
    n: int = 2000
    max_w: float = (
        20.0  # weight cap (x mean) in the reweighting: lower = more diverse field, looser marginals
    )
    # how the field's information edge enters OUTCOMES (these never change the field's lineups):
    # "shift" = #59 per-player outcome shift tied to the public view; "strength" = #65 points added to every
    # field lineup's score, independent of what it rosters (SD strength_tau across replicates)
    # Strength = the real field's lead over our simulated field at its 90th percentile, both scored on actual
    # points, by stakes (DECISIONS #66): 2020 low-stakes 3-max fields +3.0 (11 slates); 2026 $25-$5,300 fields
    # +7.0 (2 slates, 11 contests). Within a slate SE / HS / MME fields did not differ, so stakes is the only
    # split. Unknown fee = low stakes. tau = 0: untested.
    info_mode: str = "strength"
    strength_low: float = 3.0
    strength_high: float = 7.0
    strength_fee_cut: float = 20.0  # entry fee at which a field counts as "high" (2026-like) stakes
    strength_tau: float = 0.0


OUTCOME_ONLY = (
    "info_mode",
    "strength_low",
    "strength_high",
    "strength_fee_cut",
    "strength_tau",
)  # excluded from the field cache key


def field_strength(cfg: FieldConfig, fee: float | None) -> float:
    """Points added to every field lineup for a contest with this entry fee (#66)."""
    return cfg.strength_high if fee is not None and fee >= cfg.strength_fee_cut else cfg.strength_low


def for_contest(fields: list[Field], cfg: FieldConfig, fee: float | None, seed: int) -> list[Field]:
    """The fields with the information edge of a contest at this entry fee (strength mode); as is in shift mode."""
    if cfg.info_mode == "shift":
        return fields
    if cfg.info_mode != "strength":
        raise ValueError(f"unknown info_mode {cfg.info_mode!r}")
    z = np.random.default_rng([seed, 65]).standard_normal(len(fields))
    s = field_strength(cfg, fee)
    return [
        Field(f.lineups, f.pool, f.params, f.seed, f.weights, None, s + cfg.strength_tau * z[r])
        for r, f in enumerate(fields)
    ]


def contest_fee(contest_id: int) -> float | None:
    with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
        r = c.sql("SELECT entry_fee FROM contest WHERE contest_id = ?", params=[contest_id]).fetchall()
    return r[0][0] if r else None


def contests_for(season: int, week: int) -> pl.DataFrame:
    with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
        ct = c.sql(
            "SELECT contest_id, contest_name, entries, entry_fee, coalesce(max_entries_per_user, "
            "observed_max_entries_per_user) AS max_entries FROM contest WHERE season = ? AND week = ? "
            "AND contest_id IN (SELECT DISTINCT contest_id FROM contest_payout)",
            params=[season, week],
        ).pl()
    return ct.with_columns(
        pl.struct("entry_fee", "max_entries")
        .map_elements(lambda r: segment(r["entry_fee"], r["max_entries"]), return_dtype=pl.Utf8)
        .alias("segment")
    )


def build_fields(
    pool: pl.DataFrame, seg: str, cfg: FieldConfig, seed: int, n: int | None = None, fee: float | None = None
) -> list[Field]:
    """cfg.replicates simulated fields (DECISIONS #56/#59/#60).
    Target ownership = w_soft * softmax model + (1 - w_soft) * a projection-optimizer pilot field's marginals
    (the salary-relief chalk the softmax misses). Each replicate draws a shared public view g ~ N(0, 1) per player
    that tilts its target by exp(sigma_own * g) and shifts outcomes by info_pts * sigma_own * g. The field is
    then sampled in ownership mode, so it matches the tilted target with full diversity (no reweighting)."""
    n = n or cfg.n
    key = hashlib.sha1(
        json.dumps(
            [
                pool["slate_id"][0],
                seg,
                {k: v for k, v in asdict(cfg).items() if k not in OUTCOME_ONLY},
                seed,
                n,
                pool["player_id"].to_list(),
                pool["proj"].round(3).to_list(),
                pool[f"own_{seg.lower()}"].fill_null(-1).round(3).to_list(),
            ]
        ).encode()
    ).hexdigest()[:16]
    path = FIELD_CACHE / f"{pool['slate_id'][0]}_{seg}_{key}.npz"
    if path.exists():  # fields are deterministic given (pool, cfg, seed): reuse
        z = np.load(path)
        cached = [Field(z[f"l{r}"], pool, asdict(cfg), seed, None, z[f"s{r}"]) for r in range(cfg.replicates)]
        return for_contest(cached, cfg, fee, seed)
    col = f"own_{seg.lower()}"
    soft = pool[col].fill_null(0.0).to_numpy() if col in pool.columns else None
    pos = pool["dk_pos"].to_numpy()
    active = pool["proj"].fill_null(0.0).to_numpy() >= 0.5
    pilot = simulate_field(
        pool, 1000, FieldParams.for_segment(seg, sigma=cfg.sigma, casual_share=0.0), seed=seed
    )
    opt_own = pilot.ownership()["sim_own"].to_numpy()
    base = opt_own if soft is None or soft.sum() == 0 else cfg.w_soft * soft + (1 - cfg.w_soft) * opt_own
    out = []
    for r in range(cfg.replicates):
        g = np.random.default_rng([seed, r, 59]).standard_normal(pool.height)
        target = base * np.exp(cfg.sigma_own * g)
        for q in np.unique(pos):  # keep roster math: each position keeps its total
            m = pos == q
            if target[m].sum() > 0:
                target[m] *= base[m].sum() / target[m].sum()
        f = simulate_own_field(
            pool, np.minimum(target, 95.0), n, FieldParams.for_segment(seg), seed=seed + 101 * r
        )
        f.shift = np.where(active, cfg.info_pts * cfg.sigma_own * g, 0.0)
        out.append(f)
    FIELD_CACHE.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        path,
        **{f"l{r}": f.lineups for r, f in enumerate(out)},
        **{f"s{r}": f.shift for r, f in enumerate(out)},
    )
    return for_contest(out, cfg, fee, seed)


def real_entries(contest_id: int, pool: pl.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Real lineups as pool-row indices (complete lineups only), their DK points, and entry ids."""
    with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
        lp = c.sql(
            "SELECT entry_id, player_id FROM contest_lineup_player WHERE contest_id = ? AND player_id IS NOT NULL",
            params=[contest_id],
        ).pl()
        pts = c.sql(
            "SELECT entry_id, points FROM contest_entry WHERE contest_id = ?", params=[contest_id]
        ).pl()
    row = {p: i for i, p in enumerate(pool["player_id"].to_list())}
    lp = lp.with_columns(pl.col("player_id").replace_strict(row, default=None).alias("r")).drop_nulls("r")
    g = lp.group_by("entry_id").agg(pl.col("r").sort()).filter(pl.col("r").list.len() == 9)
    g = g.join(pts, on="entry_id")
    return np.array(g["r"].to_list(), dtype=np.int64), g["points"].to_numpy(), g["entry_id"].to_numpy()


def realized_payout(score: float, field_scores: np.ndarray, pay: Payouts) -> float:
    """Our entry added to the real field (field_scores = all real entries, ours excluded)."""
    s = np.round(field_scores, 2)
    x = round(float(score), 2)
    a, t = float((s > x).sum()), float((s == x).sum())
    return float((pay.C(np.array([a + t + 1]))[0] - pay.C(np.array([a]))[0]) / (t + 1))


def replay_week(
    season: int, week: int, cfg: FieldConfig | None = None, n_sims: int = 10_000, seed: int = 7, log=print
):
    cfg = cfg or FieldConfig()
    pool, _ = slate_pool(season, week, "historical")
    res = run_sim(season, week, n=n_sims, seed=seed, source="historical", persist=False, lock=True)
    pts = sim_points(pool, res.players, res.points)
    actual = pool["actual_dk_points"].fill_null(0.0).to_numpy()
    # independent sims for reporting: the pick is chosen on pts, its EV is reported on pts_hold (no winner's curse
    # from sim noise; model bias remains)
    res_h = run_sim(season, week, n=n_sims, seed=seed + 1, source="historical", persist=False, lock=True)
    pts_hold = sim_points(pool, res_h.players, res_h.points)
    cands = candidates(pool, pts, n=1500, seed=seed)
    log(f"{season} W{week}: {pool.height} players, {len(cands)} candidates")
    rows, calib = [], []
    fields_by_seg: dict[str, list[Field]] = {}
    for ct in contests_for(season, week).iter_rows(named=True):
        seg = ct["segment"] if ct["segment"] in ("SE", "HS", "MME") else "SE"
        if seg not in fields_by_seg:
            fields_by_seg[seg] = build_fields(pool, seg, cfg, seed)
        pay = Payouts.from_contest(ct["contest_id"])
        fields = for_contest(fields_by_seg[seg], cfg, ct["entry_fee"], seed)  # strength by stakes (#66)
        cs = ContestSim(pts, fields, pay)
        cs_hold = ContestSim(pts_hold, fields, pay)
        real_lu, real_pts, _ = real_entries(ct["contest_id"], pool)
        k = int(min(ct["max_entries"] or 1, 5))
        cs_rank = ranking_sim(cs, fields)  # choose as production does (#64, #65)
        chosen, _ = greedy_portfolio(cs_rank, cands, k)
        ours = cands[chosen]
        our_actual = actual[ours].sum(1)
        realized = sum(realized_payout(s, real_pts, pay) for s in our_actual)
        r_all = cs_hold.evaluate(ours)
        ev_hold = float(cs_hold.portfolio(ours).mean())
        rows.append(
            {
                "contest_id": ct["contest_id"],
                "name": ct["contest_name"],
                "segment": seg,
                "entries": ct["entries"],
                "fee": ct["entry_fee"],
                "k": len(chosen),
                "pred_ev_insample": float(cs.portfolio(ours).mean()),
                "pred_ev": ev_hold,
                "pred_roi": ev_hold / (pay.fee * len(chosen)) - 1,
                "pred_p_cash_first": float(r_all.p_cash[0]),
                "realized": realized,
                "realized_roi": realized / (pay.fee * len(chosen)) - 1,
                "our_best_score": float(our_actual.max()),
                "cash_line": float(
                    np.sort(real_pts)[::-1][min(int((pay.prize > 0).sum()), len(real_pts)) - 1]
                ),
                "winning": float(real_pts.max()),
            }
        )
        # EV-engine calibration on the real entries: predicted EV vs realized payout. Skipped above 5,000
        # entries: the leave-one-out payout is O(n^2), and scoring 117k real lineups x 10k sims needs ~9 GB.
        if len(real_lu) and len(real_pts) <= 5000:
            ev_real = cs_hold.evaluate(real_lu).ev
            realized_real = np.array(
                [realized_payout(s, np.delete(real_pts, i), pay) for i, s in enumerate(real_pts)]
            )
            calib.append(
                pl.DataFrame(
                    {
                        "contest_id": ct["contest_id"],
                        "segment": seg,
                        "fee": pay.fee,
                        "pred_ev": ev_real,
                        "realized": realized_real,
                    }
                )
            )
        log(
            f"  {ct['contest_name'][:40]:40s} {seg} k={len(chosen)} pred ROI {rows[-1]['pred_roi']:+.1%} "
            f"realized {rows[-1]['realized_roi']:+.1%} (best {our_actual.max():.1f}, cash {rows[-1]['cash_line']:.1f})"
        )
    return pl.DataFrame(rows), (pl.concat(calib) if calib else None), cands, pool
