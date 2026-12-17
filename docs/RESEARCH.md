# Research notes (Phase 1, 2026-12-13)

Detailed notes are in `docs/research/`. Each one comes from a subagent that read the primary sources. I checked the claims that matter for design against our own data where we could. Evidence-strength ratings are inside each file.

| File | Contents |
|---|---|
| [research/literature_core.md](research/literature_core.md) | A1: Haugh & Singal, Hunter/Vielma/Zaman, Getty et al., Musco et al. (payout structures), Bergman et al. (2-entry E[max]), Clair & Letscher (pools), Evans et al., Mlčoch, Beal et al. |
| [research/literature_payouts.md](research/literature_payouts.md) | A2: lotto/pari-mutuel prize splitting, duplication data (golf Milly), correlation tables, sim recipes, ceiling definitions, Kelly/bankroll, measuring edge (worked sample-size example) |
| [research/practitioners.md](research/practitioners.md) | B: 8 practitioner videos (Stokastic Spy/Power Sweep winners data, ETR, DFS Army), where they agree and disagree, hypotheses H1–H14 |
| [research/video_rdJlcBI7ejM.md](research/video_rdJlcBI7ejM.md) | The reference-site video: what it says (and doesn't say) about each metric |
| [research/rules_and_sources.md](research/rules_and_sources.md) | C: DK rules, late swap, nflverse update timing, Open-Meteo and ESPN terms |

## C. DK scoring: verified empirically (`src/dfs/core/scoring.py`)
DK's rules page is not reachable by scripts (403). Every value in CLAUDE.md matches DK's 2025 DKNetwork guide. The behaviour also matches the data:

| Check | n | Exact match |
|---|---|---|
| 2026 W13 vs **DK's own FPTS** (both contest files) | 219 players | **218** (DST: 21/22; ARI off by 2, unexplained) |
| Offense vs RotoGuru DK points, 2014–2021 | 50,390 player-games | 99.44% (MAE 0.015) |
| DST vs RotoGuru, 2015–2021 | 3,570 team-games | 97–98% per season (2014: 88%) |

Two rules we could only settle from data (DECISIONS #25–26):
- **Fumbles lost** includes return fumbles.
- **DST points allowed** excludes TDs and safeties scored off this team's *offense* (pick-sixes, fumble returns) but includes return TDs allowed by its special teams.

## What the research means for our design (Phases 2–8)

### 1. Opponent and ownership model
- Use position-level Dirichlet-style shares regressed on salary, projection, value, implied total, recent points and salary change (Haugh & Singal; plus momentum, which they say they left out).
- **Keep the posterior uncertainty.** Plugging in fixed ownership made Haugh & Singal's portfolios overconfident.
- We have n = 1 slate, so use strong priors and report 80% and 95% interval coverage by position as slates accumulate.

### 2. Field simulator: the weakest point in the literature
- Nobody publishes a calibrated joint model of how lineups are built.
- Calibrate ours to our CSVs:
  - stack-shape rates (naked QB 12%, QB+1 52%, QB+2 34%);
  - bring-back rate (56%);
  - FLEX mix (RB 52%, WR 31%, TE 17%);
  - dupe rate;
  - salary used (needs W13 salaries).
- Include a **sharp, optimizer-like subpopulation** (Evans et al.) and test how sensitive results are to its size.
- Run every EV against **≥3 field "worlds"**: market, sharp, and our own. This follows the reference tool (DECISIONS #28).

### 3. EV engine
- Simulate a **finite field explicitly** at 500–5,000 entries. The quantile shortcut in Haugh & Singal is built for fields of about 200k.
- Use DK's real payout table, with ties and duplicates splitting the prize.
- Objective = Σ prize × P(finish in that prize bucket), not P(win).

### 4. Simulator
- Game-level simulation with share allocation, so variance comes from correlated game environments, not a hand-set λ.
- Recompute correlations from nflverse, conditional on game total and spread. Don't trust the published secondhand tables (QB–WR1 .57 and so on).
- Validate against threshold hit rates, e.g. 4for4: QB+WR1 scores ≥50 together in 15% of team-games.

### 5. Ceilings
- Practitioners use p85 as "ceiling" (4for4, FantasyLabs). That is not the tail that wins GPPs.
- We show p50/p85/p95/p99 plus a tail mean, calibrated (coverage and PIT).
- Ceiling and super-ceiling percentiles for the reference site are fitted in Phase 8.

### 6. Portfolio for 3/5-max
- Greedy marginal-EV selection over a simulated candidate pool. Submodularity guarantees greedy gets at least 63% of the optimum.
- Score the portfolio jointly, as E[max] (Bergman et al.).
- Choose the overlap cap by simulation. Published caps (4–7 shared players, 6 of 9) were tuned for 50–200 entries in other sports.

### 7. Leverage vs field size
- Theory says go more contrarian as fields grow (Clair & Letscher; Haugh & Singal).
- No DFS paper measures how much. We will measure it by simulation at 500, 1k, 2.5k and 5k entries.

### 8. Bankroll and honesty about the evidence
- Per-entry ROI SD in a ~3,500-entry $50 GPP is about 2.6–6.4×.
- A ±10pp 95% CI on ROI needs about 2.6k–16k entries (about 4.9k in the middle case).
- **Your own SE results cannot confirm a realistic edge in any reasonable time.** Back-tests over many historical slates, with slate-clustered CIs, are the only route.
- If an edge appears, size it with a fraction of Kelly or drawdown-constrained Kelly.

## Practitioner hypotheses on our real fields
First pass on the 2026 W13 field: see docs/BACKTESTS.md (2026-12-13).
- One slate cannot separate structure from noise.
- Directional matches: fewer naked QBs among top-10% lineups; QB+2 > QB+1 in the top 10%.
- Directional mismatches: fewer bring-backs and non-QB secondary pairs in the top 1%.
- Re-run weekly.

## Claims we will NOT build in as facts (no adequate evidence found)
- "Fade chalk" or "winners have N low-owned players" (based only on selecting winners).
- Any specific dollar value of ownership data.
- "Sims beat medians" (no head-to-head back-test found).
- Published correlation tables that give no method.
- Transferring any overlap cap, λ or stack count between sports or sites.
- That skill evidence from head-to-head and 50/50 games implies GPP profit after rake.
- Any headline ROI from the papers: all come from 10–38 contests, and Haugh & Singal's "350%" is about 33% of fees.
- Any dupe-rate estimate. We found none published, so ours comes from our CSVs.

## Open items
- DK's official PA definition and Lineup Edits text: ask the user to paste the rules page (it is behind 403 for scripts).
- Whether nflverse lines are opening or closing (treated as closing; start our own snapshots in W15).
- The ARI W13 DST 2-point discrepancy.
- Get Stokastic's 3-season Spy/Power Sweep winners tables if they publish them (an external check on H1–H8).
