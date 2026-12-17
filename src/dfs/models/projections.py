"""Player DK-point projections as full distributions.

Models (all walk-forward: fitted on weeks < t only):
  B0  climatology        position-level empirical distribution, no player information
  B1  rolling average     shrunk decayed DK points per game played; 0 if ruled Out          (dumb baseline)
  B2  salary-implied      per-position linear fit of points on DK salary (slate rows only)   (market baseline)
  S   structural          team volume (Vegas-adjusted) x opportunity share x efficiency -> DK points | active
  M1  two-part GBM        P(plays offensive snaps) x E[points | active], structural S as a feature, no salary
  M2  M1 + salary         per-position ridge stack of M1 mean and DK salary (slate rows)
Distributions: points | active come from the empirical outcomes of the K training rows whose out-of-sample
predicted mean is nearest (per position): calibrated by construction if the past resembles the present.
M1 then mixes in the probability of not playing (a point mass at 0).
"""

from __future__ import annotations

import numpy as np
import polars as pl
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor

MODEL_VERSION = "proj-v3-2026-12-15"  # v2: shifted neighbours + DST recal (#49); v3: depth-role recal (#50)
TAUS = np.round(np.arange(1, 100) / 100, 2)  # 99 quantile levels
POS_CODE = {"QB": 0, "RB": 1, "WR": 2, "TE": 3, "DST": 4}

PLAYER_FEATURES = [
    "pos_code",
    "tgt_share",
    "car_share",
    "att_share",
    "tgt_share_n",
    "car_share_n",
    "att_share_n",
    "catch_rate",
    "ypt",
    "rec_td_rate",
    "ypc",
    "rush_td_rate",
    "ypa",
    "pass_td_rate",
    "int_rate",
    "dk_pg",
    "snap_pg",
    "rz_tgt_pg",
    "rz_car_pg",
    "i10_car_pg",
    "adot",
    "n_eff",
    "fum_pg",
    "games_season",
    "weeks_since_last",
    "last_tgt_share",
    "last_car_share",
    "last_snap_pct",
    "last_dk",
    "inj_out",
    "inj_doubtful",
    "inj_q",
    "prac_dnp",
    "prac_limited",
    "vacated_tgt",
    "vacated_car",
    "depth_att",
    "depth_snap",
    "opp_allowed_pos",
    "opp_allowed_rel",
    "implied",
    "team_spread",
    "total_line",
    "is_home",
    "t_pa_pg",
    "t_ra_pg",
    "t_pts_pg",
    "t_neutral_pass_rate",
    "t_epa_play",
    "opp_pts_allowed_pg",
    "team_pa_hat",
    "team_ra_hat",
    "s_active",
]
DST_FEATURES = [
    "implied",
    "opp_implied",
    "team_spread",
    "total_line",
    "is_home",
    "d_dst_pg",
    "d_sacks_pg",
    "d_take_pg",
    "t_pa_allowed_pg",
    "o_dst_allowed_pg",
    "o_sacks_taken_pg",
    "o_give_pg",
    "opp_pts_pg",
    "opp_epa_play",
    "t_n_eff",
]
GBM = dict(max_iter=300, learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=40, l2_regularization=1.0)
GBM_DST = dict(
    max_iter=200, learning_rate=0.04, max_leaf_nodes=15, min_samples_leaf=60, l2_regularization=2.0
)
KNN_K = 600


# ------------------------------------------------------------------------------------------ team volume
def fit_team_volume(tw_train: pl.DataFrame) -> dict[str, np.ndarray]:
    """Ridge of team pass/rush attempts on as-of volume + Vegas. Returns coefficient vectors."""
    d = tw_train.drop_nulls(["pass_att", "rush_att", "t_pa_pg", "t_ra_pg", "implied", "team_spread"])
    X = _vol_X(d)
    lam = 1.0 * np.eye(X.shape[1])
    lam[0, 0] = 0.0
    out = {}
    for y in ("pass_att", "rush_att"):
        out[y] = np.linalg.solve(X.T @ X + lam, X.T @ d[y].to_numpy().astype(float))
    return out


def _vol_X(d: pl.DataFrame) -> np.ndarray:
    return np.column_stack(
        [
            np.ones(d.height),
            d["t_pa_pg"].to_numpy(),
            d["t_ra_pg"].to_numpy(),
            d["implied"].fill_null(22.0).to_numpy(),
            d["team_spread"].fill_null(0.0).to_numpy(),
        ]
    ).astype(float)


