"""Contest metadata the standings CSV lacks (name, size, buy-in, payouts), from user-supplied files.

Sources, in priority order:
1. data/user/contests/<contest_id>_contest.json: the DK contest JSON saved by the user (buy-in, payouts, ...)
2. data/user/contests/contest_info.csv: hand-entered fallback (one row per contest)
"""

from __future__ import annotations

import polars as pl

from dfs.core.paths import USER
from dfs.ingest.dk_contest_json import read_contest_json

INFO_PATH = USER / "contests" / "contest_info.csv"

# Provisional stakes tiers (docs/DECISIONS.md 2026-12-13 #19). "HS" ownership samples = tier "high".
STAKES_TIERS = ((100.0, "high"), (20.0, "mid"), (0.0, "low"))


def stakes_tier(entry_fee: float | None) -> str | None:
    if entry_fee is None:
        return None
    return next(t for lo, t in STAKES_TIERS if entry_fee >= lo)


def field_type(max_entries_per_user: int | None) -> str | None:
    if max_entries_per_user is None:
        return None
    return {1: "SE", 3: "3-max", 5: "5-max"}.get(
        max_entries_per_user, "MME" if max_entries_per_user >= 20 else f"{max_entries_per_user}-max"
    )


def _load_csv() -> dict[int, dict]:
    if not INFO_PATH.exists():
        return {}
    df = pl.read_csv(INFO_PATH, infer_schema_length=0)
    out = {}
    for r in df.iter_rows(named=True):

        def num(k: str, cast=float, r: dict = r):
            v = (r.get(k) or "").strip()
            return cast(v) if v else None

        out[int(r["contest_id"])] = {
            "contest_name": r.get("contest_name"),
            "contest_size": num("contest_size", int),
            "max_entries_per_user": num("max_entries_per_user", int),
            "entry_fee": num("entry_fee"),
            "prize_pool": num("prize_pool"),
            "top_prize": num("top_prize"),
        }
    return out


def load_info() -> dict[int, dict]:
    """Contest metadata; JSON values override the CSV where both exist. JSON entries also carry `payouts`."""
    out = _load_csv()
    for p in sorted((USER / "contests").glob("*_contest.json")):
        j = read_contest_json(p)
        base = out.get(j["contest_id"], {})
        out[j["contest_id"]] = base | {k: v for k, v in j.items() if v is not None} | {"info_source": str(p)}
    return out
