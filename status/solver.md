# Status: Yassine (solver)

**Updated:** 2026-12-12 | local archive 080d47a

## Now
Contract v0.5 solver integrated in local working copy. No parser dependency.

## Done
Fresh CP-SAT model per candidate, independent of temporary parser. All 11 rule types exercised in one combined test. Validates successful plans with shared checker. No database edits.

## Last score
Local Linux, four solver workers; no Docker verification. Direct JSON replay: 30/30 valid approval states across 17 public cases at 2 s each (cost varies substantially). Drinks at 30 s: EUR 276900.94 (+1.91%). Five direct tests passed. Service default stub before/after 11.1%; fixture-enabled smoke run 84.0% at 5 s with all 30 plans compliant. No real parser score or reworded score. Full replay and fixture run preceded the final explanation and capacity diagnostic edits.

## Blocked / Requests to the other roles
Service retains previous plan on timeout. solve() has no previous-plan argument and returns empty orders on timeout. Retest once new parser lands.

## Contract change proposal
None.

## Next
Benchmark production budget in Docker, especially pack-size cases and long conversations. Retest integration with new parser. Follow AGENTS.md packaging rules before publishing.

## Optional repair experiment (2026-12-12)
SOLVER_REPAIR=progressive enables local, expanded and global search. Default remains cold.
ex-16 paired run on Linux, 4 workers, 2.5 seconds per solve, common first plan.
Turns 2–10 verified 9/9 each. Mean reference gaps cold 28.09%, hint 18.80%, progressive 6.49%.
One repetition, no Docker. Last verified candidate is not guaranteed approved. Retest at 10 s on Windows.
