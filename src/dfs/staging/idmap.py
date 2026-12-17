"""Crosswalk DK / RotoGuru / contest player names to nflverse gsis_id, one (season, week) at a time.

Cascade (first hit wins; `method` records which step matched):
  override        data/overrides/player_map.csv (source_name [+ source]) -> gsis_id
  dst             DST rows: player id = canonical team abbreviation
  team_key_pos    same team + same position family + name key (full name / football name / stats name)
  week_key_pos    name key + position family, unique across ALL teams that week (trades, stale team labels)
  team_key        same team + name key, any position (DK position differs from nflverse, e.g. Taysom Hill)
  team_last_pos   same team + position family + last name + compatible first name, unique
                  (prefix: Mitch/Mitchell, Josh/Joshua; or a NICKNAMES pair: Mike/Michael, Jody/Joseph)
  fuzzy:<score>   rapidfuzz WRatio >= FUZZY_MIN within team (+ position family when possible)
Candidates for a week = that week's nflverse weekly roster (all statuses) UNION players with a stat row.
Every mapping is validated downstream (docs/BACKTESTS.md): DK points agreement, duplicate targets.
"""

from __future__ import annotations

import polars as pl
from rapidfuzz import fuzz, process

from dfs.core.names import name_key
from dfs.core.paths import OVERRIDES
from dfs.ingest import nflverse

FUZZY_MIN = 90
FAMILY = {"QB": "QB", "RB": "RB", "FB": "RB", "HB": "RB", "WR": "WR", "TE": "TE", "LS": "TE", "DST": "DST"}
OFFENSE = ("QB", "RB", "FB", "HB", "WR", "TE", "LS")
MAP_COLS = ["gsis_id", "method", "score"]


NICKNAMES = [
    {"mike", "michael"},
    {"jody", "joseph", "joe"},
    {"nick", "nicholas"},
    {"bill", "william"},
    {"bob", "robert", "bobby"},
    {"tony", "anthony"},
    {"jim", "james", "jimmy"},
    {"jake", "jacob"},
    {"zach", "zachary", "zack"},
    {"ben", "benjamin"},
    {"cam", "cameron"},
    {"gabe", "gabriel"},
]


def first_names_compatible(a: str, b: str) -> bool:
    """Same person's first name? a/b are name_key first tokens."""
    if not a or not b:
        return False
    if a.startswith(b) or b.startswith(a):
        return True
    return any(a in g and b in g for g in NICKNAMES)


def _nk(col: str) -> pl.Expr:
    return pl.col(col).map_elements(name_key, return_dtype=pl.Utf8)


def week_candidates(season: int, week: int, rosters: pl.DataFrame, stats: pl.DataFrame) -> pl.DataFrame:
    """One row per (gsis_id, team, key) for the week; several keys per player (full, football, stats name)."""
    r = rosters.filter(
        (pl.col("week") == week) & pl.col("position").is_in(OFFENSE) & pl.col("gsis_id").is_not_null()
    )
    base = r.select("gsis_id", "team", "position", "full_name", "football_name", "last_name")
    st = stats.filter((pl.col("week") == week) & pl.col("position").is_in(OFFENSE)).select(
        pl.col("player_id").alias("gsis_id"),
        "team",
        "position",
        pl.col("player_display_name").alias("full_name"),
        pl.lit(None, pl.Utf8).alias("football_name"),
        pl.col("player_display_name").str.split(" ").list.last().alias("last_name"),
    )
    c = pl.concat([base, st], how="vertical_relaxed").unique(subset=["gsis_id", "team", "full_name"])
    c = c.with_columns(
        pl.col("position").replace_strict(FAMILY, default=None).alias("fam"),
        _nk("last_name").alias("last_key"),
    )
    keys = pl.concat(
        [
            c.select("gsis_id", "team", "fam", "last_key", _nk("full_name").alias("key")),
            c.filter(pl.col("football_name").is_not_null()).select(
                "gsis_id",
                "team",
                "fam",
                "last_key",
                pl.concat_str([pl.col("football_name"), pl.col("last_name")], separator=" ")
                .map_elements(name_key, return_dtype=pl.Utf8)
                .alias("key"),
            ),
        ]
    )
    return keys.unique()


def load_overrides() -> dict[tuple[str, str | None], str]:
    p = OVERRIDES / "player_map.csv"
    if not p.exists():
        return {}
    df = pl.read_csv(p, infer_schema_length=0)
    out = {}
    for r in df.iter_rows(named=True):
        if r.get("gsis_id"):
            out[(r["source_name"], (r.get("source") or None))] = r["gsis_id"]
    return out


def _unique_hit(cands: pl.DataFrame) -> str | None:
    ids = cands["gsis_id"].unique()
    return ids[0] if len(ids) == 1 else None


