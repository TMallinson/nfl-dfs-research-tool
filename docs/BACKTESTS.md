# Back-tests and baselines

Every back-test and field baseline goes here, dated, with sample sizes. Newest first.

---

# 2026-12-13 — First real-field baseline (Phase 0)

Run: `uv run dfs contest ingest data/user/contests/contest-standings-198394732.csv data/user/contests/contest-standings-198394736.csv --season 2026 --week 13`
(run_ids are in DuckDB table `contest`; nflverse snapshot `data/raw/nflverse/2026-12-13/`).

## Read this first: what it can and can't tell us
- **n = 2 single-entry contests, 1 slate, 7,722 lineups.** Field-level rates are precise (CIs about ±1pp). They describe *how this field builds*, which is what the field simulator must reproduce.
- **"Top 1% vs field" gaps are NOT strategy evidence.** Top 1% is n = 44 and n = 34. Who finished there mostly reflects which games and players hit on this one Sunday. For example, top lineups had fewer 4+ game stacks because the high-total games didn't all boom. Treat those columns as anecdotes until we have about 100 contest-slates.
- **Contest sizes:** the CSVs hold 4,342 and 3,380 entries, not the 4,444 and 3,409 you quoted. Most likely the contests didn't fill (to confirm from the contest page). DK's %Drafted denominator is the CSV entry count (verified to 0.005pp).
- **Buy-in and payout table are unknown.** `data/user/entry_history.csv` doesn't exist yet, and DK blocks automated access. Until we have them, the HS vs SE label and the true cash line are unknown.
- **Salary used is not computed yet:** it needs a Week 13 salary file (see `docs/DATA_SOURCES.md`).

## Findings worth carrying forward (field-level, precise)
1. **FLEX mix in the real field: RB 52% / WR 31% / TE 17%.** Lineup shape is RB 2.52 / WR 3.31 / TE 1.17. The reference site's simulated field (2.40 / 3.37 / 1.24) **over-uses TE in FLEX** (its shape implies about 24% vs 17% real, pooled CI 16.1–17.8) and under-uses RB. This confirms the spec's suspicion. Caveat: our numbers are W13 and theirs are W14, but FLEX mix is usually stable week to week.
2. **Stacking is near-universal but shallow.** 88% stack the QB with at least 1 WR/TE: QB+1 52%, QB+2 34%, QB+3+ 2%, naked 12%. 15% pair the QB with his own RB.
3. **Bring-backs:** 56% of lineups have at least 1 player from the QB's opponent, and 10% have 2 or more. Game stacks of 4+ players from one game: 37%.
4. **Duplication is low in SE: 2.4% and 2.8% of entries are in duplicate groups** (largest group 10 and 8). Unique lineups: 4,279 of 4,342 and 3,318 of 3,380.
5. **Ties are everywhere:** 75% and 68% of entries share their exact score with another entry. The EV engine must split prizes across ties, not just across duplicates.
6. **Scores:** winning 196.9 / 187.8; top 1% ≥ 174.3 / 173.5; median about 120.
7. **Ownership was concentrated.** Top players by total ownership, with RB + FLEX slots summed: Bucky Irving 48.2%, Jahmyr Gibbs 42.5%, then about 34% for the next two.
8. **No multi-entry users** in either contest (every EntryName is unique, with no "(k/n)" suffix). Both are true single-entry fields.



## Validation

| check | 198394732 | 198394736 |
|---|---|---|
| entries in CSV | 4,342 | 3,380 |
| lineups parsed / blank / parse errors | 4,342 / 0 / 0 | 3,380 / 0 / 0 |
| unresolved names | 0 | 0 |
| fuzzy matches | 0 | 0 |
| ownership recompute max abs diff (pp) | 0.0050 | 0.0050 |
| (player,slot) rows compared | 333 | 326 |
| rows in lineups but missing from DK player block | 3 (max 0.12%) | 4 (max 0.03%) |
| %Drafted sum | 899.70 | 900.10 |
| tie groups / entries in ties / rank errors | 1146 / 3238 / 0 | 866 / 2310 / 0 |
| duplicate groups / entries in them / largest | 41 / 104 / 10 | 34 / 96 / 8 |
| users / multi-entry users | 4,342 / 0 | 3,380 / 0 |
| illegal rosters | 0 | 0 |
| salary-cap check | n/a (no salary file yet) | n/a (no salary file yet) |

## Construction (field vs top 1%)

| metric | 198394732 field | 198394736 field | 198394732 top 1% (n=44) | 198394736 top 1% (n=34) | pooled field | pooled top 1% (n=78) |
|---|---|---|---|---|---|---|
| naked QB | 11.1 (10.2–12.1) | 13.6 (12.5–14.8) | 6.8 (2.3–18.2) | 2.9 (0.5–14.9) | 12.2 (11.5–12.9) | 5.1 (2.0–12.5) |
| QB+1 | 52.3 (50.8–53.8) | 51.8 (50.1–53.5) | 54.5 (40.1–68.3) | 52.9 (36.7–68.5) | 52.1 (51.0–53.2) | 53.8 (42.9–64.5) |
| QB+2 | 34.4 (33.0–35.8) | 32.8 (31.2–34.4) | 31.8 (20.0–46.6) | 44.1 (28.9–60.5) | 33.7 (32.6–34.7) | 37.2 (27.3–48.3) |
| QB+3+ | 2.2 (1.8–2.7) | 1.8 (1.4–2.3) | 6.8 (2.3–18.2) | 0.0 (0.0–10.2) | 2.0 (1.7–2.4) | 3.8 (1.3–10.7) |
| QB+RB same team | 15.4 (14.4–16.5) | 15.3 (14.2–16.6) | 13.6 (6.4–26.7) | 5.9 (1.6–19.1) | 15.4 (14.6–16.2) | 10.3 (5.3–19.0) |
| bring-back (any opp player) | 55.7 (54.3–57.2) | 56.3 (54.7–58.0) | 45.5 (31.7–59.9) | 47.1 (31.5–63.3) | 56.0 (54.9–57.1) | 46.2 (35.5–57.1) |
| bring-back given QB stacked | 58.8 (57.3–60.4) | 59.8 (58.0–61.6) | 43.9 (29.9–59.0) | 48.5 (32.5–64.8) | 59.3 (58.1–60.4) | 45.9 (35.1–57.2) |
| bring-back 2+ | 10.2 (9.3–11.1) | 10.6 (9.6–11.7) | 2.3 (0.4–11.8) | 5.9 (1.6–19.1) | 10.3 (9.7–11.0) | 3.8 (1.3–10.7) |
| game stack 4+ (one game) | 37.4 (36.0–38.9) | 36.4 (34.8–38.1) | 22.7 (12.8–37.0) | 26.5 (14.6–43.1) | 37.0 (35.9–38.1) | 24.4 (16.2–34.9) |
| game stack 5+ (one game) | 10.5 (9.6–11.5) | 9.9 (9.0–11.0) | 9.1 (3.6–21.2) | 8.8 (3.0–23.0) | 10.3 (9.6–11.0) | 9.0 (4.4–17.4) |
| non-QB team stack 2+ | 39.0 (37.6–40.5) | 41.6 (39.9–43.2) | 27.3 (16.3–41.8) | 29.4 (16.8–46.2) | 40.1 (39.0–41.2) | 28.2 (19.4–39.0) |
| QB + own DST | 3.6 (3.1–4.2) | 3.0 (2.5–3.6) | 0.0 (0.0–8.0) | 2.9 (0.5–14.9) | 3.3 (3.0–3.8) | 1.3 (0.2–6.9) |
| DST vs own offensive player | 7.3 (6.6–8.1) | 7.8 (7.0–8.8) | 13.6 (6.4–26.7) | 5.9 (1.6–19.1) | 7.5 (7.0–8.1) | 10.3 (5.3–19.0) |
| FLEX = RB | 52.4 (50.9–53.9) | 51.3 (49.6–53.0) | 47.7 (33.8–62.1) | 41.2 (26.4–57.8) | 51.9 (50.8–53.0) | 44.9 (34.3–55.9) |
| FLEX = WR | 30.7 (29.3–32.0) | 31.7 (30.2–33.3) | 38.6 (25.7–53.4) | 44.1 (28.9–60.5) | 31.1 (30.1–32.2) | 41.0 (30.8–52.1) |
| FLEX = TE | 16.9 (15.8–18.1) | 17.0 (15.7–18.3) | 13.6 (6.4–26.7) | 14.7 (6.4–30.1) | 16.9 (16.1–17.8) | 14.1 (8.1–23.5) |

**Lineup shape** (mean RB / WR / TE per lineup, FLEX included; sums to 7):

