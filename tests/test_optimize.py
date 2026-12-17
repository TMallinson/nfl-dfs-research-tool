"""Lineup MILP + field generator + portfolio invariants on a synthetic 4-game slate."""

from __future__ import annotations

import numpy as np
import polars as pl
import pytest

from dfs.optimize.lineup import CAP, LineupBuilder, Pool

TEAMS = ["A", "B", "C", "D", "E", "F", "G", "H"]
OPP = {"A": "B", "B": "A", "C": "D", "D": "C", "E": "F", "F": "E", "G": "H", "H": "G"}


def synthetic_pool(seed=0) -> pl.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for t in TEAMS:
        for pos, k, sal in (
            ("QB", 2, (5000, 8000)),
            ("RB", 3, (4000, 9000)),
            ("WR", 5, (3000, 9000)),
            ("TE", 2, (2500, 7000)),
            ("DST", 1, (2000, 4000)),
        ):
            for j in range(k):
                s = int(rng.integers(sal[0] // 100, sal[1] // 100)) * 100
                rows.append(
                    {
                        "player_id": f"{t}{pos}{j}",
                        "name": f"{t}{pos}{j}",
                        "dk_pos": pos,
                        "team": t,
                        "opp": OPP[t],
                        "salary": s,
                        "proj": s / 1000 * rng.uniform(1.5, 3.2),
                    }
                )
    return pl.DataFrame(rows)


def legal(pool: Pool, idx: np.ndarray) -> bool:
    pos = list(pool.pos[idx])
    c = {p: pos.count(p) for p in ("QB", "RB", "WR", "TE", "DST")}
    return (
        len(idx) == 9
        and c["QB"] == 1
        and c["DST"] == 1
        and 2 <= c["RB"] <= 3
        and 3 <= c["WR"] <= 4
        and 1 <= c["TE"] <= 2
        and c["RB"] + c["WR"] + c["TE"] == 7
        and pool.salary[idx].sum() <= CAP
    )


def test_optimal_lineup_is_legal_and_optimal_by_brute_force_bound():
    df = synthetic_pool()
    pool = Pool.from_df(df)
    b = LineupBuilder(pool)
    proj = df["proj"].to_numpy()
    idx = b.solve(proj)
    assert legal(pool, idx)
    rng = np.random.default_rng(1)
    for _ in range(300):  # random legal-ish lineups never beat the optimum
        s = rng.normal(size=len(proj))
        j = b.solve(s)
        assert legal(pool, j) and proj[j].sum() <= proj[idx].sum() + 1e-9


def test_stack_bring_back_te_and_dst_rules():
    df = synthetic_pool()
    pool = Pool.from_df(df)
    b = LineupBuilder(pool)
    rng = np.random.default_rng(2)
    for _ in range(40):
        s = rng.uniform(1, 10, pool.n)
        idx = b.solve(s, stack=2, bring_back=True, no_vs_dst=True, max_te=1)
        assert legal(pool, idx)
        q = idx[pool.pos[idx] == "QB"][0]
        pc = [i for i in idx if pool.pos[i] in ("WR", "TE") and pool.team[i] == pool.team[q]]
        assert len(pc) >= 2
        assert any(pool.team[i] == pool.opp[q] and pool.pos[i] != "DST" for i in idx)
        assert (pool.pos[idx] == "TE").sum() == 1
        d = idx[pool.pos[idx] == "DST"][0]
        assert not any(pool.opp[i] == pool.team[d] and pool.pos[i] != "DST" for i in idx)


def test_lock_in_out_and_overlap():
    df = synthetic_pool()
    pool = Pool.from_df(df)
    b = LineupBuilder(pool)
    proj = df["proj"].to_numpy()
    best = b.solve(proj)
    keep = best[:3]
    out = best[3:]
    idx = b.solve(proj, lock_in=keep, lock_out=out)
    assert set(keep) <= set(idx) and not (set(out) & set(idx)) and legal(pool, idx)
    alt = b.solve(proj, avoid=[best], max_overlap=5)
    assert len(set(alt) & set(best)) <= 5


def test_field_generator_reproducible_and_reweight_preserves_roster_math():
    from dfs.field.sim import FieldParams, construction, simulate_field

    df = synthetic_pool()
    p = FieldParams.for_segment("SE", sigma=0.2)
    f1 = simulate_field(df, 60, p, seed=5, workers=1)
    f2 = simulate_field(df, 60, p, seed=5, workers=1)
    assert (f1.lineups == f2.lineups).all()
    pool = Pool.from_df(df)
    assert all(legal(pool, lu) for lu in f1.lineups)
    own = f1.ownership()
    assert own["sim_own"].sum() == pytest.approx(900.0)
    assert own.filter(pl.col("dk_pos") == "QB")["sim_own"].sum() == pytest.approx(100.0)
    c = construction(f1)
    assert 0 <= c["naked"] <= 1 and c["sal"] <= CAP
    g = f1.reweight(own["sim_own"].to_numpy())  # target = current -> weights ~ 1
    assert np.allclose(g.weights, 1.0, atol=1e-6)


def test_greedy_portfolio_and_late_swap():
    from dfs.contest.ev import ContestSim, Payouts
    from dfs.optimize.portfolio import greedy_portfolio, late_swap

    df = synthetic_pool()
    pool = Pool.from_df(df)
    rng = np.random.default_rng(3)
    S = 400
    pts = (df["proj"].to_numpy()[None, :] * rng.gamma(4, 0.25, size=(S, pool.n))).astype(np.float32)
    b = LineupBuilder(pool)
    field = np.array(
        [
            np.sort(b.solve(df["proj"].to_numpy() * np.exp(0.3 * rng.standard_normal(pool.n))))
            for _ in range(80)
        ]
    )
    M = 200
    prize = np.zeros(M)
    prize[:40] = np.linspace(60, 15, 40)
    pay = Payouts(M, 10.0, prize * (M * 10 * 0.85) / prize.sum())
    cs = ContestSim(pts, [field], pay)
    cands = np.unique(field, axis=0)
    chosen, evs = greedy_portfolio(cs, cands, 3, max_overlap=6, shortlist=40)
    assert len(chosen) == 3 and len(set(chosen)) == 3
    for i in range(3):
        for j in range(i):
            assert len(set(cands[chosen[i]]) & set(cands[chosen[j]])) <= 6
    assert evs[-1] == pytest.approx(cs.portfolio(cands[chosen]).mean())
    started = np.isin(pool.team, ["A", "B"])
    cur = cands[chosen[0]]
    new, r, r_cur = late_swap(cs, df, cur, started, n=30)
    assert set(i for i in cur if started[i]) <= set(new)  # started players of ours stay
    assert not any(started[i] and i not in cur for i in new)  # no one else from started games
    assert r.ev.max() >= r_cur.ev[0] - 1e-9  # the current lineup is among the options


def test_lineups_are_ranked_without_the_info_shift_but_reported_with_it():
    """DECISIONS #64: choose on fields without the #59 outcome shift; report EV with it."""
    from dfs.contest.ev import ContestSim, Payouts
    from dfs.field.sim import Field
    from dfs.optimize import portfolio
    from dfs.optimize.portfolio import late_swap, ranking_fields

    df = synthetic_pool()
    pool = Pool.from_df(df)
    rng = np.random.default_rng(5)
    pts = (df["proj"].to_numpy()[None, :] * rng.gamma(4, 0.25, size=(300, pool.n))).astype(np.float32)
    b = LineupBuilder(pool)
    lus = np.array(
        [
            np.sort(b.solve(df["proj"].to_numpy() * np.exp(0.3 * rng.standard_normal(pool.n))))
            for _ in range(60)
        ]
    )
    shift = np.where(rng.random(pool.n) < 0.3, 6.0, 0.0)  # the field "knows" a third of the pool will boom
    fld = Field(lus, df, shift=shift)
    assert portfolio.RANK_WITH_INFO is False
    (plain,) = ranking_fields([fld])
    assert plain.shift is None and fld.shift is shift and plain.lineups is fld.lineups
    M = 200
    prize = np.zeros(M)
    prize[:40] = np.linspace(60, 15, 40)
    pay = Payouts(M, 10.0, prize * (M * 10 * 0.85) / prize.sum())
    cs, cs_rank = ContestSim(pts, [fld], pay), ContestSim(pts, ranking_fields([fld]), pay)
    assert not np.allclose(cs.evaluate(lus).ev, cs_rank.evaluate(lus).ev)
    started = np.isin(pool.team, ["A", "B"])
    cur = lus[0]
    new_rank, r, _ = late_swap(cs, df, cur, started, n=40, seed=1, cs_rank=cs_rank)
    new_info, r_info, _ = late_swap(cs, df, cur, started, n=40, seed=1)
    assert np.allclose(r.ev, r_info.ev)  # reported EVs come from the info-aware sim either way
    assert cs_rank.evaluate(new_rank[None]).ev[0] >= cs_rank.evaluate(new_info[None]).ev[0] - 1e-9
    assert cs.evaluate(new_info[None]).ev[0] >= cs.evaluate(new_rank[None]).ev[0] - 1e-9
    # ranking_sim: a separate sim only when a field carries the shift; strength-mode fields reuse `cs` (#65)
    sep = portfolio.ranking_sim(cs, [fld])
    assert sep is not cs and np.allclose(sep.evaluate(lus).ev, cs_rank.evaluate(lus).ev)
    strong = [Field(lus, df, strength=2.0)]
    cs_s = ContestSim(pts, strong, pay)
    assert portfolio.ranking_sim(cs_s, strong) is cs_s


def test_field_strength_lowers_every_lineup_and_strength_mode_drops_the_shift():
    """DECISIONS #65: strength = pts added to every field lineup, whatever it rosters."""
    from dfs.backtest.contest_replay import FieldConfig, field_strength, for_contest
    from dfs.contest.ev import ContestSim, Payouts
    from dfs.field.sim import Field

    df = synthetic_pool()
    pool = Pool.from_df(df)
    rng = np.random.default_rng(6)
    pts = (df["proj"].to_numpy()[None, :] * rng.gamma(4, 0.25, size=(200, pool.n))).astype(np.float32)
    b = LineupBuilder(pool)
    lus = np.array(
        [
            np.sort(b.solve(df["proj"].to_numpy() * np.exp(0.3 * rng.standard_normal(pool.n))))
            for _ in range(50)
        ]
    )
    M = 100
    prize = np.zeros(M)
    prize[:20] = np.linspace(40, 10, 20)
    pay = Payouts(M, 10.0, prize * (M * 10 * 0.85) / prize.sum())
    evs = [ContestSim(pts, [Field(lus, df, strength=d)], pay).evaluate(lus).ev for d in (0.0, 5.0, 500.0)]
    assert (evs[1] <= evs[0] + 1e-9).all() and evs[1].mean() < evs[0].mean()
    assert np.allclose(evs[2], 0.0)  # a field 500 pts stronger leaves nothing
    shifted = [Field(lus, df, shift=np.ones(pool.n)) for _ in range(4)]
    cfg = FieldConfig(info_mode="strength", strength_low=3.0, strength_tau=1.0)
    out = for_contest(shifted, cfg, None, seed=1)
    assert all(f.shift is None for f in out)
    s = np.array([f.strength for f in out])
    assert len(set(s)) == 4 and abs(s.mean() - 3.0) < 2.0
    assert for_contest(shifted, FieldConfig(info_mode="shift"), 50.0, seed=1) is shifted
    # DECISIONS #66: strength by stakes; unknown fee = low stakes; re-applying for another fee overrides it
    c = FieldConfig()
    assert field_strength(c, None) == field_strength(c, 5.0) == c.strength_low
    assert field_strength(c, 20.0) == field_strength(c, 5300.0) == c.strength_high > c.strength_low > 0
    low = for_contest(shifted, c, None, seed=1)
    high = for_contest(low, c, 100.0, seed=1)
    assert all(f.shift is None and f.strength == c.strength_low for f in low)
    assert all(f.strength == c.strength_high for f in high)
    assert out[0].without_info().strength == out[0].strength  # ranking keeps the strength


def test_flex_rule():
    df = synthetic_pool()
    pool = Pool.from_df(df)
    b = LineupBuilder(pool)
    rng = np.random.default_rng(4)
    for fx in ("RB", "WR", "TE"):
        idx = b.solve(rng.uniform(1, 10, pool.n), flex=fx)
        pos = list(pool.pos[idx])
        assert legal(pool, idx) and pos.count(fx) == {"RB": 3, "WR": 4, "TE": 2}[fx]


def test_ownership_mode_matches_target_marginals():
    from dfs.field.sim import FieldParams, simulate_own_field

    df = synthetic_pool()
    pos = df["dk_pos"].to_numpy()
    rng = np.random.default_rng(6)
    target = np.zeros(df.height)
    for p, tot in (("QB", 100), ("RB", 265), ("WR", 325), ("TE", 110), ("DST", 100)):
        m = pos == p
        w = rng.gamma(0.7, 1.0, m.sum())
        target[m] = tot * w / w.sum()
    target = np.minimum(target, 60)
    f = simulate_own_field(
        df, target, 400, FieldParams.for_segment("SE"), seed=2, rounds=3, pilot=200, workers=4
    )
    own = f.ownership()["sim_own"].to_numpy()
    rel = (target >= 2) | (own >= 2)
    assert np.abs(own - target)[rel].mean() < 3.5  # 400 lineups: binomial noise alone is ~1.5-2pp
    assert np.corrcoef(own, target)[0, 1] > 0.9
    assert f.weights is None and f.lineups.shape == (400, 9)
