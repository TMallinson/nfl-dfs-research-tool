# Video notes: rdJlcBI7ejM (Ship It Nation, "NFL DFS Week 14 Leverage Lane")

Compiled 2026-12-13 by a research subagent from the auto-caption transcript, which was fetched with youtube-transcript-api (2,394 segments). The notes paraphrase the transcript; timestamps are m:ss. The video was uploaded 2026-12-12 and runs 1:26:51. The hosts are Alex Blickle (Blick Analytics) and AJ (FTN ownership projections). The tool on screen is **Blick Analytics**, a commercial human-built suite; the captions render its name as "Epic analytics".

**Important caveat.** The video does **not** mention 10,000 joint sims, the 1,665-lineup field, any AI build or tech stack, percentile definitions, or any back-test or ROI numbers. A grep of the transcript confirms this. Treat the video as a source of directional hints only, not formulas.

## Metric findings
| Metric | What the video says | Confidence it tells us the formula |
|---|---|---|
| OWN SE/HS/MME | (20:40–21:19) Alex sets a per-player SE target, starting from a formula and then manually adjusting ~90% of players. A contest-sim "field generation" layer then builds lineups from other sites' projections plus sharp-vs-casual building tendencies. The displayed ownership is that layer's output. A "high stakes solver" derives HS from the SE target. Example: Zay Flowers at HS 24.5 / SE 22 / MME 18. HS > SE is read as steam; HS < SE as "protected". QB ownership is driven largely by WR choices (50:41). | medium on structure, low on numbers |
| CON OWN, Δ | (12:17, 17:50–18:30, 76:31–78:30) CON OWN is the share of field lineups containing a player, given the players already selected; players can also be excluded. Δ = CON OWN − unconditional ownership. Examples: with Flowers selected, Chase drops 17%→7%. Bowers given Mendoza is 61%; Bowers with Herbert and Mendoza both out is about 1–2%. | high, as a lookup over the simulated field per contest type |
| GPP SCORE | (15:35–15:55, 43:53, 53:45, 77:12–77:24) Finds slate-breakers and "good chalk". It is ownership-aware: Bowers is negative at 8% owned and would be about +5 at 2%. A player who "sims well" (Njoku) can still be negative. | low–medium; looks like sim top-X% rate vs ownership (a leverage measure) |
| VALUE | (43:17–43:30, 46:30–47:20, 24:28–24:40) Built from past contests: what top-1% lineups got at each position and price point. Measured in points (±), e.g. Downs +6. | medium-high: PROJ − a position×salary benchmark from historical top-1% lineups |
| PROJ | Alex calls it "conservative" (24:28). It regresses efficiency heavily to priors, has a route-count efficiency penalty, a designed-QB-run variable, redistributes injury opportunity (with manual fixes), and is checked against props/markets. Mean vs median is not stated. | low |
| CEILING / SUPER CEILING | (31:44–32:17, 34:03) Comes from the sim distribution and is driven by explosive-play rate. Ceiling moves less than PROJ when PROJ changes. No percentiles are given. | low; hypothesis is p90–95 / p99 |
| MATCHUP | The column is not discussed. The hosts use FTN adjusted line yards, explosive-run rates, and coverage splits informally. | none |
| Sim | (63:20–66:10, 81:45–83:44) Runs three "worlds" (market, sharp, own) and reads sim ROI and top-0.1% rate per world. Correlations are both direct (QB–receiver) and environment-driven: opposing RBs both benefit from a shootout. Game totals are fat-tailed ("30 or 55 more likely than 43"). | medium on structure |

## Strategy claims (no sample sizes anywhere, so all weak)
- Anecdotal or tool-backed:
  - Field lineups under-pair expensive WRs.
  - Chalk is fine when its median outcome is high.
  - Cheap TE chalk can balloon (Autton went from ~10% projected to ~22%).
- Opinion:
  - Cap chalky WRs at 2–3 per lineup.
  - Watch where the pivots go when a player's ownership passes 40%.
  - Use cheap low-owned WRs as leverage.
  - Volatile players are MME plays, not SE.
  - Don't put a TE in FLEX alongside Bowers.
  - Rain hurts short passing more than deep.

## Hypotheses to test (against the reference CSV, not this video)
1. PROJ: compare our sim mean vs p50 against the reference. Expect it to sit slightly below consensus.
2. CEILING / SUPER CEILING: fit candidate percentile pairs (p90/p99, p95/p99, p95/p99.5). Expect the RB/WR ceiling ratio to exceed QB's.
3. VALUE: test PROJ − f_pos(salary), with f fit from top-1% lineups' points by position and salary.
4. GPP SCORE: test top-1% or optimal rate minus ownership, a ratio of the two, and a per-position z-score. It should flip sign when ownership moves from 8% to 2%.
5. OWN: compare HS − SE against value; check QB ownership vs its teammate WR ownership; test whether MME is a flattened version of SE.
6. CON OWN / Δ: reproduce them from our simulated field, and check them on the real 4,342-lineup field.
7. MATCHUP: test it against trailing fantasy points allowed by position, with and without opponent adjustment.
8. Run each lineup against three fields (market, sharp, own projections). Report the ROI spread across them as field-model uncertainty.
9. The 10,000-sim and 1,665-lineup figures must come from somewhere else. Find the reference site's own documentation before relying on them.
