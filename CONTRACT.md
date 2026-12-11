# CONTRACT.md: the interfaces between solver, parser and service

**Version 0.2** (2026-12-11). Change only via the contract process in `AGENTS.md`.
v0.2 replaces the v0.1 sketch: it fixes the rule JSON, answers v0.1's open questions (replace/remove = `ops`,
data-changing rules = `data_change`, check types per rule type) and is proven against all 17 example cases.

The three parts never import each other's internals. They meet only through this contract:

| Role | Owns | Builds against |
|---|---|---|
| Solver | `solver/solve.py`: `solve(rules, db_path, time_limit_s)` | rule JSON (section 2), `shared/rules.py`, `shared/rules_fixtures.json` |
| Parser (LLM) | `parsing/parse.py`: `parse(text, files, active_rules, db_path, pending)` | rule JSON, `ParseResult` (section 3), fixtures |
| Service + UI | `service/server.py` (stdlib HTTP server from the kit skeleton), Dockerfile, rule store, chat UI | the two stubs, which already have the final signatures |

Shared files (`shared/`):

| File | What |
|---|---|
| `shared/rules.py` | Helpers all three use: `validate_rule` (the rule schema, in code), days to units, first arrival week, rule to checker checks, conflict and capacity pre-checks, local grading |
| `shared/rules_fixtures.json` | Expected parser output for every turn of the 17 example cases |
| `shared/tools/validate_fixtures.py` | Proves the fixtures + `rules.py` give exactly the case files' checks. Run from the repo root: `python shared/tools/validate_fixtures.py` |
| `shared/tools/make_fixtures.py` | Source of the fixtures (edit here, re-run, re-validate) |

Stubs (so everything runs end to end from hour 1; integration = replacing their bodies):
- `parsing/parse.py`: answers the 17 example messages from the fixtures by exact text, declines anything else.
- `solver/solve.py`: returns the kit's basic plan, ignoring the rules.

---

## 1. Principles

1. **The parser resolves, the solver computes.** The parser turns names into ids (products, suppliers, warehouses, weeks) and words into numbers ("40% of capacity" becomes 34,400). The solver never sees names or categories.
2. **Days stay days.** A rule stores `days: 30`, not units. Days are converted per product and warehouse by `rules.days_to_units()`, so the solver and the checker use the same rounding.
3. **Weeks are always explicit lists** of week numbers 1–13 (`null` = all weeks). "Every second week starting in week 1" is stored as the blocked weeks `[2,4,...,12]`.
4. **One rule = one graded check.** If the planner says two things ("25 days in Hamburg, 15 in Munich"), the parser returns two rules. This is how the case files count rules.
5. **Data-changing rules use the checker's own `data_changes` format**, so the solver can call `checker.apply_changes()` directly.

## 2. Rule JSON

Every rule has the same envelope:

```json
{
  "id": "R3",
  "type": "stock_min",
  "description": "From week 8 on, each snack has at least 35 days of stock in each warehouse.",
  "scope": { "suppliers": null, "products": [1,2,3,4,5,6], "warehouses": null, "weeks": [8,9,10,11,12,13] },
  "params": { "days": 35 },
  "source": { "text": "One more thing: from week 8 on ...", "file": null }
}
```

- `id`: given by the rule store on approval (the parser leaves it out for new rules).
- `scope`: each key is `null` (= all) or a list of integer ids. Weeks are order weeks for order rules and stock weeks for stock rules.
- `description`: one plain sentence for the planner. It is shown in `GET /rules` and used in the explanation.
- `source` is optional and only for display.

### Rule types

| `type` | `params` | Meaning (README definitions) | Checker check | Seen in |
|---|---|---|---|---|
| `stock_min` | `{"days": N}` or `{"units": N}` | End-of-week stock ≥ N days (S×91 ≥ N×sum of 13 forecasts) or ≥ N units. Applies only from the **first week a new order can arrive** (1 + smallest lead time of the product) and only within `scope.weeks`. | `end_stock_min` | ex-01, 03, 05, 09, 11, 12, 13, 16, 17 |
| `stock_max_on_arrival` | `{"days": N}` or `{"units": N}` | In a week where a **new** order arrives, start-of-week stock after deliveries ≤ N days. Existing stock and open orders alone never break it. | `start_stock_max_on_arrival` | ex-12, 16 |
| `line_max` | `{"max_units": 0, "unless_days_below": null \| N}` | Each order line (supplier × product × warehouse × order week) in scope is ≤ `max_units`. `0` = do not order (closure, rhythm). With `unless_days_below: N` the cap does not apply when start-of-week stock in the order week is **below** N days. | `line_max` | ex-02, 04, 07, 08, 16 |
| `sum_limit` | `{"measure": "quantity"\|"spend"\|"orders", "op": "<="\|">=", "value": X, "penalty_per_unit": null}` | Total over the order lines in scope, counted in the **order week**. Spend = qty × price of that week (after price changes), no order cost, no open orders. `orders` counts supplier × warehouse × week. With `penalty_per_unit` it is soft: each unit over the limit costs that many euros. | `sum` | ex-06, 14, 16 |
| `multiple_of` | `{"multiple": N}` | Each order line in scope is a multiple of N. | `multiple` | ex-10, 16 |
| `order_size_min` | `{"min_units": N}` | Each order (supplier × warehouse × week) in scope has ≥ N units in total. | `order_size_min` | checker only |
| `lost_sales_max` | `{"max_units": N}` | Lost sales of the products/warehouses/weeks in scope together ≤ N. | `lost_sales_max` | checker only |
| `data_change` | `{"changes": {...}}` | Changes a value in the data. All calculations use the changed value. No check of its own. | via `data_changes` | ex-15 (and ex-11 as a fix) |

