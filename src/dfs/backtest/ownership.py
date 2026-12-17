"""Walk-forward ownership back-test: each slate's contests are predicted by a model fit on earlier slates only."""

from __future__ import annotations

import numpy as np
import polars as pl

from dfs.ownership.data import flex_by_segment, load_all
from dfs.ownership.model import FEATURES, POSITIONS, Contest, OwnershipModel, totals

BASELINE_FEATURES = {"proj_only": ("log_proj",), "value_only": ("log_proj", "value")}


def _mask(cs: list[Contest], keep: tuple[str, ...]) -> list[Contest]:
    m = np.array([f in keep for f in FEATURES], dtype=float)
    return [
        Contest(c.contest_id, c.slate_id, c.segment, c.entries, c.X * m, c.own, c.groups, c.pos) for c in cs
    ]


def _uniform(c: Contest, flex: dict[str, float]) -> np.ndarray:
    T = totals(flex)
    pos = np.array(c.pos)
    out = np.zeros(len(pos))
    for p in POSITIONS:
        g = pos == p
        if g.any():
            out[g] = T[p] / g.sum()
    return out


def walk_forward(min_train_slates: int = 3, log=print) -> pl.DataFrame:
    cs, pools, ct, fl = load_all()
    gw_of = dict(zip(ct["contest_id"].to_list(), ct["gw"].to_list(), strict=True))
    slates = sorted(
        {c.slate_id for c in cs}, key=lambda s: gw_of[next(c.contest_id for c in cs if c.slate_id == s)]
    )
    rows = []
    for i, s in enumerate(slates):
        if i < min_train_slates:
            continue
        tr = [c for c in cs if c.slate_id in slates[:i]]
        te = [c for c in cs if c.slate_id == s]
        flex = flex_by_segment(fl, {c.contest_id for c in tr})
        models = {"M": OwnershipModel().fit(tr, flex)}
        for name, keep in BASELINE_FEATURES.items():
            models[name] = OwnershipModel().fit(_mask(tr, keep), flex)
        seen = {c.segment for c in tr}
        for c in te:
            seg = c.segment if c.segment in seen else "SE"
            pos = np.array(c.pos)
            preds = {
                k: m.predict(c.X if k == "M" else _mask([c], BASELINE_FEATURES[k])[0].X, pos, seg)
                for k, m in models.items()
            }
            preds["uniform"] = _uniform(c, models["M"].flex[seg])
            pid = pools[s]["player_id"].to_list()
            for k, pr in preds.items():
                rows.append(
                    pl.DataFrame(
                        {
                            "slate_id": s,
                            "contest_id": c.contest_id,
                            "segment": c.segment,
                            "seg_used": seg,
                            "entries": c.entries,
                            "model": k,
                            "player_id": pid,
                            "pos": c.pos,
                            "pred": pr,
                            "own": c.own,
                        }
                    )
                )
        log(
            f"{s}: trained on {len(tr)} contests / {i} slates; tau={ {k: round(v, 2) for k, v in models['M'].tau.items()} }"
        )
    return pl.concat(rows)


def summarize(d: pl.DataFrame, by: list[str]) -> pl.DataFrame:
    rel = (pl.col("own") >= 1) | (pl.col("pred") >= 1)
    noise = (
        ((pl.col("own") / 100) * (1 - pl.col("own") / 100) / pl.col("entries")).sqrt()
        * 100
        * np.sqrt(2 / np.pi)
    )
    return (
        d.group_by(*by, "model")
        .agg(
            pl.col("contest_id").n_unique().alias("contests"),
            pl.col("slate_id").n_unique().alias("slates"),
            (pl.col("pred") - pl.col("own")).abs().mean().alias("mae_all"),
            (pl.col("pred") - pl.col("own")).abs().filter(rel).mean().alias("mae_rel"),
            noise.filter(rel).mean().alias("noise_floor_rel"),
            pl.corr("pred", "own", method="spearman").alias("spearman"),
            pl.col("pred").filter(pl.col("own") >= 20).mean().alias("pred_when_own20+"),
            pl.col("own").filter(pl.col("own") >= 20).mean().alias("own_when_own20+"),
        )
        .sort(*by, "mae_rel")
    )