| | field | top 1% |
|---|---|---|
| 198394732 | 2.52 / 3.31 / 1.17 | 2.48 / 3.39 / 1.14 |
| 198394736 | 2.51 / 3.32 / 1.17 | 2.41 / 3.44 / 1.15 |
| reference site's simulated field (W14) | 2.40 / 3.37 / 1.24 | |

## Stack + bring-back combinations (share of entries)

`QB+k` = k same-team WR/TE (FLEX included); `bbN` = N players from the QB's opponent (capped at 2).

**198394732:** QB+1+bb0 24.6%, QB+1+bb1 23.7%, QB+2+bb1 17.9%, QB+2+bb0 11.4%, naked+bb0 7.7%, QB+2+bb2 5.1%, QB+1+bb2 4.0%, naked+bb1 2.9%, QB+3++bb1 1.2%, QB+3++bb0 0.6%, naked+bb2 0.6%, QB+3++bb2 0.4%

**198394736:** QB+1+bb1 24.1%, QB+1+bb0 23.5%, QB+2+bb1 17.0%, QB+2+bb0 10.5%, naked+bb0 9.0%, QB+2+bb2 5.4%, QB+1+bb2 4.2%, naked+bb1 3.9%, QB+3++bb1 0.8%, naked+bb2 0.7%, QB+3++bb0 0.7%, QB+3++bb2 0.3%

## Scores

| | 198394732 | 198394736 |
|---|---|---|
| winning | 196.88 | 187.80 |
| top 0.1% | 184.16 | 183.72 |
| top 1% | 174.26 | 173.46 |
| top 10% | 150.92 | 149.12 |
| top 20% (assumed cash-line proxy) | 140.28 | 138.62 |
| top 25% | 135.58 | 134.86 |
| median | 119.70 | 119.84 |
| p10 | 95.00 | 95.38 |

The cash line is **not known**: DK's payout table isn't in the standings CSV. The top-20% row is a placeholder until the payout table is supplied.

## Salary used

Not computed: there is no Week 13 DK salary file (`data/user/salaries/2026_w13_main.csv` or `_main_draftables.json`). DK blocks automated access, so this needs a user export.

## Entrants + duplication

- **198394732:** 4,342 users, 4,342 with 1 entry, 0 with >1. Unique lineups 4,279. 104 entries (2.40%) are in 41 duplicate groups; the largest group is 10.
- **198394736:** 3,380 users, 3,380 with 1 entry, 0 with >1. Unique lineups 3,318. 96 entries (2.84%) are in 34 duplicate groups; the largest group is 8.

---
## 2026-12-13 — Practitioner hypotheses vs our real fields (2026 W13, 2 SE contests pooled)

**Read this first.** These numbers come from **one slate**, so which lineups landed in the top 1% depends almost entirely on which games and players hit that Sunday. Both contests cover the same slate, so they are not independent samples. The 95% Wilson CIs below cover sampling within this slate only. They do **not** cover slate-to-slate variation, which dominates. **Nothing here supports a conclusion.** It is a baseline to re-run as contests accumulate. Hypotheses are numbered as in docs/research/practitioners.md.

Sample: 7,722 entries; top 1% = 78 entries; top 10% = 773 entries.

| Feature | Field % | Top 1% % [95% CI] | Top 1% ÷ field | Top 10% % [95% CI] | Top 10% ÷ field |
|---|---|---|---|---|---|
| H3 naked QB | 12.2 | 5.1 [2–12] | 0.42 | 8.4 [7–11] | 0.69 |
| H2 QB+1 | 52.1 | 53.8 [43–64] | 1.03 | 44.6 [41–48] | 0.86 |
| H1 QB+2 | 33.7 | 37.2 [27–48] | 1.10 | 44.5 [41–48] | 1.32 |
| QB+3+ | 2.0 | 3.8 [1–11] | 1.9 | 2.5 [2–4] | 1.22 |
| H4 any bring-back | 56.0 | 46.2 [36–57] | 0.82 | 49.3 [46–53] | 0.88 |
| H4 double bring-back | 10.3 | 3.8 [1–11] | 0.37 | 6.1 [5–8] | 0.59 |
| H8 2+ players from one non-QB team | 40.1 | 28.2 [19–39] | 0.70 | 30.4 [27–34] | 0.76 |
| 4+ players from one game | 37.0 | 24.4 [16–35] | 0.66 | 33.4 [30–37] | 0.90 |
| H11 ≥1 player owned <1% | 20.5 | 19.2 [12–29] | 0.94 | 18.6 [16–22] | 0.91 |
| 2+ players owned <10% | 90.9 | 100 [95–100] | 1.10 | 98.1 [97–99] | 1.08 |
| TE in FLEX | 16.9 | 14.1 [8–24] | 0.83 | 16.3 [14–19] | 0.96 |
| WR in FLEX | 31.1 | 41.0 [31–52] | 1.32 | 38.3 [35–42] | 1.23 |

Ownership sum per lineup: field 140%, top 1% 110%. Players owned <10% per lineup: field 3.7, top 1% 5.0.

**What agrees with the practitioner claims, all directional only:**
- Naked QB is under-represented in the top 1%.
- QB+2 beats QB+1 in the top 10% (ratio 1.32 vs 0.86).
- Top-1% lineups were lower-owned overall.

**What disagrees on this slate:**
- Bring-backs, double bring-backs and non-QB secondary pairs were *under*-represented.
- WR in FLEX was *over*-represented. Stokastic's Spy data showed the opposite.

**Leverage by position and ownership bucket** = top-1% slot share ÷ field slot share. Small counts make it noisy. Examples: the QB 10–20% bucket scored 0.08 from 1 top-1% slot; the 3–10% buckets had 1.5–1.7 for QB, RB and WR. That fits "the sweet spot is 3–10% owned", **but one slate cannot distinguish a structural effect from which mid-owned players happened to hit**.

**Re-run plan.** Re-run every week. Report pooled ratios with **slate-clustered** bootstrap CIs. Do not act on any feature until it shows the same direction over ≥10 slates.

---
## 2026-12-13 — W13 re-run with real salaries and payout tables

**Inputs.** The user saved these files: `data/user/salaries/2026_w13_main.csv` (a post-lock export) and `data/user/contests/<id>_contest.json` for both contests. Every lineup now has salaries: 0 missing, 0 over the cap. The payout tables reconcile exactly. Prizes paid equal the pool ($400k / $150k), so field ROI = −rake.

| | Spy 198394732 | Red Zone 198394736 |
|---|---|---|
| buy-in / stakes tier | $100 / **high** (our HS ownership sample) | $50 / mid |
| entries / max | 4,342 / 4,444 | 3,380 / 3,409 |
| prize pool, top prize | $400k, $100k (25% of pool) | $150k, $15k (10%) |
| places paid | 895 (20.6% of entries) | 784 (23.2%) |
| min cash | $150 (1.5×) | $100 (2×) |
| **cash line** | **139.56** | **136.16** |
| rake on entries collected (full field) | 7.9% (10.0%) | 11.2% (12.0%) |

**Salary used.** Pooled: 54.8% of lineups used the full $50,000, 43.6% left $100–500, and 1.5% left more than $500.

**H12 — duplicates vs salary left / ownership** (pooled, 7,722 entries):

| salary left | entries | share in a dupe group |
|---|---|---|
| $0 | 4,232 | 3.33% |
| $100–500 | 3,369 | 1.75% |
| $600–1,000 | 111 | 0% |
| >$1,000 | 10 | 0% |

| quintile of Σ log(ownership) | dupe rate | largest group |
|---|---|---|
| q1–q2 (least owned) | 0.13% | 2 |
| q3 | 0.39% | 2 |
| q4 | 2.07% | 3 |
| q5 (most owned) | **10.2%** | 10 |

So dupes are concentrated in the top ownership quintile and in full-cap lineups. Golf Milly data shows the same direction. At 3–4k entries, the dupe risk outside the chalkiest 20% of lineups is negligible. **This is the first real calibration target for the field simulator's dupe model.**

**Salary-based hypotheses and realized ROI.** Realized ROI uses the actual payouts, with tied prizes split evenly. The 95% CIs are bootstrapped *within this one slate*, so they do not include slate-to-slate variation. **One slate. Do not act on these numbers.**