`data_change.changes` uses the checker's format exactly. Kinds:

```json
{
  "price":              [{"supplier": 6, "product": 27, "price": 1.95, "weeks": [5,6]}],
  "lead_time":          [{"supplier": 5, "product": 21, "lead_time_weeks": 3}],
  "min_order_quantity": [{"supplier": 2, "product": 10, "min_order_quantity": 500}],
  "capacity":           [{"warehouse": 1, "week": 7, "capacity": 34400}],
  "demand":             [{"product": 7, "warehouse": 1, "week": 5, "quantity": 900}],
  "lane":               [{"supplier": 2, "product": 7, "price": 1.5, "lead_time_weeks": 2, "min_order_quantity": 300}],
  "attribute":          [{"entity": "supplier", "id": 3, "field": "country", "value": "Vietnam"}]
}
```

`price.weeks` is optional (no weeks = all weeks). `capacity` is always per week. `lane` adds or replaces a supplier-product pair. `attribute` is ours, not the checker's: it fixes a descriptive value (a country, a category) that only matters when the parser resolves scopes. `rules.apply_rule_changes()` applies all of them.

Not seen in the examples, but the checker knows them: `stock_value_max` (stock value of a warehouse) and `cost_max` (a rule that only adds a cost). We add a type only when a rule needs it.

### How the solver uses a rule

| Type | CP-SAT constraint, using `planner.Model` variables |
|---|---|
| `stock_min` | `end_stock[p,w,wk] >= units` for each item of `rules.rule_to_checks()` |
| `stock_max_on_arrival` | `start_stock[p,w,wk] <= units` enforced if any new arrival of p in w in week wk is > 0 |
| `line_max` | `quantity[s,p,w,wk] <= max` (0 = drop the variable); with an exception: enforced only if `start_stock[p,w,wk] >= below` |
| `sum_limit` | linear sum over `quantity` (× price for spend, over `order_placed` for orders) |
| `multiple_of` | `quantity == N × k`, k a new int variable |
| `data_change` | apply to the data before `build_model()` |

The simplest correct path: call `rules.rule_to_checks(rule, data)` and turn each check item into a constraint. Then the solver enforces exactly what is graded.

## 3. `parse()`

```python
def parse(text: str, files: list[dict], active_rules: list[dict], db_path: str,
          pending: dict | None = None) -> ParseResult
```

- `files`: `[{"name": "policy.pdf", "content": b"..."}]` (the service decodes base64).
- `active_rules`: the active rules with ids, in the order they were activated.
- `pending`: the `pending` object from our last answer, if that answer was a `question` or `data_gap`; else `None`. With it the parser knows that `text` answers its question (ex-11 turn 1, ex-12 turn 2).

`ParseResult`:

```json
{
  "type": "proposal | question | data_gap | decline",
  "text": "For the planner. In question/data_gap/decline it names the cause: product, supplier, rule or value.",
  "ops": [ {"op": "add", "rule": { ...rule without id... }},
           {"op": "remove", "rule_id": "R1"} ],
  "cause": { "kind": "conflict | ambiguous | missing_value | wrong_value | impossible | unsupported",
             "rules": ["R1"], "suppliers": [3], "products": [1,2], "field": "Supplier.Country" },
  "pending": { "original_text": "...", "question": "...", "draft_ops": [] }
}
```

- `ops` is only filled for a `proposal`. **Replace** = `remove` + `add`. **Remove** = only `remove`. Changing part of a rule (ex-16 turn 4: "30 days in Hamburg, none in Munich") = remove the old rule and add the new one.
- `cause` is required for `question`, `data_gap` and `decline`. The service puts it in the logs; the grader only reads `text`, and it looks for the **names**, so `text` must spell out the supplier, the product, the rule value (e.g. "45 days", "snacks") or the field.
- `pending` is required for `question` and `data_gap`. The service stores it and passes it back with the next message.

