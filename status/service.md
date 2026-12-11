# Status: Iram (service & delivery, contract owner)

**Updated:** 2026-12-12 01:40 (CET) by Claude Code

## Now
- Bonus A built (branch `claude/project-thread-0jkkjf`): miner, endpoints, UI tab, `bonus_work/track_a/FINDINGS.md`.
- Bonus B built (PR 11, stacked on PR 10): `bonus_work/track_b/`, tab "Supplier news".
- Chat UI at `GET /` (`ui/index.html`, PR 8). Next: eval score log.
- Docs brought up to date with today's merged work (contract v0.5, service hardening).

## Done (today)
- Bonus A: 4 patterns in the suggestion log (Mekoralis multiples of 500: 90/0; Wiszelka closed week 7: 9/0; drinks +16%
  May-July and Castorella closed in August: outside weeks 1-13, shown not proposed); 7 comment groups classed as
  one-time decisions. Propose → normal proposal → Approve; never auto-activated. `python bonus_work/track_a/test_mine.py`.
- Bonus track B (`bonus_work/track_b/`, demo guide in its README): news risk, inquiry drafts, replies → 11 contract-JSON
  rule proposals, Siamelle flagged "nothing useful"; UI tab "Supplier news", `GET /bonus/b`, `POST /bonus/b/propose`.
  Offline by default, optional OpenAI path. `python bonus_work/track_b/test_track_b.py` 19/19.
- Chat UI (PR 8): four answer types colour-coded, Approve on the latest proposal, file attach (.txt/.eml/.csv/.pdf),
  plan grid (product × supplier/warehouse × week, changes vs previous plan highlighted), cost/lines/units deltas,
  active rules with their JSON, two-click reset. Service adds `cost` to the plan JSON and serves `/ui/names.json`.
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
1. Write the reworded cases out (`python shared/tools/make_reword_fixtures.py --cases eval/reworded`) and run them
   once the real parser lands; log scores in `eval/scores.md`.
2. Presentation. (`bonus_work/track_a/discoveries.json` copies kit rows: include it in the kit-removal check.)
3. Track B reads `bonus/b_external_signal/` from the kit: when the kit goes, keep those files elsewhere and set `TRACK_B_DIR`.
4. **Remove the organisers' kit from the repo and its history before 2026-12-12 23:59** (AGENTS.md).
