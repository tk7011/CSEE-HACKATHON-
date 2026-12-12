# Parser inputs and outputs (contract v0.6)

A one-page reference for what goes into `parse()` and what comes out. The source of truth is `CONTRACT.md` §3
(Iram's contract); the rule format is `CONTRACT.md` §2 and `docs/RULE_MANUAL.md`. If they disagree, they win.

The service (`service/server.py`) calls `parse()` once for each planner message (`POST /message`).

## Inputs

```python
parse(text: str, files: list[dict], active_rules: list[dict], db_path: str,
      pending: dict | None = None, history: list[dict] | None = None) -> ParseResult
```

| Input | What it is | Example |
|---|---|---|
| `text` | What the planner typed | `"Keep 30 days of safety stock for all drinks."` |
| `files` | Attachments, already decoded by the service. Types in the test: `.txt`, `.eml`, `.csv`, `.pdf`. `parsing/files.py` turns them into text; after our question the service passes the same files again with the answer | `[{"name": "policy.pdf", "content": b"%PDF-1.4..."}]` |
| `active_rules` | The rules approved so far, with ids, in approval order. The service keeps them in memory and passes them on every call; the planner never sends them. Empty after `POST /reset`. | `[{"id": "R1", "type": "stock_min", "scope": {...}, "params": {"days": 45}, ...}]` |
| `db_path` | Path of the company database (`DB_PATH`). Open read-only. Names → ids: `shared/names.json`, `rules.resolve_name` | `"/data/db.sqlite"` |
| `pending` | Our last answer's open question or data gap, if the last answer was one; else `None`. Tells us `text` is the planner's reply to it. | `{"original_text": "...", "missing": [{"entity": "supplier", "id": 3, "field": "country"}], "literal_ops": [...], ...}` |
| `history` | Past approved proposals, oldest first (for "undo", "the Castorella rule") | `[{"proposal": 3, "ops": [...]}]` |

What the database holds: 30 products in 5 categories (Drinks, Household, Pantry, Personal Care, Snacks), 6 suppliers,
45 supplier–product pairs (price, lead time, minimum order), 2 warehouses (Hamburg = 1, Munich = 2), stock,
open orders, weekly forecasts. Weeks 1–13 of 2027 (week 1 starts Monday 4 January 2027).

Known data traps (check again with `rules.suspect_values`):
- Mekoralis Trading (supplier 3) has no country.
- Siamelle Naturals (supplier 4) has the country "TH", not "Thailand".
- Wiszelka Partners (5) → Body Lotion 250 ml (21) has no lead time.
- "Coconut products" is not a category: match by product name (Coconut Chips 1, Coconut Water 7, Coconut Milk 14).

## Output: `ParseResult`

```json
{"type": "proposal | question | data_gap | decline",
 "text": "for the planner; in question/data_gap/decline it names the cause",
 "ops": [{"op": "add", "rule": {...}}, {"op": "remove", "rule_id": "R1"}],
 "cause": {"kind": "conflict | ambiguous | missing_value | wrong_value | impossible | unsupported | out_of_horizon",
           "rules": ["R1"], "suppliers": [3], "products": [1,2], "field": "Supplier.Country",
           "mention": ["Mekoralis Trading", "country"]},
 "pending": {"original_text": "...", "question": "...", "options": [...], "literal_ops": [...],
             "missing": [...], "draft_ops": [...], "questions_asked": 1, "files": ["policy.pdf"]}}
```

Each `add` rule carries `scope.selector` (v0.6, optional): how the planner named the scope, e.g.
`{"category": ["Pantry"]}`. The ids in `scope` are what is planned with; the selector is for display and for
re-resolving after a data change. A rule from a file has `source.kind = "document"` and `source.file` = its name.

- `ops` only for a proposal. Several `add` ops = several rules in one message (ex-05, ex-17). Replace = `remove` + `add`.
  Remove = only `remove`.
- `cause` required for question, data_gap and decline. `cause.mention` = the exact names the text must contain; the
  service appends any that are missing (the test script scores the cause by these words).
- `pending` required for question and data_gap; the service passes it back with the planner's reply.
  `literal_ops` = the literal reading, used when the reply is "Apply the rule exactly as I wrote it."

The test script scores by `type`. A proposal's text may end with "Approve?": that doesn't make it a question.

| `type` | When | Example `text` |
|---|---|---|
| `proposal` | Clear and possible: one reasonable reading, the data supports it. Say the reading. | "I understood: every drink (6 products) keeps at least 30 days of stock at the end of each week, in both warehouses." |
| `question` | Two readings that give different plans, a name that matches nothing, or a clash with an active rule | "The 30-day maximum conflicts with R1 (snacks, at least 45 days). Should the maximum skip snacks, or replace the snack rule?" |
| `data_gap` | The rule needs a value that is missing or wrong | "Mekoralis Trading has no country in the data, so I can't tell if its products (Coconut Milk 400 ml, …) are from Thailand." |
| `decline` | Impossible or not supported | "90 days of stock for every product does not fit into the warehouses' capacity." |

How the type is chosen (DECISIONS.md, 2026-12-12): the LLM gives signals, code decides by fixed rules.

## One full turn (ex-01)

```
in:  text="Keep 30 days of safety stock for all drinks."  files=[]  active_rules=[]  pending=None
out: {"type": "proposal", "text": "I understood: ...",
      "ops": [{"op": "add", "rule": {"type": "stock_min", "scope": {"products": [7,8,9,10,11,12], ...},
                                    "params": {"days": 30}, "source": {"quote": "Keep 30 days of safety stock for all drinks."}}}]}
then: the service tries a solve → POST /approve → R1 active → new plan → the checker tests each drink ≥ 30 days of stock each week
```
