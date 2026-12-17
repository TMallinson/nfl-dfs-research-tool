"""Field simulator: opponent lineups as noisy optimizers (DECISIONS #56).

Each simulated entrant maximises   score_i = proj_i * exp(sigma * z_i - sigma^2/2) * (prior_i / mean_prior_pos)^kappa
under DK rules, with construction rules drawn per lineup from the segment's observed tendencies:
QB stack size (>= n same-team WR/TE), bring-back (>= 1 player from the QB's opponent), no offence vs own DST.
* sigma: disagreement between entrants (and with our projection).
* kappa: pull towards the ownership model's prior, i.e. the public's view where it differs from our projection.
Because entrants optimise under the salary cap, value plays concentrate the way the real field does, which a
per-player ownership model cannot reproduce (DECISIONS #55).
"""

from __future__ import annotations

import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, field

import numpy as np
import polars as pl

from dfs.optimize.lineup import LineupBuilder, Pool

# Observed in the 2026 contests (contest_construction; BACKTESTS Phase 6). Realised stack >= drawn minimum.
DEFAULT_STACK = {
    "SE": (0.10, 0.53, 0.35, 0.02),
    "HS": (0.05, 0.51, 0.41, 0.03),
    "MME": (0.11, 0.54, 0.33, 0.02),
}
DEFAULT_BRING_BACK = {"SE": 0.70, "HS": 0.76, "MME": 0.55}  # drawn minimum; realised is ~0.07 higher
# P(salary floor) over (50000, 49900, 49700, 49500, 49000, 48000): 2026 contest_construction
DEFAULT_SALARY = {
    "SE": (0.53, 0.25, 0.17, 0.037, 0.016, 0.002),
    "HS": (0.59, 0.23, 0.14, 0.034, 0.012, 0.002),
    "MME": (0.50, 0.24, 0.18, 0.050, 0.027, 0.006),
}
SALARY_FLOORS = (50_000, 49_900, 49_700, 49_500, 49_000, 48_000)
DEFAULT_FLEX = {"SE": (0.65, 0.26, 0.09), "HS": (0.82, 0.14, 0.04), "MME": (0.62, 0.28, 0.10)}  # RB, WR, TE


@dataclass
class FieldParams:
    segment: str = "SE"
    sigma: float = 0.12  # "sharp" entrants
    casual_sigma: float = 0.30  # "casual" entrants: wider spread, gives the reweighting coverage
    casual_share: float = 0.5
    kappa: float = 0.0
    stack_p: tuple[float, ...] = DEFAULT_STACK["SE"]  # P(min stack = 0, 1, 2, 3)
    bring_back: float = DEFAULT_BRING_BACK["SE"]
    no_vs_dst: float = 0.93
    flex_te: float = 0.07  # used only when flex_p is None: P(entrant allows a 2nd TE)
    flex_p: tuple[float, float, float] | None = DEFAULT_FLEX["SE"]  # P(FLEX = RB, WR, TE), drawn per lineup
    sigma_shared: float = 0.0  # per-field shared shock: the public's view vs ours (field-model uncertainty)
    salary_p: tuple[float, ...] | None = None  # P(salary floor) (ownership mode)
    mode: str = "proj"  # "proj": noisy optimizer on projections; "own": Gumbel sampler on target ownership
    min_proj: float = 2.0  # pruning: players below this projection are never drafted by the sim

    @classmethod
    def for_segment(cls, seg: str, **kw) -> FieldParams:
        kw.setdefault("flex_p", DEFAULT_FLEX[seg])
        kw.setdefault("salary_p", DEFAULT_SALARY[seg])
        return cls(segment=seg, stack_p=DEFAULT_STACK[seg], bring_back=DEFAULT_BRING_BACK[seg], **kw)


