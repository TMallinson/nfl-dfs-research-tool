from pathlib import Path

import polars as pl
import pytest

from dfs.contest.standings import (
    LineupParseError,
    compare_ownership,
    lineup_keys,
    parse_entry_name,
    parse_lineup,
    read_standings,
    recompute_ownership,
    wilson,
)
from dfs.core.names import name_key
from dfs.core.teams import dst_name_to_team, norm_team

ROOT = Path(__file__).resolve().parents[1]
CONTESTS = sorted((ROOT / "data/user/contests").glob("contest-standings-*.csv"))

HEADER = "Rank,EntryId,EntryName,TimeRemaining,Points,Lineup,,Player,Roster Position,%Drafted,FPTS\n"
L1 = (
    "DST Vikings  FLEX Cade Otton QB Josh Allen RB Bucky Irving RB Saquon Barkley TE Trey McBride "
    "WR Justin Jefferson WR Khalil Shakir WR Pat Bryant"
)


# ------------------------------------------------------------------------------------------ tokenizer
def test_parse_lineup_basic():
    pairs = parse_lineup(L1)
    assert pairs[0] == ("DST", "Vikings")
    assert ("FLEX", "Cade Otton") in pairs and len(pairs) == 9


def test_parse_lineup_order_independent():
    scrambled = (
        "QB Josh Allen WR Khalil Shakir RB Bucky Irving TE Trey McBride DST Vikings WR Pat Bryant "
        "FLEX Cade Otton RB Saquon Barkley WR Justin Jefferson"
    )
    assert sorted(parse_lineup(scrambled)) == sorted(parse_lineup(L1))


@pytest.mark.parametrize(
    "name",
    [
        "Ja'Marr Chase",
        "Jacory Croskey-Merritt",
        "Kyle Pitts Sr.",
        "Harrison Wallace III",
        "C.J. Stroud",
        "Amon-Ra St. Brown",
        "DJ Moore",
        "Travis Etienne Jr.",
    ],
)
def test_parse_lineup_tricky_names(name):
    s = L1.replace("Pat Bryant", name)
    assert ("WR", name) in parse_lineup(s)


def test_parse_lineup_name_containing_position_letters():
    # tokens must be whole uppercase words followed by whitespace
    s = L1.replace("Pat Bryant", "Te'o Qbert Flexman")
    assert ("WR", "Te'o Qbert Flexman") in parse_lineup(s)


def test_parse_lineup_bad_counts():
    with pytest.raises(LineupParseError):
        parse_lineup(L1.replace("RB Saquon Barkley ", ""))
    assert parse_lineup("   ") == []


def test_entry_name():
    assert parse_entry_name("someuser") == ("someuser", None, None)
    assert parse_entry_name("some user (3/150)") == ("some user", 3, 150)


# ------------------------------------------------------------------------------------------ names/teams
def test_name_key():
    assert name_key("Ja'Marr Chase") == "jamarr chase"
    assert name_key("Kenneth Walker III") == "kenneth walker"
    assert name_key("Kyle Pitts Sr.") == "kyle pitts"
    assert name_key("C.J. Stroud") == "cj stroud"
    assert name_key("Jacory Croskey-Merritt") == "jacory croskeymerritt"


def test_teams():
    assert norm_team("LAR") == "LA" and norm_team("jac") == "JAX" and norm_team("WSH") == "WAS"
    assert dst_name_to_team("Vikings ") == "MIN" and dst_name_to_team("49ers") == "SF"
    assert dst_name_to_team("Commanders") == "WAS" and dst_name_to_team("Kansas City Chiefs") == "KC"
    with pytest.raises(ValueError):
        norm_team("XXX")


# ------------------------------------------------------------------------------------------ synthetic file
def _write(tmp_path: Path, rows: list[str], block: list[str]) -> Path:
    lines = [HEADER]
    for i, r in enumerate(rows):
        b = block[i] if i < len(block) else ",,,"
        lines.append(f"{r},,{b}\n")
    p = tmp_path / "contest-standings-123456789.csv"
    p.write_text("﻿" + "".join(lines), encoding="utf-8")
    return p


def test_synthetic_ties_dupes_blank(tmp_path):
    other = L1.replace("Pat Bryant", "DJ Moore")
    rows = [
        f"1,11,alice,0,150.0,{L1}",
        f"1,12,bob (1/2),0,149.99999,{L1}",  # float noise tie + duplicate lineup
        f"3,13,bob (2/2),0,120.5,{other}",
        "4,14,carol,0,0,",  # blank lineup
    ]
    p = _write(tmp_path, rows, ["Josh Allen,QB,75.00%,20"])  # DK counts the blank entry in the denominator
    cf = read_standings(p)
    assert cf.contest_id == 123456789
    assert cf.entries.height == 4 and cf.blank_lineups == 1
    assert cf.entries.filter(pl.col("entry_id") == 12)["points"][0] == 150.0
    assert cf.entries.filter(pl.col("user") == "bob").height == 2
    keys = lineup_keys(cf.slots.rename({"name": "player_id"}))
    dupes = keys.group_by("lineup_key").agg(pl.len().alias("c"))
    assert sorted(dupes["c"].to_list()) == [1, 2]
    own = recompute_ownership(cf)
    qb = own.filter((pl.col("name") == "Josh Allen") & (pl.col("slot") == "QB"))
    assert qb["pct_recomputed"][0] == pytest.approx(75.0)  # 3 of 4 entries (DECISIONS #38)


def test_wilson():
    lo, hi = wilson(50, 100)
    assert 0.40 < lo < 0.41 and 0.59 < hi < 0.60


# ------------------------------------------------------------------------------------------ real files
@pytest.mark.skipif(not CONTESTS, reason="no user contest files")
@pytest.mark.parametrize("path", CONTESTS, ids=lambda p: p.stem)
def test_real_file_ownership_recompute(path):
    cf = read_standings(path)
    assert cf.parse_errors == []
    assert cf.slots.height == 9 * (
        cf.entries.height - cf.blank_lineups
    )  # W14 contests have 1-46 blank lineups
    own, fmt = compare_ownership(cf)  # DK's block is per slot (most files) or per player (DECISIONS #52)
    both = own.filter(pl.col("pct_drafted").is_not_null() & pl.col("pct_recomputed").is_not_null())
    assert both["abs_diff"].max() <= 0.0051  # DK rounds %Drafted to 2 dp
    assert own.filter(pl.col("pct_recomputed").is_null()).height == 0  # every block row seen in lineups
    missing = own.filter(pl.col("pct_drafted").is_null())
    # DK omits a few rarely drafted (player, slot) rows: <=6 rows, <=5 lineups each across 11 real contests
    assert missing.height <= 10
    assert (missing["cnt"].max() or 0) <= max(5, round(0.0015 * cf.entries.height))
    # block total + omitted rows = 900% x submitted/all entries, up to DK's 2-dp rounding of each row
    expect = 900 * (cf.entries.height - cf.blank_lineups) / cf.entries.height
    got = cf.player_block["pct_drafted"].sum() + missing["pct_recomputed"].sum()
    assert abs(got - expect) <= 0.005 * cf.player_block.height


@pytest.mark.skipif(not CONTESTS, reason="no user contest files")
@pytest.mark.parametrize("path", CONTESTS, ids=lambda p: p.stem)
def test_real_file_rank_consistency(path):
    e = read_standings(path).entries
    exp = e["points"].rank("min", descending=True).cast(pl.Int64)
    assert (exp == e["rank"]).all()
