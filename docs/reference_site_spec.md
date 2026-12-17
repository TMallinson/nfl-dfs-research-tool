# Reference site: design + reverse-engineering spec
Source: screenshots of another AI-built NFL DFS tool, shown in the Ship It Nation video
https://www.youtube.com/watch?v=rdJlcBI7ejM (2026 Week 14 main slate, data "UPDATED 2026-12-11 11:41 PM ET").
Screenshots: data/reference/reference_screenshots/. Transcribed numbers: data/reference/week14_2026_reference.csv.
Goal: reproduce the information design (not the branding) and reverse-engineer and back-test its metrics.

## Page 1 — Slate table
- Title "NFL Main Slate — <season> Week <n>". Subtitle: "main-slate ownership · per-position GPP leverage scores · projection · ceilings — from 10,000 joint slate simulations".
- Muted "UPDATED <timestamp> ET" line.
- Controls: search box, team dropdown (ALL TEAMS), position pills ALL/QB/RB/WR/TE/DST (active pill = teal/green outline + green text), CSV download button on the right.
- Columns: PLAYER, TEAM, OPP ("@" = away), POS, $, GPP SCORE, VALUE, OWN SE %, OWN HS %, OWN MME %, PROJ, CEILING, SUPER CEILING, MATCHUP.
- Click a header to sort (arrow on the active column); hover a header for its definition tooltip; footer "N players · click a column to sort · hover a header for its definition"; collapsible "COLUMN KEY" panel.
- Look: near-black background, monospace numbers and labels, bold sans-serif title, uppercase muted headers, centered cells, subtle row dividers. Signed values green when positive, red/salmon when negative. PROJ/CEIL colored by tier (green normal, red when low). Bright-green cell highlight on hover/selection.

## Page 2 — Conditional lineup builder
- Condition chips: "IN: <player> ×" (also support OUT), an "OR MODE" toggle, and "clear".
- Summary line, e.g. "715 lineups expected to meet these conditions in this 1,665-lineup field (43.0% of the field) · shape RB 2.45 / WR 3.33 / TE 1.22 (field 2.40 / 3.37 / 1.24)".
  - "Shape" = average RB/WR/TE count per lineup, FLEX included (sums to 7.0).
- Table columns: [+ / ✓], PLAYER, POS, TEAM, OPP, SAL, OWN, CON OWN, Δ, PROJ, GPP, VALUE, CEIL.
- Right panel "BUILDING": $used / $50,000 · $remaining-per-open-slot; slots QB, RB1, RB2, WR1–3, TE, FLEX, DST; running PROJ; "SAVE TO OPTIMIZER / SIM →" button.

## Metric hypotheses (each must be tested; record results in docs/BACKTESTS.md)
- PROJ: user believes it is the median. Test median vs mean of our sim distribution; the distributions are right-skewed, so the two differ.
- CEILING / SUPER CEILING: upper percentiles of the 10k-sim distribution. Test p80/p85/p90/p95 for CEILING and p95/p97.5/p99 for SUPER. Pick the pair that minimizes error across all players.
- VALUE: projection minus a position-specific salary-implied expectation.
  - QB fits almost exactly: VALUE ≈ PROJ − (0.3 + 3.0 × salary/1000). Goff 23.0 @ 6600 → 2.9 ✓; Purdy 20.3 @ 7000 → −1.0 ✓; Milton 18.3 @ 5400 → 1.8 ✓.
  - RB is roughly PROJ − (3.0 × sal/1000 − 4.6), but drifts at the extremes.
  - WR/TE are clearly nonlinear. Fit a smooth curve (polynomial, LOWESS or isotonic) per position, on this slate's player pool vs on historical data, and see which reproduces the numbers.
- MATCHUP: identical for every player at a position on the same team (KC TEs +15.2%, TEN TEs +11.7%, BAL WRs −2.2%, LV TEs −4.6%, CAR TEs −4.5%).
  - So it is opponent DK points allowed to that position vs league average, in %, probably schedule-adjusted and/or regressed. Test windows (season-to-date, last N) and adjustments.
