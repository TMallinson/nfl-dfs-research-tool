"""Contest EV engine (DECISIONS #57): candidate lineups x joint sims vs a simulated field -> payouts.

For sim s, a candidate with score x in a contest of M entries, represented by N sampled field lineups:
    above = #field > x,  tied = #field == x  (identical lineups: duplicates), scaled by (M - 1) / N
    payout = [C(above + tied + 1) - C(above)] / (tied + 1)
where C(r) is the cumulative payout of ranks 1..r (linearly interpolated), i.e. tied entries split the prizes of
the ranks they occupy, as DK does. Field uncertainty enters through several independently simulated fields
(each with its own shared 'public view' shock); sims are split across them in blocks.
"""

from __future__ import annotations

from dataclasses import dataclass

import duckdb
import numpy as np
import polars as pl

from dfs.core.paths import WAREHOUSE


@dataclass
class Payouts:
    size: int  # M entries
    fee: float
    prize: np.ndarray  # prize by rank 1..M (0 beyond the paid places)

    @property
    def cum(self) -> np.ndarray:
        return np.concatenate([[0.0], np.cumsum(self.prize)])

    def C(self, r: np.ndarray) -> np.ndarray:
        """Cumulative payout of ranks 1..r for fractional r in [0, M]."""
        r = np.clip(r, 0, self.size)
        return np.interp(r, np.arange(self.size + 1), self.cum)

    @classmethod
    def from_contest(cls, contest_id: int) -> Payouts:
        with duckdb.connect(str(WAREHOUSE), read_only=True) as c:
            k = c.sql(
                "SELECT entries, contest_size, entry_fee FROM contest WHERE contest_id = ?",
                params=[contest_id],
            ).fetchall()[0]
            t = c.sql(
                "SELECT min_rank, max_rank, payout FROM contest_payout WHERE contest_id = ?",
                params=[contest_id],
            ).fetchall()
        size = int(k[0])  # the actual entries (DK pays the table to whoever entered)
        prize = np.zeros(size)
        for a, b, v in t:
            prize[a - 1 : min(b, size)] = v
        return cls(size, float(k[2]), prize)

    def scaled(self, size: int, fee: float | None = None) -> Payouts:
        """Same payout shape (prize share by rank percentile) for another field size / buy-in."""
        fee = self.fee if fee is None else fee
        pool_ratio = (size * fee) / (self.size * self.fee)
        q = np.arange(1, size + 1) / size
        cum_old = self.cum / self.cum[-1]
        new_cum = np.interp(np.concatenate([[0.0], q]), np.arange(self.size + 1) / self.size, cum_old) * (
            self.cum[-1] * pool_ratio
        )
        return Payouts(size, fee, np.diff(new_cum))


def lineup_points(points: np.ndarray, lineups: np.ndarray) -> np.ndarray:
    """(S, P) player sims x (K, 9) lineup indices -> (S, K) lineup scores (float64, rounded to 2 dp)."""
    out = np.zeros((points.shape[0], len(lineups)))
    for j in range(lineups.shape[1]):
        out += points[:, lineups[:, j]]
    return np.round(out, 2)


@dataclass
class EVResult:
    ev: np.ndarray  # (K,) mean payout
    roi: np.ndarray
    p_cash: np.ndarray
    p_top1: np.ndarray
    p_win: np.ndarray
    mean_score: np.ndarray
    dupes: np.ndarray  # expected number of identical lineups among the other M-1 entries
    payout_sims: np.ndarray  # (S, K)

    def frame(self) -> pl.DataFrame:
        return pl.DataFrame(
            {
                "ev": self.ev,
                "roi": self.roi,
                "p_cash": self.p_cash,
                "p_top1": self.p_top1,
                "p_win": self.p_win,
                "mean_score": self.mean_score,
                "dupes": self.dupes,
            }
        )