| Feature | field % | top 1% % [CI] | top1 ÷ field | n | realized ROI [CI] |
|---|---|---|---|---|---|
| H5 QB <10% owned | 61.5 | 93.6 [86–97] | 1.52 | 4,746 | +35% [−4, +89] |
| H5 QB salary ≤ $6,000 | 65.1 | 80.8 [71–88] | 1.24 | 5,024 | −5% [−24, +20] |
| H7 cheapest TE < $4,000 | 52.6 | 53.8 [43–64] | 1.02 | 4,063 | +4% [−34, +61] |
| H7 TE in FLEX | 16.9 | 14.1 [8–24] | 0.83 | 1,308 | +57% [−46, +256] |
| H6 DST ≥ $3,300 | 27.7 | 20.5 [13–31] | 0.74 | 2,142 | +6% [−49, +107] |
| H1 QB+2 | 33.7 | 37.2 [27–48] | 1.10 | 2,601 | −20% [−32, −4] |
| H2 QB+1 | 52.1 | 53.8 [43–64] | 1.03 | 4,023 | +6% [−37, +72] |
| H3 naked QB | 12.2 | 5.1 [2–12] | 0.42 | 942 | −51% [−62, −38] |
| H4 any bring-back | 56.0 | 46.2 [36–57] | 0.82 | 4,324 | −34% [−45, −19] |
| $0 salary left | 54.8 | 60.3 [49–70] | 1.10 | 4,232 | −4% [−35, +50] |
| $100–500 left | 43.6 | 39.7 [30–51] | 0.91 | 3,369 | −14% [−41, +20] |
| all entries | 100 | | | 7,722 | −9.3% |

Average salary by position, field vs top 1%: QB $5,616 vs $5,913; RB $18,479 vs $16,169; WR $18,296 vs $20,313; TE $4,634 vs $4,590; DST $2,887 vs $2,955. This slate rewarded spending at WR rather than RB.

**Reading.**
- On this slate, the QB+2 lineups had a top-1% rate *above* the field but ROI *below* it. QB+2 caught more mid-tier prizes without more big wins. This is exactly why we optimize ROI, not top-1% rates.
- Every ROI interval comes from one slate. The worked example in docs/research/literature_payouts.md implies we need thousands of entries across many slates before any of these is readable.

## 2026-12-13 — Phase 2 warehouse validation (ID crosswalk + marts)

**What was checked.** 69,973 salary rows across 180 main slates (2014–2024 plus 2026 W13). Marts run `marts-20261213T181643Z-825b05`.

