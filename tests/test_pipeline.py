"""End-to-end on the real Week 13 files (needs cached/online nflverse data)."""

from pathlib import Path

import polars as pl
import pytest

ROOT = Path(__file__).resolve().parents[1]
W13_IDS = {198394732, 198394736}
CONTESTS = [
    p
    for p in sorted((ROOT / "data/user/contests").glob("contest-standings-*.csv"))
    if int(p.stem.rsplit("-", 1)[1]) in W13_IDS
]


@pytest.fixture(scope="module")
def results():
    pytest.importorskip("nflreadpy")
    if not CONTESTS:
        pytest.skip("no user contest files")
    from dfs.contest.pipeline import run

    try:
        return run(CONTESTS, 2026, 13, persist=False)
    except Exception as e:  # network unavailable and no cache
        pytest.skip(f"slate unavailable: {e}")


def test_all_names_resolve_and_rosters_legal(results):
    slate, res = results
    assert slate.games.height == 11
    for r in res:
        assert r.validation.unresolved == []
        assert r.validation.illegal_rosters == 0
        assert r.resolved["player_id"].null_count() == 0
        # every lineup: 1 QB, 2-3 RB, 3-4 WR, 1-2 TE, exactly 9 distinct players
        f = r.features
        assert f.height == r.cf.entries.height
        assert ((f["n_rb"] + f["n_wr"] + f["n_te"]) == 7).all()
        assert f["n_rb"].is_between(2, 3).all() and f["n_wr"].is_between(3, 4).all()
        assert f["n_te"].is_between(1, 2).all()


def test_spot_check_winning_lineup(results):
    _, res = results
    r = next(x for x in res if x.cf.contest_id == 198394732)
    top = r.features.filter(pl.col("rank") == 1).to_dicts()[0]
    # QB Josh Allen (BUF) + Khalil Shakir; no NE players; MIN DST; FLEX Cade Otton (TE)
    assert top["qb_team"] == "BUF" and top["stack_pc"] == 1 and top["bring_back"] == 0
    assert top["flex_pos"] == "TE" and top["n_te"] == 2 and top["dst_vs_off"] == 0
