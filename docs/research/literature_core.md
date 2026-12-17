# A1. Core DFS game theory and portfolio literature (subagent review, 2026-12-13)

**Correction:** arXiv 1909.12938 is a Fantasy Premier League paper, **not** Haugh & Singal. Cite Haugh & Singal by its DOI or SSRN page.

## 1. Haugh & Singal (2021), "How to Play Fantasy Sports Strategically (and Win)"
*Management Science* 67(1):72–92. DOI 10.1287/mnsc.2019.3528; SSRN 3393127; open manuscript at http://www.columbia.edu/~mh2078/DFS_Revision_1_May2019.pdf

**Opponent model**
- Each position has selection probabilities p ~ Dirichlet(α), with log α = Xβ, fit in Stan.
- Features: a constant, FantasyPros' ownership estimate, salary, and the authors' projection. They say adding momentum would have helped.
- Training uses weeks 1…T−1 of the same season.
- Fixing p at its point estimate made portfolios **overconfident**, so the uncertainty in p must be kept.
- Stacking enters through a copula mixed with probability q (QB + his WR1). q was estimated from about 300 hand-collected entries.

**Objective**
- Maximize Σ_d R_d·P(F > G_(r_d)), where G_(r_d) is the opponent benchmark score for payout tier d.
- Solved as a series of mean + λ·variance binary quadratic programs.
- The best λ was about 0 for double-ups and large for top-heavy contests.
- The covariance between our lineup and the benchmark matters.
- The benchmark G is approximated by a quantile of one opponent's score. That approximation suits a field of ~200k, not 500–5,000.

**Multiple entries**
- The objective is submodular, so greedy selection is guaranteed to reach at least 63% of the optimum.
- They use greedy selection with an overlap cap γ and no repeated lineups.
- Without forced diversity, greedy produced only about 10 distinct lineups out of 50.

**Results**
- Setting: FanDuel NFL 2017, 17 weeks; top-heavy contest with ~200k entries; 50 entries of $1 each.
- Profit $280.74 (the benchmark made about ⅓ of that).
- The "350%" headline is profit ÷ peak capital. As a return on the $850 in fees it is about 33%. The model itself had predicted about $6k.
- Double-up and 5×-up contests showed no robust edge.
- Most of the model-implied value comes from knowing ownership at all. The Dirichlet uncertainty added about 10% more.
- The QB 95% prediction intervals covered about 95%, with big misses (Elliott at ~80%).

**Strength**
- Method: moderate. Profit claim: weak (one season, n=17).

**For us**
- Simulate a **finite field explicitly**, including dupes.
- Carry ownership uncertainty through to EV.
- Don't reuse their γ (6 of 9 players, N=50).

## 2. Hunter, Vielma & Zaman, "Picking Winners in DFS Using Integer Programming"
arXiv 1604.01455

**Setting**
- **No NFL.** DK NHL in 2015 (38 contests, up to 24k entries) and MLB in 2016 (10 contests, 38–57k entries).

**Method**
- Objective: maximize P(at least one lineup wins).
- Heuristic: high mean, high variance, low correlation between lineups.
- Greedy integer programs with stacking constraints and an overlap cap γ.

**Results**
- With one lineup, the median profit was −100%. Mean profit was driven by outliers.
- The order lineups were created in barely related to how they finished (ρ = 0.09).
- The best γ was about 7 on slates under 4 games and about 4 on slates over 9 games.
- MLB: finished 1st, 2nd, 3rd and 7th across 10 contests.

**Strength**
- Logic: moderate. Profit: weak.

**For us**
- The overlap cap should shrink as the slate gets bigger.
- For 3–5 entries, choose the cap by simulation.

## 3. Getty, Li, Yano, Gao & Hosoi (2018), "Luck and the Law," *SIAM Review* 60(4)
DOI 10.1137/16M1102094

- FanDuel 2013–15 head-to-head and 50/50 contests: about 190k NFL head-to-head players and 312k NFL 50/50 players.
- Skill outweighs luck after about **25 games in NFL** (about 5 in NBA, 20 in MLB, 40 in NHL).
- Strength: strong that skill exists. Says **nothing about GPP ROI** after rake.
- For us: this is a statistical-power warning.

## 4. Musco, Sviridenko & Thaler, "Determining Tournament Payout Structures for DFS"
arXiv 1601.04203

- Payout tables follow an approximately power-law curve with buckets of equal prizes and a minimum cash of about 1.5× the entry fee. Ties split the prize.
- For us:
  - Use DK's real payout table.
  - A power law is a fallback for synthetic fields.
  - Payouts get more top-heavy as field size grows.

## 5. Bergman, Cardonha, Imbrogno & Lozano, "Optimizing the expected maximum of two linear functions…"
arXiv 2112.07002

