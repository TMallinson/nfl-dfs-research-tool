"""Per-lineup construction features + field-level summary for a contest."""

from __future__ import annotations

import math
from collections import Counter

import polars as pl

from dfs.contest.standings import wilson

PASS_CATCHERS = {"WR", "TE"}


def lineup_features(rs: pl.DataFrame, entries: pl.DataFrame) -> pl.DataFrame:
    """rs: resolved slots with entry_id, slot, player_id, dk_pos, team, opp, game_key, salary(nullable)."""
    rows = []
    has_salary = rs["salary"].null_count() == 0
    for (eid,), g in rs.group_by("entry_id"):
        recs = g.to_dicts()
        qb = next(r for r in recs if r["slot"] == "QB")
        dst = next(r for r in recs if r["slot"] == "DST")
        flex = next(r for r in recs if r["slot"] == "FLEX")
        off = [r for r in recs if r["slot"] != "DST"]
        qt, qo = qb["team"], qb["opp"]
        stack_pc = sum(1 for r in off if r["team"] == qt and r["dk_pos"] in PASS_CATCHERS)
        stack_rb = sum(1 for r in off if r["team"] == qt and r["dk_pos"] == "RB")
        bring_back = sum(1 for r in off if r["team"] == qo)
        bring_back_pc = sum(1 for r in off if r["team"] == qo and r["dk_pos"] in PASS_CATCHERS)
        team_counts = Counter(r["team"] for r in off)
        game_counts = Counter(r["game_key"] for r in off)
        non_qb_team = Counter(r["team"] for r in off if r["team"] != qt)
        pos_counts = Counter(r["dk_pos"] for r in off)
        rows.append(
            {
                "entry_id": eid,
                "qb_team": qt,
                "stack_pc": stack_pc,
                "stack_rb": stack_rb,
                "bring_back": bring_back,
                "bring_back_pc": bring_back_pc,
                "stack_label": (
                    "naked" if stack_pc == 0 else f"QB+{min(stack_pc, 3)}{'+' if stack_pc >= 3 else ''}"
                ),
                "max_team": max(team_counts.values()),
                "max_game": max(game_counts.values()),
                "n_games": len(game_counts),
                "max_non_qb_team": max(non_qb_team.values()) if non_qb_team else 0,
                "qb_dst_same": dst["team"] == qt,
                "dst_vs_off": sum(1 for r in off if r["opp"] == dst["team"]),
                "flex_pos": flex["dk_pos"],
                "n_rb": pos_counts["RB"],
                "n_wr": pos_counts["WR"],
                "n_te": pos_counts["TE"],
                "salary": sum(r["salary"] for r in recs) if has_salary else None,
            }
        )
    f = pl.DataFrame(rows, schema_overrides={"salary": pl.Int64})
    return entries.select("entry_id", "rank", "points").join(f, on="entry_id", how="inner")


def _rate(df: pl.DataFrame, expr: pl.Expr) -> dict:
    k = int(df.select(expr.cast(pl.Int64).sum()).item())
    n = df.height
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "pct": 100 * k / n if n else math.nan, "lo": 100 * lo, "hi": 100 * hi}


