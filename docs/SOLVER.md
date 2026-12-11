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

> [!WARNING]
> **Startup is near the limit.** On a 4-core laptop the kit's basic solve took ~4.5 minutes (2026-12-11), and the
> final test needs `/health` within 5 minutes of the start. Measure it in Docker with `--cpus=4` first; options:
> cache the basic plan in a file built before the freeze, a lower `deterministic_time`, or 4 workers.

## Plan
1. One function per rule type, `apply_<type>(model, data, rule)`, chosen from a dict by `rule["type"]`; simplest
   correct path: turn each item of `rules.rule_to_checks()` into a constraint.
2. Test each type straight from `shared/rules_fixtures.json` with `rules.check_plan()`: no LLM and no server needed.
3. Measure solve time per case inside Docker; tune `deterministic_time` and workers.

## Ladder (fill in)
| Step | Cases passing | Notes |
|---|---|---|