@dataclass
class Field:
    lineups: np.ndarray  # (n, 9) indices into pool.df rows
    pool: pl.DataFrame
    params: dict = field(default_factory=dict)
    seed: int = 0
    weights: np.ndarray | None = None  # max-entropy weights (reweight); None = equal
    shift: np.ndarray | None = None  # per-player outcome shift (pts) tied to this field's public view (#59)
    strength: float = (
        0.0  # pts added to every lineup's score: an information edge not tied to ownership (#65)
    )

    def without_info(self) -> Field:
        """The same field with no per-player outcome shift (#59): the public view still tilts who it rosters, and
        an ownership-independent strength (#65) is kept (used to RANK our lineups, DECISIONS #64)."""
        return Field(self.lineups, self.pool, self.params, self.seed, self.weights, None, self.strength)

    def ownership(self) -> pl.DataFrame:
        w = np.ones(len(self.lineups)) if self.weights is None else self.weights
        cnt = np.bincount(self.lineups.ravel(), weights=np.repeat(w, 9), minlength=self.pool.height)
        return self.pool.select("player_id", "name", "dk_pos", "team", "salary").with_columns(
            pl.Series("sim_own", 100.0 * cnt / w.sum())
        )

    def reweight(self, target: np.ndarray, iters: int = 500, tol: float = 0.05, max_w: float = 20.0) -> Field:
        """Max-entropy weights w_j = exp(sum_i lambda_i [i in j]) so weighted ownership matches target (% per
        pool row) as closely as the generated lineups allow (iterative scaling, damped, weights capped)."""
        n_pool = self.pool.height
        L = self.lineups
        lam = np.zeros(n_pool)
        t = np.nan_to_num(np.asarray(target, float), nan=0.0)
        present = np.bincount(L.ravel(), minlength=n_pool) > 0
        for _ in range(iters):
            w = np.exp(lam[L].sum(1))
            w = np.minimum(w / w.mean(), max_w)
            cur = 100.0 * np.bincount(L.ravel(), weights=np.repeat(w, 9), minlength=n_pool) / w.sum()
            ok = present & (t > 0.05)
            if np.abs(cur[ok] - t[ok]).max() < tol:
                break
            lam[ok] += 0.5 * np.log(t[ok] / np.maximum(cur[ok], 1e-3))
            lam[present & (t <= 0.05)] -= 0.5
            lam = np.clip(lam, -8, 8)
        w = np.exp(lam[L].sum(1))
        w = np.minimum(w / w.mean(), max_w)
        return Field(self.lineups, self.pool, self.params, self.seed, w / w.mean(), self.shift, self.strength)

    @property
    def ess(self) -> float:
        if self.weights is None:
            return float(len(self.lineups))
        return float(self.weights.sum() ** 2 / (self.weights**2).sum())

    def keys(self) -> np.ndarray:
        return np.sort(self.lineups, axis=1)


_B: LineupBuilder | None = None
_FULL_IDX: np.ndarray | None = None


def _init(df: pl.DataFrame, keep: np.ndarray, quiet: bool = False) -> None:
    global _B, _FULL_IDX
    if quiet:  # worker processes: HiGHS prints MIP debug lines straight to fd 1
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
    _B = LineupBuilder(Pool.from_df(df[keep.tolist()]))
    _FULL_IDX = keep


