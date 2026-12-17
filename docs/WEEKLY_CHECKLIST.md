# Weekly data checklist (you)

DK keeps contest-standings CSVs for **about 10 days** after a contest ends. Older ones download as 0 bytes.

## Before lock (Wed–Sat)
- [ ] Lobby → NFL → Classic main slate → **Export to CSV**. Save it as `data/user/salaries/<season>_w<week>_main.csv`.

## Within 10 days after the slate (Tue is easiest)
- [ ] For **every contest you entered**: My Contests → Results → open the contest → **Export Lineups to CSV**. Save it to `data/user/contests/`, keeping DK's `contest-standings-<id>.csv` name.
- [ ] **One large single-entry contest you did NOT enter**, ideally 500–5,000 entries: Contest Lobby → NFL → **Watch Live** → open the contest → **Export Lineups to CSV**. *(DK help article KB0010448 documents this path for contests you're not in. Please confirm it works on your account the first time.)*
- [ ] **One high-stakes contest you did NOT enter**, same path. This is our HS ownership sample.
- [ ] Forgot the pre-lock salary export? A **post-lock** DKSalaries.csv from the same draft group works too (verified W13).
- [ ] For each contest, save its **contest JSON** (steps below). It has the buy-in, payout table and sizes, none of which are in the standings CSV, and the EV engine needs the payout table. If that doesn't work, add a row to `data/user/contests/contest_info.csv` by hand.

## Contest details + salaries for a past contest (in your own logged-in browser)
1. Open `https://api.draftkings.com/contests/v1/contests/<contestId>?format=json` and save it (⌘S, format "Page Source" or "Raw") as `data/user/contests/<contestId>_contest.json`. This has the entry fee, payout table, sizes and `draftGroupId`.
2. Find `draftGroupId` in that page (⌘F). Then either:
   - open `https://www.draftkings.com/lineup/getavailableplayerscsv?draftGroupId=<id>`, which downloads a normal DKSalaries.csv; save it as `data/user/salaries/<season>_w<week>_main.csv`; **or**
   - open `https://api.draftkings.com/draftgroups/v1/draftgroups/<id>/draftables` and save it as `data/user/salaries/<season>_w<week>_main_draftables.json`.
3. If either page shows "Access Denied" or comes back empty for an old slate, tell me. The fallback is to type the salaries for the ~200 players drafted in our contests.

## Monthly
- [ ] DK → Account → **Entry History** export → `data/user/entry_history.csv`.

## Lines snapshots (me, automated by command — run before lock)
Run each of these once: Thu evening, Sat evening, and Sun about 11:30 ET (one ESPN request each). This gives W15+ leak-free pre-lock lines.
```bash
uv run dfs ingest lines --season 2026 --week <n>
```

## Then run (after you've saved the files above)
```bash
uv run dfs ingest week --season 2026 --week <n>
```
This refreshes current-season nflverse data, ingests the week's contest CSVs (their week comes from the contest JSON), and rebuilds every mart.

## Projections for the upcoming week
Run this after the Friday injury report, then again on Sunday morning:
```bash
uv run dfs ingest nflverse
uv run dfs ingest lines --season 2026 --week <n>
uv run dfs project --season 2026 --week <n>
uv run dfs sim --season 2026 --week <n>
```
The output says which inputs were carried forward: roster, injuries, lines. An "everyone treated as healthy" note means nflverse hasn't published that week's injury report yet, so check the news yourself.
Re-run the full back-test (`uv run dfs backtest projections`, about 10 min) after model changes, not every week.

## Ownership for the upcoming week
- After `dfs project` (needs DKSalaries.csv ingested): `uv run dfs own --season <season> --week <week>` prints OWN SE / HS / MME and stores them in `ownership_projection`. The model refits on every stored contest before that week.
- After new contest CSVs are ingested and `dfs build` is run: `uv run dfs backtest ownership` refreshes the walk-forward record (`ownership_oos`).
- Caveat: the live forecast uses Friday status. Game-day inactives (about 90 minutes before kickoff) move ownership a lot, for example a cheap backup whose starter sits. The late-swap news feed is a Phase 6 item.

## Lineups (after `dfs project` and `dfs own`)
- SE: `uv run dfs optimize --season <s> --week <w> --contest-type SE --entries 1 --size <entries> --fee <buy-in>`
- 3/5-max: the same with `--entries 3` or `--entries 5`, plus `--contest-type HS` for $300+ buy-ins.
- Pass `--contest-id <id>` to use the exact payout table of a stored contest. Otherwise the payouts are a rescaled template from the closest stored contest of that type.
- Runtime: about 10–15 minutes per slate and contest type (field generation); later runs reuse the cached fields.
- Lineups are chosen and reported against a field stronger than our projections suggest: +7 pts for $20+ contests, +3 below $20 (field strength by stakes, DECISIONS #65/#66). `ev` and `ev_rank` match. The run info shows `field_strength`. The ROI level is uncertain: field strength varies by about ±6 pts from slate to slate, and on 2026 our own lineups did better than this level implies. Neither number is a forecast to bet on, and leverage ranking is still unproven.
- After the slate, once the standings CSVs are in: re-check the break-even strength (DECISIONS #66). It is the strength at which our predicted ROI of all real entries equals their realized ROI, about −rake.
- Neither is a forecast to bet on. On 13 real-field slates, no EV ranking beat ranking by projected mean.
## Late swap (Sunday, after the early games kick off)
- `uv run dfs late-swap --season <s> --week <w> --lineup "QB name,RB,...,DST"`. Players in games that have started stay fixed. It prints the EV-best swap for the rest.
- Caveat: the game-day inactives feed is not built yet, so re-run `dfs project` after the inactives are out if possible.

## Sunday morning, before lock (consensus projections, DECISIONS #63)
- About 11:45 ET, after the early games' inactives: `uv run dfs ingest sleeper --live --season <s> --week <w>`, then `uv run dfs project --season <s> --week <w>`. The output notes say "consensus with Sleeper (N players matched)".
- Then re-run `dfs own` and `dfs optimize`. Re-snapshot before late swap for the 4 pm games.
- Monthly or after the season: `uv run dfs ingest sleeper` then `uv run dfs backtest consensus` to refit the blend on the new weeks.
