"""Render contest validation + construction summaries as text / markdown."""

from __future__ import annotations

import polars as pl

from dfs.contest.construction import summarize
from dfs.contest.info import load_info
from dfs.contest.pipeline import ContestResult
from dfs.contest.standings import lineup_keys


def _pct(r: dict) -> str:
    return f"{r['pct']:.1f} ({r['lo']:.1f}–{r['hi']:.1f})"


def pooled_summary(results: list[ContestResult]) -> dict:
    feat = pl.concat([r.features.with_columns(pl.lit(r.cf.contest_id).alias("cid")) for r in results])
    # ranks are per-contest; pooled 'top1' = union of each contest's top 1%
    tops = pl.concat([r.features.sort("rank").head(r.summary["top1_n"]) for r in results])
    feat = feat.with_columns(pl.col("entry_id").is_in(tops["entry_id"].implode()).alias("_top"))
    feat = feat.with_columns(pl.when(pl.col("_top")).then(0).otherwise(pl.col("rank") + 10**6).alias("rank"))
    keys = pl.concat([lineup_keys(r.resolved.filter(pl.col("player_id").is_not_null())) for r in results])
    users = pl.concat([r.cf.entries.select("user") for r in results])
    s = summarize(feat.drop("_top", "cid"), keys, users)
    s["top1_n"] = tops.height
    return s