- Picks 2-entry portfolios by maximizing E[max] under a Gaussian model. The problem is NP-hard, so they use a cutting-plane method.
- Tested on 16 DK NFL **Showdown** contests in 2018: +$5k exact vs −$4k sequential.
- Strength: weak–moderate; n=16, which is noise.
- For us: **choose 3- and 5-max entries jointly**, using simulated E[max] or marginal EV.

## 6. Evans, Roush, Pitts & Hornby (2018), *Journal of Gambling Studies* 34(3)
DOI 10.1007/s10899-018-9766-y. Only the abstract was read.

- DK NBA: winners draft differently from losers. Players who enter more lineups profit more often.
- For us: the field model needs a **sharp, multi-entry subpopulation**.

## 7. Clair & Letscher (2007), "Optimal Strategies for Sports Betting Pools," *Operations Research* 55(6)
Preprint: https://www.stat.berkeley.edu/~aldous/157/Papers/clair.pdf

- In pick'em pools the public over-bets favorites.
- The optimal picks get **more contrarian as the pool grows**. Picking all favorites loses in pools of thousands.
- For us: this predicts more leverage at 5,000 entries than at 500, and more in SE than in a diversified 5-max. The size of the effect has to be simulated.

## 8. Mlčoch (CTU thesis 2021; *ITOR* 2024, DOI 10.1111/itor.13344, unread)

- Soccer (EPL on FanTeam). A generative simulation feeds a mixed-integer quadratic program that rewards mean, variance and within-lineup covariance, and penalizes correlation between lineups.
- Fields of 1.2–1.9k players: profit over 10 test weeks, driven by outliers.
- They cut down the portfolio size when the field shrank.
- Strength: weak.

## 9. Beal, Norman & Ramchurn (2020), *IJCSS* 19(2)

- An NFL MIP optimizer on FanDuel 2014–17.
- Reported 81.3% of weeks above a fixed "cash line", which is an average figure, not real contest data.
- Weak; do not cite it as evidence of GPP profit.

## Abstract-only reads
- Seel & Strack (2013), *Journal of Economic Theory*: risk-taking in winner-take-all contests.
- Easton & Newell (2019), *Journal of Sports Analytics*: skill vs chance.
- DK NFL cohort of 10,385 players, *Journal of Gambling Studies*: behaviour only.
- Sharpstack Cholesky white paper.
- AMS-553 course project.

## Searched for, NOT found
- A peer-reviewed DK NFL Classic ownership model fit to entry-level data.
- Any measurement of optimal leverage vs field size.
- Any measurement of dupe frequency or the cost of prize-splitting.
- → Our contest CSVs are the primary source for all three.

## Synthesis (pipeline implications)
1. **Opponent model:** Dirichlet-style position shares regressed on salary, projection, external ownership and momentum. Keep posterior uncertainty; use strong priors, since we have n=1 slate. Report interval coverage by position.
2. **Joint field structure is the weakest point in the literature.** Calibrate stack rate, bring-back rate, salary used and dupe rate from our CSVs. Treat all of them as uncertain.
3. **Simulate a finite field explicitly** at 500–5,000 entries, rather than using the quantile shortcut.
4. **EV objective:** Σ payout tier × P(finishing in that tier), with dupe splitting, using the real payout table. Not P(win).
5. **Variance should come from correlated game environments in the simulation,** not from a hand-set λ.
6. **3/5-max:** greedy marginal EV over a candidate pool, evaluated jointly (E[max]). Choose the overlap cap by simulation.
7. **SE:** pick the single highest-EV lineup. It is usually not the highest-mean lineup. Report P(top 1%) and ROI with bootstrap intervals.
8. **Leverage vs field size:** estimate it by simulation at 500, 1k, 2.5k and 5k entries, with field uncertainty.
9. **Include a sharp, optimizer-like subpopulation** in the field and test sensitivity to its size.
10. **Evaluation:** published profits come from n of 10–38 contests. Getty's ~25-game crossover means many slates are needed. Always report ranges.

## Claims NOT well supported
- P(win)-maximizing portfolios with low overlap for 3–5 entries. This is untested; the studies used 50–200 entries.
- Haugh & Singal's "350%" (really about 33% on fees, in one season).
- Transferring any specific γ, stack count or λ between sports or sites.
- That Dirichlet ownership models are calibrated for DK, SE or HS contests, or for non-QB positions.
- That Gaussian lineup scores are right in the tail.
- That skill evidence from 50/50 and head-to-head contests means GPP profit after rake.
- Beal's 81.3%, Bergman's +$5k, and Mlčoch's profits as evidence of an edge.
- Any published dupe-rate estimate (we found none).