def _work(args) -> np.ndarray:
    base, n, seed, p = args
    rng = np.random.default_rng(seed)
    out = np.full((n, 9), -1, dtype=np.int64)
    own_mode = p["mode"] == "own"
    for k in range(n):
        if own_mode:  # base = log target ownership (+ fitted offsets); Gumbel noise = sampling ∝ ownership
            s = base + rng.gumbel(size=len(base))
            s = s - s.min() + 1.0
            fl = SALARY_FLOORS[
                int(rng.choice(len(SALARY_FLOORS), p=np.asarray(p["salary_p"]) / sum(p["salary_p"])))
            ]
        else:
            sig = p["casual_sigma"] if rng.random() < p["casual_share"] else p["sigma"]
            s = base * np.exp(sig * rng.standard_normal(len(base)) - sig * sig / 2)
            fl = 0.0
        stack = int(rng.choice(len(p["stack_p"]), p=np.asarray(p["stack_p"]) / sum(p["stack_p"])))
        bb = bool(rng.random() < p["bring_back"])
        nv = bool(rng.random() < p["no_vs_dst"])
        fx = None
        if p["flex_p"] is not None:
            fx = ("RB", "WR", "TE")[int(rng.choice(3, p=np.asarray(p["flex_p"]) / sum(p["flex_p"])))]
        te = 2 if (fx is None and rng.random() < p["flex_te"]) else (2 if fx == "TE" else 1)
        idx = _B.solve(s, stack=stack, bring_back=bb, no_vs_dst=nv, flex=fx, max_te=te, min_salary=fl)
        if idx is None:
            idx = _B.solve(s, flex=fx, min_salary=fl)
        if idx is None:
            idx = _B.solve(s)
        out[k] = _FULL_IDX[idx]
    return out


def simulate_own_field(
    df: pl.DataFrame,
    target: np.ndarray,
    n: int,
    p: FieldParams,
    seed: int = 0,
    rounds: int = 3,
    pilot: int = 600,
    workers: int | None = None,
) -> Field:
    """Ownership-mode field (DECISIONS #60): each entrant maximises log(target_i) + offset_i + Gumbel under DK
    rules + construction rules + a salary floor. Offsets are fitted in pilot rounds so the realised marginals
    match target; every lineup has weight 1 (no reweighting, so the field keeps its natural diversity)."""
    p = FieldParams(**{**asdict(p), "mode": "own"})
    t = np.nan_to_num(np.asarray(target, float), nan=0.0)
    keep_mask = (t >= 0.05) | (df["dk_pos"].to_numpy() == "DST")
    keep = np.where(keep_mask)[0]
    off = np.zeros(df.height)
    for r in range(rounds):
        base = np.log(np.maximum(t, 0.05) / 100.0) + off
        f = _run(df, keep, base[keep], pilot, p, seed + 1000 * (r + 1), workers)
        cur = f.ownership()["sim_own"].to_numpy()
        ok = keep_mask & (t > 0.05)
        off[ok] += 0.8 * np.log(np.maximum(t[ok], 0.05) / np.maximum(cur[ok], 0.05))
        off = np.clip(off, -6, 6)
    base = np.log(np.maximum(t, 0.05) / 100.0) + off
    f = _run(df, keep, base[keep], n, p, seed, workers)
    f.params = asdict(p) | {"offsets_rounds": rounds}
    return f


