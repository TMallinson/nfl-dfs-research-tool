# DK rules and data-source verification (agent notes, 2026-12-13)

**DK's official rules page** (draftkings.com/help/rules/nfl) returned **403** to the agent, and support.draftkings.com returned only an empty loading page. The best DK-published source the agent could read is the DKNetwork beginner's guide dated 2025-08-27 (https://dknetwork.draftkings.com/2025/08/27/nfl-dfs-beginners-guide-draftkings/).

## Scoring
Every value in CLAUDE.md matches the 2025 DKNetwork table:
- Offense, including 6 points for punt, kickoff and FG return TDs scored by offensive players.
- DST, including 6 points each for an INT return TD, a fumble-recovery TD, and a blocked punt or FG return TD.
- The points-allowed (PA) tiers. RotoWire and RotoGrinders give the same tiers.
- Roster and $50k cap, from RotoWire (2023).

**PA definition (NOT officially verified):** DKNetwork's 2022 Reignmakers article (a different DK format) says PA counts only points allowed while the defense or special teams is on the field, so it excludes points off offensive turnovers such as pick-sixes. → We test this empirically (see docs/RESEARCH.md §C).

**Scoring history:** the 300-yard and 100-yard bonuses existed by 2016 (RotoWire 2016; 4for4 2018). The agent found no DK DST rule change in 2024–2026. The 2024 bonus change it found belongs to FanDuel, not DK. It did not verify any DK scoring rules for 2014–2015.

## Late swap (NOT officially verified)
Per Stokastic, NFL late swap locks each player at his own game's kickoff. Contests without late swap lock at the first kickoff. Check the "Lineup Edits" section on each contest's page.

## nflverse
- Per the docs, as of Nov 2024:
  - player stats update nightly, 3–5am ET, during the season
  - schedules update about every 5 minutes
  - snap counts update 4 times a day
  - PFR advanced stats update daily at 07 UTC
- **Schedules: the docs don't say whether `spread_line` and `total_line` are opening or closing lines.** Positive spread = home team favored. → For no-leakage work, we store our own pre-lock line snapshots, each with an `available_at` timestamp. We treat nflverse lines as closing-ish, and any back-test that uses them carries a mild leakage caveat.

## Open-Meteo
- Free for non-commercial use: <10,000 calls/day, 5,000/hour, 600/minute.
- CC-BY 4.0.
- The ERA5 archive lags about 5 days.
- This is fine for a personal tool. Re-check the terms if the tool is ever monetized.

## ESPN site.api
Undocumented and unsupported, with no published terms of use. If we use it: cache everything, wait ≥300 ms between calls, and back off on 429 errors.
