"""DraftKings contest-standings CSV parser + validation.

File layout (verified 2026-12-13 on contests 198394732 / 198394736):
  * UTF-8 with BOM. Header: Rank,EntryId,EntryName,TimeRemaining,Points,Lineup,,Player,Roster Position,%Drafted,FPTS
  * Entry block (cols 0-5), one row per entry. Lineup = one string "DST Vikings  FLEX Cade Otton QB ...".
  * Player block (cols 7-10), filled only in the first ~330 rows. One row per (player, ROSTER SLOT):
    'Roster Position' is the slot the player was drafted into (QB/RB/WR/TE/FLEX/DST), NOT his position, so a
    player can have two rows (e.g. RB 43.25% and FLEX 4.95%). %Drafted sums to ~900 across the block.
"""

from __future__ import annotations

import csv
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

SLOT_COUNTS = {"QB": 1, "RB": 2, "WR": 3, "TE": 1, "FLEX": 1, "DST": 1}
_TOKEN_RE = re.compile(r"(?:^|\s+)(QB|RB|WR|TE|FLEX|DST)\s+")
_ENTRY_RE = re.compile(r"^(?P<user>.*?)(?:\s+\((?P<k>\d+)/(?P<n>\d+)\))?$")


class LineupParseError(ValueError):
    pass


def parse_lineup(s: str) -> list[tuple[str, str]]:
    """Split a DK lineup string into (slot, name) pairs. Slot order in the string is not assumed."""
    s = s.strip()
    if not s:
        return []
    parts = _TOKEN_RE.split(s)
    if parts[0].strip():
        raise LineupParseError(f"text before first position token: {s!r}")
    out = [(parts[i], parts[i + 1].strip()) for i in range(1, len(parts) - 1, 2)]
    counts = Counter(slot for slot, _ in out)
    if counts != Counter(SLOT_COUNTS) or any(not n for _, n in out):
        raise LineupParseError(f"bad slot counts {dict(counts)} in {s!r}")
    return out


def parse_entry_name(name: str) -> tuple[str, int | None, int | None]:
    m = _ENTRY_RE.match(name.strip())
    assert m
    k, n = m["k"], m["n"]
    return m["user"], (int(k) if k else None), (int(n) if n else None)


@dataclass
class ContestFile:
    contest_id: int
    path: Path
    entries: (
        pl.DataFrame
    )  # rank, entry_id, entry_name, user, entry_k, entry_n, time_remaining, points(2dp), points_raw, lineup
    slots: pl.DataFrame  # entry_id, slot (QB/RB/WR/TE/FLEX/DST), slot_idx, name
    player_block: pl.DataFrame  # name, roster_pos, pct_drafted, fpts
    blank_lineups: int = 0
    parse_errors: list[str] = field(default_factory=list)


def read_standings(path: Path) -> ContestFile:
    path = Path(path)
    m = re.search(r"(\d{6,})", path.stem)
    contest_id = int(m.group(1)) if m else -1
    entries, slots, block, errors = [], [], [], []
    blank = 0
    with open(path, encoding="utf-8-sig", newline="") as f:
        rdr = csv.reader(f)
        header = next(rdr)
        assert header[:6] == ["Rank", "EntryId", "EntryName", "TimeRemaining", "Points", "Lineup"], header
        assert header[7:11] == ["Player", "Roster Position", "%Drafted", "FPTS"], header
        for row in rdr:
            row = row + [""] * (11 - len(row))
            if row[7].strip():
                block.append(
                    {
                        "name": row[7].strip(),
                        "roster_pos": row[8].strip(),
                        "pct_drafted": float(row[9].rstrip("%")),
                        "fpts": float(row[10] or "nan"),
                    }
                )
            if not row[1].strip():
                continue
            user, k, n = parse_entry_name(row[2])
            eid = int(row[1])
            entries.append(
                {
                    "rank": int(row[0]),
                    "entry_id": eid,
                    "entry_name": row[2],
                    "user": user,
                    "entry_k": k,
                    "entry_n": n,
                    "time_remaining": row[3],
                    # DK floats carry noise (196.87999); ranks are on 2-dp points.
                    "points": round(float(row[4]), 2),
                    "points_raw": float(row[4]),
                    "lineup": row[5],
                }
            )
            if not row[5].strip():
                blank += 1
                continue
            try:
                pairs = parse_lineup(row[5])
            except LineupParseError as e:
                errors.append(str(e))
                continue
            seen: Counter[str] = Counter()
            for slot, nm in pairs:
                seen[slot] += 1
                slots.append({"entry_id": eid, "slot": slot, "slot_idx": seen[slot], "name": nm})
    return ContestFile(
        contest_id,
        path,
        pl.DataFrame(entries, schema_overrides={"entry_k": pl.Int64, "entry_n": pl.Int64}),
        pl.DataFrame(slots),
        pl.DataFrame(block),
        blank,
        errors,
    )


