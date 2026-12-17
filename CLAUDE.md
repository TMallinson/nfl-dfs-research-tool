# NFL DFS Research Lab — Project Memory

## Mission
Personal research + decision tool for DraftKings NFL Classic main-slate GPPs.
Target contests: single entry (SE), 3-max, 5-max, field sizes ~500–5,000 entries (user, 2026-12-13).
Objective: maximize expected profit (ROI after rake) — NOT projected points.

## Golden rules
1. No leakage. Every feature carries an `available_at` timestamp; models may only use data available before that slate's lock. Walk-forward validation only (train on weeks < t, predict week t).
2. Every displayed number is reproducible: each run stores run_id, data snapshot time, model versions, sim seed.
3. Free data only unless the user explicitly approves a paid source.
4. Respect each site's ToS and rate limits. Cache every download in the raw layer; never re-fetch what is cached. Nothing behind a login unless the user exports it themselves.
5. Calibrated > fancy. Show calibration (coverage of p10/p50/p90, PIT histograms) before accuracy claims. Always compare against a dumb baseline.
6. Ask the user before: adding paid deps/services, deleting data, changing DK scoring rules, or anything irreversible.
7. Log every non-obvious choice in docs/DECISIONS.md (date, decision, why, alternatives).

## DraftKings NFL Classic (verify against DK's official rules page in Phase 1; fix here if different)
- Roster: QB, RB, RB, WR, WR, WR, TE, FLEX (RB/WR/TE), DST. Salary cap $50,000.
- Offense: pass TD 4; 0.04/pass yd; 300+ pass yds +3; INT −1; 0.1/rush yd; 0.1/rec yd; 100+ rush yds +3; 100+ rec yds +3; reception +1; rush/rec/return TD 6; fumble lost −1; 2-pt conversion 2; offensive fumble-recovery TD 6.
- DST: sack 1; INT 2; fumble recovery 2; return/defensive TD 6; safety 2; blocked kick 2; 2-pt/XP return 2; points allowed 0→+10, 1–6→+7, 7–13→+4, 14–20→+1, 21–27→0, 28–34→−1, 35+→−4.
- VERIFIED 2026-12-13 (src/dfs/core/scoring.py): matches DK's own FPTS for 218/219 players (2026 W13) and RotoGuru DK points for 99.4% of 50k offense / 96% of 4k DST games (2014–21). Empirical details:
  - Fumbles lost = ALL lost fumbles (incl. kick/punt returns).
  - DST points allowed = opponent score − 6×TDs and − 2×safeties scored off this team's OFFENSE (pick-sixes, fumble returns). Return TDs allowed by its special teams DO count.

## Default stack (change only with a logged reason)
- Python 3.12 + uv. Polars (nflreadpy returns Polars) + DuckDB warehouse (`data/warehouse.duckdb`) over a Parquet raw layer.
- Modeling: scikit-learn, LightGBM, statsmodels; PyMC or NumPyro if hierarchical models are needed.
- Simulation: vectorized NumPy (Numba if needed); ≥10,000 joint sims per slate.
- Lineup optimization: OR-Tools CP-SAT (or PuLP + HiGHS).
- CLI: Typer → `dfs ingest | features | train | sim | own | field | optimize | backtest | serve`.
- API: FastAPI. Frontend: Vite + React + TypeScript + TanStack Table. Design spec: docs/reference_site_spec.md.
- Quality: pytest, ruff. Tests for scoring, ID mapping, salary/roster constraints and sim invariants are mandatory.

## Repo layout
src/dfs/{ingest,staging,features,models,sim,ownership,field,contest,optimize,backtest,api}/
web/                      # React UI
data/raw/<source>/<date>/ # immutable downloads
data/reference/           # reference-site data from screenshots (back-test targets)
data/user/                # user-exported DK salary CSVs and contest-standings CSVs
docs/RESEARCH.md          # literature + video notes with links
docs/DECISIONS.md
docs/BACKTESTS.md         # every back-test result, dated
docs/reference_site_spec.md
data/reference/reference_screenshots/  # reference-site screenshots (not under docs/)

