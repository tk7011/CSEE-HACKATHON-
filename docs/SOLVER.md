# SOLVER.md: rules → CP-SAT constraints

Owner: Solver. Code: `solver/solve.py` (and `planner/planner.py`, which the kit allows us to change).

## Goal
`solve(rules, db_path, time_limit_s)` returns a `SolveResult` (CONTRACT.md section 4): a plan that obeys the basic constraints and every active rule, close in cost to the
reference (full cost points up to +1%, zero at +10%), and finishes well inside 5 minutes on 4 CPUs.

## Facts that matter
- Definitions (days of stock, when an order counts, spend, safety and maximum stock, months by week): the section
  "Definitions for Rules" in `KIT_README.md`. `tests/checker.py` implements them exactly: when in doubt, read it.
- `planner.Model` exposes `quantity`, `line_ordered`, `order_placed`, `start_stock`, `end_stock`, `lost_sales` and
  `cost_terms`, so constraints are added between `build_model` and `solve`.
- Data-changing rules (price, lead time, capacity, possibly only for some weeks) must be applied to `Data` before
  `build_model`. The checker's `apply_changes`, `price_in_week` and `capacity_in_week` show what it expects.
- The kit asks for 8 workers and 60 deterministic seconds; under `--cpus=4` that runs slower. Measure in Docker.
- Rule types and their checks: the tables in CONTRACT.md section 2. `rules.rule_to_checks(rule, data)` expands a rule
  into exactly the checks the checker grades; `checker.py` knows more check types than the examples use.
- Data-changing rules are `data_change` rules; apply them in memory with `rules.apply_rule_changes()`, never to the file.
- Return `status: "infeasible"` with a `reason` instead of raising: the service turns it into a decline.

- Contract v0.5 (2026-12-11) changes for the solver: a `>=` total counts only weeks in which an order of its
  selection can still arrive by week 13; new type `cost_max` (total plan cost, checker check `cost_max`); new relative
  data change `lead_time_delta` (supplier-wide changes skip lanes whose lead time is missing). Rule types and checks:
  CONTRACT.md section 2, plain-language meaning: `docs/RULE_MANUAL.md`.
- `docs/contract-review/scratch_solve.py` is a throwaway solver from the contract review: it turns every check from
  `rules.rule_to_checks` into a CP-SAT constraint on the kit model and, with 20 s of deterministic time on 4 CPUs,
  produced plans the real checker accepted for 10 rule types (`docs/contract-review.md`, "Scratch solver results").
  A useful reference and a fallback, not reviewed team code.

> [!IMPORTANT]
> **Time budget: aim for ≤ 60 s per solve in Docker (`--cpus=4`).** The final test has about 66 turns in 120 minutes.
> `solve()` runs in a separate worker process (`service/solve_worker.py`): respect `time_limit_s` (the service passes
> ≤ 120 s and kills the process 30 s later) and return the best plan found as `status: "ok"`. On `infeasible` the
> service solves a second time without the active rules (capped at 60 s) to tell a clash (question) from an impossible
> rule (decline), so one `/message` can cost two solves. The kit planner alone takes ~55 s in Docker.
> Startup is solved: the basic plan is cached in `service/cache/` (`/health` is 200 under 1 s).

## Plan
1. One function per rule type, `apply_<type>(model, data, rule)`, chosen from a dict by `rule["type"]`; simplest
   correct path: turn each item of `rules.rule_to_checks()` into a constraint.
2. Test each type straight from `shared/rules_fixtures.json` with `rules.check_plan()`: no LLM and no server needed.
3. Measure solve time per case inside Docker; tune `deterministic_time` and workers.

## Ladder (fill in)
| Step | Cases passing | Notes |
|---|---|---|
