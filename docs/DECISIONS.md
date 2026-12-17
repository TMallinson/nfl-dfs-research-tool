# Decisions log

Format: date — decision. **Why.** Alternatives considered.

## 2026-12-13 (Phase 0)

1. **Python 3.12 via uv**, pinned with `requires-python = ">=3.12,<3.13"`. The system Python is 3.13, and CLAUDE.md specifies 3.12, so uv manages the interpreter. Alternative: run on 3.13. Rejected, because some sim/ML wheels (Numba, PyMC) lag new Pythons.
2. **Deployment: local only (macOS)**, chosen by the user. FastAPI + Vite on localhost, DuckDB file on disk, no auth.
3. **DK workflow features:** build **late swap**. Do **not** build DK bulk-upload CSV export for now (user's choice).
4. **No scripted access to DraftKings.** www.draftkings.com/robots.txt disallows `/lineup/` (which covers `getavailableplayerscsv`), `/contest/`, `/draft/` and `/contests/gamecenter/`. api.draftkings.com returns an Akamai 403 to non-browser clients, and the Terms of Use page also 403s to automated fetches, so we could not read it. Golden rule 4 applies. Salaries, contest metadata and payouts come only from **user exports**: DKSalaries.csv, standings CSVs, entry history, or JSON pages the user saves from their own browser. Alternative: request the draftables endpoint with a browser-like client. Rejected, because that would be evading bot protection.
5. **Teams, opponents and games for contest analysis come from nflverse** (weekly rosters for the contest week, plus schedules). These are free and CC-BY 4.0. With them, stacks and bring-backs can be computed without DK salary data.
6. **Main-slate definition:** regular-season **Sunday games with kickoff 13:00–16:59 ET** (1:00, 4:05, 4:25 and 4:30). *Revised the same day:* the first version (any Sunday game before 17:00) wrongly included 9:30am London games. The revised window matches all 59 DK main-slate files from 2020–2024 exactly. This gives 11 games for 2026 W13, which matches the 22 and 21 DSTs drafted in the two contests. Revisit for weeks with Saturday or international games.
7. **DK contest-standings player block is keyed by (player, roster slot)**, not by player. "Roster Position" is the slot drafted into, so a player can have both an RB row and a FLEX row. A player's total ownership is the sum over slots. DK omits a few tiny second-slot rows (≤0.12%), so **the lineups are the source of truth** for ownership. %Drafted is computed over the entries present in the CSV (verified to ±0.005pp). CLAUDE.md has been corrected to match.
8. **Points are rounded to 2 dp** before ties and ranks are computed (DK floats carry noise like 196.87999). With rounding, ranks reproduce exactly. The raw value is kept as `points_raw`.
9. **Duplicate lineup = the same 9 players**, whatever the slot assignment (FLEX vs RB). This is DK's prize-splitting notion. Alternative: slot-aware keys. Those would undercount dupes.
10. **Long snappers count as TE-eligible.** DK lists them at TE (each W13 contest had one at $2,500 min price), so nflverse `LS` maps to TE. Alternative: manual overrides per name. Rejected, because the rule generalizes.
11. **DK position of a player** = the non-FLEX slot they were drafted into in our contest files. If they only appeared at FLEX, fall back to the nflverse position family (FB→RB, LS→TE). Once a DKSalaries.csv exists, its Position column takes over.
12. **Name resolution order:** override file, then exact name, then normalized key (accents, punctuation and Jr./Sr./II–V stripped), then fuzzy match (WRatio ≥ 92, logged for review). Unresolved names are reported, never dropped. W13 resolved 205/205 with 0 fuzzy matches.
13. **Warehouse is derived data.** Ingest is idempotent per contest (delete and insert inside a transaction). If a table's schema changes, ingest fails loudly instead of migrating: delete `data/warehouse.duckdb` and re-ingest from the raw and user files.
14. **Raw-layer caching:** nflverse pulls are written once per snapshot date to `data/raw/nflverse/<date>/` with a `.meta.json` sidecar. A past snapshot is never refetched. `data/raw/` and the warehouse are gitignored.
15. **Reference screenshots stay in `data/reference/reference_screenshots/`.** They were not moved. CLAUDE.md and the spec now point there.
16. **ruff:** E501 is ignored (the formatter owns wrapping) and so is B008 (Typer's documented `Option()` default style).

### Same day, after the user's answers
17. **Field-size scope is ~500–5,000 entries** (user). CLAUDE.md is updated. Every contest stores `contest_size`, `entries`, `fill_rate`, `entry_fee`, `prize_pool` and `effective_rake`. The field simulator and EV engine must be validated across that whole range: small fields mean fewer duplicates, flatter payouts and a smaller share of first place. Ownership models get field size and stakes as covariates once n allows it.
18. **Contest metadata lives in `data/user/contests/contest_info.csv`**, because the standings CSV lacks it. W13: 198394732 is "NFL $400K Spy [$100K to 1st, Single Entry]" with 4,444 max entries and 4,342 actual (97.7% fill). 198394736 is "NFL $150K Red Zone [Single Entry]" with 3,409 max and 3,380 actual (99.1% fill). Entry fees are still unconfirmed: prize pool ÷ size suggests about $100 and $50.
19. **Stakes tiers (provisional):** low < $20 ≤ mid < $100 ≤ high. "HS" ownership samples are the high tier. This is a judgment call; revisit when we have more contests. Alternative: a dollar threshold of $300+. Rejected for now, because the user's games run up to about $100.
20. **Historical DK salaries.** `dfs.staging.hist_salaries` builds `dk_salary_hist` (main slate only). For each season and week it uses, in priority order:
    1. a DK CSV whose games exactly equal the nflverse main slate;
    2. a DK CSV with extra games, filtered down to the main-slate games;
    3. RotoGuru's "all-week" salaries, filtered to main-slate teams.
    
    Season and week come from Game Info dates joined to nflverse schedules, never from file names. That catches mislabelled files: pureslurp's `2022/Week2/DKSalaries-Week2.csv` is really 2021 Week 2. GitHub files are pinned by commit SHA.
21. **RotoGuru use:** it has no robots.txt, no ToS page, and its footer says "All rights reserved". We fetch each week once, 2 s apart, cache the raw HTML, use it only for private research, and never redistribute it. The user approved using "whatever you can find" for prior salaries. The same private-use rule applies to pureslurp, which has no licence.
22. **Canonical team codes = current franchise abbreviations** (LA, LV, LAC, JAX). nflverse keeps historical codes (STL, OAK, SD) in old seasons, so `nflverse.load` maps them on read; the raw parquet stays untouched. This was found because 2014–2019 RotoGuru weeks were "missing" the STL and OAK DSTs.
23. **RotoGuru salaries are used, but flagged.** They match DK on 99.95% of overlapping player-weeks. They cover only players who played (57% of DK's pool), so `dk_salary_hist.pool_complete = false` for those weeks. Slate-level back-tests use the 61 full-pool weeks as the primary set and report the RotoGuru weeks separately. Rows with $0 salary are dropped.
24. **No free 2025 DK salaries exist** in any source we found (pureslurp stops at 2024, RotoGuru at 2021). We are leaving that gap rather than paying for data.
25. **DST points allowed (2026-12-13).** PA = opponent score − 6×TDs and − 2×safeties scored while this team's offense was on the field. Return TDs against its special teams still count. DK's rules page was unreachable (403), so the rule was chosen from 5 candidates by exact-match rate against RotoGuru DK points: 97–98% for 2015–21, vs 89–92% for "final score". It matches DK's own 2026 W13 FPTS for 21/22 DSTs; ARI is off by 2, unexplained. DST scoring therefore uses nflverse **play-by-play**, not team_stats, because team_stats under-counts defensive TDs in some seasons. Alternatives: final score; excluding all non-offensive TDs; −7 per TD.
26. **Fumbles lost = nflverse `fumbles_lost_total`**, which includes return fumbles. It fixed 238 of the offense mismatches.
27. **Vegas lines and leakage.** The nflverse docs don't say whether schedule `spread_line`/`total_line` are opening or closing lines; we treat them as ≈closing. Back-tests that use them carry a stated mild-leakage caveat. From 2026 W15 on, we store our own pre-lock line snapshots with `available_at`.
28. **Field-model uncertainty = "worlds".** Following the reference tool's market/sharp/own split, every EV run is scored against ≥3 field models: market-projection field, sharp-tendency field, our-projection field. We report the spread, not one number.
29. **Team codes in nflverse are normalized on read** (see #22). team_stats and pbp were added to the cached loaders.
30. **Contest metadata source (2026-12-13).** The user-saved DK contest JSON is authoritative and overrides `contest_info.csv`, which stays as a hand-entered fallback. The parser asserts that payout tiers are contiguous, non-increasing and sum to `totalPayouts`. **Cash line** = lowest score among entries ranked ≤ places paid (ties at the boundary cash). Realized payouts split tied prizes evenly over the tied ranks, as DK does.
31. **NumPy added** (free; already in the planned sim stack). First used for bootstrap CIs.
32. **New columns** were added to the `contest` table with `ALTER TABLE … ADD COLUMN IF NOT EXISTS` (places_paid, min_cash, draft_group_id, cash_line, info_source). This avoids deleting and rebuilding the warehouse.
33. **nflverse cache policy (2026-12-13).** Raw files live at `data/raw/nflverse/<snapshot_date>/<dataset>_<season>.parquet`. Completed seasons never refetch: any cached snapshot is reused. The current season reuses its latest snapshot unless `refresh=True`; `dfs ingest week` sets that flag, and so does `dfs ingest nflverse --refresh`. Each refresh writes a new dated snapshot rather than overwriting the old one, so earlier runs stay reproducible. Every marts run records the snapshot dates it used in `run_registry`. Alternative rejected: always refetch the current season, which is wasteful and loses the as-of state.
34. **`available_at` conventions in the marts.**
    - `player_game` and `team_game`: kickoff + 4h.
    - `injury_report`: the report's `date_modified`.
    - `game.lines_available_at` and `game.weather_available_at`: kickoff. nflverse lines are ≈closing, and temp/wind are observed, not forecast. So using them for a pre-lock decision is a labelled proxy (`lines_kind = nflverse_schedule_closing_unverified`, `weather_kind = observed`), not a leak-free feature. From W15 on, our ESPN snapshots replace the lines.
    - `slate_player.salary_available_at` is null for archives (DK posts salaries about 5 days before lock).
    - Modelling code must filter on these columns, and tests assert `available_at > kickoff` for box-score rows.
35. **Contest → week assignment.** A contest's week comes from `contestStartTime` in its saved JSON, matched to the NFL week of REG games on that ET calendar day. A CSV without a JSON goes to the `--week` given on the command line, with a printed warning, and only if it is not already in the warehouse. A stored contest is never relabelled silently.
36. **Main slate = Saturday or Sunday, whichever has more 13:00–16:59 ET REG kickoffs (ties → Sunday).** The old Sunday-only rule gave a 1-game "main slate" in 2016 W16. DK's real main slate that week was on Saturday Dec 24, and the same happened in 2022 W16. One helper (`staging.slate.main_slate_expr`) now feeds both `dk_salary_hist` and the marts.
37. **Player-ID crosswalk (`staging/idmap.py`).** Matching is per (season, week). Candidates are nflverse weekly rosters plus anyone with a stat row. The steps run in order:
    1. override
    2. DST
    3. same team + position family + name key
    4. a unique week-wide match, for stale team labels after trades
    5. same team, any position (Taysom Hill)
    6. same team + position + last name + compatible first name (prefix, or a NICKNAMES pair such as Mike/Michael or Jody/Joseph)
    7. fuzzy (WRatio ≥ 90, same first initial)

    If two source rows map to one gsis_id in a week, the better method keeps it and the other is marked `conflict`. This happened in the mislabelled 2021 W2 pureslurp file. A rule that matched on last name + initial alone was rejected: it mapped absent players onto teammates (Anthony → Diontae Johnson). Results are in BACKTESTS 2026-12-13 "ID crosswalk".
38. **%Drafted denominator = ALL entries, blank lineups included (2026-12-15).** Week 13 had no blank lineups, so the two denominators agreed there. In W14, contests with 1–46 blank lineups match DK to 0.005pp only when the blanks are counted, and are off by up to 0.05pp when they are not. `recompute_ownership` and the `player_ownership` mart use all entries. As a result, the player block sums to 900% × submitted/entries, not exactly 900%. Models of *lineup* construction should still drop blank entries.
39. **Slate salaries are mapped with the shared ID crosswalk (2026-12-15).** `build_slate` used to join DK salary rows to rosters on name key + team. That missed DK nicknames (Matt Hibner = Matthew, Nick Singleton = Nicholas), so those players had no salary and no contest match. It now runs `idmap.map_week`, the same path as the historical salaries. Each player keeps DK's own spelling as `dk_name`, which the contest resolver matches first. Slot legality accepts DK's listed position as well as nflverse's (DK lists BAL WR Ty Pezza as a TE).
40. **Injury reports count as pre-lock (2026-12-15).** For 2014–2024, nflverse `date_modified` falls before kickoff in 99.8–100% of rows (median 47–55 h before, i.e. the Friday final report). For 2025–26 the field is null; those rows are assumed pre-lock, because official reports are always published before games. Game-day inactive status (rosters `INA`) is **not** a feature. It only places a player in the candidate population, because in reality it is known before lock only for the early window.
41. **Feature construction (Phase 3).**
    - **Decayed sums:** half-life 6 weeks in-season; the previous season counts 0.5×.
    - **Shrinkage:** rates are shrunk to *as-of* league position priors with fixed pseudo-counts, e.g. 35 team pass attempts for target share, 30 targets for yards/target, 200 attempts for pass-TD rate.
    - These constants were set a priori from typical stabilisation rates, **not tuned on the evaluation seasons**. Tuning them is future work and must use 2015–17 only.
    - Shares are also normalised across the team's *available* players (not ruled Out), which redistributes opportunity from injured and departed players.
    - Defence-vs-position = decayed DK points allowed to each position family, shrunk.
42. **scikit-learn HistGradientBoosting instead of LightGBM.** LightGBM's macOS wheel needs Homebrew `libomp`, which is a system install. sklearn's HGB is the same histogram-GBM family, handles NaN natively, and needs no system change. We can switch if it ever becomes the bottleneck.
43. **Two-part projection model.**
    - **Structure:** P(plays offensive snaps) from a GBM classifier × E[DK points | active] from a GBM regressor. Salary is excluded, and the structural estimate S is one of the features. This is also the structure the simulator needs: draw active/inactive, then performance.
    - **Distribution if active:** the empirical outcomes of the 600 *out-of-sample* history rows with the nearest predicted mean, per position. This is nonparametric and calibrated by construction if the past resembles the present.
    - **Full distribution:** a mixture with a point mass at 0 for not playing.
    - **Rejected alternatives:**
      - GBM quantile regression: 9+ models per week and quantile crossing.
      - Parametric (gamma/normal) shapes: they miss DK's TD-driven multimodality.
44. **Projection evaluation populations.** Models are scored on three populations:
    - (A) every ACT/INA roster candidate, zeros included, 2016+;
    - (B) "established" players with FPPG ≥ 8 on pre-lock history;
    - (C) real DK pools from pool-complete salary slates, salary ≥ $4k ($5k QB).

    Pool players with no projection, e.g. on IR, get a point mass at 0, so they are never silently dropped. Comparisons use paired row-level differences with week- or slate-clustered bootstrap CIs.
45. **Unplayed games are never labels.** `game_done` = the team-game has play-by-play. Training, scoring and team-volume fits use finished games only. This was found when 2026 W14's Monday game, not yet played, would have been labelled "did not play".
46. **Interval coverage is measured with the randomised PIT, not inclusive quantile bounds (2026-12-15).** About 40% of candidates score exactly 0, so an inclusive [q10, q90] interval "covers" every zero whenever q10 = 0. That overstated coverage at 87–88% when it is really 80–81%. Coverage, the below-median rate and the PIT histogram now all use the randomised PIT. The test `test_summary_coverage_uses_pit_with_point_mass` checks this.
47. **Projection baselines.**
    - B0 = climatology (position pool quantiles).
    - B1 = decayed FPPG over games played × (1 − ruled Out). It is 0 with no history.
    - B2 = salary-only ridge per position, fit on earlier slates.

    B1 is the "dumb baseline" required by golden rule 5. B2 is the market baseline. Both get distributions from the same NearestOutcomes method, so CRPS differences reflect the means, not the distribution method.
48. **Live projections use carried-forward inputs, and say so.** When week t's nflverse roster or injury report is not yet published, `dfs project` carries each team's latest roster forward, treats everyone as healthy, and prints that. Lines come from the latest ESPN pre-lock snapshot when one exists. Output is stored in `player_projection` with its run_id, and the notes are saved in `run_registry`.
49. **Phase 3 distribution fixes found in Phase 4 (2026-12-15).**
    - **Shifted neighbours.** NearestOutcomes now rescales the 600 neighbours' outcomes by mu / mean(neighbour mu), clipped to [0.5, 2].
      - Before: at the top of the projection range every neighbour has a lower mean, so the distribution sat low exactly for the best players. Top-decile players beat their p90 11–13% of the time (target 10%).
      - After: 9–10%. Top-decile CRPS −1.3% [−0.087, −0.046 pts]; overall CRPS −0.3%, CI excludes 0.
    - **DST recalibration.** DST GBM means were over-spread: top decile projected 10.8, scored 9.0. They now get a walk-forward linear recalibration y ≈ a + b·mu, fitted on earlier weeks only. Top-decile DST MAE 5.11 → 4.68. CRPS neutral (CI includes 0). Needed so the shifted distributions don't inherit the mean error.
    - Rejected: a second neighbour dimension for player-specific volatility. Players with volatile histories are tail-calibrated already (beyond p90 10.3–11.1% in the top volatility tercile), so it would add complexity for no measured gain.
50. **Depth-role recalibration (proj-v3).** The held-out sim validation showed stacks running 1.45 pts low.
    - **Cause:** the GBMs compress depth charts.
      - Starters were under-projected: QB1 −0.48, RB1 −0.57, WR1 −0.43, TE1 −0.40 pts. For QB1 this is P(play) (.914 predicted vs .941 played); for the others, points-if-active.
      - Backups were over-projected: QB2 +0.45, RB3 +0.43, WR3–4 +0.3–0.4.
      - For lineup building this biases toward cheap backups over studs.
    - **Fix:** `RoleCalibrator`. Per depth role (ranked by raw projection within team/position), fitted on earlier out-of-sample weeks only:
      - a logit shift on P(play) so the mean equals the observed play rate;
      - a ratio on points-if-active, clipped to [0.8, 1.25].
    - **Rejected:** role as a GBM feature, which is already implicit via depth ranks and shares and did not prevent the compression; isotonic per role, more parameters for about 2k rows per role per season.
51. **Joint simulator = calibrated marginals + empirical role copula (Schaake shuffle).**
    - **What a template is.** Each historical game gives one template: the vector of out-of-sample PITs of 13 depth roles per side (QB1–2, RB1–3, WR1–5, TE1–2, DST), favourite side first.
    - **How a sim works.** Each sim draws a template per game and gives each player his role's PIT. Ranks of those PITs across sims reorder each player's own stratified forecast quantiles.
    - **What this guarantees.** Marginals are exactly the calibrated Phase 3 forecasts. Dependence is copied from real games, including tail dependence and game script.
    - **Rejected:**
      - A structural sim (team volume → Dirichlet-multinomial shares → efficiency). It needs many parameters, and its marginals would have to be recalibrated anyway.
      - A Gaussian copula with a fitted role correlation matrix. It has no tail dependence, which is exactly what GPP stacks pay for.
    - **Costs:**
      - Dependence is role-average, not team-specific (e.g. a run-first team's QB–WR link is the league average).
      - No counterfactuals beyond re-ranking roles.
      - Games are simulated independently: the cross-game ICC is +0.037, which ignores a small league-wide weekly scoring factor.
      - Template choice: all earlier games (2016+). Conditioning on similar total/spread (k = 300) gave no gain.

## 2026-12-15 (Phase 5: ownership)
52. **DK's player block has two formats. We validate against whichever one matches.** Most 2026 files have one row per (player, roster slot). The 2020 tidyDK files and the 24-entry 2026 Thunderdome have one row per player, holding his total over slots under an arbitrary slot label.
    - `compare_ownership` computes both comparisons and keeps the one with the smaller p99 error. A duplicated-name rule failed on the 2020 Millionaire, which has stray per-slot rows.
    - All 41 contests now match %Drafted to 0.005 pp.
    - Ownership labels always come from lineup slot counts, never from the block.
53. **Ownership model = softmax within position, one shared β (8 numbers), one temperature τ per segment, and roster-math totals.**
    - **Roster-math totals.** QB = DST = 100. RB/WR/TE = base slots + the segment's observed FLEX share × 100. Each player is capped at 100%, with the excess redistributed inside his position. Totals are exactly 900.
    - **Segments.**
      - SE: max 1, buy-in < $300.
      - HS: buy-in ≥ $300.
      - MME: max ≥ 20.
      - FEW: 2020 3-max, buy-in unknown.
      - **This contradicts CLAUDE.md's "Spy $100 → HS".** On W14, the four $50/$100 SE contests differ from each other by only 0.1–0.35 pp beyond binomial noise. HS multi-entry differs from SE by 1–1.5 pp, and the Milly by 0.9–1.0 pp. So the $100 Spy is SE.
    - **Fit.** Multinomial log-likelihood of each contest's position shares, with weight entries/(entries + 1000) and a small L2 penalty.
    - **Features.** All pre-lock: our projection, value, salary, implied total, FPPG (last 8), last game, P(play), and 1/projection-rank.
    - **Rejected:**
      - Per-segment β: too few contests (41 contests, 17 slates).
      - GBM on logit(own): no data for it.
      - A value-rank feature: walk-forward gain of 0.00.
      - Training on the reference site's OWN columns: forbidden by CLAUDE.md.
54. **Lock-time news layer (game-day inactives).** Inactives are public about 90 minutes before each game, before its players lock (late swap), and the field reacts to them. Example: 2026 W14 Gibbs, Questionable with P(play) .92, was inactive, and Vaki at $4,700 was 53% owned.
    - **How it works.**
      - INA → P(play) = 0.
      - ACT → P(play | active) by position group (a 2-parameter logistic).
      - Same-group teammates absorb a share α_g of the vacated Friday points, in proportion to their own Friday points. Fitted α: QB ≈ .6–.7, RB ≈ .5–.6, WR/TE ≈ .2–.4.
      - Fitted by season, walk-forward.
    - **Result.** CRPS −1.9% on all players 2017–26, CI [−0.052, −0.042] per player.
    - **Used for:**
      - ownership features (stored as `projection_lock`);
      - the coming late-swap tool.
    - **Gap.** Friday projections (`dfs project`) still lack it live. A pre-game inactives feed is needed (Phase 6, late swap).
55. **Chalk is under-predicted, and this is accepted for now.** Players with ≥ 20% actual ownership average 37% (2026); we predict about 15%.
    - A linear per-player softmax can't see why the field converges: a cheap backup frees salary that improves whole lineups.
    - The fix belongs in the Phase 6 field simulator, which builds whole lineups. Its marginals become the ownership forecast and are checked against this model.

## 2026-12-15 (Phase 6: field, EV, optimizer, late swap)
56. **Field simulator = noisy-optimizer lineups (structure) reweighted to target ownership (marginals).**
    - **How lineups are generated.**
      - Each simulated entrant maximizes our projection × lognormal noise (σ = 0.12) under DK rules.
      - Rules are drawn per lineup from the segment's 2026 tendencies:
        - minimum QB stack size;
        - bring-back;
        - FLEX position (RB/WR/TE);
        - no offense vs own DST (93%).
    - **Reweighting.** Max-entropy (iterative-scaling) weights pull the field's ownership to 0.75 × softmax model + 0.25 × the generator's own marginals.
    - **Uncertainty.** Four field replicates, each with a shared "public view" shock (σ_shared = 0.10), carry field-model uncertainty into EV.
    - **Calibration** (6 slate/segment cases: 2026 W13 SE, W14 SE/HS/MME, 2020 W9/W15 MME).
      - σ = 0.12 is the only noise level that reproduces the real fields' duplicate rate (2–7% of entries vs 2.4–7.7% real), salary use (47–55% at exactly $50k vs 49–59%) and most of the chalk (W14 SE: 34% vs 41% real; the softmax alone gets 13%).
      - Higher σ gives better raw marginals but no duplicates and too little salary used.
      - Ownership-prior pull inside the objective (κ > 0) made everything worse and is off.
      - On marginal MAE the softmax alone is as good as any blend (3.52 vs 3.62 at 0.75). The 0.75 blend is a deliberate trade for chalk realism, which drives EV and duplicates.
    - **Rejected:**
      - Ownership-driven random sampling: ignores the salary cap, so it gives unrealistic salary and duplicates.
      - Exact field size: we simulate 2,000 lineups per replicate and scale the counts to M − 1.
57. **EV engine.**
    - **Payout rule.** For each sim, rank against the scaled field counts. Payout = [C(above + tied + 1) − C(above)] / (tied + 1), with C = cumulative payout (fractional ranks interpolated). Ties and duplicates split prizes exactly as DK does; duplicates are identical lineups, which always tie.
    - **Weights.** Weighted fields are handled directly, so reweighting creates no artificial duplicates.
    - **Portfolios.** Each of our entries competes with the field and with our other entries.
    - **Payout templates.** Without a contest id, the payout table comes from the stored contest of the same segment closest in size, rescaled by rank percentile and prize pool.
58. **Our lineups.**
    - **Candidates.** About 1,500 unique lineups from the noisy optimizer on our projections. Half use the mean, half use 0.5·mean + 0.5·p90 from the joint sims, with GPP-leaning stack rules.
    - **Selection.**
      - SE: argmax EV.
      - k-max: greedy on exact joint E[sum of payouts] over the top-300 EV shortlist, with at most 6 shared players between our lineups.
    - **Late swap.**
      - Players in started games are fixed: ours in, all others out.
      - Finished games are conditioned on by replacing those players' sims with final points. This is exact because games are simulated independently (#51).
      - Simplification: in-progress games are not conditioned on, and the field is assumed not to late-swap.
59. **The field knows things our projections don't, and the EV engine charges for it.**
    - **Evidence 1 (players).** Ownership above what our model expected predicts outperformance of our projection: +2.1 pts per log-unit of surprise (2020, 11 slates, CI [1.7, 2.5]) and +1.1 (2026, CI [1.0, 1.2]). Players owned 2× or more of expectation beat their projection by +3.7 / +2.7 pts.
    - **Evidence 2 (no pre-lock signal).** Predicted ownership carries no such signal: 0.0 in 2020. The information is pre-lock news and crowd knowledge we can't observe.
    - **Evidence 3 (lineups).** Across 16 slates, our optimizer lineups were predicted to beat the average real entry by 17.4 pts but beat it by 4.5. Realized ÷ predicted = 0.26, CI [−0.01, 0.53].
    - **The model.** Each field replicate draws a public view g ~ N(0, 1) per player. It tilts the field's target ownership by exp(0.8·g), where 0.8 is the SD of log(actual / predicted own) beyond noise (0.76–0.97). It also shifts that block's outcomes by 1.5 × 0.8 × g pts, where 1.5 is the midpoint of the two slopes.
    - **Consistency checks.**
      - The simulated field's strength under our projections matches the real fields' (122.9 vs 122.8, 123.5 vs 124.9, 132.7 vs 129.6, 123.3 vs 122.2).
      - The info boost needed to reproduce the 0.26 ratio is 0.76–1.01× what these parameters give.
      - Real entries evaluated by the model: −23% / +3% ROI (W13 / W14) against fair −11% / −10%.
    - **Consequence.** Contrarian lineups pay the empirically measured price for ignoring the crowd.
60. **Field generator: ownership-mode Gumbel sampler (supersedes the reweighting in #56).**
    - **Why reweighting failed.** Reweighting a projection-optimizer field to realistic ownership collapsed the effective sample to about 100 of 1,000 lineups. Even unweighted, the field was too homogeneous: under the model, real entries won 33× and finished top-1% 4× more often than nominal, with ROI +335%.
    - **How the sampler works.**
      - Each entrant maximizes log(target own) + offset + Gumbel noise. Gumbel makes each choice roughly proportional to ownership.
      - Constraints: DK rules, construction rules, and a salary floor drawn from the real 2026 distribution (53% exactly $50k).
      - Offsets are fitted in 3 pilot rounds so the marginals match the target. All weights are 1.
    - **Target.** 0.75 × softmax + 0.25 × a projection-optimizer pilot field (salary-relief chalk), tilted by the replicate's public view.
    - **Result.** Real entries' P(cash) is 0.23 (nominal 0.23) and top-1% 1.4–1.6% (nominal 1%).
    - **Known gaps.**
      - Duplicates: 0.1% vs 2–8% real, so EV for chalky lineups is optimistic.
      - P(win) for non-field lineups is still about 2.5× nominal: the top-rank granularity of N = 2,000 lineups standing in for M = 3–4k entries.
      - Speed: about 12 minutes per slate and segment at N = 3,000 × 4 replicates.
    - **Reported EV.** Our picks' EV comes from an independent set of sims (holdout), which removes winner's curse from sim noise but not model bias.
61. **Top-rank extrapolation.** A field sample of N lineups standing for M > N entries makes rank 1 mean "beat N", which inflated P(win) about 2.5× in SE and wildly in the Milly (+6,756% "ROI").
    - **The fix.** Above each sim's k-th highest field score (k = max(10, 2% of N)), the fraction of the field above x is modeled as (k/N)·exp(−(x − u)/β), with β the mean excess of the top k (peaks-over-threshold, exponential).
    - **Test.** A 300-lineup sample standing for 3,000 entries gives P(win) within 0.3–2.5 × 1/M (test_ev).
    - **Limits.** Not used for weighted fields. For mega contests (M/N > 20) the extrapolation spans orders of magnitude, so top-prize EV there stays unreliable.
    - **Mitigation.** Fields are cached on disk (data/sims/fields/, keyed by pool, config and seed) because generation is the slow step.
62. **Strategy back-test against real fields (`dfs backtest strategy`, src/dfs/backtest/strategy.py).**
    - **Slates.** Every slate with a real field: the 2020 nickel 3-max contests (W5–17 except W7 and W13; 24–48k entries) and the largest 2026 SE contest (W13, W14).
    - **Picks** use pre-lock information only: walk-forward projections, lock news, walk-forward ownership (2020 uses the FEW model as SE) and simulated fields.
    - **Scoring.** Each pick is scored against 300 random subsamples of the real field. Each subsample is a contest of M − k real entries plus our k, paid on the 2026 W14 $50 SE payout table rescaled to M = 1,000 / 4,000 (SE) or 2,000 (3-max).
    - **Uncertainty.** Subsampling removes rank noise, not the slate's outcome, so CIs bootstrap over slates.
    - **Calibration set.** All ~1,500 candidates per slate are scored the same way, to test whether predicted EV ranks real payouts.
    - **Alternatives.**
      - Simulated fields for 2021–25 were rejected for now: they test the model against itself.
      - The real 2020 payout tables are not stored, which is why the SE template is used.
63. **Consensus with Sleeper/Rotowire projections (2026-12-16).**
    - **Why.** Residual diagnosis showed the box-score model is exhausted. Short-window role changes, air-yards share, WOPR, residual momentum and weather each cut M1's error by under 0.6%. A conditional tail-width model made CRPS worse (+1.1%). The remaining gap is information the public has and we don't (#59).
    - **Source.** Sleeper's public API (`api.sleeper.app/projections/nfl/<season>/<week>`) serves Rotowire's final weekly stat-line projections for 2018 onward.
      - Free, read-only, no auth; robots.txt allows all; we stay at ≤ 1 request/s, cached, never re-fetched.
      - ESPN's fantasy API was rejected because its host refuses robots.txt with a 403.
    - **Leakage audit.**
      - Sleeper's MAE for established starters matches ours (6.4–6.9), so its stored projections are not contaminated by actual results.
      - It has no late-window advantage, so it shows no post-lock information.
      - Inactives are projected at 0, so this is Rotowire's final pre-game projection. That is consistent with our lock layer, which also uses game-day inactives.
      - Caveat: no timestamp. For late games it may include news from after the main-slate lock, the same caveat as nflverse lines.
    - **Model.** Per position: y ≈ a + b·our_lock_mean + c·slp + d·miss + e·miss·our. Least squares, walk-forward by season, fit from 2018.
      - P(play) stays the lock layer's; points if active = mean / P(play).
      - Distributions use NearestOutcomes pools built from the consensus's own earlier out-of-sample errors. M1's pools made it too wide: >p90 rate 7.7% instead of 8.8–10%.
      - The Sleeper weight rises over time: QB 0.52 → 0.62, RB 0.47 → 0.56 (2021 → 2026).
    - **Result.** On DK-priced players, 2020+ walk-forward: CRPS −2.9% [−3.5, −2.3], with QB −6.8%, RB −3.3%, WR −1.8%, TE −1.5%, DST −1.1%. Every season from 2019 to 2026 improves. Ownership walk-forward also improves (2026 SE MAE_rel 4.10 → 3.85).
    - **Why QBs gain most.** Sleeper knows who starts. In 538 QB-weeks it called the starter where we had a backup; those QBs averaged 14.3 pts.
    - **Live use.** `dfs ingest sleeper --live --season S --week W` on Sunday morning, after the 90-minute inactives, then `dfs project`, which applies the consensus to that snapshot.
    - **Alternatives.**
      - Adding Sleeper as a GBM feature was rejected: it would mix final game-day information into the Friday model.
      - Paid projection feeds were not needed.
64. **Leverage test (2026-12-16; `dfs backtest leverage`, then `dfs backtest leverage-report`; src/dfs/backtest/leverage.py). Decision (user, 2026-12-16): option 1, rank without the info shift.**
    - **Design.**
      - Slates: the 13 real-field slates of #62.
      - Candidates per slate: 3,000, of which 1,000 are plain GPP candidates and 2,000 were generated with an explicit fade of predicted ownership (1.5 and 3 pts per log-unit). `candidates(tilt=…)` was added for this.
      - Each candidate is scored three ways:
        - predicted EV on holdout sims at info_pts 0 / 0.75 / 1.5. The outcome shift is linear in info_pts, so the field lineups are reused.
        - realized payout against real-field subsamples.
        - 200 pseudo-realities (independent sims vs the simulated field). These show what the model expects a 13-slate test to look like.
      - EV is split within each slate into a part explained by the lineup's own distribution (quadratic in mean, sd, p90, p99) and the remainder, the field part.
    - **Findings.**
      - The **points part works**: slope 1.13 / 0.97 (SE-1000 / SE-4000), against 1.05 for the model.
      - The **field part does not**: slope −0.59 [−2.3, +1.1] against the model's +0.78. Only 3–5% of model pseudo-runs come out this low.
      - **The crowd-information adjustment of #59 ranks in the wrong direction.** Its slope is −2.2 [−3.6, −0.5] against the model's +1.0 (model p ≤ 0.006). It is negative in both seasons and on 8 of 13 slates, and dropping any one slate leaves −1.6 to −2.4. Lineups it penalized for being contrarian did *better*.
      - Holding the points distribution fixed, lower predicted lineup ownership did slightly better: −0.08 ROI per log-unit [−0.22, +0.05]. The model expected about 0.
      - **Ranking:** the top-decile realized ROI ranked by EV minus ranked by mean is +1 pt (info 0), −1/+4 (0.75) and −10/−4 (1.5). All CIs are about ±35 pts. The model itself expected +17 to +27, but its own 13-slate range also crosses 0, so this test cannot confirm a leverage edge even if one exists.
      - **Explicit fades that give up projection lose more than predicted**: realized ROI falls 0% → −17% → −49% against predicted −21% → −35% → −60%.
      - **The shift is needed for the ROI *level*.** Fade-0 predicted ROI against realized: at info_pts 0 the prediction is +27% to +54% against realized −15% to +2%; 0.75 matches 2020; 1.5 matches 2026.
    - **Interpretation.** The field really is stronger than our projections (level, #59 player evidence: 1.37 pts per log-unit of ownership surprise in 2020, 0.45 in 2026, with consensus projections). But modeling that as a per-player shift tied to the field's ownership tilt turns it into a contrarian penalty, and the real fields do not support that penalty.
    - **Options for the user.**
      1. Rank lineups by EV with info 0 and report ROI with the info-aware EV.
      2. Redesign the info effect as field strength that is not tied to ownership.
      3. Keep the current setup.
    - **Decision (user, 2026-12-16): option 1.**
      - Lineups are *chosen* against fields without the #59 outcome shift (`optimize.portfolio.RANK_WITH_INFO = False`, `ranking_fields()`). The field's ownership tilt is kept.
      - Every *reported* EV, ROI, P(cash) and P(top 1%) still uses the info-aware fields, because that is what gets the level right.
      - Applies to `dfs optimize` (new column `ev_rank`, `rank_with_info` in the run params), late swap, and the replay of our picks (`dfs backtest contests`).
      - The strategy back-test (#62) keeps its named strategies: `ev_max` / `ev_greedy` = the old rule; `ev_max_no_info` = the new rule for SE.
      - **Expected effect is small:** on these 13 slates, top-decile ROI ranked this way equals ranking by mean (+1 pt [−32, +33]). This change removes a demonstrated wrong-direction penalty; it does not add a demonstrated edge.
      - **Next (option 2, later):** model the field's information edge as strength that is not tied to ownership, then re-run `dfs backtest leverage`.
65. **Field strength replaces the ownership-tied info shift (2026-12-16; `dfs backtest leverage`, then `dfs backtest strength-report`; `FieldConfig.info_mode="strength"`, `strength_mu=3.7`).**
    - **Model.**
      - The field's information edge is now a *strength*: points added to every simulated field lineup's score, whatever it rosters (`Field.strength`, added in `ContestSim`).
      - The per-replicate public view still tilts the field's *ownership* (sigma_own 0.8, in the field cache key). Only the #59 per-player *outcome* shift is gone.
      - Because `without_info()` keeps the strength, ranking and reporting now use the same fields. The #64 split (`RANK_WITH_INFO`) only matters if `info_mode="shift"` is chosen again.
    - **How strength was measured.**
      - Both fields were scored on actual DK points: the real field, and our 4×2,000 simulated SE field.
      - The real field led by +3.8 pts at its mean, +3.7 at p90, +1.8 at p99 and +0.3 at p99.9. The SD across slates is about 6.6, and 2 of 13 slates are clearly negative.
      - So the edge is mid-field and fades in the far tail.
      - Our simulated fields have the *higher* projections (by 1.6 pts), so the edge is information our projections lack, not lineup quality on our numbers.
      - mu = 3.7 is the pooled p90 gap. tau = 0, because cross-replicate variation of strength was not tested.
    - **Test.** The same 13 slates × 3,000 candidates as #64 (pools now sorted, see below). The strength grid is 0–20 pts. Each slate's strength is estimated leave-one-slate-out from the other slates' gaps. Pseudo-realities were drawn at strength 4.
      - **Level.** Mean absolute error of predicted vs realized ROI over the three fade groups (0 / 1.5 / 3 pts per log-own), for SE-1000 and SE-4000:
        - shift 0.19 / 0.15
        - strength 0: 0.18 / 0.27
        - LOO gap_mean: 0.09 / 0.07
        - **LOO gap_q90: 0.09 / 0.07**
        - LOO gap_q99: 0.07 / 0.13
      - **Fade-0 SE-1000 against realized +10% [−22, +52]:** predicted −22% (shift), +24% (strength 0), −6% (q90), +9% (q99).
      - **Implied strength:** the strength at which predicted matches realized level is 1.7 [0, 6.4] (SE-1000) and 2.5 [0, 7.0] (SE-4000). That is consistent with the measured 1.8–3.8.
      - **Field part of EV now has a positive slope** on realized payout: +0.22 [−0.67, +1.13] (SE-1000) and +0.31 [−0.33, +1.26] (SE-4000). The model expects +0.8 (13-slate range −0.6 to +2.5). Under the shift it was −0.59, and the info adjustment −2.15 (model p ≤ 0.006).
      - **The points part is unchanged:** about 1.06 / 0.90.
      - **Ranking:** top-decile realized ROI ranked by strength-EV minus ranked by mean is −8 pts [−50, +33] (SE-1000) and −4 [−60, +52] (SE-4000), against −12 / −14 for the shift. The model expects +19 / +26, with a 13-slate range of −30 to +136 / −48 to +188. **Not distinguishable from 0 in either direction.**
    - **Why adopt it.**
      - It is no worse on any check and better on every one where the shift failed: level error halved, field-part slope no longer negative, real results inside the model's own 13-slate range.
      - It is simpler: one number, measured from real fields, and the same fields for choosing and reporting.
    - **Caveat.** This removes a contradiction; it does not show an edge. Leverage ranking is still unproven at n = 13. Revisit as contests accumulate.
    - **Alternatives considered.**
      - Keep #64 option 1 (shift for the level, no shift for the ranking). This is incoherent, and its level is worse.
      - Strength at the p99 gap (1.8). Best fade-0 level, but it under-predicts the fade penalty.
      - A tail-shaped strength (bigger mid-field than at the top, as measured). Deferred: it needs a per-lineup rule, not a constant.
    - **Reproducibility fix found along the way.** `slate_pool` row order varied between processes, so the field cache never hit and the same seed could give different fields and candidates. It is now sorted by player_id, and the sims were verified identical across processes.
      - All stored runs made before 2026-12-16 evening (#59–#64 tables, strategy v2, `contest_replay`, `optimize_lineup`) are statistically valid but not bit-reproducible.
      - Example: the fade-0 realized ROI of the re-drawn candidate set moved from 2020 +2% / 2026 −15% (#64) to +10% / +9%. That is candidate-set noise of the size the slate bootstrap already shows.
    - **Re-runs under strength mode (2026-12-16; shift-era tables kept as `*_shift`).**
      - Strategy back-test: candidate-level level error 1–14 pts, against 0–24 under the shift. Ranking is still no better than mean projection, and there is no winner's curse in the top EV percentile.
      - Replay on the 2026 real entries: strength 3.7 *overstates* the level of the $50+ fields (SE +9% predicted vs −10% realized; HS +24% vs −9%). Their measured gap is 7.5–8.6 pts.
    - **Open question: strength by field type.** 2020 nickel fields show a gap of about 3, the 2026 $50–$100 fields about 8. One number for both understates the sharper fields. The 2026 evidence is 2 slates, so a stakes-dependent strength would be fit on very little data. Not done yet.
    - **Implementation notes.**
      - `optimize.portfolio.ranking_sim()` reuses the reporting ContestSim when no field has a shift.
      - `replay_week` no longer scores real entries above 5,000 (OOM on the 117k Milly).
66. **Field strength by stakes (user, 2026-12-16: "Yes, by contest type"). `FieldConfig.strength_low = 3.0` (fee < $20 or unknown), `strength_high = 7.0` (fee ≥ $20); `field_strength()`, `for_contest()` in backtest/contest_replay.py.**
    - **Measured per contest.** For every 2026 contest, the real entries and our simulated field for its segment were both scored on actual DK points. Real minus simulated at p90:
      - W13: $50 SE +0.8, $100 SE +2.4.
      - W14: $25 MME +11.6, $50 SE +13.7 / +14.7, $100 SE +11.8 / +12.6, HS $444 +13.1, $555 +13.5, $4,747 +10.0. Two tiny fields were left out for noise: $1,500 (67 entries) +19.8 and $5,300 (24 entries) +3.7.
    - **Contest type does not matter within a slate.** SE, HS and MME fields of the same slate lead our field by about the same amount, so there is no separate SE/HS/MME strength. The big 2026 number is mostly a W14 *slate* effect, where every field knew something our projections missed.
    - **What remains is stakes or era:** 2020 low-stakes 3-max fields +3.0 (11 slates) against 2026 $25–$5,300 fields +7.0 (2 slates, each slate weighted equally). Stakes and era cannot be separated with these data. Every production contest is $20+, so in practice it is a single production value of 7.0.
    - **Independent check, the break-even strength.** A real field as a whole must realize −rake, about −10%. The strength at which our predicted ROI of ALL real entries equals their realized ROI is about 4.5–5.0 on W13 and about 6.4–8.4 on W14 (SE 6.4–7.1, HS 7.3–8.4). That agrees with 7.0, and its spread between slates (5 vs 7) is far smaller than the p90 gap's (1.6 vs 12.5). It is the better estimator wherever payouts exist; the 2020 fields have none.
    - **Leave-one-slate-out error** of the break-even level: about ±12 ROI pts. Scored with W14's strength, W13's real entries are predicted at −25% against −11% realized.
    - **Ranking within real fields is still poor.** At strength 7, the top 5% of real entries by our EV were predicted +18% to +58% and realized −62% to +43%, mostly negative. Facemask is an outlier at +283% at 3.7.
    - **Alternatives considered.**
      - Separate SE/HS/MME strengths: no within-slate evidence for them.
      - A fee-continuous curve: 2 slates cannot fit it.
      - Keeping 3.7: it overstates 2026 EV by 20–30 pts.
    - **Re-runs with the tiers (2026-12-16).**
      - Replay of our picks: predicted EV $55,351 (3.7: $69,236) against realized $36,350, on fees of $37,605.
      - Strategy back-test: 2020 predicted −1% / +9% against realized +8% / +7% (SE-1000 / SE-4000); 2026 −27% / −20% against −3% / +15%.
    - **Tension, unresolved at n = 2.** On 2026, the strength that matches realized ROI is about 6 for *all real entries* (SE 5.8, HS 6.6; actual payouts) but only about 1–2 for *our plain candidates* (template payouts, real-field subsamples). Our candidates realized about 19 pts better than the average real entry (+9% vs −10%), while the model expected them to do worse.
    - **Kept 7.0 on purpose.** Overstating EV, and so entering −EV contests, is the costlier error. A 19-pt realized edge over $50+ fields from 2 slates is exactly the kind of edge CLAUDE.md says not to claim. Revisit when ≥ 6 slates of 2026-style contests exist. The break-even estimator (real entries at −rake) is cheap to recompute each week from standings CSVs.
