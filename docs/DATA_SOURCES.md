# Free data sources — audit

First audit: 2026-12-13 (Phase 0). Phase 1C will extend this. "Verified" means it was fetched or loaded successfully today. Anything else is labelled.

## Coverage matrix (free sources only)
Updated 2026-12-13 after the salary backfill. DuckDB table `dk_salary_hist`, built by `uv run dfs ingest hist-salaries`. It has 69,138 rows covering **179 main-slate weeks**, and every week passes the check that DST count = 2 × main-slate games.

| Season | DK main-slate salaries (weeks) | Source | Full DK pool? | Actual DK ownership | Lines | Results |
|---|---|---|---|---|---|---|
| 2014–2019 | 17/17 each | RotoGuru | ⚠️ players who played only | none | ✅ | ✅ |
| 2020 | 17/17 | tidyDK (MIT) | ✅ | ✅ tidyDK large-field standings (Millionaire W2–12, 14–16; nickel W2–17), not SE | ✅ | ✅ |
| 2021 | 17/18 (missing W18) | RotoGuru + pureslurp W2 | ⚠️ except W2 | none | ✅ | ✅ |
| 2022 | 10/18 (missing 1, 11, 13–18) | pureslurp | ✅ | none | ✅ | ✅ |
| 2023 | 16/18 (missing 2, 6) | pureslurp | ✅ | none | ✅ | ✅ |
| 2024 | 17/18 (missing 18) | pureslurp | ✅ | none | ✅ | ✅ |
| 2025 | **none found** | — | — | none | ✅ | ✅ |
| 2026 | W13 ✅ (user export, post-lock); W14+: your weekly DKSalaries.csv | you | ✅ | ✅ your contest CSVs (W13: 2 SE) | ✅ | ✅ W1–13 |

**How good is RotoGuru?** We checked it against the real DK files on all 9,601 main-slate rows from 2020 and 2021 W2. Salaries match exactly for **99.95%** of the 5,515 player-weeks that appear in both; 3 differ, two by $100. But RotoGuru lists only players who recorded a game, so it holds **57% of DK's pool**. Inactive and late-scratched players are missing. Those weeks are flagged `pool_complete = false`. Slate-level back-tests (optimizer, field, EV) must either treat them separately or accept a mild hindsight advantage. Player-level work (projection vs salary, value curves, DK points) is unaffected. RotoGuru also gives **actual DK points for 2014–2021**, which Phase 2 will use to test our scoring code.

**Backfill recommendation (updated).**
- Stats and lines: 2014+ (nflverse).
- Slate-level strategy back-tests: use the 61 weeks with full pools (2020, 2021 W2, 2022–2024) as the primary set. 2014–2019 and 2021 are a secondary set, reported separately.
- 2025 is a hole. Free sources stop there, and the only fix is hand entry or a paid source, which I'm not recommending.

## Source details

### nflverse via nflreadpy: verified, CC-BY 4.0 (attribute nflverse)
| Dataset | Seasons | 2026 latest | Notes |
|---|---|---|---|
| schedules | 1999–2026 | W14 (1 result) | spread_line, total_line, moneylines, roof, surface, temp/wind. temp/wind are sparse: only 45 of 194 completed 2026 games have them, so use Open-Meteo instead |
| player_stats | 1999–2026 | W14 | box scores (no DK-points column; computed in core/scoring.py, verified) |
| pbp | 1999–2026 | W14 | 372 columns |
| rosters / rosters_weekly | 2026 tested | W14 | gsis, espn, sleeper, pfr, pff ids |
| snap_counts | 2013–2026 | W14 | keyed by pfr_player_id, needs a pfr→gsis map |
| nextgen_stats | 2016–2026 | W14 | only the passing type was inspected |
| ftn_charting | 2022–2026 | W14 | play-level |
| injuries | 2009–2026 | W14 | |
| depth_charts | 2026 tested | date-based | |
| ff_opportunity | 2020–2026 | W14 | expected fantasy points |
| ff_playerids | current | — | **no DraftKings ID column**. DK names map by name + team + overrides |

