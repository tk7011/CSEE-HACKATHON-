# CONTRACT.md: the interfaces between solver, parser and service

**Version 0.1** (draft, agree it in the first 30 minutes). Change only via the contract process in `AGENTS.md`.

The three parts never import each other's internals. They meet only through the two contracts below.
Once they are agreed, each person works against fake inputs and outputs, and nobody waits on anyone.

## Contract 1: rule JSON

Every rule is one JSON object. The exact types and fields go in `shared/rule_schema.json`; one example rule
per example case goes in `shared/rules_fixtures.json` (the shared test data for solver and parser).

Shape (example, not final):

```json
{"id": "r1", "type": "safety_stock", "products": ["P01", "P02"], "warehouse": "W1", "days": 30,
 "source": "the planner's sentence or the attachment it came from"}
```

Rule types to define on day one (from the challenge brief; confirm against the 17 cases):
`safety_stock`, `max_stock`, `spend_cap`, `supplier_ban`, `price_change`, `lead_time_change`, `capacity`.

Rules:
- Every field uses the definitions in `KIT_README.md` and units (days of stock, week numbers, currency).
- Product, supplier and warehouse ids are the `Id` values in `db.sqlite`, never names.
- A rule type the schema can't express → the parser returns `decline`, it never invents a type.

## Contract 2: function signatures

```python
# parsing/parse.py (Parser): message + attachments -> one answer
parse(text: str, files: list[dict], active_rules: list[dict], db_path: str) -> dict
# files: as POST /message sends them: [{"name": "policy.pdf", "content_base64": "..."}]
# returns {"type": "proposal" | "question" | "data_gap" | "decline",
#          "text": "answer shown to the planner; for question/data_gap it names the cause",
#          "rule": {...} or None}   # "rule" only for "proposal"

# solver/solve.py (Solver): active rules + data -> plan
solve(rules: list[dict], db_path: str) -> dict
# returns {"orders": [{"SupplierId", "ProductId", "WarehouseId", "OrderWeek", "Quantity"}, ...],
#          "explanation": "what changed and which rule caused it"}   # the shape of POST /approve
```

- `db_path` is the path of `db.sqlite` (`DB_PATH`). Read it with `planner.load_data(db_path)`; the parser may also
  query it with `sqlite3` to find missing or wrong values.
- Inside `solve`: load data → apply rules that change data (price, lead time, capacity) → `planner.build_model` →
  add one constraint per plan-limiting rule → `planner.solve`. With 4 CPUs the kit's 8 solver workers share them:
  keep each call well inside 5 minutes.
- `solve` and `parse` may raise; the service catches it and still answers validly (a failed call would zero the rest
  of the case). Don't rely on that: it costs the turn.

## Open questions for the first 30 minutes

- How does a rule **replace or remove** an earlier rule (`ex-07`: "Replace the closure", "Remove the closure rule")?
  For example a proposal whose rule is `{"type": "remove_rule", "target": "r1"}`, handled by the service.
- Do rules that only change data (`ex-15` capacity) share the schema with constraint rules, or get their own list?
- Which `tests/checker.py` check types map to which rule types (`end_stock_min`, `start_stock_max_on_arrival`,
  `line_max`, `multiple`, `sum`, and the ones the examples don't use yet)?

## Who calls what (inside `service/server.py`)

```
/message  -> parse(...)  -> a proposal's rule is stored as pending; the reply is {type, text}
/approve  -> pending rule becomes active -> solve(active rules) -> store and return the plan
/plan     -> the stored plan (unchanged until /approve)     /rules -> {"rules": active rules}
/reset    -> restore the database, no rules, the basic plan
```

Exact request and response bodies: `INTERFACE.md`.

## Stubs (so everything runs end to end from hour 1)

- `parsing/parse.py` (stub): always returns `{"type": "decline", ...}`
- `solver/solve.py` (stub): returns the kit's basic plan, ignoring rules
- `service/server.py` is real and already calls both, so the whole pipeline runs from the first commit.

Integration = swapping the stubs for the real functions.
