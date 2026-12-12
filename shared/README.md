# shared/: the rule format and its test data

Everything here is shared by the parser, the solver and the service. The JSON files are **test data for programs**,
written in the vocabulary of the organisers' checker (`tests/checker.py`), so they can look strange if you open
them cold. This page explains how to read them. The full rules are in `CONTRACT.md` and, in plain language,
`docs/RULE_MANUAL.md`.

Change anything here only through the contract process in `AGENTS.md`.

## The files

| File | What it is | Written by | Checked by |
|---|---|---|---|
| `rules.py` | Helpers for all three roles: `validate_rule`, days to units, rule to checker checks, conflicts, names, `describe` | by hand | `tools/check_validate_rule.py` |
| `rules_fixtures.json` | The answer we expect from the parser for every turn of the 17 example cases | `tools/make_fixtures.py` | `tools/validate_fixtures.py` |
| `conversation_fixtures.json` | 22 situations the example cases don't cover (data gaps, conflicts, undo, batches …) plus date and name tables | `tools/make_conversation_fixtures.py` | `tools/validate_conversations.py` |
| `reword_fixtures.json` | 3 rewordings of every example turn; the expected answer is the original turn in `rules_fixtures.json` | `tools/make_reword_fixtures.py` | `tools/validate_conversations.py` |
| `names.json` | Every product, category, supplier, warehouse and retailer name (and alias) with its database id | `tools/make_names.py` (from `data/db.sqlite`) | `tools/validate_conversations.py` |
| `schema/*.json` | Formal JSON Schemas of a rule and of a parser answer, including an OpenAI strict-mode version that is **reference only** (OpenAI rejects it: nested deeper than its 4-level limit; the parser sends its own `parsing/schema.py`). Generated, very long, not meant for reading | `tools/make_schema.py` | `tools/validate_conversations.py` |

**The JSON files are generated.** Edit the `tools/make_*.py` script, run it, then run the checker next to it.
A hand edit to the JSON is lost the next time someone runs the script.

```bash
python shared/tools/make_fixtures.py && python shared/tools/validate_fixtures.py
python shared/tools/check_validate_rule.py
python shared/tools/validate_conversations.py
```

## How to read a rule

```json
{
  "id": "R2",
  "type": "stock_max_on_arrival",
  "description": "In a week in which a new order arrives, no product outside Snacks has more than 30 days of stock.",
  "scope": {
    "suppliers": null,
    "products": [7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30],
    "warehouses": null,
    "weeks": null,
    "selector": {"exclude": {"category": ["Snacks"]}}
  },
  "params": {"days": 30}
}
```

- **`description` is the human version.** Read it first. Everything else is the same sentence for the solver.
- **Ids, not names.** The solver works with database ids only. To read them:
  - products: 1–6 Snacks, 7–12 Drinks, 13–18 Pantry, 19–24 Personal Care, 25–30 Household (single names in `names.json`)
  - suppliers: 1 Lotavana Foods, 2 Brenkhof Produktion, 3 Mekoralis Trading, 4 Siamelle Naturals, 5 Wiszelka Partners, 6 Castorella Alimentos
  - warehouses: 1 Hamburg, 2 Munich
  - weeks: 1–13 of 2027; week 1 starts Monday 4 January 2027
- **`scope.selector` (v0.6) says the same in names**: `{"category": ["Drinks"]}`, `{"supplier_names": ["Wiszelka Partners"]}`,
  `{"exclude": {"category": ["Snacks"]}}`. It is optional and only for people, audit and re-resolving after a data fix.
  The id lists are what gets planned; `validate_rule` (with data) refuses a selector that gives other ids.
- **`null` means all**, not "none" or "unknown". `"warehouses": null` = both warehouses.
- **Filters combine with AND.** `suppliers: [1], products: [1, 7, 14]` = the coconut products, ordered from Lotavana.
- **`weeks` depends on the rule type**: the week an order is placed for ordering rules (`line_max`, `sum_limit`,
  `multiple_of` …), the week whose stock is checked for stock rules (`stock_min`, `stock_max_on_arrival`).

## Conventions that surprise newcomers

| You see | It means | Why |
|---|---|---|
| `"type": "line_max", "params": {"max_units": 0}` | No order at all (a ban or closure) | A cap of 0 units per order line is how the checker expresses a ban |
| ex-04 blocks weeks 2–12, ex-16 blocks 2–12 **and 13** | `weeks` holds the **blocked** weeks | "Every second week from week 1" allows week 13; "only weeks 1, 3, …, 11" does not |
| `"unless_days_below": 10` | The ban is lifted for a product with under 10 days of stock at the start of the week | From the example "except for products with less than 10 days of stock" |
| `"days": 30` instead of a number of units | Days of stock, as the README defines them | Converted per product and warehouse by `rules.days_to_units()`, the same way the checker does it |
| `stock_max_on_arrival` for "never hold more than 30 days" | The README's definition of maximum stock: it is only checked in weeks when a new order arrives | Taken literally from the README, because that is what the checker grades |
| `"op": "add"` in `ops`, `"op": "<="` in `params` | Two different things: the first adds or removes a rule, the second is a comparison | Historical; renaming would break the parser and the schemas |
| Fields that are always `null` (`penalty_per_unit`, `unless_days_below`) | Not used by this rule | The OpenAI strict mode needs every field present ("wire form"); the rule store drops the nulls ("stored form", `rules.normalize_rule`) |
| `data_change` with `{"capacity": [{"warehouse": 1, "week": 7, "capacity": 34400}, …]}` | A change to the data, in the checker's own `data_changes` format | So the checker can apply it unchanged; one entry per week is that format |
| `"expect": "proposal"` vs `"expect": ["question", "data_gap"]` | One accepted answer vs several | Copied from the organisers' case files |
| `if_guessed: ["R1", "R2"]` | The rules in the organisers' case file that a wrong guess would add | Used by the test script's scoring, not by us |
| Rule ids `R1`, `D1` | The organisers' numbering in the case files | The real rule store numbers rules itself (`rules.next_rule_id`) |
| `cause.field: "Supplier.Country"` but `field: "country"` in a data change | Table.Column of the database vs the field name in the checker's data | Known inconsistency; see "Open points" |

## Open points

- The same database field is spelled three ways: `Supplier.Country` / `Supplier_Product.LeadTimeWeeks` in `cause.field`,
  `country` / `lead_time_weeks` in `data_change` and `pending.missing`. Unifying them is a contract change that touches
  the parser prompt, so it waits for the parser's agreement.
- `expect` is a string for proposals and a list otherwise; the parser stub relies on that, so it stays for now.