def summarize(feat: pl.DataFrame, dupe_keys: pl.DataFrame, users: pl.DataFrame) -> dict:
    """Return a nested dict of field construction stats (rates carry 95% Wilson CIs)."""
    n = feat.height
    top1_n = max(1, math.ceil(0.01 * n))
    top1 = feat.sort("rank").head(top1_n)
    out: dict = {"n": n, "top1_n": top1_n}

    def rates(df: pl.DataFrame) -> dict:
        return {
            "naked QB": _rate(df, pl.col("stack_pc") == 0),
            "QB+1": _rate(df, pl.col("stack_pc") == 1),
            "QB+2": _rate(df, pl.col("stack_pc") == 2),
            "QB+3+": _rate(df, pl.col("stack_pc") >= 3),
            "QB+RB same team": _rate(df, pl.col("stack_rb") >= 1),
            "bring-back (any opp player)": _rate(df, pl.col("bring_back") >= 1),
            "bring-back given QB stacked": _rate(
                df.filter(pl.col("stack_pc") >= 1), pl.col("bring_back") >= 1
            ),
            "bring-back 2+": _rate(df, pl.col("bring_back") >= 2),
            "game stack 4+ (one game)": _rate(df, pl.col("max_game") >= 4),
            "game stack 5+ (one game)": _rate(df, pl.col("max_game") >= 5),
            "non-QB team stack 2+": _rate(df, pl.col("max_non_qb_team") >= 2),
            "QB + own DST": _rate(df, pl.col("qb_dst_same")),
            "DST vs own offensive player": _rate(df, pl.col("dst_vs_off") >= 1),
            "FLEX = RB": _rate(df, pl.col("flex_pos") == "RB"),
            "FLEX = WR": _rate(df, pl.col("flex_pos") == "WR"),
            "FLEX = TE": _rate(df, pl.col("flex_pos") == "TE"),
        }

    out["field"] = rates(feat)
    out["top1"] = rates(top1)
    out["shape"] = {c: float(feat[c].mean()) for c in ("n_rb", "n_wr", "n_te")}
    out["shape_top1"] = {c: float(top1[c].mean()) for c in ("n_rb", "n_wr", "n_te")}
    out["stack_detail"] = (
        feat.with_columns(pl.format("{}+bb{}", "stack_label", pl.col("bring_back").clip(0, 2)).alias("lbl"))
        .group_by("lbl")
        .agg(pl.len().alias("n"))
        .with_columns((pl.col("n") / n * 100).alias("pct"))
        .sort("n", descending=True)
    )
    out["n_games_dist"] = feat.group_by("n_games").agg(pl.len().alias("n")).sort("n_games")

    pts = feat["points"]
    out["scores"] = {
        "winning": float(pts.max()),
        "top 0.1%": float(feat.sort("rank")["points"][max(0, math.ceil(0.001 * n) - 1)]),
        "top 1%": float(feat.sort("rank")["points"][top1_n - 1]),
        "top 10%": float(feat.sort("rank")["points"][math.ceil(0.10 * n) - 1]),
        "top 20%": float(feat.sort("rank")["points"][math.ceil(0.20 * n) - 1]),
        "top 25%": float(feat.sort("rank")["points"][math.ceil(0.25 * n) - 1]),
        "median": float(pts.median()),
        "p10": float(pts.quantile(0.10)),
    }

    if feat["salary"].null_count() == 0:
        s = feat["salary"]
        left = 50_000 - pl.col("salary")
        buckets = {
            "$0 left": left == 0,
            "$100–500 left": (left >= 100) & (left <= 500),
            "$600–1,000 left": (left > 500) & (left <= 1000),
            "$1,100–2,000 left": (left > 1000) & (left <= 2000),
            "> $2,000 left": left > 2000,
        }
        out["salary"] = {
            "mean_used": float(s.mean()),
            "median_used": float(s.median()),
            "p10_used": float(s.quantile(0.10)),
            "p90_used": float(s.quantile(0.90)),
            "buckets": {b: _rate(feat, m) for b, m in buckets.items()},
            "buckets_top1": {b: _rate(top1, m) for b, m in buckets.items()},
        }
    else:
        out["salary"] = None

    dk = dupe_keys.group_by("lineup_key").agg(pl.len().alias("c"))
    out["dupes"] = {
        "unique_lineups": dk.height,
        "entries_duplicated": int(dk.filter(pl.col("c") > 1)["c"].sum() or 0),
        "dupe_groups": dk.filter(pl.col("c") > 1).height,
        "largest_group": int(dk["c"].max() or 0),
        "pct_entries_duplicated": 100 * int(dk.filter(pl.col("c") > 1)["c"].sum() or 0) / n,
    }
    u = users.group_by("user").agg(pl.len().alias("c"))
    out["entrants"] = {
        "users": u.height,
        "single": u.filter(pl.col("c") == 1).height,
        "multi": u.filter(pl.col("c") > 1).height,
    }
    return out