### Historical DK salaries
- **tidyDK** (github.com/Dmunslow/tidyDK, MIT): verified. 2020 W1–17 `DKSalaries_NFL2020_Week_NN_ms.csv` in native DK format. It also holds 2020 contest-standings CSVs. Contest standings DOWNLOADED and ingested 2026-12-15 (30 files, about 800 MB, cached under data/raw/github/Dmunslow__tidyDK/): Millionaire (150-max) W2–12 and W14–16, nickel (3-max) W2–12 and W14–17. W7 is excluded from ownership training: the pool file lacks a game the field could draft (ownership covers <97% of 900). The 2020 player block is one row per player (total own), not per slot (DECISIONS #52). Entry fees are unknown (no contest JSON).
- **pureslurp/DKNFL** (GitHub, pinned at commit c031119): **2022–2024 only; there is no 2025 folder.** It has 62 DKSalaries files: 59 are exact main slates, 3 are supersets, and the rest are showdown, Thursday/Saturday or playoff files, which we skip. One file is mislabelled: `2022/Week2/DKSalaries-Week2.csv` is really 2021 Week 2. There is **no licence**, so these are for private use only.
- **RotoGuru**: reachable over **http only** at `http://rotoguru1.com/cgi-bin/fyday.pl?week=W&year=YYYY&game=dk&scsv=1`; https fails. It covers 2014–2021, weeks 1–17 (no playoffs, no 2022+). It has no robots.txt, no ToS page, and its footer says "All rights reserved". We fetched each week once, 2 s apart (136 pages, cached in `data/raw/rotoguru/`), for private research only. Columns: Week;Year;GID;Name;Pos;Team;h/a;Oppt;DK points;DK salary.
- **Kaggle** "Historical NFL Fantasy 2020" (sourced from RotoGuru): needs a login and duplicates tidyDK's season.
- **DraftKings endpoints:** off-limits for scripts (see DECISIONS #4).

### Historical actual ownership
- **FTN weekly "NFL DFS ownership review"** (DK $50 single-entry, e.g. "Red Zone"): indexed by search, but the site returns 403 to automated fetches, so its robots.txt and ToS are unreadable. **Collect by hand only**, after you read the ToS in a browser. It is the best free SE-ownership benchmark.
- **FantasyTeamAdvice** ownership history: free tier covers roughly the last 3 months, with the top of each slate visible and the rest locked. The full CSV is paid, so it needs your approval and is not recommended now.
- RotoGrinders, FantasyLabs, ETR, Stokastic and others: projections or paywalled. No free structured historical *actual* ownership was found.
- **Your own DK contest CSVs** are the main source going forward.

### Update cadence and lines caveats (Phase 1, see docs/research/rules_and_sources.md)
- nflverse docs (Nov 2024):
  - player stats: nightly, 3–5am ET
  - schedules: about every 5 minutes
  - snap counts: 4 times a day
  - injuries: cadence not documented
- **Schedule `spread_line`/`total_line`: the docs don't say whether these are opening or closing lines.** We treat them as ≈closing, and back-tests that use them carry a mild-leakage caveat (DECISIONS #27). From 2026 W15 we snapshot ESPN's pre-lock lines ourselves, each with `available_at`.
- nflverse `pbp` (2014+) is now cached. DST scoring uses it, because team_stats under-counts defensive TDs.

### Lines, odds, weather
- **ESPN snapshots are live from 2026-12-13** (`dfs ingest lines`). The first one is W15, captured Sun Dec 13: 16/16 games with DK-provider spread, total and open lines. ESPN shows closing moneylines as "OFF" mid-week, so the opening values are stored too. Stored as `data/raw/espn/<date>/scoreboard_<season>_w<wk>_<HHMMSSZ>.json`. `espn_lines.prelock_lines` keeps the latest snapshot taken strictly before each game's kickoff.
- **ESPN** `site.api.espn.com/.../nfl/scoreboard`: verified to return current DK-provider spread, total and moneyline (open and close). Historical dates return `odds = None`. The core API historical odds are unconfirmed. The endpoint is unofficial: cache everything and use it only for live pre-lock lines.
- **The Odds API:** free tier is 500 credits/month and needs an account (needs your approval). Historical odds are paid. Not needed, because nflverse covers historical lines.
- **Open-Meteo archive:** verified (HTTP 200), coverage back to at least 1990. Limits: <10k calls/day, 5k/hour, 600/min, and a 300k monthly cap. Non-commercial use only (re-check if the tool is ever monetized). CC-BY 4.0. The ERA5 archive lags ~5 days. Needs a stadium→lat/lon table (Phase 2).

### Week 13 2026 salaries: resolved 2026-12-13
The user saved a **post-lock** DKSalaries.csv: 579 players, 22 teams, Game Info "Final", Roster Position "/". The reader infers roster slots from the position, and games come from nflverse. A post-lock export is therefore fine for back-filling a slate. Contest JSONs give buy-in, payouts and draftGroupId (157298 for the W13 main slate).
- player_stats does **not** carry DK points. We compute them in `src/dfs/core/scoring.py`, which is verified (docs/RESEARCH.md §C).


## Sleeper / Rotowire weekly projections (added 2026-12-16, DECISIONS #63)
- Endpoint: `https://api.sleeper.app/projections/nfl/<season>/<week>?season_type=regular&position[]=QB|RB|WR|TE|DEF`. It is public, read-only and needs no auth. robots.txt allows everything, and Sleeper's docs ask clients to stay under 1,000 calls/min.
- Coverage: 2018 to now, 17–18 weeks a season, about 240–380 projected players a week, provider Rotowire. 2016–17 return rows with no stats. 99%+ map to gsis via the ff_playerids `sleeper_id`.
- Each week holds the provider's final pre-game projection: inactives get 0. There is no timestamp, so treat it as available at kickoff (late-game caveat).
- Cache: `data/raw/sleeper/<date>/projections_<season>_w<week>.json`. Live snapshots get a `_<HHMMSSZ>` suffix, and the latest one wins. Table: `sleeper_projection`.
