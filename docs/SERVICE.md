# SERVICE.md: service, evaluation and delivery

Owner: Service. Code: `service/server.py`, `Dockerfile`, `ui/`, `eval/`, `bonus_work/`.

## Goal
The six calls of `INTERFACE.md` never fail and never time out; a planner can chat with the system in the demo; the
hand-in (evaluation, decision log, presentation, README) is complete.

## Facts that matter
- One failed call (error, timeout, broken JSON, no `orders`) zeroes the rest of the case. `service/server.py`
  already turns exceptions from `parse`/`solve` into valid answers; keep it that way.
- Flow (CONTRACT.md section 5): `/message` parses and, for a proposal, solves right away (infeasible → `decline`);
  `/approve` only activates the stored result and returns it, so it is instant. The store gives rule ids R1, R2, ….
- `/plan` must not change before `/approve` (−0.5).
- Ready within 5 minutes of start (`/health`); each call within 5 minutes; 120 minutes for all cases.
- The test mounts the database at `/data/db.sqlite` (`DB_PATH`) and sets `PORT=8000` and `OPENAI_API_KEY`.

> [!NOTE]
> **Startup and time limits (2026-12-11).** The basic plan is read from `service/cache/basic_plan_<db hash>.json`
> (`python service/basic_plan.py` rewrites it), so `/health` is 200 under 1 s after `docker run`. If the data ever
> differs, the service solves it at startup (~55 s in Docker, 4 CPUs) and `/health` stays 503 meanwhile.
> `/message` has a 270 s budget: `parse()` gets 110 s, `solve()` runs in a separate process (`service/solve_worker.py`),
> gets `time_limit_s` ≤ 120 s and is killed 30 s after it; a timeout, crash, out-of-memory or broken plan becomes a
> `decline`. On `infeasible`, a second solve (data changes + the new rule only, capped at 60 s and inside the same
> budget) tells a clash with active rules (question naming them) from an impossible rule (decline), as CONTRACT v0.5 says.
> Knobs: `MESSAGE_BUDGET_S`, `PARSE_TIMEOUT_S`, `SOLVE_TIME_LIMIT_S`, `CONFLICT_SOLVE_CAP_S`.
> Checks: `python eval/test_service_guards.py` (fake hanging/crashing parse and solve) and
> `python eval/smoke_test.py --url … --db …` (odd input, `/reset` restores the file byte for byte).

## Plan (status 2026-12-11)
1. ✓ Baseline: example cases against the stubs, inside Docker with `--cpus=4 --memory=6g` (11.1%, 0 failed calls).
   ✓ Service hardening: cached basic plan, time budgets, killable solver, byte-exact `/reset`, never-crash guards.
   ✓ Contract v0.2 → v0.5 (Iram owns `CONTRACT.md`).
2. … Chat UI for the demo (`ui/`), using the same six calls: in progress.
3. … Own evaluation: `eval/README.md` + score history exist; reworded cases still to write out with
   `python shared/tools/make_reword_fixtures.py --cases eval/reworded`, then run once the real parser lands.
4. ✓ Bonus A: `bonus_work/track_a/mine.py` finds unwritten rules in the suggestion log (pack size, recurring closure,
   season uplift; ≥ 2 years, ≥ 5 rows, ≤ 10% against), `GET /discoveries` + `POST /discoveries/propose|reject`, UI tab
   "Found in the log" (propose → normal proposal → Approve). Findings: `bonus_work/track_a/FINDINGS.md`.
5. README (where each deliverable is), decision log, presentation. README and log kept current; presentation not started.
6. Remove the organisers' kit from the repo and its history before 2026-12-12 23:59 (see `AGENTS.md`).