def markdown(results: list[ContestResult], season: int, week: int, salary_source: str | None) -> str:
    cols = [str(r.cf.contest_id) for r in results]
    pooled = pooled_summary(results) if len(results) > 1 else None
    L: list[str] = []
    L.append(f"## {season} Week {week} main slate — real-field baseline (contests {', '.join(cols)})\n")
    L.append(
        "Source: user-exported DK contest-standings CSVs. Teams/opponents from nflverse weekly rosters "
        "+ schedules. Rates are % of entries with 95% Wilson CIs. **n = 2 contests on 1 slate:** "
        "this is a descriptive baseline, not evidence of any edge.\n"
    )

    L.append("### Validation\n")
    L.append("| check | " + " | ".join(cols) + " |")
    L.append("|---|" + "---|" * len(cols))
    v = [r.validation for r in results]
    rows = [
        ("entries in CSV", [f"{x.entries:,}" for x in v]),
        (
            "lineups parsed / blank / parse errors",
            [f"{x.lineups_parsed:,} / {x.blank_lineups} / {x.parse_errors}" for x in v],
        ),
        (
            "unresolved names",
            [str(len(x.unresolved)) + (f" {x.unresolved}" if x.unresolved else "") for x in v],
        ),
        ("fuzzy matches", [str(len(x.fuzzy_matches)) for x in v]),
        ("ownership recompute max abs diff (pp)", [f"{x.own_max_abs_diff_pp:.4f}" for x in v]),
        ("(player,slot) rows compared", [str(x.own_rows_compared) for x in v]),
        (
            "rows in lineups but missing from DK player block",
            [f"{len(x.own_missing_in_lineups)} (max {x.own_missing_max_pct:.2f}%)" for x in v],
        ),
        ("%Drafted sum", [f"{x.pct_drafted_sum:.2f}" for x in v]),
        (
            "tie groups / entries in ties / rank errors",
            [f"{x.tie_groups} / {x.entries_in_ties} / {x.tie_rank_errors}" for x in v],
        ),
        (
            "duplicate groups / entries in them / largest",
            [f"{x.dupe_groups} / {x.entries_in_dupe_groups} / {x.largest_dupe_group}" for x in v],
        ),
        ("users / multi-entry users", [f"{x.users:,} / {x.users_multi_entry}" for x in v]),
        ("illegal rosters", [str(x.illegal_rosters) for x in v]),
        (
            "salary-cap check",
            [
                "n/a (no salary file yet)" if not x.salary_checked else f"{x.lineups_over_cap} over cap"
                for x in v
            ],
        ),
    ]
    for name, vals in rows:
        L.append(f"| {name} | " + " | ".join(vals) + " |")
    L.append("")

    L.append("### Construction (field vs top 1%)\n")
    hdr = [f"{c} field" for c in cols] + [
        f"{c} top 1% (n={r.summary['top1_n']})" for c, r in zip(cols, results, strict=True)
    ]
    if pooled:
        hdr += ["pooled field", f"pooled top 1% (n={pooled['top1_n']})"]
    L.append("| metric | " + " | ".join(hdr) + " |")
    L.append("|---|" + "---|" * len(hdr))
    for metric in results[0].summary["field"]:
        vals = [_pct(r.summary["field"][metric]) for r in results]
        vals += [_pct(r.summary["top1"][metric]) for r in results]
        if pooled:
            vals += [_pct(pooled["field"][metric]), _pct(pooled["top1"][metric])]
        L.append(f"| {metric} | " + " | ".join(vals) + " |")
    L.append("")
    L.append("**Lineup shape** (mean RB / WR / TE per lineup, FLEX included; sums to 7):\n")
    L.append("| | field | top 1% |")
    L.append("|---|---|---|")
    fmt = lambda d: f"{d['n_rb']:.2f} / {d['n_wr']:.2f} / {d['n_te']:.2f}"  # noqa: E731
    for r in results:
        L.append(f"| {r.cf.contest_id} | {fmt(r.summary['shape'])} | {fmt(r.summary['shape_top1'])} |")
    L.append("| reference site's simulated field (W14) | 2.40 / 3.37 / 1.24 | |")
    L.append("")

    L.append("### Stack + bring-back combinations (share of entries)\n")
    L.append(
        "`QB+k` = k same-team WR/TE (FLEX included); `bbN` = N players from the QB's opponent "
        "(capped at 2).\n"
    )
    for r in results:
        d = r.summary["stack_detail"].head(12)
        L.append(
            f"**{r.cf.contest_id}:** "
            + ", ".join(f"{a} {p:.1f}%" for a, p in zip(d["lbl"], d["pct"], strict=True))
        )
        L.append("")

    L.append("### Scores\n")
    L.append("| | " + " | ".join(cols) + " |")
    L.append("|---|" + "---|" * len(cols))
    for k in results[0].summary["scores"]:
        L.append(f"| {k} | " + " | ".join(f"{r.summary['scores'][k]:.2f}" for r in results) + " |")
    L.append("")
    info = load_info()
    if all(r.cf.contest_id in info and info[r.cf.contest_id].get("payouts") is not None for r in results):
        if L and L[-1] == "":
            L.pop()  # continue the scores table
        L.append(
            "| entry fee / prize pool | "
            + " | ".join(
                f"${info[r.cf.contest_id]['entry_fee']:,.0f} / ${info[r.cf.contest_id]['prize_pool']:,.0f}"
                for r in results
            )
            + " |"
        )
        L.append(
            "| places paid (% of entries) | "
            + " | ".join(
                f"{info[r.cf.contest_id]['places_paid']:,} ({100 * info[r.cf.contest_id]['places_paid'] / r.cf.entries.height:.1f}%)"
                for r in results
            )
            + " |"
        )
        L.append(
            "| **cash line** (lowest cashing score) | "
            + " | ".join(
                f"**{r.cf.entries.filter(pl.col('rank') <= info[r.cf.contest_id]['places_paid'])['points'].min():.2f}**"
                for r in results
            )
            + " |"
        )
        L.append(
            "| min cash / top prize | "
            + " | ".join(
                f"${info[r.cf.contest_id]['min_cash']:,.0f} / ${info[r.cf.contest_id]['top_prize']:,.0f}"
                for r in results
            )
            + " |"
        )
        L.append(
            "| rake on entries actually collected | "
            + " | ".join(
                f"{100 * (1 - info[r.cf.contest_id]['prize_pool'] / (r.cf.entries.height * info[r.cf.contest_id]['entry_fee'])):.1f}%"
                for r in results
            )
            + " |"
        )
        L.append("")
        L.append(
            "Payouts come from the user-saved DK contest JSON (`data/user/contests/<id>_contest.json`). The "
            "top-20% row above is only a generic reference point.\n"
        )
    else:
        L.append(
            "The cash line is **not known**: DK's payout table isn't in the standings CSV. Save the contest JSON "
            "(docs/WEEKLY_CHECKLIST.md). The top-20% row is a placeholder.\n"
        )

    L.append("### Salary used\n")
    if results[0].summary["salary"] is None:
        L.append(
            f"Not computed: there is no Week {week} DK salary file (`data/user/salaries/{season}_w{week}_main.csv` "
            "or `_main_draftables.json`). DK blocks automated access, so this needs a user export.\n"
        )
    else:
        for r in results:
            s = r.summary["salary"]
            L.append(
                f"**{r.cf.contest_id}:** mean {s['mean_used']:,.0f}, median {s['median_used']:,.0f}, "
                f"p10 {s['p10_used']:,.0f}, p90 {s['p90_used']:,.0f}"
            )
            L.append("")
            L.append("| bucket | field | top 1% |")
            L.append("|---|---|---|")
            for b in s["buckets"]:
                L.append(f"| {b} | {_pct(s['buckets'][b])} | {_pct(s['buckets_top1'][b])} |")
            L.append("")
        L.append(f"Salary source: `{salary_source}`\n")

    L.append("### Entrants + duplication\n")
    for r in results:
        e, d = r.summary["entrants"], r.summary["dupes"]
        L.append(
            f"- **{r.cf.contest_id}:** {e['users']:,} users, {e['single']:,} with 1 entry, {e['multi']} "
            f"with >1. Unique lineups {d['unique_lineups']:,}. {d['entries_duplicated']} entries "
            f"({d['pct_entries_duplicated']:.2f}%) are in {d['dupe_groups']} duplicate groups; the largest "
            f"group is {d['largest_group']}."
        )
    L.append("")
    return "\n".join(L)
