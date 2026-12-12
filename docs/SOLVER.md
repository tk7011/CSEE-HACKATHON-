# Purchase solver

Yassine owns the solver. The service calls `solver.solve(rules, db_path, time_limit_s)` with the full candidate rule set. See [the contract](../CONTRACT.md) for the interface.

## How a proposed plan is checked

1. Validate and normalize the rules. Apply temporary changes to a fresh in-memory copy of the planning data. The original database stays unchanged.
2. Expand the rules with `shared.rules.rule_to_checks`. Build a fresh OR-Tools CP-SAT model in `solver/engine.py`. Integer order quantities and order indicators link supplier minimums, lead times, inventory, sales and warehouse capacity. Minimize purchasing, ordering, storage, shortage and penalty costs less the value of remaining stock.
3. Try a related previous candidate or a database-matched cached basic plan. Recheck it against the current rules before accepting it. Even an invalid starting plan can guide search.
4. First let CP-SAT change a subset of orders, then search the full model with the remaining time. Keep the lowest-cost verified plan found. A failed restricted search cannot establish that the full problem is infeasible.
5. Return orders, cost and rule effects on success. The service owns approval. A timeout means no verified plan was available in time. A proven conflict can return an explanation and a separately verified lower stock minimum. The suggestion never changes a rule automatically.

For example, the Hamburg test required at least 111,575 units in week 4 against capacity of 86,000. The solver verified that 49 days of stock worked instead of 90. This is a feasible option, with no claim that it is the largest possible value.

## Why these search choices

- **Progressive repair.** In one ten-second-per-turn comparison on ex-16 turns 2–10, all three methods passed 9/9 checks. Mean gaps were 15.90% starting from scratch, 10.94% with hints alone and 5.24% with progressive repair. Reusing the prior plan protects good purchasing decisions while a new rule is handled.
- **Forecast changes.** When demand rises, first free orders for affected products and warehouses. On x-310 and x-503 at three seconds, the cached baseline passed 0/2 checks and targeted repair passed 2/2.
- **Spending caps.** When one new hard, ungrouped spending cap over specified weeks is violated, the first phase can resize existing orders on affected routes and open orders in the first week after the cap. It receives up to 30% of the remaining search budget. The full model then allows other changes. Set `SOLVER_BUDGET_REPAIR=0` to disable this phase. On Windows, separate ten-second runs before and after the change gave gaps of 5.81% and 0.17% on ex-06, and 12.39% and 1.14% on ex-16 turn 4. Search results vary.
- **Alternative solver.** SCIP passed 51/53 extended development checks but had a 94.20% worst valid cost gap at ten seconds. The cached CP-SAT baseline also passed 51/53 with a 6.43% worst valid gap. We kept SCIP for experiments.

## Docker verification on 12 December 2026

Run from the repository root with the default settings. Each replay solve requests ten seconds. The service has a separate time limit.

```sh
docker build -t csee-budget .
docker run --rm --cpus=4 --memory=6g csee-budget python -m unittest discover -s solver -t .
docker run --rm --cpus=4 --memory=6g csee-budget python -m solver.replay --seconds 10
```

All 34 unit tests passed. The replay used stored rule inputs for the 17 public examples. It checked the resulting plans against the organisers' expected constraints. It skips turns without plan changes and does not test language interpretation, questions, approvals or HTTP latency.

| Level | Valid plans | Cost at most 1% above reference | Mean cost gap |
|---|---:|---:|---:|
| 1 | 3/3 | 3/3 | +0.14% |
| 2 | 7/7 | 7/7 | +0.22% |
| 3 | 4/4 | 4/4 | +0.19% |
| 4 | 4/4 | 2/4 | +1.04% |
| 5 | 2/2 | 1/2 | +3.07% |
| Long | 10/10 | 9/10 | +0.45% |
| **All** | **30/30** | **26/30** | **+0.59%** |

The mean gives each plan equal weight and uses the printed gaps. Median elapsed time was about 9.94 seconds per solve. Wall time occasionally exceeded ten seconds. The four larger gaps were ex-15 (+6.04%, temporary capacity), ex-12 turn 3 (+1.74%), ex-13 turn 2 (+1.43%) and ex-16 turn 4 (+1.33%). Reference costs are comparison values, not proofs of optimality. These figures describe one offline run and cannot predict the final live score.
