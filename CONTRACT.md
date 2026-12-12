# CONTRACT.md: the interfaces between solver, parser and service

**Version 0.6.1** (2026-12-12). Change only via the contract process in `AGENTS.md`.
Plain-language guide to every rule type, with example sentences and when to ask or decline: **`docs/RULE_MANUAL.md`**
(written so the parser can also put it into its prompt). Why v0.3 looks like this: `docs/contract-v0.3/PROPOSAL.md`.

**Changelog**
- **v0.6.1** (docs only): the OpenAI schema files in `shared/schema/` are **reference only**. Tested with a real key
  (2026-12-12, `eval/schema_probe.py`): OpenAI strict mode rejects them with a generic 400 because they nest objects
  5 to 8 levels deep (all but `openai/rules_cost_max.json`); it accepts at most 4 (root included). The parser does not send them: it asks the model for its
  own small extraction table (`parsing/schema.py`, 4 levels) and builds the `ParseResult` in code. Any schema sent to
  OpenAI must stay within 4 nested object levels; check a new one with `python eval/schema_probe.py <file>`.
- **v0.6**: optional `scope.selector` (Taha's proposal): the planner's grouping in names (`{"category": ["Drinks"]}`),
  for display, audit and re-resolving after a data fix (`rules.resolve_selector`, `rules.selector_drift`). The ids stay
  the only thing planned with; `validate_rule(rule, data)` refuses a selector that gives other ids. Fixtures carry
  selectors, are written with short lists on one line, and `shared/README.md` explains how to read them. Additive:
  every v0.5 rule is still valid.
- **v0.5**: closes the gaps of the independent review (`docs/contract-review.md`). Conflicts the solver finds become a
  `question` (§3, §5: re-solve without the active rules); `>=` totals count only weeks in which an order can still
  arrive; new type `cost_max` (checker check `cost_max`); new relative kind `lead_time_delta`; supplier-wide lead times
  skip lanes whose lead time is missing; `rules.suspect_values()` finds data problems by generic tests;
  `validate_rule` rejects unknown ids, empty lists, negative values, supplier filters on product-level types and
  changes on missing lanes (the schema too); answers for new suppliers, unknown names, "only from X" where X doesn't sell
  it, stock totals across warehouses and percentages of demand (RULE_MANUAL.md). All additive except: a supplier filter on
  `stock_min`, `stock_max_on_arrival`, `lost_sales_max` or `stock_value_max` is now invalid (it was silently ignored).
- **v0.4**: machine-checkable and conversation-complete. Formal JSON Schemas (`shared/schema/`, incl. an OpenAI strict
  structured-outputs schema and small per-type fallbacks), wire form vs stored form (`rules.normalize_rule`,
  `rules.to_wire`), rule `label` and `source` (provenance), ids never reused + `history` + undo (`rules.invert_ops`),
  batch proposals, withdrawing a proposal (`cause.kind: "withdrawn"`), document-versus-data contradictions
  (`"document_vs_data"`), `pending.draft_ops`, the name table (`shared/names.json`, `rules.resolve_name`), fixed
  explanation sentences (`rules.describe`), conversation fixtures (21 scenarios + dates + names) and 99 rewordings of
  the 17 example cases. All additive: every v0.3 rule is still valid.
- **v0.3**: covers every check type `tests/checker.py` knows (the final test can only grade rules through them).
  Added: `sum_limit.per` (per week / month / order …), `stock_min.at` and `stock_min.cover_weeks`,
  `line_max.week_basis`, `lost_sales_max.max_share`, types `stock_value_max` and `surcharge`, relative data changes
  (`price_pct`, `demand_pct`, `capacity_pct`, supplier-wide lanes), calendar helpers, `min_lost_sales` and wider
  conflict / impossibility pre-checks; `ParseResult` gets `cause.mention`, `pending.files/options/literal_ops/missing/questions_asked`.
  All additive: every v0.2 rule is still valid and expands to the same checks. Decisions D1–D8 in `DECISIONS.md`.
- **v0.2**: replaced the v0.1 sketch: fixed rule JSON, `ops` for replace/remove, `data_change`, proven against all 17 example cases.

The three parts never import each other's internals. They meet only through this contract:

| Role | Owns | Builds against |
|---|---|---|
| Solver | `solver/solve.py`: `solve(rules, db_path, time_limit_s)` | rule JSON (section 2), `shared/rules.py`, `shared/rules_fixtures.json` |
| Parser (LLM) | `parsing/parse.py`: `parse(text, files, active_rules, db_path, pending, history)` | rule JSON, `ParseResult` (section 3), fixtures |
| Service + UI | `service/server.py` (stdlib HTTP server from the kit skeleton), Dockerfile, rule store, chat UI | the two stubs, which already have the final signatures |

Shared files (`shared/`):

| File | What |
|---|---|
| `shared/rules.py` | Helpers all three use: `validate_rule` (the rule schema, in code), days to units, first arrival week, rule to checker checks, conflict and capacity pre-checks, local grading |
| `shared/README.md` | v0.6: how to read the JSON files (ids, null = all, blocked weeks, wire vs stored form) |
| `shared/rules_fixtures.json` | Expected parser output for every turn of the 17 example cases |
| `shared/tools/validate_fixtures.py` | Proves the fixtures + `rules.py` give exactly the case files' checks. Run from the repo root: `python shared/tools/validate_fixtures.py` |
| `shared/tools/verify_extensions.py` | Proves the v0.3 extensions are graded by the real checker as intended (needs a basic plan file; see its docstring) |
| `docs/RULE_MANUAL.md` | The rule types in plain language: example sentences → JSON, edge cases, when to ask / decline |
| `shared/tools/make_fixtures.py` | Source of the fixtures (edit here, re-run, re-validate) |
| `shared/schema/rule.schema.json`, `parse_result.schema.json` | v0.4: the formal JSON Schema of a rule and of a `ParseResult` (wire form, full ranges) |
| `shared/schema/parse_result.openai.json`, `shared/schema/openai/rules_<type>.json` | v0.4: the same for OpenAI Structured Outputs (`strict: true`). **Reference only (v0.6.1): OpenAI rejects them, they nest deeper than its 4-level limit; the parser uses its own `parsing/schema.py`** |
| `shared/names.json` | v0.4: every name, alias and SKU → database id (`rules.resolve_name`, `rules.name_of`) |
| `shared/conversation_fixtures.json` | v0.4: questions, data gaps, declines, conflicts, follow-ups, batches, withdraw, undo, dates, names |
| `shared/reword_fixtures.json` | v0.4: three rewordings of every turn of the 17 example cases (expected output = the original fixture) |
| `shared/tools/make_schema.py`, `make_names.py`, `make_conversation_fixtures.py`, `make_reword_fixtures.py` | Sources of the files above (edit there, re-run) |
| `shared/tools/validate_conversations.py` | Proves the schemas, names, dates and conversation fixtures hold for our data (`--parser` also runs `parse()` on them) |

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
  "label": "Snacks 35 days from week 8",
  "source": { "kind": "planner", "text": "One more thing: from week 8 on ...", "file": null,
              "quote": "from week 8 on, snacks need 35 days in both warehouses", "evidence": null }
}
```

- `id`: given by the rule store on approval: `R1`, `R2`, … in approval order, **never reused** until `/reset`
  (`rules.next_rule_id`), so an id in the history always means the same rule. The parser leaves it out for new rules.
- `label` (v0.4, optional): a short name the planner can use to point at the rule ("drop the Hamburg spend cap").
  If missing, `rules.label_of()` makes one from the description.
- `scope`: each key is `null` (= all) or a list of integer ids. Weeks are order weeks for order rules and stock weeks for stock rules.
- `scope.selector` (v0.6, optional): how the planner chose the ids, in the data's names. Keys: `category`,
  `product_names`, `product_name_contains`, `product_supplier_country` (products with at least one supplier there) and
  `exclude` (an object with those four keys) fill `products`; `supplier_names`, `supplier_country` fill `suppliers`;
  `warehouse_names` fills `warehouses`. A list inside a key = any of; keys combine with AND; country codes count as
  the country ("TH" = Thailand). The solver and the checker ignore it. `rules.resolve_selector(selector, data)` gives
  the ids; `validate_rule(rule, data)` checks they equal the scope's (pass data with the active data changes applied);
  `rules.selector_drift(rules, data)` lists rules whose selector gives other ids after a data fix, so they can be
  re-proposed. Example: `"scope": {"suppliers": null, "products": [7,8,9,10,11,12], "warehouses": null, "weeks": null,
  "selector": {"category": ["Drinks"]}}`.
- `description`: one plain sentence for the planner. It is shown in `GET /rules` and used in the explanation.
- `source` (v0.4, optional, display and audit only): `kind` = `planner | document | suggestion_log | supplier_reply | news | data_fix`,
  `text` (the message), `file`, `quote` (the sentence the rule comes from), `evidence` (bonus A: `rows_for`,
  `rows_against`, `note`). It never changes the plan.
- **Wire form and stored form (v0.4).** The LLM returns the **wire form**: every key of the schema present, unused ones
  `null` (OpenAI strict mode requires all keys). The rule store keeps the **stored form**: no nulls.
  `rules.normalize_rule()` turns wire into stored, `rules.to_wire()` the other way; `validate_rule` and
  `rule_to_checks` accept both. `shared/schema/rule.schema.json` validates the wire form.
- **Wording (v0.4).** `rules.describe(rule)` gives the fixed sentence for every rule type (RULE_MANUAL.md §5). The parser
  may write a better `description` (e.g. "products with a supplier in Thailand"); the service uses `describe` when the
  description is missing and in explanations.

### Rule types

| `type` | `params` | Meaning (README definitions) | Checker check | Seen in |
|---|---|---|---|---|
| `stock_min` | one of `{"days": N}`, `{"units": N}`, `{"cover_weeks": N}`; optional `"at": "end"` (default) \| `"start"` | End-of-week stock ≥ N days (S×91 ≥ N×sum of 13 forecasts) or ≥ N units. Applies only from the **first week a new order can arrive** (1 + smallest lead time of the product) and only within `scope.weeks`. `cover_weeks`: ≥ the forecast of the next N weeks (no bound in week 13). `at: "start"`: start-of-week stock after deliveries. | `end_stock_min` / `start_stock_min` | ex-01, 03, 05, 09, 11, 12, 13, 16, 17 |
| `stock_max_on_arrival` | `{"days": N}` or `{"units": N}` | In a week where a **new** order arrives, start-of-week stock after deliveries ≤ N days. Existing stock and open orders alone never break it. | `start_stock_max_on_arrival` | ex-12, 16 |
| `line_max` | `{"max_units": 0, "unless_days_below": null \| N, "week_basis": "order" \| "arrival"}` | Each order line (supplier × product × warehouse × order week) in scope is ≤ `max_units`. `0` = do not order (closure, rhythm). With `unless_days_below: N` the cap does not apply when start-of-week stock in the order week is **below** N days. `week_basis: "arrival"`: `scope.weeks` are **delivery** weeks; the order week is arrival − lead time per lane (default `order`, the README rule). | `line_max` | ex-02, 04, 07, 08, 16 |
| `sum_limit` | `{"measure": "quantity"\|"spend"\|"orders", "op": "<="\|">=", "value": X, "penalty_per_unit": null, "per": null \| [...]}` | Total over the order lines in scope, counted in the **order week**. Spend = qty × price of that week (after price changes), no order cost, no open orders. `orders` counts supplier × warehouse × week. With `penalty_per_unit` it is soft: each unit over the limit costs that many euros. `per`: one total **per group**, any of `supplier`, `product`, `warehouse`, `week`, `month` (not week and month together); e.g. `["week"]` = "per week", `["supplier","warehouse","week"]` = "per order". v0.5: a `>=` total counts only the weeks in which an order of its selection can still arrive by week 13 (README: "Every order must arrive by week 13"), so "order from Brenkhof every week" = weeks 1–11; `rule_to_checks` trims this, the parser writes the planner's weeks. | `sum` (one per group) | ex-06, 14, 16 |
| `multiple_of` | `{"multiple": N}` | Each order line in scope is a multiple of N. | `multiple` | ex-10, 16 |
| `order_size_min` | `{"min_units": N}` | Each order (supplier × warehouse × week) in scope has ≥ N units in total. | `order_size_min` | checker only |
| `lost_sales_max` | `{"max_units": N}` or `{"max_share": 0..1}` | Lost sales of the products/warehouses/weeks in scope together ≤ N (share: of the forecast in scope, rounded down). Check `rules.min_lost_sales` first: some lost sales happen in every plan. | `lost_sales_max` | checker only |
| `stock_value_max` | `{"max_value": €, "unit_value": "lowest_price"}` | End-of-week stock value of each warehouse in scope ≤ €, valued at each product's lowest purchase price (decision D2, **our assumption**: the README defines no stock value; base price, not a week price). | `stock_value_max` | checker only |
| `surcharge` | `{"measure": "quantity"\|"spend"\|"orders", "amount": €, "above": 0}` | A rule that only adds a cost: each unit / euro of spend / order in scope above `above` costs `amount` euros (fees, customs, an order-cost rise). | `sum` with `penalty` (graded via the total cost) | checker only |
| `cost_max` | `{"max_cost": €}`, scope all null | v0.5: the total cost of the whole plan (purchase + order + storage + shortage − remaining stock value + surcharges) ≤ €. | `cost_max` | checker only |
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

`price.weeks` is optional (no weeks = all weeks). `capacity` is always per week. `lane` adds or replaces a supplier-product pair. `attribute` is ours, not the checker's: it fixes a descriptive value (a country, a category) that only matters when the parser resolves scopes.

v0.3 relative kinds (ours; the parser copies the planner's numbers, code does the arithmetic):

```json
{
  "price_pct":    [{"supplier": 1, "product": 14, "pct": 6, "weeks": [5,6,7,8,9,10,11,12,13]}],
  "demand_pct":   [{"product": 23, "retailer": 5, "weeks": [6,7], "pct": 30}],
  "capacity_pct": [{"warehouse": 1, "weeks": [7,8,9,10], "pct": -60}],
  "lead_time":    [{"supplier": 1, "product": null, "lead_time_weeks": 8}],
  "lead_time_delta": [{"supplier": 2, "product": null, "weeks_delta": 1}]
}
```

v0.5: `lead_time_delta` = "lead times grow / shrink by N weeks" (code adds it to each lane, never below 0). A supplier-wide
`lead_time` or `lead_time_delta` **skips lanes whose lead time is missing** (Wiszelka / Body Lotion): filling it would be a
guess. The proposal text says the lane was skipped; to fix that lane the planner names it (then a `lead_time` for that
product).

`product: null` (price_pct, lead_time, lead_time_delta, min_order_quantity) = every lane of the supplier. `demand_pct` takes a `warehouse`
(null = both) or a `retailer` (changes only that retailer's share of its warehouse). `weeks` optional = all weeks.
`rules.apply_rule_changes()` applies the rules one after the other (later wins), each against the data as changed by
the earlier ones; `rules.absolute_changes()` gives the checker-format dict. Rounding: prices 6 decimals, demand whole
units, capacity and shares down.

Kinds the checker cannot apply (initial stock, order / storage / shortage cost, open orders, a lead time that depends on
the week) cannot be graded, so no final-test proposal can need them: decline, except an order-cost rise, which is a
`surcharge` on `orders`.

### How the solver uses a rule

| Type | CP-SAT constraint, using `planner.Model` variables |
|---|---|
| `stock_min` | `end_stock[p,w,wk] >= units` for each item of `rules.rule_to_checks()` |
| `stock_max_on_arrival` | `start_stock[p,w,wk] <= units` enforced if any new arrival of p in w in week wk is > 0 |
| `line_max` | `quantity[s,p,w,wk] <= max` (0 = drop the variable); with an exception: enforced only if `start_stock[p,w,wk] >= below` |
| `sum_limit` | linear sum over `quantity` (× price for spend, over `order_placed` for orders) |
| `multiple_of` | `quantity == N × k`, k a new int variable |
| `stock_min` with `at: "start"` | `start_stock[p,w,wk] >= units` |
| `lost_sales_max` | linear sum over the model's lost-sales variables |
| `stock_value_max` | `sum(end_stock[p,w,wk] × unit_value[p]) <= max` per warehouse and week |
| `surcharge` / soft `sum_limit` | new var `over >= total − value`, `over >= 0`; objective `+= penalty × over` |
| `cost_max` | `sum(cost terms incl. surcharge penalties) <= max_cost` (same scale as the objective) |
| `data_change` | apply to the data before `build_model()` (`rules.apply_rule_changes`) |

The simplest correct path: call `rules.rule_to_checks(rule, data)` and turn each check item into a constraint. Then the solver enforces exactly what is graded.

## 3. `parse()`

```python
def parse(text: str, files: list[dict], active_rules: list[dict], db_path: str,
          pending: dict | None = None, history: list[dict] | None = None) -> ParseResult