# --------------------------------------------------------------------------------------------- validation


@dataclass
class Validation:
    contest_id: int
    entries: int
    lineups_parsed: int
    blank_lineups: int
    parse_errors: int
    unresolved: list[str]
    ambiguous: list[str]
    fuzzy_matches: list[str]
    own_max_abs_diff_pp: float
    own_rows_compared: int
    own_missing_in_block: list[str]
    own_missing_in_lineups: list[str]
    own_missing_max_pct: float
    pct_drafted_sum: float
    tie_groups: int
    entries_in_ties: int
    tie_rank_errors: int
    dupe_groups: int
    entries_in_dupe_groups: int
    largest_dupe_group: int
    unique_lineups: int
    users: int
    users_multi_entry: int
    max_entries_per_user: int
    salary_checked: bool
    lineups_over_cap: int | None
    illegal_rosters: int

    def lines(self) -> list[str]:
        ok = lambda b: "OK " if b else "!! "  # noqa: E731
        sal = (
            "not checked (no salary file)"
            if not self.salary_checked
            else f"{self.lineups_over_cap} lineups over $50,000"
        )
        return [
            f"contest {self.contest_id}",
            f"{ok(self.parse_errors == 0)}entries {self.entries:,} | lineups parsed {self.lineups_parsed:,} | "
            f"blank {self.blank_lineups} | parse errors {self.parse_errors}",
            f"{ok(not self.unresolved)}unresolved names: {len(self.unresolved)} {self.unresolved[:10]}",
            f"{ok(not self.ambiguous)}ambiguous names: {len(self.ambiguous)} {self.ambiguous[:10]}",
            f"   fuzzy matches (review): {len(self.fuzzy_matches)} {self.fuzzy_matches[:10]}",
            f"{ok(self.own_max_abs_diff_pp < 0.01)}ownership recompute vs %Drafted: max |diff| "
            f"{self.own_max_abs_diff_pp:.4f} pp over {self.own_rows_compared} (player,slot) rows; "
            f"in block not lineups {len(self.own_missing_in_block)}, in lineups not block "
            f"{len(self.own_missing_in_lineups)}",
            f"   %Drafted sum {self.pct_drafted_sum:.2f} (expect ~900)",
            f"{ok(self.tie_rank_errors == 0)}ties: {self.tie_groups} groups, {self.entries_in_ties} entries, "
            f"rank errors {self.tie_rank_errors}",
            f"   duplicates: {self.dupe_groups} groups, {self.entries_in_dupe_groups} entries in dupe groups, "
            f"largest {self.largest_dupe_group}, unique lineups {self.unique_lineups:,}",
            f"   entrants: {self.users:,} users, {self.users_multi_entry} with >1 entry, max "
            f"{self.max_entries_per_user}",
            f"{ok(self.illegal_rosters == 0)}illegal rosters (positions): {self.illegal_rosters} | salary cap: {sal}",
        ]


def recompute_ownership(cf: ContestFile) -> pl.DataFrame:
    """Per (name, slot) share of entries, joined to DK's %Drafted.

    Denominator = ALL entries, blank lineups included: that is DK's own definition (verified 2026 W14, where
    contests with 1-46 blank lineups match to 0.005pp only with this denominator; DECISIONS #38)."""
    n = cf.entries.height
    mine = (
        cf.slots.group_by("name", "slot")
        .agg(pl.len().alias("cnt"))
        .with_columns((pl.col("cnt") / n * 100).alias("pct_recomputed"))
    )
    blk = cf.player_block.rename({"roster_pos": "slot"})
    return mine.join(blk, on=["name", "slot"], how="full", coalesce=True).with_columns(
        (pl.col("pct_recomputed").fill_null(0) - pl.col("pct_drafted").fill_null(0)).abs().alias("abs_diff")
    )


def compare_ownership(cf: ContestFile) -> tuple[pl.DataFrame, str]:
    """Recomputed ownership vs DK's %Drafted in whichever block format the file uses.

    DK exports two formats: one block row per (player, roster slot) ("slot"; most 2026 files) or one row per
    player holding his total over slots ("player"; the 2020 tidyDK files and the 26-entry 2026 Thunderdome).
    Both are computed and the format that matches is returned (DECISIONS #52)."""
    slot = recompute_ownership(cf)
    n = cf.entries.height
    player = (
        cf.slots.group_by("name")
        .agg(pl.len().alias("cnt"))
        .with_columns((pl.col("cnt") / n * 100).alias("pct_recomputed"))
        .join(
            cf.player_block.group_by("name").agg(pl.col("pct_drafted").sum(), pl.col("fpts").max()),
            on="name",
            how="full",
            coalesce=True,
        )
        .with_columns(
            (pl.col("pct_recomputed").fill_null(0) - pl.col("pct_drafted").fill_null(0))
            .abs()
            .alias("abs_diff")
        )
    )

    def err(d: pl.DataFrame) -> float:
        m = d.filter(pl.col("pct_drafted").is_not_null() & pl.col("pct_recomputed").is_not_null())
        return float(m["abs_diff"].quantile(0.99) or 0.0) if m.height else float("inf")

    return (player, "player") if err(player) < err(slot) else (slot, "slot")


