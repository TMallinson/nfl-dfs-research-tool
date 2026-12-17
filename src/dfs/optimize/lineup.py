"""DK NFL Classic lineup MILP (HiGHS via scipy.optimize.milp).

Roster: QB, 2-3 RB, 3-4 WR, 1-2 TE, DST, 9 players total (FLEX = the 7th RB/WR/TE), salary <= 50,000.
Optional per-solve rules: the QB has >= n same-team pass catchers (WR/TE), >= 1 player from the QB's opponent
(bring-back), no offensive player facing his own DST, fixed-in / fixed-out players (late swap), a max overlap
with earlier lineups, and a minimum salary.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import polars as pl
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import csr_matrix, vstack

CAP = 50_000
POS_BOUNDS = {"QB": (1, 1), "RB": (2, 3), "WR": (3, 4), "TE": (1, 2), "DST": (1, 1)}


@dataclass
class Pool:
    """Arrays for one slate's player pool (row order = df order)."""

    df: pl.DataFrame
    pos: np.ndarray
    salary: np.ndarray
    team: np.ndarray
    opp: np.ndarray
    player_id: np.ndarray

    @classmethod
    def from_df(cls, df: pl.DataFrame) -> Pool:
        df = df.filter(pl.col("dk_pos").is_in(list(POS_BOUNDS)) & pl.col("salary").is_not_null())
        return cls(
            df,
            df["dk_pos"].to_numpy(),
            df["salary"].to_numpy().astype(float),
            df["team"].to_numpy(),
            df["opp"].to_numpy(),
            df["player_id"].to_numpy(),
        )

    @property
    def n(self) -> int:
        return len(self.pos)


class LineupBuilder:
    """Builds the fixed part of the MILP once; each solve only changes the objective and a few rows."""

    def __init__(self, pool: Pool):
        self.pool = pool
        n = pool.n
        rows, lo, hi = [], [], []
        for p, (a, b) in POS_BOUNDS.items():
            rows.append((pool.pos == p).astype(float))
            lo.append(a)
            hi.append(b)
        rows.append(np.ones(n))
        lo.append(9)
        hi.append(9)
        rows.append(pool.salary)
        lo.append(0)
        hi.append(CAP)
        self.A0 = csr_matrix(np.vstack(rows))
        self.lo0, self.hi0 = np.array(lo, float), np.array(hi, float)
        self.qb = np.where(pool.pos == "QB")[0]
        off = np.isin(pool.pos, ["QB", "RB", "WR", "TE"])
        pc = np.isin(pool.pos, ["WR", "TE"])
        # per QB: indicator rows of his pass catchers and of the opponent's offense
        self.pc_rows = csr_matrix(
            np.array([(pc & (pool.team == pool.team[q])).astype(float) for q in self.qb])
        )
        self.opp_rows = csr_matrix(
            np.array([(off & (pool.team == pool.opp[q])).astype(float) for q in self.qb])
        )
        self.qb_eye = csr_matrix(
            (np.ones(len(self.qb)), (np.arange(len(self.qb)), self.qb)), shape=(len(self.qb), n)
        )
        # offense vs own DST: x_i + x_dst(opp of i) <= 1 for each (offensive player, opposing DST)
        dst_of = {pool.team[i]: i for i in np.where(pool.pos == "DST")[0]}
        r, cidx = [], []
        for i in np.where(off)[0]:
            d = dst_of.get(pool.opp[i])
            if d is not None:
                r.append(len(r))
                cidx.append((i, d))
        if cidx:
            ii = np.repeat(np.arange(len(cidx)), 2)
            jj = np.array(cidx).ravel()
            self.vs_dst = csr_matrix((np.ones(len(jj)), (ii, jj)), shape=(len(cidx), n))
        else:
            self.vs_dst = None

    def solve(
        self,
        score: np.ndarray,
        stack: int = 0,
        bring_back: bool = False,
        no_vs_dst: bool = False,
        min_salary: float = 0.0,
        lock_in: np.ndarray | None = None,
        lock_out: np.ndarray | None = None,
        avoid: list[np.ndarray] | None = None,
        max_overlap: int = 9,
        max_te: int = 2,
        flex: str | None = None,
        time_limit: float = 10.0,
    ) -> np.ndarray | None:
        """Indices of the 9 players maximising sum(score), or None if infeasible."""
        n = self.pool.n
        A, lo, hi = [self.A0], [self.lo0], [self.hi0]
        if min_salary > 0:
            lo[0] = lo[0].copy()
            lo[0][-1] = min_salary
        if max_te < 2 or flex is not None:
            hi[0] = hi[0].copy()
            order = list(POS_BOUNDS)
            if flex is not None:  # FLEX must be this position: the other two are held at their base counts
                for p_, base in (("RB", 2), ("WR", 3), ("TE", 1)):
                    if p_ != flex:
                        hi[0][order.index(p_)] = base
            if max_te < 2:
                hi[0][order.index("TE")] = min(hi[0][order.index("TE")], max_te)
        if stack > 0:  # sum_pc(team q) - stack * x_q >= 0
            A.append(self.pc_rows - stack * self.qb_eye)
            lo.append(np.zeros(len(self.qb)))
            hi.append(np.full(len(self.qb), np.inf))
        if bring_back:
            A.append(self.opp_rows - self.qb_eye)
            lo.append(np.zeros(len(self.qb)))
            hi.append(np.full(len(self.qb), np.inf))
        if no_vs_dst and self.vs_dst is not None:
            A.append(self.vs_dst)
            lo.append(np.zeros(self.vs_dst.shape[0]))
            hi.append(np.ones(self.vs_dst.shape[0]))
        for prev in avoid or []:
            row = np.zeros(n)
            row[prev] = 1.0
            A.append(csr_matrix(row))
            lo.append(np.zeros(1))
            hi.append(np.array([float(max_overlap)]))
        lb, ub = np.zeros(n), np.ones(n)
        if lock_in is not None:
            lb[lock_in] = 1.0
        if lock_out is not None:
            ub[lock_out] = 0.0
        res = milp(
            -np.asarray(score, float),
            constraints=LinearConstraint(vstack(A).tocsr(), np.concatenate(lo), np.concatenate(hi)),
            integrality=np.ones(n),
            bounds=Bounds(lb, ub),
            options={"time_limit": time_limit, "disp": False},
        )
        if res.x is None:
            return None
        return np.where(res.x > 0.5)[0]


def flex_slot(pool: Pool, idx: np.ndarray) -> int:
    """Index (into idx) of the player DK would put in FLEX: the extra RB/WR/TE beyond 2/3/1, latest... we use the
    lowest-salary extra as a convention (only matters for display and FLEX-mix stats)."""
    pos = pool.pos[idx]
    for p, base in (("RB", 2), ("WR", 3), ("TE", 1)):
        m = np.where(pos == p)[0]
        if len(m) > base:
            return int(m[np.argmin(pool.salary[idx][m])])
    raise ValueError("no FLEX found")