```

- `history` (v0.4, optional): the approved proposals of this conversation, oldest first:
  `[{"proposal": 3, "ops": [...]}]`, where each `remove` op also carries the removed rule (`"rule": {...}`) and each
  `add` op's rule carries the `id` the store gave it on approval (v0.5: `invert_ops` needs it).
  "Undo the last change" = `rules.invert_ops(history[-1])` (remove what it added, add back what it removed, old ids).
  Names like "the Castorella rule" or "the Hamburg cap" are matched against `label`, `description` and scope of the
  active rules; if two rules fit, ask.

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
  "cause": { "kind": "conflict | ambiguous | missing_value | wrong_value | impossible | unsupported | out_of_horizon",
             "rules": ["R1"], "suppliers": [3], "products": [1,2], "field": "Supplier.Country",
             "mention": ["Mekoralis Trading", "country"] },
  "pending": { "original_text": "...", "files": ["policy.pdf"], "question": "...",
               "options": [ {"label": "skip snacks", "ops": [ ... ]} ],
               "literal_ops": [ ... ],
               "missing": [ {"entity": "supplier", "id": 3, "field": "country"} ],
               "questions_asked": 1 }
}
```

- `ops` is only filled for a `proposal`. **Replace** = `remove` + `add`. **Remove** = only `remove`. Changing part of a rule (ex-16 turn 4: "30 days in Hamburg, none in Munich") = remove the old rule and add the new one.
- `cause` is required for `question`, `data_gap` and `decline`. The service puts it in the logs; the grader only reads `text`, and it looks for the **names**, so `text` must spell out the supplier, the product, the rule value (e.g. "45 days", "snacks") or the field.
- `cause.mention` (v0.3): the names and values the reply must contain (supplier, product, rule value, field), spelled as
  in the data. **The service checks that each one appears in `text` and appends any that is missing.** The grader scores
  the cause by these words.
