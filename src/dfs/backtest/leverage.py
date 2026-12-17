"""Does the ownership/leverage part of EV earn its place? (DECISIONS #64)

For each slate with a real field, a wide candidate set (plain GPP candidates, plus candidates generated with an
explicit fade of predicted ownership) is scored three ways:
  * predicted EV on holdout sims, under three settings of the field's information edge (info_pts 0 / 0.75 / 1.5;
    the outcome shift is linear in info_pts, so the same field lineups are reused);
  * realized payout against subsamples of the REAL field (the one real outcome of the slate);
  * pseudo-realized payout in P independent sims against the simulated field: what the model itself expects
    the realized numbers to look like, which gives the power of a 13-slate test.

The question is decomposed as: holding a lineup's own points distribution fixed (mean, sd, p90, p99), does the
rest of predicted EV (ownership, duplication, correlation with the field) predict realized payout?
"""

from __future__ import annotations

import numpy as np
import polars as pl

from dfs.backtest.contest_replay import FieldConfig, build_fields, real_entries
from dfs.backtest.strategy import SCENARIOS, SE_TEMPLATE, _real_contest, realized_single
from dfs.contest.ev import ContestSim, Payouts, lineup_points
from dfs.core.paths import DATA
from dfs.field.pool import slate_pool
from dfs.field.sim import Field
from dfs.optimize.portfolio import candidates, sim_points
from dfs.sim.run import run as run_sim

INFO = (0.0, 0.75, 1.5)  # info_pts variants; FieldConfig().info_pts is the reference (1.5)
FADES = (0.0, 1.5, 3.0)  # pts per log-unit of predicted ownership removed when generating candidates
STRENGTH = (0.0, 2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 15.0, 20.0)  # field-strength grid, pts (#65)
PSEUDO_STRENGTH = 4.0  # strength used for the strength-mode pseudo-realities (~ measured mean/p90 gap, #65)
PSEUDO = DATA / "sims" / "leverage"
SE_SCEN = tuple(s for s in SCENARIOS if s.entries == 1)


def _actual_own(contest_id: int, pool: pl.DataFrame) -> np.ndarray:
    import duckdb

    from dfs.core.paths import WAREHOUSE

    with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
        a = c.sql(
            "SELECT player_id, sum(pct_recomputed) AS act FROM contest_ownership WHERE contest_id = ? GROUP BY 1",
            params=[contest_id],
        ).pl()
    return pool.select("player_id").join(a, on="player_id", how="left")["act"].fill_null(0.0).to_numpy()


