# Status: Iram (service & delivery, contract owner)

**Updated:** 2026-12-11 23:58 (CET) by Claude Code

## Now
- Chat UI (`ui/`, served by the service) in progress.
- Docs brought up to date with today's merged work (contract v0.5, service hardening).

## Done (today, all merged into `main`)
- Contract v0.2 → v0.5 (PRs 1, 2, 5): 11 rule types, JSON Schemas incl. OpenAI strict, `docs/RULE_MANUAL.md`,
  22 conversation fixtures, 99 rewordings; v0.5 = clash → question, `>=` totals only in orderable weeks, `cost_max`,
  `lead_time_delta`, `suspect_values()`, stricter `validate_rule`.
- Independent contract review + fixes (PR 3, `docs/contract-review.md`).
- Service hardening (PR 4): `/health` < 1 s from the cached basic plan, `/message` ≤ 270 s, solver in a killable worker
  process, `parse()` 110 s cap, byte-exact `/reset`, never-crash guards, second solve (≤ 60 s) to tell clash from
  impossible.

## Last score
`Examples 11.1% (stubs), 0 failed calls, Docker --cpus=4 --memory=6g, --max-minutes 120`. Reworded: not run yet.
All contract checks and `eval/test_service_guards.py` pass on `main` (2026-12-11 23:55).

## Blocked / Requests to the other roles
- **Solver:** aim for ≤ 60 s per solve in Docker (one `/message` can need two solves; ~66 turns in 120 min).
  Respect `time_limit_s` (≤ 120 s, killed 30 s later), return the best plan found as `status: "ok"`. Startup is solved.
  Read the v0.5 changes in `docs/SOLVER.md`.
- **Parser (Taha):** `parse()` gets 110 s and receives `history`; use `shared/schema/parse_result.openai.json` and
  `docs/RULE_MANUAL.md` in the prompt. Please open a PR for `parser/setup` (your name in AGENTS.md) so it lands on `main`.
- **Both:** please push work in progress to your role branch so we can integrate early.

## Contract change proposal
- none

## Next
1. Chat UI.
2. Write the reworded cases out (`python shared/tools/make_reword_fixtures.py --cases eval/reworded`) and run them
   once the real parser lands; log scores in `eval/scores.md`.
3. Bonus A, presentation.
4. **Remove the organisers' kit from the repo and its history before 2026-12-12 23:59** (AGENTS.md).
