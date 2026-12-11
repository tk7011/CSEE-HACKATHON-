# SERVICE.md: service, evaluation and delivery

Owner: Service. Code: `service/server.py`, `Dockerfile`, `ui/`, `eval/`, `bonus_work/`.

## Goal
The six calls of `INTERFACE.md` never fail and never time out; a planner can chat with the system in the demo; the
hand-in (evaluation, decision log, presentation, README) is complete.

## Facts that matter
- One failed call (error, timeout, broken JSON, no `orders`) zeroes the rest of the case. `service/server.py`
  already turns exceptions from `parse`/`solve` into valid answers; keep it that way.
- `/plan` must not change before `/approve` (−0.5).
- Ready within 5 minutes of start (`/health`); each call within 5 minutes; 120 minutes for all cases.
- The test mounts the database at `/data/db.sqlite` (`DB_PATH`) and sets `PORT=8000` and `OPENAI_API_KEY`.

> [!WARNING]
> The service computes the basic plan at startup: ~4.5 min on a 4-core laptop, the limit for `/health` is 5 min.
> Answer `/health` only once ready, but agree with the Solver how to make startup fast (see `docs/SOLVER.md`).

## Plan
1. Baseline: run the example cases against the stubs, inside Docker with `--cpus=4 --memory=6g`.
2. Chat UI for the demo (`ui/`), using the same six calls.
3. Own evaluation: `eval/README.md` + reworded cases + score history.
4. Bonus A (`bonus/a_planner_changes/`): mine the suggestion log for unwritten rules, with evidence.
5. README (where each deliverable is), decision log, presentation.