def _counts(
    field_scores: np.ndarray, x: np.ndarray, w: np.ndarray | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """Per sim row: (weighted) number of field scores > x and == x. field_scores (S, N), x (S, K), w (N,) sums
    to N (None = equal weights)."""
    S, N = field_scores.shape
    order = np.argsort(field_scores, axis=1)
    srt = np.take_along_axis(field_scores, order, axis=1)
    cw = np.cumsum(np.ones(N) if w is None else w[order], axis=1) if w is not None else None
    off = (np.arange(S) * 1e4)[:, None]  # scores are < 1e4: flatten rows into one sorted array
    flat = (srt + off).ravel()
    xo = x + off
    right = np.searchsorted(flat, xo.ravel(), side="right").reshape(x.shape) - np.arange(S)[:, None] * N
    left = np.searchsorted(flat, xo.ravel(), side="left").reshape(x.shape) - np.arange(S)[:, None] * N
    if cw is None:
        return N - right, right - left
    cw0 = np.concatenate([np.zeros((S, 1)), cw], axis=1)  # cw0[:, k] = weight of the k lowest scores
    below_eq = np.take_along_axis(cw0, right, axis=1)
    below = np.take_along_axis(cw0, left, axis=1)
    total = cw0[:, -1:]
    return total - below_eq, below_eq - below


def _unpack(f) -> tuple[np.ndarray, np.ndarray | None]:
    """A field is an (N, 9) array, a (lineups, weights) tuple, or an object with .lineups/.weights."""
    if isinstance(f, tuple):
        lu, w = f
    else:
        lu, w = getattr(f, "lineups", f), getattr(f, "weights", None)
    if w is not None:
        w = np.asarray(w, float) * len(lu) / np.sum(w)
    return np.asarray(lu), w


def evaluate(
    points: np.ndarray,
    candidates: np.ndarray,
    fields: list[np.ndarray],
    payouts: Payouts,
    exact_dupes: list[np.ndarray] | None = None,
) -> EVResult:
    """points (S, P); candidates (K, 9); fields: list of (N, 9) simulated fields, sims split across them.
    Ties are found by score equality (identical lineups always tie)."""
    S = points.shape[0]
    X = lineup_points(points, candidates)
    blocks = np.array_split(np.arange(S), len(fields))
    pay = np.zeros_like(X)
    rank_hi = np.zeros_like(X)
    tied_all = np.zeros_like(X)
    M = payouts.size
    for fld, rows in zip(fields, blocks, strict=True):
        f, w = _unpack(fld)
        F = lineup_points(points[rows], f)
        above, tied = _counts(F, X[rows], w)
        scale = (M - 1) / f.shape[0]
        a, t = above * scale, tied * scale
        pay[rows] = (payouts.C(a + t + 1) - payouts.C(a)) / (t + 1)
        rank_hi[rows] = a + 1
        tied_all[rows] = t
    top1 = max(1, int(0.01 * M))
    # expected duplicates: identical lineups in the fields (by key), scaled
    dup = np.zeros(len(candidates))
    ck = np.sort(candidates, axis=1)
    for fld in fields:
        f, w = _unpack(fld)
        keys, inv = np.unique(np.sort(f, axis=1), axis=0, return_inverse=True)
        cnt = np.bincount(inv.ravel(), weights=np.ones(len(f)) if w is None else w)
        fk = {tuple(k): c for k, c in zip(keys.tolist(), cnt.tolist(), strict=True)}
        dup += np.array([fk.get(tuple(k), 0) for k in ck.tolist()]) * (M - 1) / f.shape[0]
    dup /= len(fields)
    return EVResult(
        ev=pay.mean(0),
        roi=pay.mean(0) / payouts.fee - 1,
        p_cash=(pay > 0).mean(0),
        p_top1=(rank_hi <= top1).mean(0),
        p_win=(rank_hi < 1.5).mean(0),
        mean_score=X.mean(0),
        dupes=dup,
        payout_sims=pay,
    )


def portfolio_payout(
    points: np.ndarray, lineups: np.ndarray, fields: list[np.ndarray], payouts: Payouts
) -> np.ndarray:
    """(S,) total payout of a set of our lineups entered together (each competes with the field AND the others)."""
    S = points.shape[0]
    X = lineup_points(points, lineups)
    blocks = np.array_split(np.arange(S), len(fields))
    M = payouts.size
    K = len(lineups)
    total = np.zeros(S)
    for fld, rows in zip(fields, blocks, strict=True):
        f, w = _unpack(fld)
        F = lineup_points(points[rows], f)
        above, tied = _counts(F, X[rows], w)
        scale = (M - K) / f.shape[0]
        Xr = X[rows]
        own_above = (Xr[:, None, :] > Xr[:, :, None]).sum(2)  # (s, k): our other lineups beating k
        own_tied = (Xr[:, None, :] == Xr[:, :, None]).sum(2) - 1
        a = above * scale + own_above
        t = tied * scale + own_tied
        total[rows] = ((payouts.C(a + t + 1) - payouts.C(a)) / (t + 1)).sum(1)
    return total


class ContestSim:
    """Caches each field block's sorted scores so many candidate sets can be evaluated cheaply."""

    def __init__(self, points: np.ndarray, fields: list, payouts: Payouts, tail: bool = True):
        self.points, self.payouts = points, payouts
        use_tail = tail
        S = points.shape[0]
        self.blocks = np.array_split(np.arange(S), len(fields))
        self.cache = []
        self.block_points = []
        for fld, rows in zip(fields, self.blocks, strict=True):
            f, w = _unpack(fld)
            shift = getattr(fld, "shift", None)
            bp = points[rows] if shift is None else points[rows] + shift[None, :].astype(points.dtype)
            self.block_points.append(bp)
            F = lineup_points(bp, f) + float(getattr(fld, "strength", 0.0))  # field strength (#65)
            order = np.argsort(F, axis=1)
            srt = np.take_along_axis(F, order, axis=1)
            ww = np.ones(f.shape[0]) if w is None else w
            cw0 = np.concatenate([np.zeros((len(rows), 1)), np.cumsum(ww[order], axis=1)], axis=1)
            off = (np.arange(len(rows)) * 1e4)[:, None]
            # exponential tail above the k-th highest score (unweighted fields): a lineup beating the whole sample
            # is not rank 1 of M when N < M (DECISIONS #61)
            N = f.shape[0]
            k = max(10, int(0.02 * N))
            u = srt[:, N - k]
            beta = np.maximum((srt[:, N - k :] - u[:, None]).mean(1), 0.5)
            tail = (u, beta, k / N) if (w is None and use_tail) else None
            self.cache.append(((srt + off).ravel(), off, cw0, N, f, w, tail))

    def _above_tied(self, X: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        A, T = np.zeros_like(X), np.zeros_like(X)
        for (flat, off, cw0, N, _f, _w, tail), rows in zip(self.cache, self.blocks, strict=True):
            xo = (X[rows] + off).ravel()
            base = (np.arange(len(rows)) * N)[:, None]
            r = np.searchsorted(flat, xo, side="right").reshape(len(rows), -1) - base
            le = np.searchsorted(flat, xo, side="left").reshape(len(rows), -1) - base
            be, b = np.take_along_axis(cw0, r, axis=1), np.take_along_axis(cw0, le, axis=1)
            a_emp, t_emp = (cw0[:, -1:] - be) / N, (be - b) / N  # as fractions of the field
            if tail is not None:
                u, beta, q = tail
                x = X[rows]
                a_tail = q * np.exp(-(x - u[:, None]) / beta[:, None])
                a_emp = np.where(x > u[:, None], a_tail, a_emp)
            A[rows], T[rows] = a_emp, t_emp
        return A, T

    def scores(self, lineups: np.ndarray) -> np.ndarray:
        """(S, K) lineup scores, each sim block with its field's outcome shift."""
        return np.vstack([lineup_points(bp, lineups) for bp in self.block_points])

    def evaluate(self, candidates: np.ndarray) -> EVResult:
        X = self.scores(candidates)
        A, T = self._above_tied(X)
        M = self.payouts.size
        a, t = A * (M - 1), T * (M - 1)
        pay = (self.payouts.C(a + t + 1) - self.payouts.C(a)) / (t + 1)
        dup = np.zeros(len(candidates))
        ck = np.sort(candidates, axis=1)
        for _flat, _off, _cw0, N, f, w, _tail in self.cache:
            keys, inv = np.unique(np.sort(f, axis=1), axis=0, return_inverse=True)
            cnt = np.bincount(inv.ravel(), weights=np.ones(N) if w is None else w)
            fk = {tuple(k): c for k, c in zip(keys.tolist(), cnt.tolist(), strict=True)}
            dup += np.array([fk.get(tuple(k), 0.0) for k in ck.tolist()]) * (M - 1) / N
        dup /= len(self.cache)
        top1 = max(1, int(0.01 * M))
        return EVResult(
            ev=pay.mean(0),
            roi=pay.mean(0) / self.payouts.fee - 1,
            p_cash=(pay > 0).mean(0),
            p_top1=(a + 1 <= top1).mean(0),
            p_win=(a + 1 < 1.5).mean(0),
            mean_score=X.mean(0),
            dupes=dup,
            payout_sims=pay,
        )

    def portfolio(self, lineups: np.ndarray) -> np.ndarray:
        """(S,) total payout of our entries together (each competes with the field and our other entries)."""
        X = self.scores(lineups)
        A, T = self._above_tied(X)
        M, K = self.payouts.size, len(lineups)
        own_above = (X[:, None, :] > X[:, :, None]).sum(2)
        own_tied = (X[:, None, :] == X[:, :, None]).sum(2) - 1
        a = A * (M - K) + own_above
        t = T * (M - K) + own_tied
        return ((self.payouts.C(a + t + 1) - self.payouts.C(a)) / (t + 1)).sum(1)