def add_team_volume(df: pl.DataFrame, coef: dict[str, np.ndarray]) -> pl.DataFrame:
    d = df.with_columns(pl.col("t_pa_pg").fill_null(34.0), pl.col("t_ra_pg").fill_null(27.0))
    X = _vol_X(d)
    return df.with_columns(
        pl.Series("team_pa_hat", X @ coef["pass_att"]), pl.Series("team_ra_hat", X @ coef["rush_att"])
    )


def add_structural(df: pl.DataFrame) -> pl.DataFrame:
    """S = expected DK points if active, from shares x team volume x shrunk efficiency (no bonuses)."""
    tgt = pl.col("tgt_share_n") * pl.col("team_pa_hat")
    car = pl.col("car_share_n") * pl.col("team_ra_hat")
    att = pl.col("att_share_n") * pl.col("team_pa_hat")
    pts = (
        tgt * pl.col("catch_rate")
        + 0.1 * (tgt * pl.col("ypt") + car * pl.col("ypc"))
        + 6 * (tgt * pl.col("rec_td_rate") + car * pl.col("rush_td_rate"))
        + 0.04 * att * pl.col("ypa")
        + 4 * att * pl.col("pass_td_rate")
        - att * pl.col("int_rate")
        - pl.col("fum_pg")
    )
    return df.with_columns(pts.alias("s_active"))


# ------------------------------------------------------------------------------------------ GBMs
def _X(df: pl.DataFrame, feats: list[str]) -> np.ndarray:
    return df.select([pl.col(c).cast(pl.Float64) for c in feats]).to_numpy()


def fit_play(train: pl.DataFrame, seed: int) -> HistGradientBoostingClassifier:
    m = HistGradientBoostingClassifier(**GBM, random_state=seed, categorical_features=[0])
    return m.fit(_X(train, PLAYER_FEATURES), train["played"].to_numpy())


def fit_points(train: pl.DataFrame, seed: int) -> HistGradientBoostingRegressor:
    a = train.filter(pl.col("played") == 1)
    m = HistGradientBoostingRegressor(**GBM, random_state=seed, categorical_features=[0])
    return m.fit(_X(a, PLAYER_FEATURES), a["y"].to_numpy())


def fit_dst(train: pl.DataFrame, seed: int) -> HistGradientBoostingRegressor:
    d = train.drop_nulls("y")
    return HistGradientBoostingRegressor(**GBM_DST, random_state=seed).fit(
        _X(d, DST_FEATURES), d["y"].to_numpy()
    )