- OWN SE / HS / MME: projected ownership for three field types. MME is flatter: chalk is lower (Hubbard SE 42.6 vs MME 34.4) and low-owned players are higher.
- GPP SCORE: "per-position GPP leverage". Likely (sim optimal-lineup rate or top-X% lineup inclusion rate) − projected ownership, scaled within position.
  - Evidence: Hubbard −9.9 at 42.6% own, Bijan −12.6 at 24.2%, J. Taylor +13.8 at 15.0%, Josh Downs −12.3 at 19.7%.
  - Test: from our sims compute optimal %, top-0.1% / top-1% inclusion, then regress the reference GPP on (rate − own) variants, per position and across positions.
- Builder OWN: does not exactly equal OWN SE (Gibbs 16.4 vs 16.9; Bijan 24.1 vs 24.2). This is consistent with ownership realized in a simulated 1,665-lineup field.
- CON OWN: a player's ownership among simulated field lineups that satisfy the condition.
- Δ (verified on all 9 visible RBs within ±0.1): Δ = CON OWN − OWN × k, where
  k = (conditional RB shape − 1) / (field RB shape − OWN of the locked player) = (2.45 − 1) / (2.40 − 0.43) ≈ 0.736.
  - That is, Δ is the excess pairing vs independence after removing the slot the locked player uses. Generalize to any position or condition set.
- Possible flaw to check: field TE shape 1.24 implies ~24% TE in FLEX, which is likely too high vs real DK fields. Measure the real FLEX mix from contest CSVs.
- Reference CSV gaps: Dylan Sampson (CLE RB, $4,900) has no OWN SE/HS/MME or SUPER CEILING in the transcription. The builder screenshot shows OWN 14.1, but builder OWN ≠ OWN SE, so it is not imputed.
- Real-field check (2026-12-13, W13, 2 SE contests): the real FLEX mix is RB 52% / WR 31% / TE 17%, shape 2.52 / 3.31 / 1.17. The reference field's 1.24 TE shape over-uses TE. See docs/BACKTESTS.md.

## Transcript evidence (Phase 1, 2026-12-13): full notes in docs/research/video_rdJlcBI7ejM.md
- **Who built it.** The hosts present the on-screen tool as **Blick Analytics** (Alex Blickle, blickanalytics.com), a commercial product. The audio says nothing about it being AI-built. The audio also never mentions "10,000 joint slate simulations" or the 1,665-lineup field; those appear only on screen. So the screenshots remain the source for those two facts.
- **Ownership pipeline.** Alex sets per-player SE targets (formula + heavy manual edits). A contest-sim field generator then builds lineups from them, mixing sharp and casual building tendencies and other sites' projections. The displayed OWN is that generator's output, and HS comes from a separate "high-stakes solver". This explains why builder OWN ≠ OWN SE: the builder reads realized ownership in the simulated field.
  - HS > SE is read as "steam" (e.g. Zay Flowers HS 24.5 / SE 22 / MME 18).
- **VALUE (the audio gives a definition).** Based on what past top-1% lineups scored at each position and salary. In points.
  - Supports the "PROJ − f_pos(salary)" hypothesis, with f fit from **historical top-1% lineups**, not this slate's pool.
  - The audio implies a very nonlinear TE curve.
- **GPP SCORE.** Ownership-aware: Bowers is negative at 8% owned but would be about +5 at 2%. A player can "sim well" and still score negative. This is consistent with (top-X% rate − own) leverage.
- **CEILING.** From the sim; driven by explosive-play rate, so it moves less than PROJ when PROJ changes. No percentiles are given.
- **The sim runs three "worlds".** Market lines, sharp tendencies, and the author's own projections. Lineup ROI is read per world.
  - → Adopt as our field-uncertainty propagation: report EV across ≥3 field models.
- **Not explained anywhere:** MATCHUP, mean vs median for PROJ, ceiling percentiles, the 1,665 figure, stacking/dupe rules.