| check | result |
|---|---|
| salary rows mapped to gsis_id / DST | **99.42%** (405 unmapped; max salary $5,000; all fringe or off-roster, e.g. Derrius Guice 2020 W1, who had been released) |
| two salary rows → one player in a slate | 0 (6 rows marked `conflict`, all in the mislabelled 2021 W2 pureslurp file) |
| mapped actual DK pts vs RotoGuru DK pts, offense 2015–21 | ≥ 99% exact (by method: team+key+pos 99.5%; week-wide 99.4%; last-name 100%; team-any-pos 100%) |
| DST pts vs RotoGuru | 96.1% (as in DECISIONS #25; 2014 is the weak year at 88%) |
| 2026 W13: every player in either contest found in `slate_player` | 219 / 219; actual pts = DK FPTS for 218 (ARI DST, known) |
| implied totals: home + away = total | exact; when spread_line > 0 the home team wins by +5.6 on average → sign convention correct (positive = home favoured) |
| snap-count coverage of offense player-games (pfr→gsis via ff_playerids) | 98.6–99.4% every season |
| non-Sunday main slates | 2016 W16 and 2022 W16 (Saturday, Christmas Eve) — DECISIONS #36 |

**Caveats that carry forward**
- Lines before 2026 W15 are nflverse ≈closing lines (DECISIONS #27/#34). Every historical back-test that uses them has mild look-ahead.
- Weather is observed, not forecast. Temp/wind are missing for 46% of outdoor 2022 games and 67% of 2026 games so far. That is a gap to fill (Open-Meteo archive) or to treat as missing.
- RotoGuru weeks (2014–2019, most of 2021) list only players who played: `pool_complete = false`.

## 2026-12-15 — Week 14 contests ingested (9 contests, 133,136 entries)

| contest | fee | entries | max/user | type | entrants with >1 entry | cash line |
|---|---|---|---|---|---|---|
| $1M Fourth Down Conversion | $4,747 | 234 | 7 | high | 69% of entries | 166.54 |
| $95K Luxury Box | $1,500 | 67 | 2 | high | 57% | 173.28 |
| $300K Facemask | $555 | 600 | 5 | high | 75% | 159.94 |
| $1M Field General | $444 | 2,502 | 75 | high (MME) | 77% | 165.92 |
| $400K Spy | $100 | 4,444 | 1 | high (SE) | — | 167.38 |
| $150K Spy | $100 | 1,666 | 1 | high (SE) | — | 164.08 |
| $125K Red Zone | $50 | 2,840 | 1 | mid (SE) | — | 168.94 |
| $50K Red Zone | $50 | 1,136 | 1 | mid (SE) | — | 167.54 |
| $2.5M Millionaire | $25 | 117,647 | 150 | mid (MME) | 78% | 163.50 |

**Validation:**
- Every contest: 0 parse errors, 0 unresolved names, ownership recompute within 0.005pp of DK's %Drafted (after DECISIONS #38).
- Our DK points = DK FPTS for ≥ 99% of drafted players (test `test_matches_dk_official_fpts_2026[14]`).
- The $130K Thunderdome (198612449, 24 entries) has a JSON but no standings CSV.

**Samples now held:**
- 2 slates.
- 6 single-entry fields (2 in W13, 4 in W14).
- First multi-entry samples: 2-, 5-, 7-, 75- and 150-max.
- First small fields: 67 / 234 / 600 entries.
- Still only 2 slates, so slate-level conclusions remain anecdotal.

## 2026-12-15 — Phase 3: projection back-test (walk-forward)
**Run:** `projbt-20261215T175759Z-44f96f`, model `proj-v3-2026-12-15`, seed 20261215. v3 adds two Phase 4 fixes, DECISIONS #49–50: shifted neighbours plus DST recalibration, and depth-role recalibration. It supersedes the v1 run `projbt-20261215T060158Z-7574b6`.
**Method:**
- Every week from 2015 W1 to 2026 W14: train on all weeks < t, then predict week t.
- Scoring uses 2016 onward; 2015 only warms up the distribution pools.
- Full tables are in `docs/backtests/2026-12-15_projections_full.md`. Rows are stored in `projection_oos` and `projection_slate_oos`.
- **M1** = P(play) × E[points | active] (GBM, no salary).
- **Baselines:**
  - B1 = decayed FPPG, 0 if no history or ruled Out.
  - S = structural share × Vegas-volume × efficiency.
  - B2 = salary-only ridge.
  - M2 = M1 + salary ridge.
- Coverage and PIT use the randomised PIT, which is correct with DK's point mass at 0.

**Calibration (M1)** is shown first, because a distribution has to be calibrated before its accuracy means anything:
- 80% intervals cover 79–82% and 50% intervals cover 49–52%, for every position and every population.
- PIT deciles fall between 0.094 and 0.103 (ideal 0.100).
- Coverage is stable across seasons, 2016–2026.
- Questionable-tagged players: 80% interval covers 89%. Their intervals are a little wide but not dangerous.

**Accuracy vs baselines.** Paired, M1 − baseline, with a 95% CI from a week- or slate-cluster bootstrap. Negative = M1 better.

| population | n rows (clusters) | CRPS vs B1 | MAE vs B1 |
|---|---|---|---|
| A: every roster candidate 2016+ | 96,901 (189 wks) | −10.6% [−0.31, −0.28 pts] | −29.5% |
| B: established (FPPG ≥ 8) | 40,580 (189 wks) | −10.0% [−0.44, −0.39] | −25.2% |
| C: real DK pools, priced above floor | 10,020 (55 slates) | −9.6% [−0.44, −0.34] | −8.2% [−0.53, −0.40 pts] |

*Correction (2026-12-15):* the first version of this table gave C's MAE as −14.9%. That figure came from an earlier ≥$4k salary filter, not the positional-floor population shown.

**Population C by position.** CRPS vs B1, 55 slates from 2020 W9 to 2026 W14:
| position | CRPS vs B1 |
|---|---|
| QB | −23.0% |
| RB | −9.0% |
| WR | −5.5% |
| TE | −7.0% |
| DST | −1.8% |

Every CI excludes 0.

**Against salary**
- The salary-only baseline B2 is *worse* than FPPG: +7.6% CRPS.
- M1 beats B2 by about 16%.
- Adding salary to M1 (M2) makes CRPS *worse*: +1.5% [+0.03, +0.09] (v1: +3.1%). Out of sample, salary carries nothing M1 doesn't already have.

**Game environment.** Over 5,694 team-games, Vegas implied team totals have MAE 7.26 against 7.67 for the team's as-of scoring average.

**Reference site, 2026 W14 (74 players, ONE slate)**
- Their PROJ has MAE 6.02; our v3 M1 mean has MAE 6.39.
- Paired difference: −0.37, 95% CI [−1.03, +0.26]. **No conclusion is possible from one slate.**
- The two are correlated at 0.83.
- Our mean is below theirs (12.5 vs 13.1; actual 13.0).
- Their CEILING ≈ our p90 and their SUPER CEILING ≈ our p95. Fitted in Phase 4; see below.

**Caveats (read before trusting the numbers)**
- **Lines are close to closing lines.** Vegas lines before 2026 W15 are nflverse lines, which are close to closing. The DFS main slate locks around 13:00 ET, close to most closings, but the late-window games had extra time. True pre-lock snapshots start at W15 (DECISIONS #34).
- **The QB gap in A/B is mostly P(play).** B1 has no concept of a backup who won't start: QB bias +5.2. In the DK pool the QB edge drops to 19% MAE.
- **Slightly under-projects priced players (v1).** In C, M1 bias was −0.3 to −0.5 pts. Most of it was depth compression (starters low, backups high), fixed in v3 (DECISIONS #50).
- **One shape per mean.** NearestOutcomes gives every player with the same mean the same shape: for example, Burrow and Allen have identical quantiles in W15. Phase 4 tested whether a player's own score volatility predicts tail misses: it does not (see Phase 4), so this is kept.
- **Not tested or not tuned:**
  - Feature constants were set a priori and not tuned (DECISIONS #41).
  - Weather is unused.
  - 2014–15 candidates miss 9–13% of DK points (roster data gaps).
  - The Vegas ablation crashed: the team-volume ridge is singular without lines. Not run.
- **Injury reports for 2025–26** have null timestamps and are assumed pre-lock (DECISIONS #40).

## 2026-12-15 — Phase 4: joint slate simulator
**Method** (DECISIONS #51):
- Each player's marginal is his calibrated Phase 3 v3 forecast, reproduced exactly by stratified quantiles.
- Dependence between players comes from an empirical role copula: the 26-role PIT vectors of 2,846 real games, 2016+. Only games *before* the simulated week are used.
- Speed: 10,000 sims × 549 players in about 1 s. Stored in `data/sims/<run_id>.npz`, with the `sim_run` and `sim_player` tables.

**What Phase 4 found in Phase 3, and fixed** (before simulating; DECISIONS #49–50, re-run as proj-v3):
| problem | before | after |
|---|---|---|
| top-decile distributions too low (beat p90; target 10%) | QB 14%, RB 13.5%, TE 11.5%, WR 11.2% | 9.4%, 9.1%, 9.0%, 10.2% |
| DST means over-spread (top decile projected vs scored) | 10.8 vs 9.0 | MAE 5.11 → 4.68 |
| depth compression (starters low / backups high, pts) | QB1 −0.48, RB1 −0.57, WR1 −0.43, TE1 −0.40; QB2 +0.45, RB3 +0.43 | QB1 −0.04, RB1 −0.15, WR1 −0.22, TE1 −0.01; QB2 +0.02, RB3 +0.15 |

Player-level volatility was also checked and needs no fix. Players with volatile histories (top tercile of residual SD) beat their p90 10.3–11.1% of the time and their p99 1.0–1.3%, so they are already tail-calibrated.

**Held-out validation, 2023–2026 (2,046 team-games, 68 weeks; templates walk-forward).**

Correlations of DK points. "actual" is from real games, with a 95% CI from a game-cluster bootstrap. Sims run 1,000 per game.
| pair | actual [95% CI] | copula sim | independent sim |
|---|---|---|---|
| QB1 – WR1 | 0.353 [0.311, 0.395] | 0.329 | 0.062 |
| QB1 – WR2 | 0.325 [0.279, 0.370] | 0.292 | 0.054 |
| QB1 – TE1 | 0.275 [0.237, 0.315] | 0.243 | 0.043 |
| QB1 – RB1 | 0.122 [0.075, 0.168] | 0.088 | 0.058 |
| RB1 – RB2 | −0.126 [−0.173, −0.067] | −0.093 | −0.020 |
| WR1 – WR2 | 0.049 [0.002, 0.093] | 0.058 | 0.069 |
| RB1 – WR1 | 0.046 [0.006, 0.089] | **−0.004** | 0.027 |
| QB1 – own DST | −0.072 [−0.120, −0.018] | −0.073 | 0.015 |
| QB1 – opp QB1 | 0.145 [0.080, 0.205] | 0.193 | 0.024 |
| QB1 – opp WR1 | 0.094 [0.045, 0.134] | 0.077 | 0.007 |
| RB1 – opp RB1 | −0.076 [−0.130, −0.025] | −0.038 | −0.010 |
| DST – opp QB1 | −0.411 [−0.444, −0.377] | **−0.334** | −0.068 |
| DST – opp RB1 | −0.273 [−0.304, −0.237] | **−0.233** | −0.042 |
| DST – opp DST | −0.210 [−0.260, −0.156] | −0.212 | −0.018 |

- Every sign is reproduced.
- 16 of 19 pairs fall inside the actual CI (5 pairs are omitted from this table; all 19 are in the validation script output).
- Outside or at the edge: RB1–WR1, DST–opp QB1, DST–opp RB1. The copula is about 20% too weak on DST against the opposing offence, and somewhat weak in general. A likely cause is randomised PITs on DK's discrete outcomes (zeros, DST integers), which add independent noise. Not fixed.

**Stack sums.** The rate at which actual scores land outside the sim's quantiles; the target is shown in each header.
| stack | sim | cov80 (80%) | <p10 (10%) | >p90 (10%) | >p95 (5%) | >p99 (1%) | CRPS vs independent [95% CI] |
|---|---|---|---|---|---|---|---|
| QB1+WR1+WR2+TE1 | copula | 80.0% | 9.4% | 10.6% | 5.2% | 1.5% | −0.6% [−0.097, −0.028 pts] |
| | independent | 71.4% | 14.0% | 14.6% | 9.0% | 3.3% | |
| game stack (+ opp WR1) | copula | 80.2% | 8.7% | 11.0% | 5.6% | 1.4% | −0.5% [−0.095, −0.025] |
| | independent | 73.4% | 12.0% | 14.6% | 8.7% | 3.2% | |
| QB1+RB1+DST | copula | 79.2% | 8.9% | 11.9% | 5.9% | 1.4% | −0.3% [−0.030, −0.009] |
| team, all 13 roles | copula | 79.0% | 10.4% | 10.6% | 5.1% | 1.3% | −0.1% (CI includes 0) |

- **Without correlation, stacks are badly mis-calibrated.** An independence sim puts actual stack scores above its p95 9% of the time (target 5%) and above its p99 3.3% (target 1%). Any EV engine that ignores correlation would underrate stacks' upside 2–3×.
- **With the copula, the p80 to p95 range is calibrated.**
- **Known gap: the extreme tail is light.** Stacks exceed the sim's p99 1.4–1.5% of the time (target 1.0%; about 2 SE). Starters' simulated means are about 0.2 pts below their point means. P(win) estimates will be somewhat optimistic for chalk and pessimistic for ceiling stacks. Re-test this against real contest results in Phase 6 before trusting any P(win).
- **Choices tested and rejected:**
  - Conditioning templates on similar total and spread (k = 300) gave no gain, so all earlier games are used.
  - Mean-matching the distributions to the point mean (to fix the light tail) over-widened top-decile tails: QB >p90 7.2%. Rejected.
- **Cross-game dependence:** ICC +0.028 for standardised game residuals in the same week (68 weeks). Small and ignored, so games are simulated independently.

**Reference site, 2026 W14** (74 players, **one slate: hypotheses, not fits**):
- **PROJ** behaves like a mean, not a median: MAE vs our sim mean 2.13, vs our median 2.75. Regressing PROJ on both puts the weight on the mean.
- **CEILING** best matches our p90: MAE 2.97, r 0.86. Tested p75–p99.5.
- **SUPER CEILING** best matches our p95: MAE 3.33, r 0.87.
- The residuals depend on position. Their QB/WR ceilings sit about 3 pts above our p90; their RB/TE ceilings sit about 1 pt below. So their QB/WR distributions are wider than ours, or their RB/TE narrower. More slates are needed to tell.

## 2026-12-15 — Phase 5: ownership model (walk-forward)
Data: 41 contests on 17 slates (4.19M entries).
- **2026:** 12 user contests (W13–14).
- **2020 (tidyDK):** 14 nickel 3-max + 15 Millionaire 150-max. W7 has 2 contests, excluded because the pool lacks SEA–ARI.
- The labels come from lineups. All contests match DK %Drafted to 0.005 pp.

Method: each slate is predicted from earlier slates only, starting after 3 slates. `dfs backtest ownership` stores the results as `ownership_oos`. MAE_rel counts players with own or pred ≥ 1%. The CIs come from a slate-cluster bootstrap; "n/a" means one slate, so no CI.

| Season / segment | Contests (slates) | MAE all | MAE_rel | Spearman | M vs proj-only (ΔMAE_rel) | M vs uniform |
|---|---|---|---|---|---|---|
| 2020 FEW (3-max) | 11 (11) | 1.25 | 3.24 | 0.86 | −0.13 [−0.19, −0.06] | −1.51 [−1.61, −1.41] |
| 2020 MME | 10 (10) | 1.22 | 3.08 | 0.89 | −0.11 [−0.18, −0.04] | −1.58 [−1.67, −1.50] |
| 2026 SE | 6 (2) | 1.17 | 4.10 | 0.79 | −0.24 [−0.37, −0.18] | −1.19 [−1.34, −1.13] |
| 2026 HS | 5 (1) | 1.44 | 5.08 | 0.62 | −0.23 n/a | −1.02 n/a |
| 2026 MME | 1 (1) | 0.94 | 3.42 | 0.85 | −0.19 n/a | −1.36 n/a |

**What feeds the model.**
- Lock-time projections (game-day inactives, DECISIONS #54) cut SE MAE_rel from 4.20 to 4.09. On W14 alone they cut our MAE against the actuals by 0.4 pp.
- Lock-time news layer on its own: CRPS −1.9% across 82,672 player-games 2017–26, CI [−0.052, −0.042].

**Vs the reference site, W14 only.** These are their 73 players, a benchmark and never training labels. The CI is a player bootstrap on ONE slate, so it is weak evidence.

| Segment | Our MAE | Ref MAE | Δ | Spearman ours / ref |
|---|---|---|---|---|
| SE | 5.60 | 5.09 | +0.51 [−0.20, +1.23] | 0.56 / 0.69 |
| HS | 6.66 | 5.44 | +1.22 [+0.57, +1.88] | 0.48 / 0.68 |
| MME | 4.33 | 4.40 | −0.07 [−1.30, +1.13] | 0.69 / 0.68 |

**Known failure: chalk.** Players with ≥ 20% actual ownership average 37–40% in 2026 (27% in 2020). We predict 15–17%.
- Biggest W14 SE misses: Monangai 56 vs 4 and Vaki 53 vs 2. Both were cheap backups whose starter was inactive, and both still miss after the news layer bumped their projections.
- Next: St. Brown (42 vs 22), Tate (44 vs 14) and Hubbard (42 vs 21).
- The field's chalk is a property of whole lineups (salary relief) that a per-player softmax can't capture (DECISIONS #55). This is the Phase 6 field simulator's main target.

**What this can't tell us yet.** 2026 has only 2 slates, and the 2020 fields differ (2020 chalk is lower). HS and 2026 MME have one slate each. The segment differences are fitted as one temperature each, and τ ranges 14.7–17.0, so the segments differ little in this model.

## 2026-12-15 — Phase 6: field simulator, contest EV engine, lineup selection
**Headline: the pipeline works end to end, and real-field checks pass in aggregate. The EV it reports for OUR lineups is still overstated, so treat it as a ranking signal, not a forecast.**

### The field knows more than our projections (DECISIONS #59)
| Test | 2020 (11–13 slates) | 2026 (2 slates) |
|---|---|---|
| Our projection's miss vs log(actual / predicted own) | +2.09 pts per log-unit [1.72, 2.49] | +1.08 [1.03, 1.21] |
| Players owned ≥ 2× our prediction: actual − projection | +3.73 (n = 210) | +2.70 (n = 46) |
| Same, using our PREDICTED own (pre-lock) | 0.00 | −2.0 (n = 405) |

Optimizer lineups vs the average real entry, 16 slates:
- predicted edge +17.4 pts;
- realized edge +4.5;
- ratio 0.26, CI [−0.01, 0.53].

Three-quarters of the edge our projections claim is illusory. The field model charges for this with the public-view shock.

### Field-generator calibration
**Ownership vs the actual field** (W14 SE, projection-optimizer generator, σ = 0.12):

| Metric | Sim | Real |
|---|---|---|
| FLEX RB / WR / TE | 65 / 26 / 8% | 69 / 25 / 7% |
| Duplicates | 4.8% | 7.7% |
| Exactly $50k | 47% | 51% |
| QB + ≥2 stack | 38% | 38% |
| Bring-back | 79% | 82% |
| Chalk ≥ 20% | 34% | 41% |

The softmax alone gets the chalk at 13%.

**Final ownership-mode generator (#60).** Strength under our projections matches the real fields to within 1–3 pts on 4 slates.

| Real entries under the model, by generator | W13 | W14 | Fair |
|---|---|---|---|
| Projection field | +335% | — | −11% |
| Ownership mode, no info shift | +14% | +72% | −11% / −10% |
| Ownership mode, info shift | −23% | +3% | −11% / −10% |

**Top-rank tail (#61).** Fixed P(win) inflation from N < M; the Milly went from +6,756% to −22%.

**Simulated vs real tails, W13 / W14.** The real values fall inside the simulated 10–90% ranges.

| | W13 sim median | W13 real | W14 sim median | W14 real |
|---|---|---|---|---|
| Cash line | 147 | 136 | 151 | 167 |
| Top-1% | 180 | 174 | 185 | 204 |
| Winning | 190 | 188 | 196 | 225 |

### EV calibration on real entries (`contest_ev_calibration`; 11 contests, 2 slates; 21,231 entries)
**By predicted-EV quintile within each contest:**

| Quintile | Predicted ROI | Realized ROI |
|---|---|---|
| Q1 | −67% | −41% |
| Q2 | −46% | −11% |
| Q3 | −30% | −34% |
| Q4 | −10% | −13% |
| Q5 | +29% | +49% |

- Spearman(predicted EV, realized payout) by contest: W14 0.25–0.42, W13 −0.06 / −0.09.
- Real entries are rated −22% on average against a fair −10%.
- Read: there is a ranking signal, but it rests on one good slate and one null slate.

### Replay of our picks (`dfs backtest contests`; holdout-sim EV; 12 contests, 2 slates)
| Contest | Type | Our entries | Predicted ROI | Realized | Our best / cash line |
|---|---|---|---|---|---|
| W13 $150K Red Zone | SE | 1 | +56% | −100% | 128.0 / 136.2 |
| W13 $400K Spy | SE | 1 | +82% | −100% | 124.0 / 139.6 |
| W14 $50K Red Zone | SE | 1 | +108% | −100% | 154.8 / 167.5 |
| W14 $125K Red Zone | SE | 1 | +138% | −100% | 154.8 / 168.9 |
| W14 $150K Spy | SE | 1 | +149% | −100% | 154.8 / 164.1 |
| W14 $400K Spy | SE | 1 | +120% | −100% | 137.1 / 167.4 |
| W14 Thunderdome $5,300 | HS | 1 | +71% | −100% | 154.8 / 162.8 |
| W14 Luxury Box $1,500 | HS | 2 | +86% | −100% | 154.8 / 173.3 |
| W14 Facemask $555 | HS | 5 | +96% | −69% | 170.3 / 159.9 |
| W14 Fourth Down $4,747 | HS | 5 | +90% | −66% | 174.2 / 166.5 |
| W14 Field General $444 | HS | 5 | +148% | −69% | 170.3 / 165.9 |
| W14 Milly $25 | MME | 5 | −22% | +4% | 181.9 / 163.5 |

Fees $37,605; predicted EV $71,779; realized $9,680.

- **What this says:** almost nothing about edge. That needs about 100+ contest-slates, and this is 2 slates with correlated outcomes.
- **What it does say:** predicted ROIs of +55–150% for our picks are far above anything the real-entry calibration supports (the best real quintile is +29% predicted, +49% realized). Until replays over many slates say otherwise, assume our EV is overstated.

### Known gaps (in order of how much they likely inflate our EV)
1. Remaining projection overconfidence for the specific lineups we pick: contrarian, high ceiling, where the model's tails are least tested.
2. Simulated fields have almost no duplicates (0.1% vs 2–8%), so chalky picks look better than they are.
3. Mega contests (M/N > 20): top-prize EV relies on tail extrapolation.
4. Strategy replay needs the 2020 contests too. They have real fields but no payout tables; use templates. Next step.

## 2026-12-15 — Strategy back-test vs REAL fields (DECISIONS #62)
13 slates (2020 W5–17 except W7 and W13, plus 2026 W13–14). Picks use pre-lock information only. Payouts follow the $50 SE template.

**Picked strategies.** ROI with 95% CI from bootstrapping slates. Each strategy has ONE lineup per slate, so this is a lottery.

| Scenario | ev_max | ev_max_no_info | proj_max | p90_max | best-mean candidate | 3-max greedy EV | 3-max top mean |
|---|---|---|---|---|---|---|---|
| SE-1000 | +845% [−99%, +2,307%] | +852% | +2% [−69%, +87%] | +287% | −14% | — | — |
| SE-4000 | +194% [−100%, +783%] | +217% | +1% | +215% | −15% | — | — |
| 3max-2000 | — | — | — | — | — | +214% [−75%, +608%] | +306% [−54%, +819%] |

- ev_max's total comes from two first-place finishes: 2020 W10 and W11.
- Predicted ROI of the picks was +84% to +149%.
- **Verdict:** uninformative; this needs hundreds of slates.

**Candidate-level test.** 19,497 lineups × 13 slates. Within each slate, lineups are ranked by predicted EV or by mean projection, split into quintiles, and paid against the real field.

| Quintile | By EV: predicted | By EV: realized [CI] | By mean: predicted | By mean: realized [CI] |
|---|---|---|---|---|
| Q1 | −49% | −40% [−66, −2] | −43% | −51% [−64, −34] |
| Q3 | −11% | +7% | −9% | −4% |
| Q5 | +43% | +21% [−41, +93] | +31% | +31% [−25, +93] |

(SE-1000; SE-4000 is similar.)

- **Ranking.** Top-EV quintile minus top-mean quintile: −10 ROI pts [−39, +21]. EV ranking was better on 6 of 13 slates. **The field and ownership modeling adds no detectable value over ranking by projected points.** Median per-slate Spearman: about 0.11 for EV and 0.16 for mean.
- **Aggregate calibration.** It is OK: all candidates, predicted −7%, realized −6% [−40%, +34%].
  - 2020 (soft $3–5 nickel fields): predicted −8%, realized 0%.
  - 2026 ($100 SE fields): predicted −4%, realized −41% [−51%, −30%]. Those fields are much stronger than the model's field. With 2 slates this could be luck, but it agrees with the Phase 6 replay.
- **Read.** The projections produce lineups that roughly hold their own against soft fields, but nothing here shows an edge. The EV layer (ownership, leverage, public-view) is calibrated on average but does not yet rank better than plain projections. The best upgrade is probably the projections themselves, not the contest machinery.

**Sample warning.** 13 slates and 1 real contest per slate, scored with a template payout table. Every CI above includes "no edge" and "big edge". This is far short of the ~100 contest-slates CLAUDE.md asks for.

## 2026-12-16 — Projection improvement: diagnosis + consensus with Sleeper/Rotowire (DECISIONS #63)
**Diagnosis first.** Can a pre-lock feature, via a walk-forward linear correction, fix the lock-time M1 errors? Shown as % MSE change, 2018–26, players with mean ≥ 4, week-cluster CIs:

| Candidate feature | Best position result |
|---|---|
| Short (2-week half-life) minus long (6-week) target, carry, snap, DK-point form | 0 ± 0.2% |
| Air-yards share, air − target share, WOPR | 0 ± 0.2% |
| Model's own recent misses (residual momentum) | −0.1% [−0.5, +0.2] |
| Wind, temperature | −0.2% [−0.4, +0.1] (WR) |
| All jointly | WR −0.6% [−0.9, −0.2]; others 0 |

Verdict: the GBM already extracts what public box scores hold.

**Tail shape.** Upper tails vary by environment. For QB, WR and TE, the >p90 rate is 7.7–8.9% in low-implied games and 10.2–10.9% in high-implied ones. Rushing QBs: 11% vs 8%. But a walk-forward conditional tail-width model made quantile loss worse: +1.1% [+0.8, +1.4]. Rejected.

**Independent public projection.** Sleeper/Rotowire, 2018+. Walk-forward by season; distributions use the consensus's own error pools. Run `cons-20261216T040553Z-8bba78`.

| Position (2020+) | n | CRPS lock → consensus | Change |
|---|---|---|---|
| All (stored players) | 61,956 | 2.375 → 2.302 | −3.1% |
| DK-priced only | 23,713 | 2.426 → 2.356 | −2.9% [−3.5, −2.3] |
| QB | 9,359 | 2.407 → 2.230 | −7.3% |
| RB | 14,648 | 2.390 → 2.302 | −3.6% |
| WR | 21,469 | 2.612 → 2.560 | −2.0% |
| TE | 12,836 | 1.745 → 1.712 | −1.9% |
| DST | 3,644 | 3.053 → 3.046 | −0.2% (priced: −1.1%) |

- **Every season improves:** 2020 −3.6%, 2021 −2.1%, 2022 −2.6%, 2023 −2.7%, 2024 −2.9%, 2025 −4.1%, 2026 −3.5%.
- **Calibration:** the >p90 rate is 7.3–10% by position (target 10%). 80% intervals cover 88%, the same as the lock layer before this change: lock-time intervals are a little wide at the bottom (<p10 is about 3–5%). That predates this change; tracked.
- **Leakage audit (#63):** no sign of contamination or post-lock information.
- **Ownership walk-forward on consensus projections, MAE_rel:**

| Segment | Before | After |
|---|---|---|
| 2020 FEW | 3.24 | 3.14 |
| 2020 MME | 3.08 | 2.97 |
| 2026 SE | 4.10 | 3.85 |
| 2026 HS | 5.08 | 4.74 |
| 2026 MME | 3.42 | 3.01 |

Predicted ownership for chalk players also rose from about 15% to about 17%.

### Strategy back-test re-run on consensus projections (v2; v1 kept as `strategy_*_v1`)
Same 13 slates (2020 ×11, 2026 ×2), seed 7, 6,000 sims, R = 300 real-field subsamples. The fields are regenerated and the candidate pools change, so v1 → v2 is not a pure projection-only comparison.

**Candidate level** (`strategy_ev_calibration`, about 19.5k candidates per scenario; CIs from a slate bootstrap):

| | v1 SE-1000 | v2 SE-1000 | v1 SE-4000 | v2 SE-4000 |
|---|---|---|---|---|
| All candidates: predicted → realized ROI | −7% → −6% | −22% → −2% | +2% → −3% | −15% → +1% |
| 2026 ($100 SE fields): predicted → realized | −4% → −41% [−51, −30] | **−21% → −21% [−29, −14]** | +5% → −41% | **−14% → −16% [−26, −6]** |
| 2020: predicted → realized | −8% → 0% | −22% → +2% | +1% → +4% | −15% → +4% |
| Per-slate Spearman, realized vs EV / vs mean | 0.083 / 0.096 | 0.086 / 0.110 | 0.078 / 0.093 | 0.080 / 0.107 |
| Top EV quintile minus top mean quintile (ROI pts) | −10 [−42, +21] | −9 [−31, +11] | −9 [−48, +33] | −16 [−44, +7] |
| EV quintile Q1 → Q5 realized | −40% → +21% | −46% → +28% | −33% → +24% | −43% → +26% |

- **2026 calibration is fixed.** The −37-point gap between predicted and realized on the real $100 SE fields is gone: predicted and realized now agree within the CI. The 2026 candidates also lose about half as much (−41% → −21%). The cause is most likely that the consensus projections (QB starters in particular) are much closer to what the field knows.
- **EV ranking is weaker than mean ranking.** With consensus projections, ranking candidates by EV is still not better than ranking by mean (−9 / −16 pts, both CIs cross 0, EV better on 7 of 13 slates). EV does separate the bottom quintile from the rest. The extra EV term (ownership/leverage) has not shown value on these 13 slates.
- **2020 predictions are now too low** (−22% predicted vs +2% realized). The 2020 fields are "FEW" contests with a proxy payout template, so this is weak evidence.

**Pick level** (one lineup or portfolio per slate; this is lottery-like, and n = 13 is far below the ~100 contest-slates needed to call an edge):

| Scenario | Strategy | v2 ROI [slate-bootstrap 95% CI] | Slates in the money |
|---|---|---|---|
| SE-1000 | ev_max | +776% [−71%, +2,423%] (driven by one big finish) | 5 |
| SE-1000 | proj_max | +0% [−81%, +93%] | 4 |
| SE-4000 | ev_max | −54% [−100%, −7%] | 3 |
| SE-4000 | ev_max_no_info | +98% [−39%, +310%] | 6 |
| 3max-2000 | ev_greedy | +251% [−59%, +838%] | 3 |
| 3max-2000 | mean_topk | +409% [+7%, +1,076%] | 7 |

The rankings between strategies flip between v1 and v2 and between field sizes. That is what noise looks like at n = 13. Nothing in this table supports choosing one strategy over another.

**Live path smoke test (2026 W15, Tuesday):**
- `dfs ingest sleeper --live` and `dfs project` ran, giving run `proj-20261216T055552Z-34b7f0`.
- Sleeper matched 537 of 549 players. Correlation between the consensus and the model mean is 0.95–0.99 by position.
- Two bugs found and fixed:
  1. A timestamped snapshot's `.meta.json` sidecar was picked as the data file. A regression test now covers this.
  2. `player_projection` lacked the new columns; `_persist` now adds them.
- The fix needed a second live request, so W15 now has two snapshots.

## 2026-12-16 — Does the ownership/leverage part of EV earn its place? (DECISIONS #64)
**Setup.**
- 13 real-field slates (2020 ×11, 2026 ×2), seed 7, 6,000 sims.
- 3,000 candidates per slate: 1,000 plain, plus 1,000 each with an ownership fade of 1.5 and 3 pts per log-unit.
- Realized payouts come from 100 real-field subsamples on the SE template.
- "Model n=13" is the range the model itself predicts for this same 13-slate test (200 pseudo-realities per slate, 500 draws).
- Reproduce with `dfs backtest leverage-report` (table `leverage_candidates`, pseudo payouts in data/sims/leverage/).

**Player level (consensus projections; #59 method):**
- Projection miss per log-unit of ownership surprise: 2020 +1.37 [1.01, 1.74] (lock projection: +1.45); 2026 +0.45 [0.36, 0.62] (lock: +0.51).
- The consensus absorbs little of the crowd's information. The EV engine uses 1.5.
- Our predicted ownership carries no signal in 2020 (−0.07) and a small one in 2026 (+0.19).

**Lineup level: slope of realized payout on parts of predicted EV (pooled, slate fixed effects, ROI units)**

| Term | SE-1000 real [slate CI] | SE-4000 real | Model (large n) | Model n=13 range | Share of model runs ≤ real |
|---|---|---|---|---|---|
| Points part of EV (own distribution) | 1.13 [0.50, 2.03] | 0.97 [0.40, 1.91] | 1.05 / 1.06 | 0.3 – 3.1 / 0.3 – 4.2 | 0.71 / 0.61 |
| Field part of EV | −0.59 [−2.33, 1.05] | −0.33 [−2.05, 1.08] | 0.78 / 0.74 | −0.55 – 2.67 / −0.52 – 2.95 | 0.03 / 0.05 |
| Lineup log-own, holding points fixed | −0.08 [−0.22, 0.05] | −0.08 [−0.22, 0.06] | +0.01 / +0.02 | −0.13 – 0.13 / −0.14 – 0.15 | 0.09 / 0.11 |
| Info adjustment (EV at 1.5 − EV at 0) | **−2.15 [−3.56, −0.53]** | **−2.16 [−3.55, −0.57]** | 0.99 / 0.98 | −0.95 – 5.5 / −1.1 – 5.1 | **0.000 / 0.006** |

- The info-adjustment slope is −2.4 in 2020 and −1.2 in 2026, and negative on 8 of 13 slates. Leaving one slate out gives −1.6 to −2.4.

**Top-decile realized ROI by ranking (difference from ranking by mean, slate-bootstrap CI)**

| Rank by | SE-1000 | SE-4000 | Model's expected gain over mean |
|---|---|---|---|
| mean | +55% | +62% | 0 |
| EV, info 0 | +1 pt [−32, +33] | +1 [−38, +45] | +17 / +23 (n=13 range −26 to +174) |
| EV, info 0.75 | −1 [−31, +30] | +4 [−32, +47] | +19 / +26 |
| EV, info 1.5 (current) | −10 [−37, +17] | −4 [−39, +35] | +20 / +27 |

**Ownership-fade candidate groups (realized vs predicted ROI)**

| Fade | SE-1000 predicted → realized [CI] | SE-4000 |
|---|---|---|
| 0 | −21% → 0% [−29, +38] | −13% → +1% |
| 1.5 pts/log-own | −35% → −17% [−40, +10] | −28% → −13% |
| 3 | −60% → −49% [−66, −29] | −57% → −47% |

**Predicted ROI level of the fade-0 candidates at each info setting**

| Info setting | 2020 predicted | 2026 predicted |
|---|---|---|
| 0 | +27% / +41% | +39% / +54% |
| 0.75 | 0% / +10% | +7% / +18% |
| 1.5 | −22% / −14% | −17% / −10% |
| Realized | +2% / +2% | −15% / −8% |

**Verdict.**
- The points side of EV is right.
- The ownership side has not earned its place. Its crowd-information penalty ranks contrarian lineups in the wrong direction, and the evidence for this is strong even at n = 13.
- Nothing beats ranking by mean. The model says 13 slates could not show its expected edge anyway.
- The shift is still needed to get the ROI *level* right, so the fix is a redesign, not deletion (see #64 options).

**Change made (user decision, #64 option 1):** lineups are now chosen against fields without the info shift. Reported EV/ROI keep it.
- Smoke test: `dfs optimize --season 2026 --week 14 --entries 3 --source historical` ran end to end (run `opt-20261216T175859Z-5c6b91`).
- The run shows `ev_rank` (no-info EV, the basis of the choice) at about $55 per entry, next to the info-aware `ev` of $29–38.
- Earlier rows of `contest_replay`, `strategy_backtest` and `optimize_lineup` were made under the old rule.

## 2026-12-16 — Field strength instead of the info shift (#65)
Commands: `dfs backtest leverage` (13 slates × 3,000 candidates, sorted pools), then `dfs backtest strength-report`.

**Real field vs our simulated SE field, both scored on actual DK points (real minus simulated, 13 slates):**

| point of the score distribution | mean | SD across slates | 2020 (11) | 2026 (2) |
|---|---|---|---|---|
| mean | +3.8 | 6.1 | +3.0 | +8.6 |
| p90 | +3.7 | 7.4 | +3.0 | +7.5 |
| p99 | +1.8 | 6.7 | +1.2 | +5.3 |
| p99.9 | +0.3 | 6.7 | +0.6 | −1.6 |

Our simulated fields project 1.6 pts *higher* than the real field.

**Predicted vs realized ROI (SE-1000; fade = pts per log-unit of predicted ownership removed when generating candidates):**

| fade | realized [95% CI] | shift 1.5 | strength 0 | LOO gap_mean | **LOO gap_q90** | LOO gap_q99 |
|---|---|---|---|---|---|---|
| 0 | +10% [−22, +55] | −22% | +24% | −6% | −6% | +9% |
| 1.5 | −16% [−34, +8] | −36% | +3% | −22% | −22% | −10% |
| 3 | −56% [−67, −44] | −60% | −35% | −51% | −51% | −43% |

SE-4000 shows the same pattern. Mean absolute level error: shift 0.15, strength 0 0.27, q90 0.07, q99 0.13. The level the realized ROI implies is a strength of 1.7 [0, 6.4] (SE-1000) and 2.5 [0, 7.0] (SE-4000).

**Slopes of realized payout (strength at LOO gap_q90; the model expects about 1 for the points part and about 0.8 for the field part):**

| | points part | field part | model 13-slate range, field part |
|---|---|---|---|
| SE-1000 | 1.06 [0.58, 1.74] | +0.22 [−0.67, +1.13] | −0.60 to +2.46 |
| SE-4000 | 0.90 [0.39, 1.62] | +0.31 [−0.33, +1.26] | −0.46 to +2.89 |

The shift mode (#64) gave a field part of −0.59 and an info adjustment of −2.15, both outside the model's range.

**Ranking.** Top-decile realized ROI, ranked by EV minus ranked by mean:

| | strength q90 | shift | model expects | model 13-slate range |
|---|---|---|---|---|
| SE-1000 | −8 [−50, +33] | −12 | +19 | −30 to +136 |
| SE-4000 | −4 [−60, +52] | −14 | +26 | −48 to +188 |

**Verdict.** Adopted (#65: `info_mode="strength"`, `strength_mu=3.7`). Strength mode halves the level error and removes the wrong-sign field effect. It shows no ranking edge over mean projection: the n = 13 evidence is weak in both directions.

### Strategy back-test re-run in strength mode (v3; shift-era v2 kept as `strategy_*_shift`)
Same 13 slates, seed 7, 6,000 sims, R = 300. Pools are now sorted, so the candidate sets differ from v2. Realized numbers move with them, as much as the CIs allow.

**Candidate level** (about 19.5k candidates per scenario):

| | v2 shift, SE-1000 | **v3 strength, SE-1000** | v2 shift, SE-4000 | **v3 strength, SE-4000** |
|---|---|---|---|---|
| All: predicted → realized | −22% → −2% | **−6% → +6%** [−22, +46] | −15% → +1% | **+4% → +8%** [−21, +48] |
| 2020: predicted → realized | −22% → +2% | −6% → +8% | −15% → +4% | +4% → +7% |
| 2026: predicted → realized | −21% → −21% | −4% → −3% [−15, +10] | −14% → −15% | +5% → +15% [−1, +30] |
| Per-slate Spearman (median), realized vs EV / vs mean | 0.107 / 0.137 | 0.112 / 0.151 | 0.086 / 0.134 | 0.105 / 0.149 |
| Top EV quintile minus top mean quintile (ROI pts) | −9 [−32, +10] | −4 [−50, +39] | −16 [−44, +6] | +1 [−67, +65] |

**By EV rank band** (strength mode; predicted → realized [slate-bootstrap CI]):

| | top 1% | 1–5% | 5–20% | 20–50% | bottom 50% |
|---|---|---|---|---|---|
| SE-1000 | +94% → +140% [−6, +320] | +59% → +26% | +28% → +52% | +3% → +23% | −28% → −21% |
| SE-4000 | +129% → +136% [−17, +359] | +80% → +39% | +43% → +45% | +13% → +32% | −22% → −21% |

In shift mode the top 1% was predicted +73% / +104% and realized +33% / +49%.

- **Level.** Strength mode closes the 2020 gap: 14 / 3 pts against 24 / 19 under the shift. It keeps 2026 about right (1 / 10 pts against 0 / 1).
- **No sign of a winner's curse at the top.** The top EV percentile realizes at least what it predicts. The CIs are wide.
- **Ranking: still no edge over mean projection.** The Spearman correlation is higher for mean, and the top-quintile difference is about 0 with ±50-pt CIs.

**Pick level** (one lineup or portfolio per slate; a lottery at n = 13):

| Scenario | Strategy | v3 ROI [CI] | Predicted | v2 ROI |
|---|---|---|---|---|
| SE-1000 | ev_max | −12% [−73, +54] | +110% | +776% |
| SE-1000 | ev_max_no_info (field with no edge) | −12% | +112% | +20% |
| SE-1000 | proj_max | 0% [−81, +95] | +68% | 0% |
| SE-4000 | ev_max | −15% [−77, +62] | +142% | −54% |
| SE-4000 | proj_max | −3% | +83% | −3% |
| 3max-2000 | ev_greedy | +8% [−66, +112] | +115% | +251% |
| 3max-2000 | mean_topk | +8% [−86, +147] | +61% | +409% |

- The v2 "+776%" came from one first place that disappeared when the candidate set was re-drawn. That is how much a single pick per slate is a lottery.
- Strength shifts the EV *level* but barely changes which lineup is top: ev_max and ev_max_no_info pick nearly the same lineups.
- The picks' predicted +110–140% is far above their realized −12% to −15%. It is consistent with the top-1% band above, given that each pick is one lottery ticket per slate. Do not read the pick prediction as a forecast.

### Replay of our picks re-run in strength mode (`dfs backtest contests`; shift-era kept as `contest_replay_shift`, `contest_ev_calibration_shift`)
**Our picks** (12 contests, 2 slates; the picks changed because the candidate sets were re-drawn):
- Fees $37,605; predicted EV $69,236 (shift: $71,779); realized $36,390 (shift: $9,680).
- The realized gain is the $4,747 Fourth Down 5-entry: +39% now against −66% before. That is a different set of lineups, so it is luck, not evidence.
- Predicted ROI per contest is +60% to +104% (HS/SE), against 4 of 12 contests in the money.

**EV calibration on the real entries** (the same 21,231 entries in both runs; only the predictions changed):

| | shift: predicted → realized | **strength: predicted → realized** |
|---|---|---|
| SE (17,804 entries, 6 contests) | −26% → −10% | **+9% → −10%** |
| HS (3,427 entries, 3 contests) | −17% → −9% | **+24% → −9%** |
| Top 5% by predicted EV | +64% → +75% | +94% → +3% |
| 5–20% | +24% → +131% | +61% → −17% |
| 20–50% | −10% → −16% | +33% → +36% |
| Bottom 50% | −47% → −55% | −9% → −36% |

- **On the 2026 $50–$5,300 fields, strength 3.7 overstates the level by 19–33 pts.** The shift understated it by 8–16 pts.
- This agrees with the measured 2026 gap: real minus simulated is +7.5 at p90 and +8.6 at the mean, against the 3.7 pooled over 13 slates, which are mostly 2020 nickel fields.
- **Ranking on these 2 slates is worse under strength.** The top 5% of real entries by strength-EV realized only +3%.
- These are 2 slates. The outcomes of all entries in a slate are correlated, so this is close to 2 data points.

**Memory fix.** The replay was killed twice (exit 137) on the $25 Milly.
- Cause: it scored all 117,647 real entries × 10,000 sims (about 9 GB) for a calibration row it then discarded, because the cap is 5,000 entries.
- Fix: the size check now comes first.
- Also, `ranking_sim()` reuses the reporting sim when no field carries a shift. That is always the case in strength mode, so it saves one ContestSim per contest in `optimize`, late swap and the replay.
- The run took 290 s, against 1,674 s for the killed attempt.



**Reproducibility.** Pools are now sorted by player_id. Runs before this are not bit-reproducible (see #65).

**Smoke test.** `dfs optimize --season 2026 --week 14 --entries 3 --source historical` ran end to end (run `opt-20261216T205523Z-9b6a77`).
- `ev` equals `ev_rank` now, at $36–39 per $20 entry; the portfolio ROI estimate is +85%.
- This is the EV of the 3 best of 1,499 candidates, scored against one assumed field strength. Read it as a ranking score, not a forecast. Across the back-test, plain candidates realized +10% [−22, +55].
- `tests/test_pool.py` checks that pool order is deterministic (it needs the warehouse).


## 2026-12-16 — Field strength by stakes (#66)
**Real-field lead over our simulated field at p90, actual DK points, per 2026 contest** (own-segment field):

| Slate | $25 MME | $50 SE | $100 SE | HS $444 / $555 / $4,747 | tiny HS $1,500 (67) / $5,300 (24) |
|---|---|---|---|---|---|
| W13 | — | +0.8 | +2.4 | — | — |
| W14 | +11.6 | +13.7, +14.7 | +11.8, +12.6 | +13.1 / +13.5 / +10.0 | +19.8 / +3.7 |

Fields of different type and stakes within one slate lead by about the same amount, so the slate effect dominates. The 2020 low-stakes 3-max fields lead by +3.0 on average (11 slates, SD about 7).

**Predicted ROI of ALL real entries vs strength** (2026, ≤5,000-entry contests, actual payouts, fee-weighted; realized about −10% = rake):

| | realized | strength 0 | 3.7 | 5 | 7 | 10 |
|---|---|---|---|---|---|---|
| SE (6 contests) | −9.7% | +52% | +9% | −3% | −19% | −38% |
| HS (5 contests) | −9.3% | +65% | +24% | +12% | −4% | −25% |

The break-even strength is about 5.8 (SE) and 6.6 (HS). By slate: W13 about 4.5–5, W14 about 6.4–8.4.

**Our plain candidates, 2026** (leverage run, fade 0, template payouts against real-field subsamples): predicted at strength 0 / 2 / 4 / 6 / 8 = +28 / +10 / −6 / −20 / −32% (SE-1000), against realized +9%, which implies a strength of about 2. SE-4000 implies about 1.

**Adopted:** 3.0 below $20 (or unknown fee), 7.0 at $20+.

**Re-runs:**
- Replay of our picks: predicted $55,351 against realized $36,350 on $37,605 of fees.
- Strategy back-test candidate level: 2020 −1% → +8% (SE-1000), +9% → +7% (SE-4000); 2026 −27% → −3%, −20% → +15%.
- Ranking is unchanged: per-slate Spearman EV 0.11 vs mean 0.15.

**Unresolved:** our lineups vs the real field (see #66). New command `dfs backtest strength-breakeven` (table `field_strength_breakeven`) recomputes the break-even strength per contest. Run it weekly once the standings CSVs are in.

**First run of `dfs backtest strength-breakeven`** (2026 W13–14, 11 contests ≤5,000 entries; the $25 Milly is skipped):
- Per contest: 4.7–7.6. The tiny $1,500 Luxury Box gives 4.8.
- Per slate: W13 4.8, W14 6.9. The mean of 5.9 is slightly below the configured 7.0.
- 7.0 is kept as the conservative end, because our own candidates imply less (about 1–2).