- **Batches (v0.4).** One message or file can give several rules (a CSV list, "three things: …"): one `proposal` with one
  `add` op per rule. If any part needs a question or data_gap, ask about that part only and keep the clear rules in
  `pending.draft_ops`; the answer then completes everything in one proposal. Rows a document marks as not valid
  (draft, cancelled) are left out, and the text says so.
- **Withdrawing (v0.4).** "Never mind", "forget it", "cancel that" while a proposal is open: `decline` with
  `cause.kind: "withdrawn"`, no ops; the service drops the open proposal (it was never active). The test script always
  approves, so this matters for the chat UI only.
- **Document versus data (v0.4).** A document states a value that differs from `db.sqlite` (a price, a lead time, a
  minimum). If the planner tells us to use the document's value ("plan with the attached prices"), propose the
  `data_change` and name the old value. If the document only mentions it in passing, ask: `question` with
  `cause.kind: "document_vs_data"` naming both values, the clear rules in `draft_ops`. Never overwrite data silently.
- `pending` is required for `question` and `data_gap`. The service stores it and passes it back with the next message.
  - `files`: attachment names; the service keeps their content and passes them to `parse()` again with the answer
    (the planner's answer comes without the file).
  - `options`: the readings offered, each with its ops, so "the first one" needs no new reading.
  - `literal_ops`: the literal reading. When the answer is "Apply the rule exactly as I wrote it." (the test script's
    answer to an unneeded question), return these as a proposal and never ask again.
  - `missing` (data_gap): the values asked for. An answer that gives one becomes a `data_change` plus the original rule,
    in one proposal (ex-11).
  - `draft_ops` (v0.4): rules already clear in the same message, added to the proposal that answers the question.
  - `questions_asked`: the test script answers at most two questions per turn; at 2, propose the best reading.

Follow-up order when `pending` is set: (1) "as written" → `literal_ops`; (2) picks an option → its ops; (3) gives a
missing value → `data_change` + original rule, scopes re-resolved; (4) changes the rule → parse `original_text` + answer;
(5) unrelated → drop `pending`, parse as a new message.

### When to answer what

| Situation | Type | Example |
|---|---|---|
| Rule is clear, data is complete, no conflict, a plan exists | `proposal` | most cases |
| The rule needs a value that is missing or clearly wrong (null country, null lead time, price 195 € for a cleaner) | `data_gap` | ex-11 turn 0 (Mekoralis has no country) |
| Two readings lead to different plans | `question` | ex-11 turn 0 is also accepted as a question |
| The new rule contradicts an active rule (`rules.find_conflicts()`, or the solver finds no plan with the active rules but one without them, §5) | `question`, naming the active rule and its value | ex-12 turn 1 ("45 days of snacks") |
| No plan can satisfy the new rule even without the other rules (`rules.impossible_reason()`, or the solver says infeasible) | `decline`, saying why | ex-13 turn 0 (90 days > capacity) |
| A rule we cannot express (no checker check fits: see `docs/RULE_MANUAL.md`, "Always decline") | `decline` | — |
| The rule only acts after week 13 ("+10% from April") | `proposal` that changes nothing, saying so | — |

**Conflict** = the new rule and an active rule **cannot both hold** (`rules.find_conflicts`: min above max, a `>=`
total above a `<=` total on the same selection; or the solver is infeasible only together with an active rule).
A stricter or looser rule of the same type that can hold together with the old one is **not** a conflict: propose it,
both stay active, and say which one binds. A new `data_change` on a value set earlier: propose it, later wins, name the
old value. Only "replace", "instead", "change … to", "no longer" remove a rule (`remove` + `add`).

Do **not** ask when the rule is clear: an unnecessary question scores 0, a guessed wrong proposal scores −0.5. When in doubt between asking and a clear literal reading, use the literal reading.

Known data problems the parser should catch when a rule touches them (README: "we do not list them"; this is what we found so far).
v0.5: `rules.suspect_values(data)` finds exactly these by generic tests (missing value, country code instead of a name,
a price over 10× the cheapest other supplier, shelf life ≤ 0), so the parser can check any rule's ids against it:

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
                      if s.status == "infeasible":          # v0.5: conflict or impossible? (INTERFACE.md §2)
                          alone = data_change rules of candidate + the rules r.ops adds
                          if solve(alone, db, short budget).status == "ok":
                              # possible alone, so it clashes with active rules: question naming them
                              # (to name the culprits: re-solve with active rules dropped one at a time, cheapest first;
                              #  if there are many, name them by type/scope). cause.kind = "conflict",
                              # pending.options = [replace the clashing rule(s)], [keep them, apply the new rule elsewhere]
                              answer question
                          else: answer decline with s.reason (impossible on its own)
                      elif s.status != "ok": answer decline with s.reason   (timeout)
                      else: store (candidate, s) as the pending proposal; answer r.type + r.text
                  else: store r.pending; answer r.type + r.text    (withdrawn: also drop the open proposal)
                  before answering: append any cause.mention word missing from r.text
POST /approve  -> active = candidate; plan = s; history.append({"proposal": n, "ops": ops, removed rules attached})
                  return {"orders", "explanation"}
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

v0.4 adds `conversation_fixtures.json` (what the 17 cases don't cover: 21 scenarios plus date, month and name
tables, checked by `tools/validate_conversations.py`) and `reword_fixtures.json` (3 rewordings per turn; the expected
output is the original turn here; `tools/make_reword_fixtures.py --cases <folder>` writes them as runnable case files).

`tools/validate_fixtures.py` checks every proposal turn: the rules expand (via `rules.rule_to_checks`) to exactly the checks and data changes in the case file. If you change the schema, re-run it.
