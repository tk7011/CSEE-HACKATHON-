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
> gets `time_limit_s` (60 s by default since 2026-12-12) and is killed 20 s after it; a timeout, crash, out-of-memory or
> broken plan becomes a `decline` unless a plan we have already follows every rule (see the solver switch below). On `infeasible`, a second solve (data changes + the new rule only, capped at 60 s and inside the same
> budget) tells a clash with active rules (question naming them) from an impossible rule (decline), as CONTRACT v0.5 says.
> Knobs: `MESSAGE_BUDGET_S`, `PARSE_TIMEOUT_S`, `SOLVE_TIME_LIMIT_S`, `CONFLICT_SOLVE_CAP_S`.
> Parser switch (`service/parser_loader.py`): `PARSER=real` (default) calls the `parsing` package, whatever version
> is on the branch (the stub on main until the Parser role merges, then the real parser, with no service change);
> `PARSER=stub` calls the fixture stub kept in `service/stub_parser.py` (escape hatch). A `parsing` package that fails
> to import is logged once and the stub answers, so the service still starts. The startup log names the parser in use.
> Check: `python eval/test_parser_switch.py` (offline; with the real parser it also runs a recorded model answer).
> **Solver switch and time cap (2026-12-12, `service/solver_loader.py`).** `SOLVER=real` (default) runs the `solver`
> package on the branch, `SOLVER=stub` the placeholder kept in `service/stub_solver.py` (the basic plan from
> `service/cache/`, instant). A `solver` that fails to import (e.g. ortools missing) is logged and the stub answers.
> After a solve that crashes, answers `timeout`, gives a broken or empty plan or is killed (and after an `ok` plan that
> fails the check; if nothing passes then, the solver's plan is kept), the service checks with
> `shared/rules.py check_plan` whether the last approved plan, then the basic plan, already follows every rule; if one
> does, it is the proposal (the reply and the explanation say it was not re-optimised), otherwise `decline`.
> `infeasible` is never replaced. Per-solve cap: `SOLVE_TIME_LIMIT_S` (default **60 s**, was 120), killed
> `SOLVE_GRACE_S` (default 20 s) later; the clash check uses the same cap (`CONFLICT_SOLVE_CAP_S`). The startup log
> names the solver and the cap. Check: `python eval/test_solver_switch.py` (offline, no ortools needed).
> Local run in one command: `scripts/run_local.ps1` (Windows) or `scripts/run_local.sh`.
> Checks: `python eval/test_service_guards.py` (fake hanging/crashing parse and solve) and
> `python eval/smoke_test.py --url … --db …` (odd input, `/reset` restores the file byte for byte).

## Plan (status 2026-12-11)
1. ✓ Baseline: example cases against the stubs, inside Docker with `--cpus=4 --memory=6g` (11.1%, 0 failed calls).
   ✓ Service hardening: cached basic plan, time budgets, killable solver, byte-exact `/reset`, never-crash guards.
   ✓ Contract v0.2 → v0.5 (Iram owns `CONTRACT.md`).
2. … Chat UI for the demo (`ui/`), using the same six calls: in progress.
3. … Own evaluation: `eval/README.md` + score history exist; reworded cases still to write out with
   `python shared/tools/make_reword_fixtures.py --cases eval/reworded`, then run once the real parser lands.
3b. ✓ Evaluation and delivery scaffolding (2026-12-11): `eval/run_eval.py` (score log, 51 reworded cases built at run
   time), `EVALUATION.md`, `eval/freeze_check.py` + `docs/FREEZE_CHECKLIST.md`, `service/llm.py` (OpenAI models in one
   place, retry/backoff/deadline, safe fallback answer; tested by `eval/test_llm_client.py`), demo script, slides
   outline, code walkthrough.
4. ✓ Bonus A: `bonus_work/track_a/` (miner, `GET /discoveries`, `POST /discoveries/propose|reject`, UI tab "Found in the log"; `FINDINGS.md`).
5. Bonus B (the track we present): `bonus_work/track_b/` (`GET /bonus/b`, `POST /bonus/b/propose`, UI tab "Supplier news"; demo guide `bonus_work/track_b/README.md`).
5. README (where each deliverable is), decision log, presentation. README and log kept current; presentation not started.
6. (Dropped 2026-12-12) The organisers' kit stays; keep the repo private while it is in it (see `AGENTS.md`).