# ------------------------------------------------------------------------------------------ distributions
class NearestOutcomes:
    """Conditional distribution of y given a predicted mean mu (per position), from out-of-sample history.

    For a new mu, take the K history rows with the nearest predicted mean (by rank) and use their realised
    outcomes' empirical quantiles. Requires history of (pos, mu_oos, y) from weeks strictly before the target.
    """

    def __init__(self, pos: np.ndarray, mu: np.ndarray, y: np.ndarray, k: int = KNN_K, shift: bool = True):
        """shift=True rescales the neighbours' outcomes by mu / mean(neighbour mu) (clipped to [0.5, 2]).
        Without it, at the top of the range all neighbours have a lower mean than the query, so the
        distribution sits too low exactly for the best players (DECISIONS #49)."""
        self.k = k
        self.shift = shift
        self.by_pos = {}
        for p in np.unique(pos):
            m = pos == p
            o = np.argsort(mu[m], kind="stable")
            self.by_pos[p] = (mu[m][o], y[m][o])

    def quantiles(self, pos: np.ndarray, mu: np.ndarray, taus: np.ndarray = TAUS) -> np.ndarray:
        out = np.full((len(mu), len(taus)), np.nan)
        for p, (smu, sy) in self.by_pos.items():
            idx = np.where(pos == p)[0]
            if not len(idx) or len(smu) < 50:
                continue
            k = min(self.k, len(smu))
            centre = np.searchsorted(smu, mu[idx])
            lo = np.clip(centre - k // 2, 0, len(smu) - k)
            for j, i in enumerate(idx):
                w = sy[lo[j] : lo[j] + k]
                if self.shift:
                    wm = smu[lo[j] : lo[j] + k].mean()
                    w = w * (np.clip(mu[i] / wm, 0.5, 2.0) if wm > 0.5 else 1.0)
                out[i] = np.quantile(w, taus)
        return out


ROLE_DEPTH = {"QB": 2, "RB": 3, "WR": 5, "TE": 2}


def depth_role(df: pl.DataFrame, score: str, key: tuple[str, ...] = ("season", "week", "team")) -> pl.Series:
    """'WR1'.. by projected `score` within team and position (ties by player_id); 'WRx' beyond the depth kept."""
    rk = pl.struct(-pl.col(score), pl.col("player_id")).rank("ordinal").over([*key, "fam"])
    depth = pl.col("fam").replace_strict(ROLE_DEPTH, default=0, return_dtype=pl.UInt32)
    return df.select(
        pl.when(rk <= depth)
        .then(pl.col("fam") + rk.cast(pl.Utf8))
        .otherwise(pl.col("fam") + "x")
        .alias("role")
    )["role"]


class RoleCalibrator:
    """Walk-forward recalibration by depth role (DECISIONS #50). The GBMs compress depth charts: starters
    under-projected (QB1 P(play) .914 vs .941 played; RB1/WR1 points-if-active 4% low), backups over.
    Per role, from EARLIER out-of-sample rows only: a logit shift so mean P(play) = observed play rate, and a
    ratio so mean points-if-active = observed (clipped to [0.8, 1.25]). Identity for roles with < min_n rows."""

    def __init__(self, role, p_raw, mu_raw, played, y, min_n: int = 400):
        role, p_raw, mu_raw = np.asarray(role), np.asarray(p_raw, float), np.asarray(mu_raw, float)
        played, y = np.asarray(played) == 1, np.asarray(y, float)
        self.shift, self.ratio = {}, {}
        for r in np.unique(role):
            m = role == r
            if m.sum() < min_n:
                continue
            lp = _logit(p_raw[m])
            target = played[m].mean()
            lo, hi = -4.0, 4.0
            for _ in range(50):  # bisection: mean(sigmoid(logit p + c)) = target
                c = (lo + hi) / 2
                if _sigmoid(lp + c).mean() < target:
                    lo = c
                else:
                    hi = c
            self.shift[r] = (lo + hi) / 2
            mp = m & played
            if mp.sum() >= min_n and mu_raw[mp].sum() > 0:
                self.ratio[r] = float(np.clip(y[mp].sum() / mu_raw[mp].sum(), 0.8, 1.25))

    def apply(self, role, p_raw, mu_raw) -> tuple[np.ndarray, np.ndarray]:
        role = np.asarray(role)
        c = np.array([self.shift.get(r, 0.0) for r in role])
        k = np.array([self.ratio.get(r, 1.0) for r in role])
        return _sigmoid(_logit(np.asarray(p_raw, float)) + c), np.asarray(mu_raw, float) * k


def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-x))


def dst_calibration(mu_raw: np.ndarray, y: np.ndarray, min_n: int = 300) -> tuple[float, float]:
    """Linear recalibration y ~ a + b*mu of the DST GBM's out-of-sample means (it over-spreads: top decile
    projected 10.8, scored 9.0). Fit on earlier weeks only; identity until min_n rows exist."""
    if len(y) < min_n:
        return 0.0, 1.0
    b, a = np.polyfit(np.asarray(mu_raw, float), np.asarray(y, float), 1)
    return float(a), float(b)


def mixture_quantiles(p_play: np.ndarray, q_active: np.ndarray, taus: np.ndarray = TAUS) -> np.ndarray:
    """Quantiles of (1-p)*delta_0 + p*F_active, where F_active is given by its quantile grid (rows)."""
    grid = np.concatenate([[0.0], taus, [1.0]])
    qa = np.concatenate([q_active[:, :1], q_active, q_active[:, -1:]], axis=1)
    p = np.clip(np.asarray(p_play, dtype=float), 1e-9, 1.0)[:, None]
    # P_active(Y < 0) and P_active(Y <= 0), per row
    f_neg = np.array([np.interp(-1e-9, r, grid, left=0.0, right=1.0) for r in qa])[:, None]
    f_zero = np.array([np.interp(0.0, r, grid, left=0.0, right=1.0) for r in qa])[:, None]
    t = taus[None, :]
    lo = t <= p * f_neg
    mid = ~lo & (t <= (1 - p) + p * f_zero)
    u = np.where(lo, t / p, np.clip((t - (1 - p)) / p, 0.0, 1.0))  # level within F_active
    vals = np.vstack([np.interp(u[i], grid, qa[i]) for i in range(len(qa))])
    return np.where(mid, 0.0, vals)


def ridge(X: np.ndarray, y: np.ndarray, lam: float = 1.0) -> np.ndarray:
    L = lam * np.eye(X.shape[1])
    L[0, 0] = 0.0
    return np.linalg.solve(X.T @ X + L, X.T @ y)