def lineup_keys(slots: pl.DataFrame, id_col: str = "player_id") -> pl.DataFrame:
    """entry_id -> canonical lineup key (sorted player ids; slot assignment ignored, as DK dupes are by players)."""
    return slots.group_by("entry_id").agg(pl.col(id_col).sort().str.join("|").alias("lineup_key"))


def validate(
    cf: ContestFile, resolved_slots: pl.DataFrame, resolution, players: pl.DataFrame, salary_available: bool
) -> Validation:
    own, _fmt = compare_ownership(cf)
    both = own.filter(pl.col("pct_drafted").is_not_null() & pl.col("pct_recomputed").is_not_null())
    miss_block = own.filter(pl.col("pct_recomputed").is_null())["name"].to_list()
    miss_lu = own.filter(pl.col("pct_drafted").is_null())["name"].to_list()

    # ties: every entry's rank must equal 1 + #entries with strictly more points
    e = cf.entries.sort("points", descending=True)
    pts = e["points"].to_list()
    first_idx: dict[float, int] = {}
    for i, p in enumerate(pts):
        first_idx.setdefault(p, i)
    tie_rank_errors = sum(1 for r, p in zip(e["rank"].to_list(), pts, strict=True) if r != first_idx[p] + 1)
    grp = e.group_by("points").agg(pl.len().alias("c")).filter(pl.col("c") > 1)

    keys = lineup_keys(resolved_slots)
    dupes = keys.group_by("lineup_key").agg(pl.len().alias("c"))
    dg = dupes.filter(pl.col("c") > 1)

    users = cf.entries.group_by("user").agg(pl.len().alias("c"))

    # roster legality by resolved position (FLEX must be RB/WR/TE; fixed slots must match)
    pos = dict(zip(players["player_id"], players["pos"], strict=True))
    from dfs.staging.resolve import SLOT_POS

    illegal = set()
    for r in resolved_slots.iter_rows(named=True):
        p = pos.get(r["player_id"])
        if p is not None and p not in SLOT_POS[r["slot"]]:
            illegal.add(r["entry_id"])
    dup_players = (
        resolved_slots.group_by("entry_id")
        .agg(pl.col("player_id").n_unique().alias("u"))
        .filter(pl.col("u") != 9)
    )
    illegal |= set(dup_players["entry_id"].to_list())

    over_cap = None
    if salary_available and "salary" in resolved_slots.columns:
        tot = resolved_slots.group_by("entry_id").agg(pl.col("salary").sum().alias("s"))
        over_cap = tot.filter(pl.col("s") > 50_000).height

    return Validation(
        contest_id=cf.contest_id,
        entries=cf.entries.height,
        lineups_parsed=cf.slots["entry_id"].n_unique(),
        blank_lineups=cf.blank_lineups,
        parse_errors=len(cf.parse_errors),
        unresolved=resolution.unresolved,
        ambiguous=sorted(set(resolution.ambiguous) - set(resolution.mapping)),
        fuzzy_matches=[f"{k} -> {v}" for k, v in resolution.method.items() if v.startswith("fuzzy")],
        own_max_abs_diff_pp=float(both["abs_diff"].max() or 0.0),
        own_rows_compared=both.height,
        own_missing_in_block=miss_block,
        own_missing_in_lineups=miss_lu,
        own_missing_max_pct=float(own.filter(pl.col("pct_drafted").is_null())["pct_recomputed"].max() or 0.0),
        pct_drafted_sum=float(cf.player_block["pct_drafted"].sum()),
        tie_groups=grp.height,
        entries_in_ties=int(grp["c"].sum() or 0),
        tie_rank_errors=tie_rank_errors,
        dupe_groups=dg.height,
        entries_in_dupe_groups=int(dg["c"].sum() or 0),
        largest_dupe_group=int(dupes["c"].max() or 0),
        unique_lineups=dupes.height,
        users=users.height,
        users_multi_entry=users.filter(pl.col("c") > 1).height,
        max_entries_per_user=int(users["c"].max() or 0),
        salary_checked=over_cap is not None,
        lineups_over_cap=over_cap,
        illegal_rosters=len(illegal),
    )


def slot_names(cf: ContestFile) -> dict[str, set[str]]:
    d: dict[str, set[str]] = defaultdict(set)
    for nm, slot in zip(cf.slots["name"], cf.slots["slot"], strict=True):
        d[nm].add(slot)
    for nm, slot in zip(cf.player_block["name"], cf.player_block["roster_pos"], strict=True):
        d[nm].add(slot)
    return d


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (math.nan, math.nan)
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (c - h, c + h)
