# A2. Payouts, ownership leverage, duplication, simulation and bankroll

Compiled 2026-12-13 by a research subagent. It read each source unless the entry says "snippet" (only a search-result snippet was seen).

**Bottom line:** free sources have **no measured ROI gain from ownership leverage** and **no measured NFL-classic dupe rate by field size**. Both have to come from our own data.

## 1. Ownership leverage
- **Moffitt & Ziemba, "Does it Pay to Buy the Pot in the Canadian 6/49 Lotto?"** arXiv:1801.02959 (https://ar5iv.labs.arxiv.org/html/1801.02959). Strong evidence for the mechanism, weak as DFS evidence.
  - When prizes are split among everyone holding the same pick, your payoff depends on how *popular* your pick is.
  - A winning ticket on popular numbers gets about 17% of the pot; one on unpopular numbers gets about 36%.
  - This is the formal basis for ownership leverage. It also suggests the leverage premium is smaller in small fields (untested).
- **Thaler & Ziemba (1988), "Parimutuel Betting Markets," J. Econ. Perspectives 2(2)** (https://www.aeaweb.org/articles?id=10.1257/jep.2.2.161). Abstract only. Background on the favourite-longshot bias and unpopular-number effects.
- **Betz (2022), Fantasy Footballers** (https://www.thefantasyfootballers.com/dfs/nfl-dfs-strategy-optimal-roster-construction-for-tournaments/). Weak–moderate: winners only, tiny sample.
  - In 2021 DK small fields (250 and 370 entries), winners averaged **2.93** players under 10% owned. Milly Maker winners averaged **5.10**.
  - 2020–22 Milly winners: 89% had a QB stack, 83% a game stack.
- **Purdum (2015), ESPN Chalk** (https://www.espn.com/chalk/story/_/id/13948971/daily-fantasy-how-much-advantage-does-player-ownership-data-really-give). An opinion poll of players. It gives no ROI figures.
- Also read, all opinion or weak:
  - Stokastic SE guide: its ownership numbers are made up.
  - 4for4 (2018): "winners average 4 players under 10% owned," with no sample size.
  - FantasyLabs Milly winners 2018 (n=17): all stacked; 15 of 17 had a player over 20% owned; 44% of the field used the full $50k.

## 2. Duplication
- **RotoGrinders, Milly Maker golf analysis (2016)** (https://rotogrinders.com/articles/draftkings-milly-maker-masters-lineup-analysis-1258937). Moderate evidence; golf, very large field.
  - 205,732 entries; 72.7% unique.
  - Lineups using the full $50k cap were 65.5% unique. Leaving $500–1,000 unused raised that to **89–98%**.
  - 8 of the 10 most-duplicated lineups spent the full cap.
- **RotoGrinders, Avoiding Lineup Duplication (2015/16)** (https://rotogrinders.com/articles/draftkings-milly-maker-strategy-avoiding-lineup-duplication-748722).
  - About 30% of full-cap lineups were duplicated.
  - The most popular lineup was entered about 122 times, so a $1M first prize would split to about $8.2k each.
- **wjwhitmire/dfs-dupe** (https://github.com/wjwhitmire/dfs-dupe). Weak: unvalidated.
  - Models dupe probability as the product of the players' ownerships × exp(−salary left/1500) × a correlation factor c, then a Binomial over the field.
  - The author says it under-counts dupes of popular stacks. It is a **baseline to beat**.
- **ETR Showdown 101** (snippet; the page returned 403 when fetched). Weak.
  - For Showdown, product-of-ownership explained r²=0.43 of dupe counts.
  - Top-1% lineups with a negatively correlated pairing were duplicated about 5.6×, vs 15.7× for others.

## 3. Correlated simulation
- **4for4 (2018), Definitive Guide to Stacking** (https://www.4for4.com/2018/preseason/definitive-guide-stacking-draftkings). Moderate; covers 2013–17.
  - How often a pair scores 50+ DK points: QB+WR1 15.3%, QB+RB1 7.5%, QB+WR2 7.2%, QB+TE1 5.6%, QB+DST 1.8%.
  - When a QB scores 25+, the opposing QB also does 61.1% of the time and the opposing WR1 26.2% of the time.
  - → Use these threshold rates as sim checks, recomputed from nflverse 2018–26.
- **Betz/FantasyLabs correlations.** Weak–moderate; no method given.
  - QB with his own WR1 .57, WR2 .51, TE1 .51, RB1 .43, RB2 .31.
  - QB with the opposing WR1 .39 and RB1 .38.
  - "RB–RB .29": implausible if same-team; verify.
- **chanzer0/NFL-DFS-Tools** (https://github.com/chanzer0/NFL-DFS-Tools). Moderate as a reference implementation, with no calibration published.
  - Gaussian copula with Iman–Conover reordering; skewed marginals (gamma, lognormal, skew-normal, …) rescaled to each player's projected mean and SD.
  - The field is generated from ownership plus a stack rate (65% in the sample config).
- **Advanced Sports Analytics (2022)** (https://advancedsportsanalytics.substack.com/p/getting-ready-for-nfl-simulations). Opinion: anchors each sim on a "key player" and shifts the others' distributions.
- **Stokastic, Projections vs Simulations (2026)** (https://www.stokastic.com/articles/dfs-strategy/dfs-projections-vs-simulations). Marketing; its examples are hypothetical. Uses 10k sims.

## 4. Ceiling definitions
- **4for4:** floor = p15, ceiling = p85 (https://www.4for4.com/nfl-dfs-floor-ceiling-projections). No calibration published.
- **FantasyLabs:** ceiling = top 15% of outcomes (snippet).
- → An 85th-percentile "ceiling" is **not** the tail that wins GPPs. Show p50, p85, p95, p99 plus a tail mean, and check coverage.

## 5. Bankroll
- **MacLean, Thorp & Ziemba, "Good and Bad Properties of the Kelly Criterion"** (https://www.stat.berkeley.edu/~aldous/157/Papers/Good_Bad_Kelly.pdf). Strong evidence.
  - Half Kelly keeps 75% of full Kelly's growth, and raises P(double before halve) from 0.67 to 0.89.
  - Over-estimating your edge is the main hazard, so use fractional Kelly.
- **Busseti, Ryu & Boyd, "Risk-Constrained Kelly Gambling,"** arXiv:1603.06183. Kelly with a drawdown constraint, for arbitrary discrete payoffs. → Suits the real payout table and correlated 3- and 5-entry sets.
- **Practitioner rules** (opinion only):
  - RotoGrinders: risk 2.5% of bankroll per slate if all GPP; hold 100–150 GPP buy-ins.
  - Footballguys: a Kelly example.
- **Back of envelope:** with per-entry ROI SD σ≈3.6 and a true edge μ=+10%, full Kelly is μ/σ²≈0.8% of bankroll per entry. That is about $6.5k of bankroll per $50 entry at full Kelly, $13k at half, and $26k at quarter.

## 6. Measuring edge
- **Getty, Li, Yano, Gao & Hosoi (2018), "Luck and the Law," SIAM Review 60(4)** (https://arrow.utias.utoronto.ca/~myano/papers/glygh_2018_fantasy_sports.pdf). Strong that skill exists; not about GPP ROI.
  - FanDuel 2013–15 head-to-head and 50/50 contests.
  - The most active players had a 0.61 win fraction vs 0.48 for the least active.
  - Real NFL rosters beat random legal rosters 86% of the time.
  - Players quit after losing streaks, which biases win-rate analyses.
- **McKinsey (2015)** (secondary sources only; the original wouldn't load). MLB, first half of 2015: the top 1.3% of players took 91% of the profits. → Use a low prior on "my ROI is positive."

### Worked example: how many entries to measure ROI ±10pp (95% CI)?
Setup: a $50 single-entry contest with 3,500 entries, 15% rake, 22% of the field paid, min-cash 1.5–2×, and payouts that decay with rank as rank^(−b), b = 0.6–1.0.
- Per-entry ROI SD is **2.6–6.4** (260–640%); about 3.6 in the middle case.
- Entries needed: n = (1.96·σ/0.10)² ≈ **4,900** (range 2,600–16,000).
- One single-entry per week is about 17 per season, so ~270 seasons.
- 5-max entries from one contest are highly correlated, so they add little.
- → **Your own results can't confirm a 5–10pp edge.** Use back-tests across many historical slates instead, with slate-clustered CIs.

## Synthesis
1. Prize-splitting works like the lotto / pari-mutuel pools above, which gives a formal basis for leverage.
2. The EV of leverage in NFL GPPs is **unmeasured**: all the evidence is descriptive.
3. Small fields may need fewer contrarian pieces (2.93 vs 5.10), but that is one year, uncontrolled.
4. Dupes rise with spending the full cap and with joint ownership. Leaving $500–1k cuts dupes sharply in golf; NFL magnitudes are unknown.
5. The field model needs joint (stack-aware) tendencies; picking players independently under-counts dupes.
6. Recompute correlation tables from nflverse, conditioned on game total and spread.
7. Existing open-source sims use copulas with skewed marginals and publish no calibration. Our calibration work would be new.
8. Ceiling p85 ≠ the GPP tail, so show multiple quantiles.
9. Measuring ROI to ±10pp takes ~5k entries, so the evidence has to come from back-tests.
10. Bankroll: use a small fraction of Kelly, or a drawdown-constrained version, on the real payout table.

**Measure on our own data:** dupe rate by salary left (needs W13 salaries); the stacked share; joint ownership vs dupe count.

## Commonly repeated claims that lack evidence
- "Fade chalk."
- "Winners have N low-owned players."
- "Ownership data is worth X ROI."
- "Sims beat medians."
- "Ceiling = p85 is the GPP outcome."
- Published correlation tables without a method.
- "Risk X% of bankroll per slate."
- "1% of players take 90% of profits" (as a statement about NFL).
- Generalizing old FanDuel 50/50 skill results to GPP ROI.
