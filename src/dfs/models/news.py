"""Lock-time news layer (DECISIONS #54): update Friday projections with game-day active/inactive status.

Inactives are announced ~90 min before each kickoff, i.e. before that game's players lock (DK late swap), so
both the field and we know them at decision time. Friday projections only know the injury report: Gibbs
(Questionable, P(play) .9) was inactive in 2026 W14 and his min-priced backup was 53% owned.

  * INA player: P(play) = 0.
  * ACT player: P(play) = P(play | active) by position group, a 2-parameter logistic on the Friday logit.
  * Teammates absorb a fitted share alpha_g of the inactive players' Friday expected points, split in
    proportion to their own Friday expected points (g: QB, RB, pass catchers WR+TE).
All parameters are fitted on earlier seasons only.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import polars as pl
from scipy.optimize import minimize

GROUP = {"QB": "QB", "RB": "RB", "WR": "PC", "TE": "PC"}


def _logit(p):
    p = np.clip(np.asarray(p, float), 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


@dataclass
class NewsModel:
    act: dict[str, tuple[float, float]] = field(default_factory=dict)  # group -> (a, b) for P(play | ACT)
    alpha: dict[str, float] = field(default_factory=dict)  # group -> share of vacated points absorbed

    def fit(self, d: pl.DataFrame) -> NewsModel:
        """d: historical rows with team, season, week, pos, p_play, mu_active, mean (Friday), status, played, y."""
        d = d.with_columns(pl.col("pos").replace_strict(GROUP, default=None).alias("grp")).filter(
            pl.col("grp").is_not_null()
        )
        for g, x in d.filter(pl.col("status") == "ACT").group_by("grp"):
            lp, y = _logit(x["p_play"].to_numpy()), x["played"].to_numpy().astype(float)

            def nll(th, lp=lp, y=y):
                z = th[0] + th[1] * lp
                return float(np.sum(np.logaddexp(0, z) - y * z))

            self.act[g[0]] = tuple(minimize(nll, np.array([1.0, 1.0]), method="Nelder-Mead").x)
        # alpha: regress active teammates' residual (y - p_lock*mu) on their share of the vacated points
        a = self._apply_p(d).with_columns(self._vacated(d)["vac_share"])
        x = a.filter((pl.col("status") == "ACT") & (pl.col("vac_share") > 0))
        for g, xx in x.group_by("grp"):
            v = xx["vac_share"].to_numpy()
            r = (xx["y"] - xx["p_lock"] * xx["mu_active"]).to_numpy()
            self.alpha[g[0]] = float(np.clip((v @ r) / (v @ v), 0.0, 1.0)) if len(v) > 30 else 0.0
        return self

    def _apply_p(self, d: pl.DataFrame) -> pl.DataFrame:
        if "grp" not in d.columns:
            d = d.with_columns(pl.col("pos").replace_strict(GROUP, default=None).alias("grp"))
        lp = _logit(d["p_play"].to_numpy())
        a = np.array([self.act.get(g, (0.0, 1.0))[0] if g else 0.0 for g in d["grp"].to_list()])
        b = np.array([self.act.get(g, (0.0, 1.0))[1] if g else 1.0 for g in d["grp"].to_list()])
        p_act = 1 / (1 + np.exp(-(a + b * lp)))
        st = d["status"].to_numpy()
        p = np.where(st == "INA", 0.0, np.where(st == "ACT", p_act, d["p_play"].to_numpy()))
        return d.with_columns(pl.Series("p_lock", p))

    @staticmethod
    def _vacated(d: pl.DataFrame) -> pl.DataFrame:
        """Per active player: (Friday expected points of inactive teammates in his group) x (his share of the
        group's active Friday expected points)."""
        key = ["season", "week", "team", "grp"]
        ina = (pl.col("status") == "INA").cast(pl.Float64)
        return d.with_columns(
            (pl.col("mean") * ina).sum().over(key).alias("_vac"),
            (pl.col("mean") * (1 - ina)).sum().over(key).alias("_act"),
        ).select(
            pl.when((pl.col("status") != "INA") & (pl.col("_act") > 0))
            .then(pl.col("_vac") * pl.col("mean") / pl.col("_act"))
            .otherwise(0.0)
            .alias("vac_share")
        )

    def apply(self, d: pl.DataFrame) -> pl.DataFrame:
        """Adds p_lock, mu_lock, mean_lock. Rows with unknown status (null) keep their Friday numbers."""
        d = self._apply_p(d)
        v = self._vacated(d)["vac_share"]
        alpha = np.array([self.alpha.get(g, 0.0) if g else 0.0 for g in d["grp"].to_list()])
        p = d["p_lock"].to_numpy()
        bump = np.where(
            p > 0, alpha * v.to_numpy() / np.maximum(p, 0.05), 0.0
        )  # E[pts] bump -> per-active mu
        mu = d["mu_active"].to_numpy() + bump
        return d.with_columns(pl.Series("mu_lock", mu), pl.Series("mean_lock", p * mu))