## Data layers & IDs
raw → staging (cleaned, typed, ID-mapped) → marts.
Primary key: nflverse gsis_id. Map DK names/IDs via the nflverse ff_playerids crosswalk + fuzzy match + `data/overrides/player_map.csv` for manual fixes. DST = team abbreviation. Normalize team abbreviations (LA vs LAR etc.).
Minimum marts: player_game, team_game, game (with Vegas lines, weather, roof), slate, slate_player (salary, position, DK id), contest, contest_payout, contest_entry (lineup + points + rank), player_ownership (slate, contest_type, actual %), projection_run, sim_run.

## Modeling pipeline (in order)
1. Game environment: team points, plays, pass rate, pace — driven by Vegas total/spread + team priors.
2. Opportunity: snap/route/target/carry/red-zone shares with shrinkage, injury/inactive redistribution.
3. Efficiency: yards per opportunity, TD rates, with shrinkage to position/role priors.
4. Joint slate simulation: sim each game → team volume → allocate to players (e.g. Dirichlet-multinomial shares) → DK points. Must reproduce empirical correlations (QB–pass catchers +, same-team RB–WR, same-team pass catchers −, game-script/bring-back effects, DST vs opposing offense −). Validate the sim's correlation matrix against historical DK points.
5. Ownership models (separate targets): SE, high-stakes (HS), MME. Fit on logit(own%); renormalize per slate so positional totals respect roster math (QB sums to 100%, all players to 900%).
6. Field simulator: generate opponent lineups per contest type that match ownership marginals AND construction tendencies (stack rates, bring-back rate, salary-used distribution, FLEX position mix, duplication). Calibrate on the user's DK contest-standings CSVs.
7. Contest EV engine: candidate lineups × sims vs simulated field → rank → payout table (with duplicate prize splitting) → EV, ROI, P(cash), P(top 1%), P(win).
8. Portfolio selection for 3/5-max: greedy marginal-EV portfolio (Hunter/Vielma/Zaman style) with overlap limits; SE = single highest-EV lineup for that field.

## Metrics we must produce (match the reference site first, then improve)
PROJ, CEILING, SUPER CEILING, VALUE, OWN SE %, OWN HS %, OWN MME %, GPP SCORE, MATCHUP, CON OWN, Δ, plus our own: optimal %, top-1% rate, leverage (optimal% − own%), boom/bust %, dupe risk, lineup EV/ROI.
Definitions and reverse-engineering hypotheses: docs/reference_site_spec.md.