### When to answer what

| Situation | Type | Example |
|---|---|---|
| Rule is clear, data is complete, no conflict, a plan exists | `proposal` | most cases |
| The rule needs a value that is missing or clearly wrong (null country, null lead time, price 195 € for a cleaner) | `data_gap` | ex-11 turn 0 (Mekoralis has no country) |
| Two readings lead to different plans | `question` | ex-11 turn 0 is also accepted as a question |
| The new rule contradicts an active rule (`rules.find_conflicts()`) | `question`, naming the active rule and its value | ex-12 turn 1 ("45 days of snacks") |
| No plan can satisfy the rules (`rules.impossible_reason()`, or the solver says infeasible) | `decline`, saying why | ex-13 turn 0 (90 days > capacity) |
| A rule we cannot express | `decline` | — |

Do **not** ask when the rule is clear: an unnecessary question scores 0, a guessed wrong proposal scores −0.5. When in doubt between asking and a clear literal reading, use the literal reading.

Known data problems the parser should catch when a rule touches them (README: "we do not list them"; this is what we found so far):

| Where | Problem |
|---|---|
| `Supplier` 3 Mekoralis Trading | `Country` is NULL |
| `Supplier` 4 Siamelle Naturals | `Country` is `"TH"`, not `"Thailand"` |
| `Supplier_Product` (5, 21) Wiszelka / Body Lotion | `LeadTimeWeeks` is NULL (planner skips this lane) |
| `Supplier_Product` (6, 27) Castorella / Surface Cleaner | `Price` is 195.0 (other lanes ≈ 1.7) |
| `Product` 29 Kitchen Roll | `ShelfLifeDays` is 0 |

## 4. `solve()`

```python
def solve(rules: list[dict], db_path: str, time_limit_s: float = 120.0) -> SolveResult
```

- `rules`: **all** rules the plan must obey (the active ones, plus the proposal's adds, minus its removes).
- `db_path`: the original data; `data_change` rules are applied in memory with `rules.apply_rule_changes()`.

```json
{
  "status": "ok | infeasible | timeout",
  "orders": [{"SupplierId": 2, "ProductId": 7, "WarehouseId": 1, "OrderWeek": 1, "Quantity": 1200}],
  "cost": 271712.0,
  "reason": "null, or why there is no plan",
  "rule_effects": {"R1": "adds 3 orders of drinks in weeks 2-4"}
}
```

- Orders: whole numbers ≥ 1, only new orders, `OrderWeek` = week placed.
- `status: "timeout"` with no solution found returns the previous plan in `orders` and lets the service decline.
- `solve` and `parse` may raise; the service catches it and still answers validly (a failed call would zero the rest
  of the case). Don't rely on that: it costs the turn.
- Determinism: fixed seed and workers, as in the planner. Budget: the full call must stay under 5 minutes with 4 CPUs, so plan for ≤ 2–3 minutes of solving.

## 5. Service flow (`service/server.py`)

```
POST /reset    -> clear rule store, pending, cached plans; plan = solve([], db)   (cache the basic plan at startup)
POST /message  -> r = parse(text, files, active, db, pending)
                  if r.type == "proposal":
                      candidate = apply(r.ops, active)
                      s = solve(candidate, db)              # solve NOW, not on approve
                      if s.status != "ok": answer decline with s.reason
                      else: store (candidate, s) as the pending proposal; answer r.type + r.text
                  else: store r.pending; answer r.type + r.text
POST /approve  -> active = candidate; plan = s; return {"orders", "explanation"}
GET  /plan     -> the plan of the ACTIVE rules (never the candidate)
GET  /rules    -> {"rules": active}
```

Solving inside `/message` keeps `/approve` instant and lets an infeasible rule turn into a decline before the planner approves it. The explanation compares the new plan with the previous one (cost delta, orders added or removed) and names the rule.

Local grading without the test runner: `rules.check_plan(db_path, orders, rules)` grades a plan against our own rule JSON using the kit's `checker.py`.

## 6. Fixtures

`rules_fixtures.json` → `cases[case_id].turns[i]`:

- proposal turns: `ops` (what `parse()` should return; ids are the case's R-numbers so they can be compared) and `active_after`.
- question / data_gap / decline turns: `expect` (accepted types), `cause`, `note` (what the text must name).
- `answers_previous: true` marks the planner's answer to our question.
- ex-11 turn 1 has `also_ok`: asking whether "TH" means Thailand is also accepted there.

`tools/validate_fixtures.py` checks every proposal turn: the rules expand (via `rules.rule_to_checks`) to exactly the checks and data changes in the case file. If you change the schema, re-run it.
