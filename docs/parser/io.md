# Parser inputs and outputs

The service (`service/server.py`) calls the parser once for each planner message (`POST /message`).
Contract: `CONTRACT.md`, Contract 2. The exact rule format is Iram's `shared/rule_schema.json`.

## Inputs

```python
parse(text: str, files: list[dict], active_rules: list[dict], db_path: str) -> dict
```

| Input | What it is | Example |
|---|---|---|
| `text` | What the planner typed | `"Keep 30 days of safety stock for all drinks."` |
| `files` | Attachments, as `POST /message` sends them. Types in the test: `.txt`, `.eml`, `.csv`, `.pdf` | `[{"name": "policy.pdf", "content_base64": "JVBERi0x..."}]` |
| `active_rules` | The rules approved so far in this conversation. The service keeps them and passes them on every call; the planner never sends them. Empty after `POST /reset`. | `[{"id": "r1", "type": "...", ...}]` |
| `db_path` | Path of the company database (`DB_PATH`). Open it read-only. | `"/data/db.sqlite"` |

What the database holds: 30 products in 5 categories (Drinks, Household, Pantry, Personal Care, Snacks),
6 suppliers, 45 supplier–product pairs (price, lead time, minimum order), 2 warehouses (Hamburg = 1, Munich = 2),
stock, open orders, weekly forecasts. Planning weeks 1–13 of 2027 (week 1 starts Monday 4 January 2027).

Known data traps (found 2026-12-11; check again with a scanner):
- Mekoralis Trading (supplier 3) has no country.
- Siamelle Naturals (supplier 4) has the country "TH", not "Thailand".
- Wiszelka Partners (5) → Body Lotion 250 ml (21) has no lead time.
- "Coconut products" is not a category: match by product name (Coconut Chips 1, Coconut Water 7, Coconut Milk 14).

## Output

```python
{"type": "proposal" | "question" | "data_gap" | "decline",
 "text": "message for the planner",
 "rules": [ ... ]}     # only for "proposal"; may hold several rules (ex-05, ex-17), a removal or a replacement
```

The test script scores by `type`. The text is free, but for `question` and `data_gap` it must name the cause
with the exact database names (see `docs/parser/scoring.md`).

| `type` | When | Example `text` | What happens next |
|---|---|---|---|
| `proposal` | Clear and possible: one reasonable reading, and the data supports it. Say the reading in the text. | "I understood: every drink (6 products) keeps at least 30 days of stock at the end of each week, in both warehouses." | The planner approves; the rule becomes active; the solver makes the new plan |
| `question` | Two readings that give different plans, or a clash with an active rule | "The 30-day maximum conflicts with the active rule for snacks (at least 45 days). Should the maximum skip snacks, or replace the snack rule?" | The planner answers in the next message |
| `data_gap` | The rule needs a value that is missing or wrong | "Mekoralis Trading has no country in the data, so I can't tell if its products (Coconut Milk 400 ml, …) are from Thailand." | The planner gives the value in the next message |
| `decline` | Impossible or not supported | "90 days of stock for every product does not fit into the warehouses' capacity." | Nothing; no rule becomes active |

Note: a proposal's text may end with "Approve?". That doesn't make it a question: only `type` counts.

## One full turn (ex-01)

```
in:  text="Keep 30 days of safety stock for all drinks."  files=[]  active_rules=[]
out: {"type": "proposal", "text": "I understood: ...", "rules": [<minimum stock, 30 days, products 7–12, both warehouses>]}
then: POST /approve -> the solver adds the rule -> new plan -> the checker tests "each drink has >= 30 days of stock each week"
```