def slate(
    season: int, week: int, seed: int = 7, n_sims: int = 6000, R: int = 100, P: int = 200, log=print
) -> tuple[pl.DataFrame, dict[str, np.ndarray]]:
    pool, _ = slate_pool(season, week, "historical")
    if "own_few" in pool.columns and pool["own_se"].null_count() == pool.height:
        pool = pool.with_columns(pl.col("own_few").alias("own_se"))
    res = run_sim(season, week, n=n_sims, seed=seed, source="historical", persist=False, lock=True)
    pts = sim_points(pool, res.players, res.points)
    res_h = run_sim(season, week, n=n_sims, seed=seed + 1, source="historical", persist=False, lock=True)
    pts_h = sim_points(pool, res_h.players, res_h.points)
    cfg = FieldConfig(info_mode="shift")  # needs the #59 shift to rescale it; strength is added below
    fields = build_fields(pool, "SE", cfg, seed)

    own = pool["own_se"].fill_null(0.0).to_numpy()
    active = pool["proj"].fill_null(0.0).to_numpy() >= 0.5
    lo = np.log(own + 0.5)
    lo_c = np.where(active, lo - lo[active].mean(), 0.0)
    blocks, groups = [], []
    for j, f in enumerate(FADES):
        cb = candidates(pool, pts, n=1000, seed=seed + 10 * j, tilt=-f * lo_c)
        blocks.append(cb)
        groups.append(np.full(len(cb), f))
    allc = np.vstack(blocks)
    cands, first = np.unique(np.sort(allc, axis=1), axis=0, return_index=True)
    fade = np.concatenate(groups)[first]

    cid = _real_contest(season, week)
    _, real_pts, _ = real_entries(cid, pool)
    real_pts = np.asarray(real_pts, float)
    act = pool["actual_dk_points"].fill_null(0.0).to_numpy()
    act_own = _actual_own(cid, pool)
    score = act[cands].sum(1)
    X = lineup_points(pts_h, cands)
    srt = np.sort(real_pts)
    out = {
        "season": season,
        "week": week,
        "fade": fade,
        "mean": X.mean(0),
        "sd": X.std(0),
        "p90": np.quantile(X, 0.90, axis=0),
        "p99": np.quantile(X, 0.99, axis=0),
        "own_pred": lo[cands].sum(1),
        "own_act": np.log(act_own + 0.5)[cands].sum(1),
        "score": score,
        "real_pct": np.searchsorted(srt, np.round(score, 2), side="left") / len(srt),
    }
    # how much stronger the REAL field is than our simulated one, both scored on the actual outcome (#65)
    real_lu, _, _ = real_entries(cid, pool)
    ra, sa = act[real_lu].sum(1), act[np.vstack([f.lineups for f in fields])].sum(1)
    for q in (0.5, 0.9, 0.99):
        out[f"gap_q{int(q * 100):02d}"] = float(np.quantile(ra, q) - np.quantile(sa, q))
    out["gap_mean"] = float(ra.mean() - sa.mean())
    pseudo: dict[str, np.ndarray] = {}
    template = Payouts.from_contest(SE_TEMPLATE)
    for sc in SE_SCEN:
        pay = template.scaled(sc.size, sc.fee)
        for info in INFO:
            k = info / cfg.info_pts
            fi = [
                Field(f.lineups, f.pool, f.params, f.seed, f.weights, None if info == 0 else f.shift * k)
                for f in fields
            ]
            r = ContestSim(pts_h, fi, pay).evaluate(cands)
            out[f"ev{int(info * 100):03d}_{sc.name}"] = r.ev
            if info == cfg.info_pts:
                out[f"dupes_{sc.name}"] = r.dupes
        for dlt in STRENGTH:
            fs = [Field(f.lineups, f.pool, f.params, f.seed, f.weights, None, dlt) for f in fields]
            out[f"evs{int(dlt):02d}_{sc.name}"] = ContestSim(pts_h, fs, pay).evaluate(cands).ev
        out[f"real_{sc.name}"] = realized_single(score, real_pts, pay, R=R, seed=seed)
        pseudo[sc.name] = ContestSim(pts[:P], fields, pay).evaluate(cands).payout_sims.astype(np.float32)
        fs = [Field(f.lineups, f.pool, f.params, f.seed, f.weights, None, PSEUDO_STRENGTH) for f in fields]
        pseudo[f"{sc.name}_str"] = ContestSim(pts[:P], fs, pay).evaluate(cands).payout_sims.astype(np.float32)
        out[f"fee_{sc.name}"] = pay.fee
    d = pl.DataFrame(out).with_row_index("cand")
    log(
        f"{season} W{week}: {len(cands)} candidates (fade groups {[int((fade == f).sum()) for f in FADES]}), "
        f"real contest {cid}, own_pred range {out['own_pred'].min():.1f}..{out['own_pred'].max():.1f}"
    )
    return d, pseudo


def save_pseudo(season: int, week: int, pseudo: dict[str, np.ndarray]) -> None:
    PSEUDO.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(PSEUDO / f"{season}_w{week}.npz", **pseudo)


def load_pseudo(season: int, week: int) -> dict[str, np.ndarray]:
    z = np.load(PSEUDO / f"{season}_w{week}.npz")
    return {k: z[k] for k in z.files}


