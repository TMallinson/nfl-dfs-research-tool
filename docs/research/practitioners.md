# Practitioner videos (compiled by a subagent, 2026-12-13)

**Sources:** auto-caption transcripts of 8 videos; transcripts are cached in the session scratchpad. Timestamps are approximate.

**How to read the "evidence":** "evidence" means the creator showed counts or percentages. None of it reports confidence intervals. All of it is **hypothesis-generating only**.

| # | Video | Date | Type | Key testable claims |
|---|---|---|---|---|
| 1 | Stokastic, "Week 2 NFL DFS: Single Lineup Sim Building" https://www.youtube.com/watch?v=Q5rv1ro2NSk | 2026-09-16 | data, n=55 winners per contest, 3 seasons | **Spy (SE, $100):** QB+2 is 51% of winners vs 39% of field; QB+1 is 38% vs 46%; naked 7%. Bring-back 53% ≈ field. 73% of winners had a QB <10% owned (field 54%). Median winning QB is $6.0k at 6.7% owned. 60% of winners had a TE <$4k (field 50%). Double-TE 27% vs 19%. WR-in-FLEX 33% vs 44%. RB + same-team WR/TE without the QB: 33% of winners. **Power Sweep (3-max, $150):** QB+2 53% vs 44%; QB+1 33% vs 42%. DST price: no edge. |
| 2 | ETR, "How to Win NFL DFS Tournaments in 2026" https://www.youtube.com/watch?v=A-PD6sZhvvY | 2026-09-06 | data (top 0.1%, mostly Milly) | Top 0.1%: RB-FLEX 44.8%, QB spend ≈ $5.6k (2025) vs $6.1k (2024), DST spend >$3.3k. DST salary barely correlates with DST points. The field single-stacks at the winners' rate but under-uses double stacks and "onslaught" builds (QB plus 3 pass catchers) and double bring-backs. The Spy field is "closer to optimal" than the Milly field. |
| 3 | DFS Army, "Stacking Rule… 70% Win" https://www.youtube.com/watch?v=s8DgmozXta8 | 2026-08-06 | data (top 100, contests of 10k+ entries, 4 seasons) | Winners' ownership sum falls as field size grows. Naked QB ≈ 10%; QB+3 only 3%. QB paired with his WR1 in only 55% of lineups. Bring-back 48.9%. 70% of lineups have a secondary correlated pair without the QB. |
| 4 | DFS Army, "5 Rules…" https://www.youtube.com/watch?v=7zfS7SAfH9E | 2026-08-14 | data (44,931 top-100 lineups, large fields) | Leverage = top-100 rate ÷ field rate. QBs favored by >7 points: 0.86. Home QBs with spread 0–6: ~1.13. RBs on teams implied <20 points: ~0.82; >26 points: 1.12. Players <1% owned are rare in winners; the sweet spot is 3–10% owned. Chalk leverage by position: RB at 25–40% owned is still >1; WR above ~30% is <1; TE above 25% is <1; QB is fine to ~20%. |
| 5 | ETR, "Small Field & Single Entry GPPs" https://www.youtube.com/watch?v=Z79IcL2Cruk | 2021-09-06 | opinion | Small fields are SE/3-max; they say 5k entries is not "small". Err toward more leverage, not less. "Flip the build" rather than swapping one player of the same price. Small-field ownership is volatile. Leaving salary on the table buys little uniqueness. Late swap matters more in small fields. Get your leverage on one-offs, not on the stack. |
| 6 | DFS Army, "Cash vs SE vs 3-max vs GPP" https://www.youtube.com/watch?v=3ksGvl6Pql8 | 2020-09-02 | opinion + 1 example | SE/3-max is a cash/GPP hybrid. High-buy-in SE fields build near-cash lineups, so chalk is predictable. Fade the single most-owned stack, but stay in the top 3–4 games. |
| 7 | ETR, "$50,000 Winner! SE" https://www.youtube.com/watch?v=RO1eE3qyfFQ | 2020-11-02 | opinion + 1 case | Eat chalk at RB; be unique at WR/TE and in the stack. Double-stack where possible. |
| 8 | SaberSim SE 2020 https://www.youtube.com/watch?v=-47RZgzKmvc ; Solo Ship W14 https://www.youtube.com/watch?v=l5dHdptrZkw | 2020 / 2026-12-11 | opinion (vendor) | Build ~150 sim lineups and pick from the top few. In fields ≤2,000 entries it is hard to avoid the top game entirely. |

## Where the sources agree
- **Naked QB is rare** among winners (~7–10%).
- **QB+2 is over-represented** among winners vs QB+1 (Stokastic, ETR, DFS Army).
- **Bring-backs** give a weak edge at best.
- **Leverage:** if unsure, take more rather than less.
- **Winning QBs** are often cheap and low-owned.
- **Cheap TE** as salary relief.
- **Secondary correlated pairs** (e.g. RB + same-team WR/TE without the QB) show up often among winners.
- **Chalk by position:** RB chalk is fine; WR and TE chalk are not.

## Where they disagree
- How contrarian to be in small fields.
- QB+1 vs QB+2 vs "onslaught".
- Whether bring-backs help.
- Salary use and DST spend.
- Explicit ownership-sum targets.

## Hypotheses to test on our standings data (n = 1 slate, 2 contests so far: report with heavy caveats)
| # | Hypothesis | Needs |
|---|---|---|
| H1 / H2 / H3 | QB+2 over-represented in the top 1%; QB+1 under; naked QB under | ✅ have it |
| H4 | Bring-back (and double bring-back) ≈ the field rate in the top 1% | ✅ |
| H5 | QB <10% owned over-represented; QB salary ~$6k | needs W13 salaries |
| H6 / H7 | Top 1% under-spends on QB/TE, over-spends on DST; TE <$4k and TE-FLEX over-represented | salaries |
| H8 | RB + same-team WR/TE without the QB over-represented | ✅ |
| H9 / H11 | Leverage by position × ownership bucket; <1% owned players rare among winners | ✅ (%Drafted) |
| H10 | Low implied-total RBs and big-favorite QBs/DSTs under-perform their ownership | lines (nflverse) |
| H12 | Dupes are rare, so unused salary buys little uniqueness | salaries |
| H13 | The field under-uses double stacks and double bring-backs | ✅ |
| H14 | Late-swap structure | our own edit history: not available |

**Caveat:** sources 2–4 are from large fields (Milly, 10k+ entries). Sources 1, 5 and 6 are closest to our 500–5,000-entry SE/3-max/5-max contests.
