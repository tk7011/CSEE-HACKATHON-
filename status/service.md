# Status: Iram (service)

**Updated:** 2026-12-11 23:30

## Now
- Chat UI at `GET /` (`ui/index.html`, branch `claude/project-thread-dhr5sv`). Next: eval score log.

## Done (since last update)
- Chat UI: four answer types colour-coded, Approve on the latest proposal, file attach (.txt/.eml/.csv/.pdf), plan grid
  (product × supplier/warehouse × week, changes vs previous plan highlighted), cost/lines/units deltas, active rules
  with their JSON, two-click reset. Service adds `cost` to the plan JSON and serves `/ui/names.json`.
- `/health` ready in <1 s (basic plan cached in `service/cache/`; was ~1–4 min of solving at startup).
- `solve()` runs in a killable worker process with a deadline; `parse()` has a timeout; `/message` ≤ 270 s.
- Never-crash: NaN-free JSON, order lines sanitised, odd bodies/files/paths answered validly, POST calls serialised.
- `/reset` restores db.sqlite byte for byte (added tables too); conversation state per CONTRACT v0.4
  (history, ids never reused, undo keeps old ids, files kept for the answer to a question, `cause.mention` appended).
- `eval/smoke_test.py` + `eval/test_service_guards.py`; Docker run exactly like the final test.

## Last score
`Examples 11.1% (stubs), 0 failed calls, Docker --cpus=4 --memory=6g, --max-minutes 120 (17 cases in <1 s; with stub proposals 56 s)`.

## Blocked / Requests to the other roles
- **Solver:** `solve()` now runs in a separate process. Respect `time_limit_s` (service passes ≤ 120 s, kills at +30 s).
  Final test ≈ 66 turns in 120 min, so aim for ≤ 60 s per solve in Docker. The kit planner alone takes ~55 s there.
  Return the best plan found as `status: "ok"`; `timeout`/`infeasible` become a decline. Startup no longer needs a fast
  basic solve (cached), so the SOLVER.md startup warning is solved.
- **Parser:** `parse()` gets 110 s (timeout → a question that keeps `original_text`). `history` is now passed.

## Contract change proposal
- none

## Next
1. Reworded-case runs + score log once the real parser/solver land.