# ----------------------------------------------------------------------------------------------------- analysis
def slopes(parts: list[tuple[np.ndarray, np.ndarray, np.ndarray]]) -> np.ndarray:
    """Pooled slate-fixed-effects regression of outcome on (points part, field part); parts = [(pts, fld, y)]."""
    Xs, ys = [], []
    for a, b, y in parts:
        Xs.append(np.column_stack([a - a.mean(), b - b.mean()]))
        ys.append(y - y.mean())
    return np.linalg.lstsq(np.vstack(Xs), np.concatenate(ys), rcond=None)[0]


def _basis(g: pl.DataFrame) -> np.ndarray:
    Z = g.select("mean", "sd", "p90", "p99").to_numpy()
    Z = (Z - Z.mean(0)) / np.maximum(Z.std(0), 1e-9)
    cols = [np.ones(len(Z))] + [Z[:, i] for i in range(4)]
    cols += [Z[:, i] * Z[:, j] for i in range(4) for j in range(i, 4)]
    return np.column_stack(cols)


def _resid(B: np.ndarray, v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    fit = B @ np.linalg.lstsq(B, v, rcond=None)[0]
    return fit, v - fit


def analyze(
    d: pl.DataFrame, n_boot: int = 2000, n_pseudo: int = 500, seed: int = 0
) -> dict[str, pl.DataFrame]:
    """Real-field estimates with slate-bootstrap CIs, next to what the model expects at the same n (pseudo)."""
    rng = np.random.default_rng(seed)
    out: dict[str, list] = {"slopes": [], "top": [], "fade": []}
    for sc in SE_SCEN:
        s = sc.name
        per = []  # per slate: dict of arrays in ROI units (payout / fee)
        for (season, week), g in sorted(d.group_by("season", "week"), key=lambda t: t[0]):
            g = g.sort("cand")
            fee = float(g[f"fee_{s}"][0])
            B = _basis(g)
            ev = g[f"ev150_{s}"].to_numpy() / fee
            ev0 = g[f"ev000_{s}"].to_numpy() / fee
            pts_part, fld_part = _resid(B, ev)
            _, own_r = _resid(B, g["own_pred"].to_numpy())
            ps = load_pseudo(season, week)[s][:, g["cand"].to_numpy()] / fee
            per.append(
                {
                    "pts": pts_part,
                    "fld": fld_part,
                    "own": own_r,
                    "ev": ev,
                    "ev0": ev0,
                    "info": ev - ev0,
                    "ev075": g[f"ev075_{s}"].to_numpy() / fee,
                    "mean": g["mean"].to_numpy(),
                    "fade": g["fade"].to_numpy(),
                    "y": g[f"real_{s}"].to_numpy() / fee,
                    "ps": ps,
                }
            )
        n = len(per)

        def pooled(idx, a, b, ys, per=per):
            return slopes([(per[i][a], per[i][b], y) for i, y in zip(idx, ys, strict=True)])

        specs = {
            "points part / field part of EV": ("pts", "fld"),
            "points part / lineup log-own (resid)": ("pts", "own"),
            "EV without info / info adjustment": ("ev0", "info"),
        }
        for label, (a, b) in specs.items():
            real = pooled(range(n), a, b, [p["y"] for p in per])
            boots = np.array(
                [pooled(idx, a, b, [per[i]["y"] for i in idx]) for idx in rng.integers(0, n, (n_boot, n))]
            )
            model = pooled(range(n), a, b, [p["ps"].mean(0) for p in per])  # the model's large-sample answer
            pse = np.array(
                [
                    pooled(range(n), a, b, [p["ps"][rng.integers(0, p["ps"].shape[0])] for p in per])
                    for _ in range(n_pseudo)
                ]
            )
            for j, name in enumerate((a, b)):
                out["slopes"].append(
                    {
                        "scenario": s,
                        "spec": label,
                        "term": name,
                        "real": real[j],
                        "real_lo": np.quantile(boots[:, j], 0.025),
                        "real_hi": np.quantile(boots[:, j], 0.975),
                        "model": model[j],
                        "model_n13_lo": np.quantile(pse[:, j], 0.025),
                        "model_n13_hi": np.quantile(pse[:, j], 0.975),
                        "p_model_le_real": float((pse[:, j] <= real[j]).mean()),
                    }
                )
        # top decile by each ranking: realized ROI, paired difference vs ranking by mean
        keys = ("mean", "ev0", "ev075", "ev")

        def top_roi(idx, key, ys, per=per):
            vals = [
                ys[k][np.argsort(-per[i][key])[: max(1, len(per[i][key]) // 10)]].mean()
                for k, i in enumerate(idx)
            ]
            return float(np.mean(vals) - 1)

        for key in keys:
            real = top_roi(range(n), key, [p["y"] for p in per])
            diffs = []
            for idx in rng.integers(0, n, (n_boot, n)):
                ys = [per[i]["y"] for i in idx]
                diffs.append(top_roi(idx, key, ys) - top_roi(idx, "mean", ys))
            pse = []  # the same comparison in pseudo-realities (one draw per slate, shared by both rankings)
            for _ in range(n_pseudo):
                ys = [p["ps"][rng.integers(0, p["ps"].shape[0])] for p in per]
                pse.append(top_roi(range(n), key, ys) - top_roi(range(n), "mean", ys))
            model = top_roi(range(n), key, [p["ps"].mean(0) for p in per])
            out["top"].append(
                {
                    "scenario": s,
                    "rank_by": key,
                    "real_roi": real,
                    "minus_mean": real - top_roi(range(n), "mean", [p["y"] for p in per]),
                    "lo": np.quantile(diffs, 0.025),
                    "hi": np.quantile(diffs, 0.975),
                    "model_roi": model,
                    "model_minus_mean": model - top_roi(range(n), "mean", [p["ps"].mean(0) for p in per]),
                    "model_n13_lo": np.quantile(pse, 0.025),
                    "model_n13_hi": np.quantile(pse, 0.975),
                }
            )
        for f in FADES:
            m = [p["fade"] == f for p in per]
            real = np.array([p["y"][k].mean() for p, k in zip(per, m, strict=True)])
            pred = np.array([p["ev"][k].mean() for p, k in zip(per, m, strict=True)])
            boots = [real[idx].mean() - 1 for idx in rng.integers(0, n, (n_boot, n))]
            out["fade"].append(
                {
                    "scenario": s,
                    "fade": f,
                    "pred_roi": pred.mean() - 1,
                    "real_roi": real.mean() - 1,
                    "lo": np.quantile(boots, 0.025),
                    "hi": np.quantile(boots, 0.975),
                    "model_roi": float(
                        np.mean([p["ps"][:, k].mean() for p, k in zip(per, m, strict=True)]) - 1
                    ),
                }
            )
    return {k: pl.DataFrame(v) for k, v in out.items()}


# ------------------------------------------------------------------------------------------ field strength (#65)
GAPS = ("gap_mean", "gap_q90", "gap_q99")


def ev_strength(g: pl.DataFrame, scen: str, delta: float) -> np.ndarray:
    """Predicted EV at field strength `delta`, linearly interpolated on the STRENGTH grid (clipped to it)."""
    grid = np.array(STRENGTH)
    E = g.select([f"evs{int(x):02d}_{scen}" for x in STRENGTH]).to_numpy()
    dl = float(np.clip(delta, grid[0], grid[-1]))
    j = int(np.clip(np.searchsorted(grid, dl, side="right") - 1, 0, len(grid) - 2))
    w = (dl - grid[j]) / (grid[j + 1] - grid[j])
    return (1 - w) * E[:, j] + w * E[:, j + 1]


def loo_mean(v: np.ndarray) -> np.ndarray:
    """Leave-one-out mean: slate i's strength is estimated from the OTHER slates' real fields only."""
    return (v.sum() - v) / (len(v) - 1)


def _top(per: list[dict], idx, key: str, ys: list[np.ndarray]) -> float:
    """Mean realized ROI of the top decile by `key` (precomputed in per[i]['top'][key]), averaged over slates."""
    return float(np.mean([ys[k][per[i]["top"][key]].mean() for k, i in enumerate(idx)]) - 1)


def analyze_strength(
    d: pl.DataFrame, n_boot: int = 2000, n_pseudo: int = 500, seed: int = 0
) -> dict[str, pl.DataFrame]:
    """Field strength instead of the ownership-tied outcome shift (#65): is the EV level right, and does the
    ranking hold up? Real estimates use each slate's leave-one-out strength; 'model' columns are what the model
    expects at the same n when reality really is a field of strength PSEUDO_STRENGTH."""
    rng = np.random.default_rng(seed)
    slates = sorted(d.group_by("season", "week"), key=lambda t: t[0])
    seasons = np.array([k[0] for k, _ in slates])
    gap = {k: np.array([float(g[k][0]) for _, g in slates]) for k in GAPS}
    rules = {"strength 0": np.zeros(len(slates))}
    rules |= {f"LOO {k}": np.clip(loo_mean(gap[k]), 0, STRENGTH[-1]) for k in GAPS}
    rules["own-slate gap_q90 (oracle)"] = np.clip(gap["gap_q90"], 0, STRENGTH[-1])
    groups = {"all": np.arange(len(slates))} | {
        str(s): np.flatnonzero(seasons == s) for s in np.unique(seasons)
    }
    out: dict[str, list] = {"deltas": [], "level": [], "implied": [], "rank": [], "slopes": [], "fade": []}
    for i, ((season, week), _) in enumerate(slates):
        out["deltas"].append(
            {"season": season, "week": week, **{k: gap[k][i] for k in GAPS}}
            | {f"delta[{r}]": v[i] for r, v in rules.items()}
        )
    grid = np.array(STRENGTH)
    for sc in SE_SCEN:
        s = sc.name
        per = []
        for i, ((season, week), g) in enumerate(slates):
            g = g.sort("cand")
            fee = float(g[f"fee_{s}"][0])
            p = {
                "y": g[f"real_{s}"].to_numpy() / fee,
                "mean": g["mean"].to_numpy(),
                "fade": g["fade"].to_numpy(),
                "shift": g[f"ev150_{s}"].to_numpy() / fee,
                "ev0": g[f"evs00_{s}"].to_numpy() / fee,
                "grid": g.select([f"evs{int(x):02d}_{s}" for x in STRENGTH]).to_numpy() / fee,
                "ev_ps": ev_strength(g, s, PSEUDO_STRENGTH) / fee,
                "ps": load_pseudo(season, week)[f"{s}_str"][:, g["cand"].to_numpy()] / fee,
                "B": _basis(g),
            }
            p |= {r: ev_strength(g, s, v[i]) / fee for r, v in rules.items()}
            p["top"] = {
                k: np.argsort(-p[k])[: max(1, len(p[k]) // 10)] for k in ("mean", "shift", "ev_ps", *rules)
            }
            per.append(p)
        n = len(per)
        f0 = [p["fade"] == 0 for p in per]

        # level: predicted vs realized ROI of the plain (fade-0) candidates, by season
        for gname, gi in groups.items():
            real = np.mean([per[i]["y"][f0[i]].mean() for i in gi]) - 1
            boots = [
                np.mean([per[i]["y"][f0[i]].mean() for i in b]) - 1 for b in rng.choice(gi, (n_boot, len(gi)))
            ]
            for r in ("shift", *rules):
                pred = np.mean([per[i][r][f0[i]].mean() for i in gi]) - 1
                out["level"].append(
                    {
                        "scenario": s,
                        "slates": gname,
                        "rule": "shift info 1.5 (current)" if r == "shift" else r,
                        "pred_roi": pred,
                        "real_roi": real,
                        "real_lo": np.quantile(boots, 0.025),
                        "real_hi": np.quantile(boots, 0.975),
                    }
                )

            # the strength the realized level implies (pred ROI is decreasing in strength)
            def implied(ix, per=per, f0=f0):
                c = np.mean([per[i]["grid"][f0[i]].mean(0) for i in ix], axis=0)
                r = np.mean([per[i]["y"][f0[i]].mean() for i in ix])
                return float(np.interp(r, c[::-1], grid[::-1]))

            b = [implied(ix) for ix in rng.choice(gi, (n_boot, len(gi)))]
            out["implied"].append(
                {
                    "scenario": s,
                    "slates": gname,
                    "implied_strength": implied(gi),
                    "lo": np.quantile(b, 0.025),
                    "hi": np.quantile(b, 0.975),
                    **{f"measured_{k}": gap[k][gi].mean() for k in GAPS},
                }
            )

        # ranking: top decile by each ranking vs by mean (paired), next to the model's n=13 range
        ys_real = [p["y"] for p in per]
        pse = []
        for _ in range(n_pseudo):
            ys = [p["ps"][rng.integers(0, p["ps"].shape[0])] for p in per]
            pse.append(_top(per, range(n), "ev_ps", ys) - _top(per, range(n), "mean", ys))
        ys_m = [p["ps"].mean(0) for p in per]
        model = _top(per, range(n), "ev_ps", ys_m) - _top(per, range(n), "mean", ys_m)
        for key in ("mean", "shift", *rules):
            diffs = []
            for idx in rng.integers(0, n, (n_boot, n)):
                ys = [per[i]["y"] for i in idx]
                diffs.append(_top(per, idx, key, ys) - _top(per, idx, "mean", ys))
            real = _top(per, range(n), key, ys_real)
            out["rank"].append(
                {
                    "scenario": s,
                    "rank_by": "shift info 1.5 (current)" if key == "shift" else key,
                    "real_roi": real,
                    "minus_mean": real - _top(per, range(n), "mean", ys_real),
                    "lo": np.quantile(diffs, 0.025),
                    "hi": np.quantile(diffs, 0.975),
                    "model_minus_mean": model,
                    "model_n13_lo": np.quantile(pse, 0.025),
                    "model_n13_hi": np.quantile(pse, 0.975),
                }
            )

        # slopes: realized payout on the points part / field part of strength EV (both should be ~1)
        def parts(key, ys, per=per):
            out_ = []
            for p, y in zip(per, ys, strict=True):
                a, b = _resid(p["B"], p[key])
                out_.append((a, b, y))
            return out_

        for r in rules:
            if r == "strength 0":
                continue
            real = slopes(parts(r, ys_real))
            boots = np.array(
                [
                    slopes([parts(r, ys_real)[i] for i in idx])
                    for idx in rng.integers(0, n, (min(n_boot, 500), n))
                ]
            )
            base = parts("ev_ps", ys_m)
            model = slopes(base)
            pse_s = np.array(
                [
                    slopes(
                        [
                            (a, b, p["ps"][rng.integers(0, p["ps"].shape[0])])
                            for (a, b, _), p in zip(base, per, strict=True)
                        ]
                    )
                    for _ in range(n_pseudo)
                ]
            )
            for j, term in enumerate(("points part", "field part")):
                out["slopes"].append(
                    {
                        "scenario": s,
                        "rule": r,
                        "term": term,
                        "real": real[j],
                        "real_lo": np.quantile(boots[:, j], 0.025),
                        "real_hi": np.quantile(boots[:, j], 0.975),
                        "model": model[j],
                        "model_n13_lo": np.quantile(pse_s[:, j], 0.025),
                        "model_n13_hi": np.quantile(pse_s[:, j], 0.975),
                    }
                )

        # fades under each rule: predicted vs realized ROI
        for f in FADES:
            m = [p["fade"] == f for p in per]
            real = np.array([p["y"][k].mean() for p, k in zip(per, m, strict=True)])
            boots = [real[idx].mean() - 1 for idx in rng.integers(0, n, (n_boot, n))]
            row = {
                "scenario": s,
                "fade": f,
                "real_roi": real.mean() - 1,
                "lo": np.quantile(boots, 0.025),
                "hi": np.quantile(boots, 0.975),
            }
            for r in ("shift", *rules):
                row[f"pred[{'shift' if r == 'shift' else r}]"] = (
                    np.mean([p[r][k].mean() for p, k in zip(per, m, strict=True)]) - 1
                )
            out["fade"].append(row)
    return {k: pl.DataFrame(v) for k, v in out.items()}
