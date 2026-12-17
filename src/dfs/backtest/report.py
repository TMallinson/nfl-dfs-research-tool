"""Aggregate walk-forward projection results into calibration / accuracy tables with honest CIs."""

from __future__ import annotations

import numpy as np
import polars as pl

from dfs.backtest.metrics import cluster_bootstrap

MODELS_ORDER = ["B0", "B1", "B2", "S", "M1", "M2"]


def summarize(df: pl.DataFrame, by: list[str]) -> pl.DataFrame:
    d = df.filter(pl.col("mean").is_not_null() & pl.col("crps").is_not_null() & pl.col("crps").is_not_nan())
    pit_bins = [((pl.col("pit") >= i / 10) & (pl.col("pit") < (i + 1) / 10)).mean() for i in range(10)]
    return (
        d.group_by(*by, "model")
        .agg(
            pl.len().alias("n"),
            (pl.col("mean") - pl.col("y")).abs().mean().alias("mae"),
            ((pl.col("mean") - pl.col("y")) ** 2).mean().sqrt().alias("rmse"),
            (pl.col("mean") - pl.col("y")).mean().alias("bias"),
            pl.col("crps").mean().alias("crps"),
            # coverage from the randomised PIT: correct with DK's point masses at 0 (inclusive intervals over-count)
            ((pl.col("pit") > 0.1) & (pl.col("pit") <= 0.9)).mean().alias("cov80"),
            ((pl.col("pit") > 0.25) & (pl.col("pit") <= 0.75)).mean().alias("cov50"),
            (pl.col("pit") <= 0.5).mean().alias("below_p50"),
            pl.max_horizontal([(b - 0.1).abs() for b in pit_bins]).alias("pit_maxdev"),
        )
        .with_columns(
            pl.col("model").replace_strict({m: i for i, m in enumerate(MODELS_ORDER)}, default=9).alias("_o")
        )
        .sort(*by, "_o")
        .drop("_o")
    )


def paired_delta(df: pl.DataFrame, model: str, ref: str, metric: str, cluster: str = "gw") -> dict:
    """Mean of (model - ref) per row, matched on the same rows, with a cluster-bootstrap 95% CI."""
    key = [c for c in ("slate_id", "season", "week", "gw", "player_id") if c in df.columns]
    a = df.filter(pl.col("model") == model)
    b = df.filter(pl.col("model") == ref)
    a = a.with_columns((pl.col("mean") - pl.col("y")).abs().alias("mae")) if metric == "mae" else a
    b = b.with_columns((pl.col("mean") - pl.col("y")).abs().alias("mae")) if metric == "mae" else b
    j = a.select(*key, pl.col(metric).alias("_a")).join(b.select(*key, pl.col(metric).alias("_b")), on=key)
    j = j.drop_nulls(["_a", "_b"]).filter(pl.col("_a").is_not_nan() & pl.col("_b").is_not_nan())
    if j.height == 0:
        return {"model": model, "ref": ref, "metric": metric, "n": 0}
    d = (j["_a"] - j["_b"]).to_numpy()
    cl = j[cluster if cluster in j.columns else key[0]].to_numpy()
    lo, hi = cluster_bootstrap(d, cl)
    return {
        "model": model,
        "ref": ref,
        "metric": metric,
        "n": j.height,
        "clusters": len(np.unique(cl)),
        "delta": float(d.mean()),
        "lo": lo,
        "hi": hi,
        "rel": float(d.mean() / j["_b"].mean()),
    }


def to_md(t: pl.DataFrame, fmt: dict[str, str] | None = None) -> str:
    fmt = {
        "mae": "{:.2f}",
        "rmse": "{:.2f}",
        "bias": "{:+.2f}",
        "crps": "{:.3f}",
        "cov80": "{:.1%}",
        "cov50": "{:.1%}",
        "below_p50": "{:.1%}",
        "pit_maxdev": "{:.3f}",
        "delta": "{:+.3f}",
        "lo": "{:+.3f}",
        "hi": "{:+.3f}",
        "rel": "{:+.1%}",
    } | (fmt or {})
    cols = t.columns
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in t.iter_rows(named=True):
        cells = []
        for c in cols:
            v = r[c]
            cells.append(
                fmt[c].format(v)
                if c in fmt and v is not None
                else (f"{v:,}" if isinstance(v, int) else str(v))
            )
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)
