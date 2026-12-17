"""Resolve DK display names to slate players (gsis_id; DST = team abbreviation)."""

from __future__ import annotations

from dataclasses import dataclass, field

import polars as pl
from rapidfuzz import fuzz, process

from dfs.core.names import name_key
from dfs.core.paths import OVERRIDES
from dfs.core.teams import dst_name_to_team

FUZZY_MIN = 92
# DK slot -> nflverse positions that may fill it
SLOT_POS = {
    "QB": {"QB"},
    "RB": {"RB", "FB"},
    "WR": {"WR"},
    "TE": {"TE", "LS"},
    "DST": {"DST"},
    "FLEX": {"RB", "FB", "WR", "TE", "LS"},
}
# nflverse position -> DK position family used for construction stats
DK_FAMILY = {"QB": "QB", "RB": "RB", "FB": "RB", "WR": "WR", "TE": "TE", "LS": "TE", "DST": "DST"}


@dataclass
class Resolution:
    mapping: dict[str, str]  # raw name -> player_id
    method: dict[str, str]  # raw name -> exact|key|dst|fuzzy:<score>|override
    unresolved: list[str] = field(default_factory=list)
    ambiguous: list[str] = field(default_factory=list)


def load_overrides() -> dict[str, str]:
    p = OVERRIDES / "player_map.csv"
    if not p.exists():
        return {}
    df = pl.read_csv(p, infer_schema_length=0)
    return {r["source_name"]: r["gsis_id"] for r in df.iter_rows(named=True) if r.get("gsis_id")}


def resolve_names(names_with_slots: dict[str, set[str]], players: pl.DataFrame) -> Resolution:
    """names_with_slots: raw DK name -> set of DK slots it appeared in (QB/RB/WR/TE/FLEX/DST)."""
    overrides = load_overrides()
    by_name: dict[str, list[dict]] = {}
    by_key: dict[str, list[dict]] = {}
    for r in players.iter_rows(named=True):
        by_name.setdefault(r["name"], []).append(r)
        by_key.setdefault(r["key"], []).append(r)
        dk_name = r.get("dk_name")
        if (
            dk_name and dk_name != r["name"] and r.get("pos") != "DST"
        ):  # DK's own spelling, from the salary file
            by_name.setdefault(dk_name, []).append(r)
            by_key.setdefault(name_key(dk_name), []).append(r)
    keys = list(by_key)
    res = Resolution({}, {})

    for raw, slots in names_with_slots.items():
        allowed = set().union(*(SLOT_POS[s] for s in slots)) if slots else set()
        if slots and set(slots) - {"FLEX"}:
            allowed = set().union(*(SLOT_POS[s] for s in set(slots) - {"FLEX"}))

        def pick(cands: list[dict], raw: str = raw, allowed: set[str] = allowed) -> dict | None:
            # DK's listed position wins over nflverse's (DK lists some WRs/long snappers as TE)
            c = [
                x
                for x in cands
                if not allowed or (x.get("dk_pos") or x["pos"]) in allowed or x["pos"] in allowed
            ]
            c = list({x["player_id"]: x for x in c}.values())
            if len(c) > 1:
                active = [x for x in c if x.get("status") == "ACT"]
                c = active if len(active) == 1 else c
            if len(c) > 1:
                res.ambiguous.append(raw)
            return c[0] if len(c) == 1 else None

        if raw in overrides:
            res.mapping[raw], res.method[raw] = overrides[raw], "override"
            continue
        if "DST" in slots:
            t = dst_name_to_team(raw)
            if t:
                res.mapping[raw], res.method[raw] = t, "dst"
            else:
                res.unresolved.append(raw)
            continue
        hit = pick(by_name.get(raw.strip(), []))
        if hit:
            res.mapping[raw], res.method[raw] = hit["player_id"], "exact"
            continue
        k = name_key(raw)
        hit = pick(by_key.get(k, []))
        if hit:
            res.mapping[raw], res.method[raw] = hit["player_id"], "key"
            continue
        best = process.extractOne(k, keys, scorer=fuzz.WRatio)
        if best and best[1] >= FUZZY_MIN:
            hit = pick(by_key[best[0]])
            if hit:
                res.mapping[raw], res.method[raw] = hit["player_id"], f"fuzzy:{best[1]:.0f}:{hit['name']}"
                continue
        res.unresolved.append(raw)
    return res