def map_week(
    rows: pl.DataFrame, cands: pl.DataFrame, source: str, overrides: dict | None = None
) -> pl.DataFrame:
    """rows: name, dk_pos, team (one week). Returns rows + gsis_id, method, score."""
    overrides = load_overrides() if overrides is None else overrides
    by_team: dict[str, pl.DataFrame] = {t: g for (t,), g in cands.group_by("team")}
    out = []
    for r in rows.iter_rows(named=True):
        name, pos, team = r["name"], r["dk_pos"], r["team"]
        fam = FAMILY.get(pos, pos)
        hit, method, score = None, None, None
        ov = overrides.get((name, source)) or overrides.get((name, None))
        if ov:
            hit, method = ov, "override"
        elif fam == "DST":
            hit, method = team, "dst"
        else:
            k = name_key(name)
            tc = by_team.get(team, cands.clear())
            steps = (
                ("team_key_pos", tc.filter((pl.col("key") == k) & (pl.col("fam") == fam))),
                ("week_key_pos", cands.filter((pl.col("key") == k) & (pl.col("fam") == fam))),
                ("team_key", tc.filter(pl.col("key") == k)),
                (
                    "team_last_pos",
                    tc.filter(
                        (pl.col("last_key") == k.split(" ")[-1])
                        & (pl.col("fam") == fam)
                        & pl.col("key").map_elements(
                            lambda c, f=k.split(" ")[0]: first_names_compatible(c.split(" ")[0], f),
                            return_dtype=pl.Boolean,
                        )
                    ),
                ),
            )
            for m, c in steps:
                if c.height and (h := _unique_hit(c)):
                    hit, method = h, m
                    break
            if hit is None and tc.height:
                # fuzzy only among same-first-initial names: a DK-listed player missing from the weekly roster
                # must not fall through to a different player (e.g. Anthony -> Diontae Johnson)
                tc = tc.filter(pl.col("key").str.slice(0, 1) == k[:1])
                pool = tc.filter(pl.col("fam") == fam)
                pool = pool if pool.height else tc
                choices = pool["key"].to_list()
                best = process.extractOne(k, choices, scorer=fuzz.WRatio)
                if best and best[1] >= FUZZY_MIN:
                    h = _unique_hit(pool.filter(pl.col("key") == best[0]))
                    if h:
                        hit, method, score = h, f"fuzzy:{best[1]:.0f}", float(best[1])
        out.append({"gsis_id": hit, "method": method, "score": score})
    return pl.concat(
        [rows, pl.DataFrame(out, schema={"gsis_id": pl.Utf8, "method": pl.Utf8, "score": pl.Float64})],
        how="horizontal",
    )


METHOD_RANK = {
    "override": 0,
    "dst": 0,
    "team_key_pos": 1,
    "team_key": 2,
    "week_key_pos": 3,
    "team_last_pos": 4,
}


def drop_conflicts(m: pl.DataFrame) -> pl.DataFrame:
    """One salary row per player per (season, week, source): if several rows map to the same gsis_id, keep the
    best-ranked method (ties: first row) and un-map the rest (method='conflict')."""
    m = m.with_row_index("_i").with_columns(
        pl.col("method").str.replace(r":.*", "").replace_strict(METHOD_RANK, default=9).alias("_r")
    )
    keys = ["season", "week", "source", "gsis_id"]
    best = (
        m.filter(pl.col("gsis_id").is_not_null() & (pl.col("dk_pos") != "DST"))
        .sort("_r", "_i")
        .group_by(keys, maintain_order=True)
        .agg(pl.col("_i").first().alias("_keep"), pl.len().alias("_n"))
        .filter(pl.col("_n") > 1)
    )
    losers = m.join(best, on=keys, how="inner").filter(pl.col("_i") != pl.col("_keep"))["_i"]
    return m.with_columns(
        pl.when(pl.col("_i").is_in(losers.implode())).then(None).otherwise("gsis_id").alias("gsis_id"),
        pl.when(pl.col("_i").is_in(losers.implode()))
        .then(pl.lit("conflict"))
        .otherwise("method")
        .alias("method"),
    ).drop("_i", "_r")


def map_salary_history(hist: pl.DataFrame) -> pl.DataFrame:
    """Map every dk_salary_hist row (all seasons/weeks/sources) to gsis_id."""
    overrides = load_overrides()
    parts = []
    for (season,), hs in hist.group_by("season", maintain_order=True):
        ros = nflverse.load("rosters_weekly", int(season))
        st = nflverse.load("player_stats", int(season))
        for (week,), hw in hs.group_by("week", maintain_order=True):
            cands = week_candidates(int(season), int(week), ros, st)
            for (src,), g in hw.group_by("source", maintain_order=True):
                parts.append(map_week(g, cands, src, overrides))
    return drop_conflicts(pl.concat(parts))