## Back-testing standards
- Projections: MAE/RMSE by position vs baselines; CRPS + interval coverage for distributions.
- Ownership: MAE, rank correlation, calibration on actual %Drafted.
- Strategy: historical replay with pre-lock info only; ROI with bootstrap CIs; report sample sizes; never claim an edge from <~100 contest-slates without saying how weak the evidence is.
- Reference replication: per-column correlation/MAE vs data/reference/*.csv. After the slate, score both our numbers and the reference numbers against actual results.

## Working style
Plan first, then small verified steps. After each phase: run the tests, update docs, and give a ≤10-line status (what works, what's next, any decision the user needs to make).

## Data decisions (user, 2026-12-13)
- Budget: FREE ONLY. You may *recommend* a paid source only after back-tests show it is the bottleneck. Quantify the expected gain, and ask first.
- DK keeps contest-standings CSVs for ~10 days. Older ones download as 0 bytes. As of 2026-12-15 we have 12 user contests over 2 slates (plus 29 public 2020 tidyDK contests) (W13: 2 SE; W14: 4 SE + 2/5/7/75/150-max, 67–117,647 entries; see docs/BACKTESTS.md). The first one was:
  - data/user/contests/contest-standings-198394732.csv: the "$100K to 1st" Spy contest, 4,444 entries, 2026 Week 13 main slate.
    (The CSV holds 4,342 entries; contest-standings-198394736.csv holds 3,380 vs 3,409 quoted. Both are true SE: no multi-entry users.)
  - Read buy-in and max-entries-per-user from data/user/entry_history.csv and the EntryName "(k/n)" suffixes.
  - If the buy-in is high, label its ownership as a high-stakes (HS) sample.
  - UPDATE 2026-12-15 (DECISIONS #53): the data says the $100 Spy SE behaves like the $50 SE (W14 excess MAE 0.1–0.35 pp). Segments: SE = max 1 and fee < $300; HS = fee ≥ $300; MME = max ≥ 20.
- Weekly collection (user does this; you build `dfs ingest --week` to pick the files up):
  - Before lock: DKSalaries.csv → data/user/salaries/<season>_w<week>_main.csv
  - Within 10 days after: every contest's standings CSV → data/user/contests/
  - Monthly: DK Entry History export → data/user/entry_history.csv
  - If DK allows exporting contests the user did NOT enter: also save one large SE contest and one high-stakes contest each week.
- Implications of n = 1 contest:
  1. Ownership: start with a low-parameter model (e.g. softmax/logit over projection, value, salary, implied team total, position, recent points, salary change), with sensible priors. Treat the reference site's Week 14 OWN SE/HS/MME as a benchmark only, never as training labels. Re-fit as weekly contests accumulate. Track the error as n grows.
  2. Field simulator: validate on the real 4,444-entry field. Compare stack rates, bring-backs, salary-used distribution, FLEX mix, duplicate rate, and the winning and cash-line scores.
  3. Strategy back-tests: run on historical slates against SIMULATED fields, with field-model uncertainty propagated, and report ROI ranges, not point estimates. Swap in real fields as contests accumulate.
- Week 13 salaries: DONE 2026-12-13. The user saved a post-lock DKSalaries export (Game Info "Final", Roster Position "/"; the parser copes) plus both contest JSONs (`data/user/contests/<id>_contest.json`, which give buy-in, payouts and draftGroupId). Spy = $100 buy-in → high-stakes (HS) sample; Red Zone = $50 → mid. Cash lines 139.56 / 136.16.
- The user had no ~500-entry W13 contests; small-field samples start in W14.
- Candidate free source of historical SE ownership: FTN weekly NFL DFS ownership-review articles, which use a DK $50 single-entry contest. Check the ToS before any automated collection; otherwise ask the user to collect by hand.

## DK contest-standings CSV (verify against the real file; fix this section if wrong)
- Two blocks side by side in one file:
  - Entry block, one row per entry: Rank, EntryId, EntryName, TimeRemaining, Points, Lineup.
    - EntryName is "user" or "user (k/n)".
    - Lineup is ONE string of position tokens followed by names (QB, RB, WR, TE, FLEX, DST). Do not assume token order.
  - Player block, only the first ~330 rows filled: Player, Roster Position, %Drafted, FPTS.
    - VERIFIED 2026-12-13: one row per (player, ROSTER SLOT). "Roster Position" is the slot drafted into
      (QB/RB/WR/TE/FLEX/DST), so a player can have an RB row AND a FLEX row; total own = sum over slots.
      %Drafted sums to ~900. DK omits a few tiny second-slot rows (<=0.12%), so lineups are the source of truth.
    - %Drafted denominator = ALL entries in the CSV, blank lineups included (recompute matches to 0.005pp; verified W13+W14).
    - Some files (all 2020 tidyDK files and the 24-entry Thunderdome) have ONE block row per player holding total ownership under an arbitrary slot label; `compare_ownership` detects which format applies (DECISIONS #52).
    - DST names are nicknames with a trailing space ("Vikings "). Points carry float noise; round to 2 dp for ranks.
    - DK lists long snappers as TE.
  - No salary, team, or payout info in the file: teams come from nflverse; salaries/payouts need user exports.
- Parser requirements:
  - Resolve names against the slate player list (spaces, Jr./Sr./III, apostrophes, hyphens, DST team names).
  - Handle blank lineups and ties.
  - Recompute ownership from the lineups and assert it matches %Drafted.
  - Flag duplicate lineups; store entrant entry counts.
- Derived tables: contest_entry, contest_lineup_player, contest_ownership, contest_construction.