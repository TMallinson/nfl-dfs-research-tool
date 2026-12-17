"""DK contest JSON parsing + tie-aware payouts."""

import json

import polars as pl
import pytest

from dfs.core.paths import USER
from dfs.ingest.dk_contest_json import payout_for_ranks, read_contest_json
from dfs.ingest.dk_salaries import read_dk_salaries_csv


def _write(tmp_path, tiers, total, **extra):
    d = {
        "contestDetail": {
            "contestKey": "123",
            "name": "Test SE",
            "entryFee": 20,
            "maximumEntries": 100,
            "entries": 98,
            "maximumEntriesPerUser": 1,
            "totalPayouts": total,
            "draftGroupId": 9,
            "payoutSummary": [
                {
                    "minPosition": a,
                    "maxPosition": b,
                    "tierPayoutDescriptions": {"Cash": "x"},
                    "payoutDescriptions": [{"value": v}],
                }
                for a, b, v in tiers
            ],
            **extra,
        }
    }
    p = tmp_path / "123_contest.json"
    p.write_text(json.dumps(d))
    return p


def test_parse_synthetic(tmp_path):
    j = read_contest_json(_write(tmp_path, [(1, 1, 500), (2, 3, 200), (4, 20, 30)], 500 + 400 + 17 * 30))
    assert j["contest_id"] == 123 and j["entry_fee"] == 20 and j["places_paid"] == 20
    assert j["top_prize"] == 500 and j["min_cash"] == 30 and j["max_entries_per_user"] == 1


def test_parse_rejects_bad_tables(tmp_path):
    with pytest.raises(AssertionError):  # gap between tiers
        read_contest_json(_write(tmp_path, [(1, 1, 500), (3, 4, 100)], 700))
    with pytest.raises(AssertionError):  # does not sum to totalPayouts
        read_contest_json(_write(tmp_path, [(1, 1, 500)], 600))


def test_payout_ties_split():
    pay = pl.DataFrame({"min_rank": [1, 2, 4], "max_rank": [1, 3, 5], "payout": [100.0, 50.0, 10.0]})
    # ranks use 'min' tie method: two entries tied for 2nd share prizes 2+3; three tied at 4 share 4,5,6(=0)
    ranks = pl.Series("rank", [1, 2, 2, 4, 4, 4, 7])
    got = payout_for_ranks(pay, ranks).to_list()
    assert got == pytest.approx([100, 50, 50, 20 / 3, 20 / 3, 20 / 3, 0])
    assert sum(got) == pytest.approx(100 + 100 + 20)


REAL = USER / "contests" / "198394732_contest.json"


@pytest.mark.skipif(not REAL.exists(), reason="needs the user's saved contest JSON")
def test_real_spy_json():
    j = read_contest_json(REAL)
    assert j["entry_fee"] == 100 and j["contest_size"] == 4444 and j["places_paid"] == 895
    assert j["top_prize"] == 100_000 and j["min_cash"] == 150 and j["draft_group_id"] == 157298


SAL = USER / "salaries" / "2026_w13_main.csv"


@pytest.mark.skipif(not SAL.exists(), reason="needs the user's W13 salary export")
def test_post_lock_salary_export():
    d = read_dk_salaries_csv(SAL)  # post-lock export: Game Info "Final", Roster Position "/"
    assert d.height == 579 and d.filter(pl.col("dk_pos") == "DST").height == 22
    rp = dict(zip(d["dk_pos"], d["roster_positions"], strict=False))
    assert rp["RB"] == "RB/FLEX" and rp["QB"] == "QB" and rp["DST"] == "DST"