def _run(df, keep, base, n, p: FieldParams, seed, workers) -> Field:
    workers = workers or max(1, (os.cpu_count() or 2) - 1)
    workers = min(workers, max(1, n // 50))
    chunks = [n // workers + (1 if i < n % workers else 0) for i in range(workers)]
    seeds = np.random.SeedSequence(seed).spawn(workers)
    jobs = [(base, c, s, asdict(p)) for c, s in zip(chunks, seeds, strict=True) if c > 0]
    if workers == 1:
        _init(df, keep)
        parts = [_work(j) for j in jobs]
    else:
        with ProcessPoolExecutor(max_workers=workers, initializer=_init, initargs=(df, keep, True)) as ex:
            parts = list(ex.map(_work, jobs))
    return Field(np.vstack(parts), df, asdict(p), seed)


def base_scores(df: pl.DataFrame, p: FieldParams) -> np.ndarray:
    proj = df["proj"].fill_null(0.0).to_numpy().astype(float)
    if p.kappa == 0:
        return proj
    col = f"own_{p.segment.lower()}"
    prior = df[col].to_numpy() if col in df.columns and df[col].null_count() < df.height else None
    if prior is None:
        return proj
    prior = np.nan_to_num(prior.astype(float), nan=0.0) + 0.1
    rel = (
        prior
        / pl.DataFrame({"p": prior, "pos": df["dk_pos"]})
        .with_columns(pl.col("p").mean().over("pos").alias("m"))["m"]
        .to_numpy()
    )
    return proj * rel**p.kappa


def simulate_field(
    df: pl.DataFrame,
    n: int,
    p: FieldParams,
    seed: int = 0,
    workers: int | None = None,
    tilt: np.ndarray | None = None,
) -> Field:
    """n opponent lineups for the pool df (needs dk_pos, salary, team, opp, proj, own_<seg>)."""
    keep = np.where((df["proj"].fill_null(0).to_numpy() >= p.min_proj) | (df["dk_pos"].to_numpy() == "DST"))[
        0
    ]
    base = base_scores(df, p)
    if tilt is not None:  # the field's shared public view (log-multiplier per player)
        base = base * np.exp(tilt)
    if p.sigma_shared > 0:  # one draw per simulated field: every entrant shares it
        g = np.random.default_rng([seed, 7]).standard_normal(len(base))
        base = base * np.exp(p.sigma_shared * g - p.sigma_shared**2 / 2)
    base = base[keep]
    workers = workers or max(1, (os.cpu_count() or 2) - 1)
    chunks = [n // workers + (1 if i < n % workers else 0) for i in range(workers)]
    seeds = np.random.SeedSequence(seed).spawn(workers)
    jobs = [(base, c, s, asdict(p)) for c, s in zip(chunks, seeds, strict=True) if c > 0]
    if workers == 1:
        _init(df, keep)
        parts = [_work(j) for j in jobs]
    else:
        with ProcessPoolExecutor(max_workers=workers, initializer=_init, initargs=(df, keep, True)) as ex:
            parts = list(ex.map(_work, jobs))
    return Field(np.vstack(parts), df, asdict(p), seed)


def construction(f: Field) -> dict:
    """Same summary stats as contest_construction, for a simulated field."""
    d = f.pool
    pos, team, opp, sal = (d[c].to_numpy() for c in ("dk_pos", "team", "opp", "salary"))
    L = f.lineups
    P, T, Opp = pos[L], team[L], opp[L]
    qb_col = np.argmax(P == "QB", axis=1)
    qb_team = T[np.arange(len(L)), qb_col]
    qb_opp = Opp[np.arange(len(L)), qb_col]
    pc = np.isin(P, ["WR", "TE"]) & (qb_team[:, None] == T)
    off = np.isin(P, ["QB", "RB", "WR", "TE"])
    bb = (off & (qb_opp[:, None] == T)).any(axis=1)
    dst_col = np.argmax(P == "DST", axis=1)
    dst_team = T[np.arange(len(L)), dst_col]
    dvo = (off & (dst_team[:, None] == Opp)).any(axis=1)
    n_rb, n_wr = (P == "RB").sum(1), (P == "WR").sum(1)
    flex = np.where(n_rb == 3, "RB", np.where(n_wr == 4, "WR", "TE"))
    salary = sal[L].sum(1)
    keys = f.keys()
    _, inv, cnt = np.unique(keys, axis=0, return_inverse=True, return_counts=True)
    stack = pc.sum(1)
    return {
        "pc": float(stack.mean()),
        "naked": float((stack == 0).mean()),
        "pc2": float((stack >= 2).mean()),
        "bb": float(bb.mean()),
        "dvo": float(dvo.mean()),
        "sal": float(salary.mean()),
        "s50": float((salary == 50_000).mean()),
        "fRB": float((flex == "RB").mean()),
        "fWR": float((flex == "WR").mean()),
        "fTE": float((flex == "TE").mean()),
        "in_dupe": float((cnt[inv.ravel()] > 1).mean()),
        "max_dupe": int(cnt.max()),
    }
