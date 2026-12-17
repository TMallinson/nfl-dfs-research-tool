"""Parse a user-saved DK contest JSON (api.draftkings.com/contests/v1/contests/<id>?format=json).

Saved by the user in their own logged-in browser as data/user/contests/<contest_id>_contest.json
(we never fetch DK ourselves: docs/DECISIONS.md #4). Verified against real files 198394732/198394736.
"""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl

PAYOUT_SCHEMA = {"min_rank": pl.Int64, "max_rank": pl.Int64, "payout": pl.Float64, "cash_only": pl.Boolean}


def read_contest_json(path: Path) -> dict:
    d = json.loads(Path(path).read_text(encoding="utf-8-sig"))["contestDetail"]
    rows = []
    for tier in d.get("payoutSummary", []):
        descs = tier.get("payoutDescriptions", [])
        rows.append(
            {
                "min_rank": int(tier["minPosition"]),
                "max_rank": int(tier["maxPosition"]),
                # value of each prize in the tier (cash; tickets carry their face value in `value`)
                "payout": float(sum(float(x.get("value") or 0) for x in descs)),
                "cash_only": set(tier.get("tierPayoutDescriptions", {})) <= {"Cash"},
            }
        )
    payouts = pl.DataFrame(rows, schema=PAYOUT_SCHEMA).sort("min_rank")
    if payouts.height:
        # tiers must be contiguous from rank 1 and non-increasing
        assert payouts["min_rank"][0] == 1, "payout table does not start at rank 1"
        assert (payouts["min_rank"][1:] == payouts["max_rank"][:-1] + 1).all(), "payout tiers not contiguous"
        assert (payouts["payout"].diff().drop_nulls() <= 0).all(), "payouts increase with rank"
    places = int(payouts["max_rank"].max()) if payouts.height else 0
    total = float(((payouts["max_rank"] - payouts["min_rank"] + 1) * payouts["payout"]).sum())
    if d.get("totalPayouts") is not None:
        assert abs(total - float(d["totalPayouts"])) < 0.5, (
            f"payout table sums to {total}, DK says {d['totalPayouts']}"
        )
    return {
        "contest_id": int(d["contestKey"]),
        "contest_name": d.get("name"),
        "contest_size": d.get("maximumEntries"),
        "entries_reported": d.get("entries"),
        "max_entries_per_user": d.get("maximumEntriesPerUser"),
        "entry_fee": float(d["entryFee"]) if d.get("entryFee") is not None else None,
        "prize_pool": float(d["totalPayouts"]) if d.get("totalPayouts") is not None else total,
        "top_prize": float(payouts["payout"][0]) if payouts.height else None,
        "places_paid": places,
        "min_cash": float(payouts["payout"][-1]) if payouts.height else None,
        "draft_group_id": d.get("draftGroupId"),
        "contest_start_utc": d.get("contestStartTime"),
        "is_guaranteed": d.get("isGuaranteed"),
        "state": d.get("contestState"),
        "payouts": payouts,
    }


def payout_for_ranks(payouts: pl.DataFrame, ranks: pl.Series) -> pl.Series:
    """Prize per entry for given (tie-aware, 'min') ranks, splitting tied prizes evenly.

    An entry tied with k-1 others at rank r receives mean(prize[r .. r+k-1]).
    """
    n = int(ranks.max()) if len(ranks) else 0
    prize = [0.0] * (n + 2)
    for t in payouts.iter_rows(named=True):
        for rk in range(t["min_rank"], min(t["max_rank"], n) + 1):
            prize[rk] = t["payout"]
    cnt = ranks.value_counts()
    k_of = dict(zip(cnt[ranks.name], cnt["count"], strict=True))
    share = {r: sum(prize[r : r + k]) / k for r, k in k_of.items()}
    return ranks.replace_strict(share, return_dtype=pl.Float64)
