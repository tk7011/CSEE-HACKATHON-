# Contract v0.3 proposal: harden the rule schema for rules we have not seen

**Status: adopted as CONTRACT.md v0.3** (2026-12-11; D1–D8 accepted as recommended, see `DECISIONS.md`). This file is
the analysis behind it. The prototype `rules_ext.py` is now part of `shared/rules.py`, and `verify_extensions.py` moved to
`shared/tools/`. The plain-language guide is `docs/RULE_MANUAL.md`.
**Evidence (at proposal time):** `verify_extensions.py` grades each proposed shape with the kit's real `tests/checker.py`: 28 of 28
expectations pass, and `shared/tools/validate_fixtures.py` still matches all 17 example cases.

## 0. Summary

1. **The grader defines what can be a correct proposal.** The final test can only grade a rule through the check
   types and data-change kinds that `tests/checker.py` knows (section 1). So the rule universe is "every combination of
   those checks", and everything else in the final test must expect a `question`, `data_gap` or `decline`.
   v0.2 already covers 6 of the 9 check types. Section 1 lists what is missing.
2. **I listed 60 rules** a planner could plausibly say (section 2), from `checker.py`, the brief, the bonus news and
   supplier replies, the suggestion log comments and ordinary supply chain practice. **30 fit v0.2 as it is,
   19 need one of the small extensions below (two of them still end as a question or data_gap), and 11 should be a
   deliberate decline or question.**
3. **Ten proposed changes** (section 3), all additive and backward compatible. The most valuable ones:
   - **P1 `sum_limit.per`**: limits per week, per month, per order ("Castorella can do 1,500 units per week",
     "Mekoralis 2,500 per month", "a truck holds 20,000 units"). This is the biggest gap: the bonus replies use it twice.
   - **P7 `surcharge`**: the kit's "rule that only adds a cost" (`cost_max` check) had no type.
   - **P8 relative data changes** (`+6%`, "40% of capacity", a retailer's promotion): code computes the numbers, not the LLM.
   - **P10 unavoidable lost sales**: "never run out of Mango Chips in Munich" is impossible as written (953 units are
     lost before any order can arrive), so the parser needs a pre-check.
4. **Conversation side** (section 4): one definition of a conflict, a `mention` list that guarantees the reply names
   the cause, and a `pending` object that keeps the attachments and the options for the follow-up turn.
5. **Eight open decisions** for you (section 5). Each has a recommendation.

---

## 1. What the checker can measure

| Checker check | What it grades | v0.2 type | Gap |
|---|---|---|---|
| `end_stock_min` | end-of-week stock ≥ units per (product, warehouse, week) | `stock_min` | per-week thresholds ("next week's demand"): **P3** |
| `start_stock_min` | start-of-week stock (after deliveries) ≥ units | — | **P2** |
| `start_stock_max_on_arrival` | stock ≤ max in weeks with a new arrival | `stock_max_on_arrival` | — |
| `line_max` | each order line ≤ max, optional "unless start stock below" | `line_max` | weeks given as **delivery** weeks: **P4** |
| `sum` (quantity / spend / orders, `<=`/`>=`, optional penalty) | one total over a selection, by order week | `sum_limit` | one total per week / month / order: **P1**; cost-only rules: **P7** |
| `order_size_min` | each order (supplier × warehouse × week) ≥ units | `order_size_min` | — |
| `lost_sales_max` | lost sales of a selection ≤ units | `lost_sales_max` | share of demand: **P5**; impossible limits: **P10** |
| `stock_value_max` | stock value of a warehouse per week ≤ euros | — | **P6** |
| `multiple` | each order line a multiple of N | `multiple_of` | — |
| `cost_max` | total cost ≤ X ("a rule that only adds a cost", INTERFACE.md §4) | — | **P7** |

| Checker data change | v0.2 | Gap |
|---|---|---|
| `price` (all weeks or some weeks), `lead_time`, `min_order_quantity`, `capacity` (per week), `demand` (per warehouse and week), `lane` | all, in the checker's own format | the planner speaks in **relative** terms and per **retailer**: **P8** |
| not in the checker: initial stock, order cost, storage cost, shortage cost, open orders, week-dependent lead time | — | the final test **cannot grade** these, so a rule that needs them is a decline (section 2, group G) |

Consequence for the parser: **a rule that no combination of these can express is never an expected proposal.**
That is the test for "decline on purpose": if we can't write the checks, neither could the case author.

## 2. Rule catalogue and fit

Legend: ✅ fits v0.2 · 🟡 fits with the named proposal · ⛔ deliberate question / data_gap / decline.
Ids: products 1–6 snacks, 7–12 drinks, 13–18 pantry, 19–24 personal care, 25–30 household; suppliers 1 Lotavana,
2 Brenkhof, 3 Mekoralis, 4 Siamelle, 5 Wiszelka, 6 Castorella; warehouses 1 Hamburg, 2 Munich.
`scope` keys not shown are `null`.

### A. Stock levels

| # | Planner says | Source | Rule JSON | Fit |
|---|---|---|---|---|
| 1 | Keep 3 weeks of stock for all Personal Care products. | practice | `stock_min {products:[19..24]} {days:21}` (weeks × 7) | ✅ |
| 2 | Hamburg must always hold at least 800 units of Oat Drink. | ex-03 reworded | `stock_min {products:[10], warehouses:[1]} {units:800}` | ✅ |
| 3 | From week 6, drinks need 40 days in Munich only. | ex-05 style | `stock_min {products:[7..12], warehouses:[2], weeks:[6..13]} {days:40}` | ✅ |
| 4 | Never hold more than 60 days of snacks. | ex-12 style | `stock_max_on_arrival {products:[1..6]} {days:60}` | ✅ |
| 5 | Don't let Laundry Detergent go above 2,000 units in Hamburg. | practice | `stock_max_on_arrival {products:[26], warehouses:[1]} {units:2000}` | ✅ (README: a maximum is always "on arrival") |
| 6 | Always keep next week's forecast of Ginger Shot on hand. | practice | `stock_min {products:[8]} {cover_weeks:1}` | 🟡 P3 |
| 7 | At least 500 units of Olive Oil must be there at the start of each week. | checker | `stock_min {products:[17]} {units:500, at:"start"}` | 🟡 P2 |
| 8 | Keep at least 10,000 units of snacks in Hamburg in total. | practice | no aggregate stock minimum in the checker | ⛔ question: "per product, or in total?" (decline if in total) |
| 9 | Hamburg may hold at most 70,000 units from week 9. | practice | `data_change {capacity:[{warehouse:1, week:9..13, capacity:70000}]}` | ✅ (it *is* a capacity, not a stock max) |
| 10 | Never hold more than half the shelf life of any household product. | practice | `stock_max_on_arrival {products:[25..30]} {days:540}` | ⛔ data_gap: Kitchen Roll `ShelfLifeDays` is 0 |
| 11 | Stock value in Hamburg must stay below 90,000 €. | checker | `stock_value_max {warehouses:[1]} {max_value:90000}` | 🟡 P6 (and a pre-check: weeks 2–3 are above 90,000 even with no orders) |

### B. When and from whom to order

| # | Planner says | Source | Rule JSON | Fit |
|---|---|---|---|---|
| 12 | Stop ordering from Mekoralis. | practice | `line_max {suppliers:[3]} {max_units:0}` | ✅ |
| 13 | Oat Drink only from Brenkhof. | practice | `line_max {suppliers:[5], products:[10]} {max_units:0}` ("only X" = ban the others) | ✅ |
| 14 | Jasmine Rice is discontinued: no orders after week 6. | log "product on hold" | `line_max {products:[13], weeks:[7..13]} {max_units:0}` | ✅ |
| 15 | Order from Lotavana only in weeks 1, 4, 7 and 10. | ex-04 style | `line_max {suppliers:[1], weeks:[2,3,5,6,8,9,11,12,13]} {max_units:0}` | ✅ |
| 16 | No orders at all in week 1, we migrate the ERP. | practice | `line_max {weeks:[1]} {max_units:0}` | ✅ |
| 17 | Munich cannot receive deliveries in week 9. | practice | `line_max {warehouses:[2], weeks:[9]} {max_units:0, week_basis:"arrival"}` | 🟡 P4 |
| 18 | Brenkhof is closed 25 Jan – 7 Feb, unless a product falls below 5 days. | ex-08 + ex-04 | `line_max {suppliers:[2], weeks:[4,5]} {max_units:0, unless_days_below:5}` | ✅ (dates via P9) |
| 19 | Mekoralis is closed for Tet in the first half of February. | bonus reply | `line_max {suppliers:[3], weeks:[5,6]} {max_units:0}` | ✅ with P9; ⛔ question if no dates are given ("around Tet") |
| 20 | Wiszelka can supply Coconut Milk at 1.49 €, MOQ 2,000, 4 weeks, first order in week 3. | bonus reply | two rules: `data_change {lane:[{supplier:5, product:14, price:1.49, lead_time_weeks:4, min_order_quantity:2000}]}` + `line_max {suppliers:[5], products:[14], weeks:[1,2]} {max_units:0}` | ✅ |
| 21 | Order lines to Brenkhof at most 3,000 units. | log "truck was full" | `line_max {suppliers:[2]} {max_units:3000}` | ✅ |
| 22 | Order from Brenkhof every week (standing order). | practice | `sum_limit {suppliers:[2]} {measure:"orders", op:">=", value:1, per:["week"]}` | 🟡 P1 |
| 23 | Never order the same product from two suppliers in one week. | practice | needs a link between lines; the checker has none | ⛔ decline |

### C. Quantities and caps

| # | Planner says | Source | Rule JSON | Fit |
|---|---|---|---|---|
| 24 | Lotavana can only give us 3,000 coconut units this quarter. | ex-14 | `sum_limit {suppliers:[1], products:[1,7,14]} {measure:"quantity", op:"<=", value:3000}` | ✅ |
| 25 | Castorella can reserve at most 1,500 Coconut Water per week. | bonus reply | `sum_limit {suppliers:[6], products:[7]} {…, value:1500, per:["week"]}` | 🟡 P1 |
| 26 | Mekoralis can take up to 2,500 Coconut Chips per month. | bonus reply | `sum_limit {suppliers:[3], products:[1]} {…, value:2500, per:["month"]}` | 🟡 P1 |
| 27 | A truck holds 20,000 units, so no order may be larger. | log "truck was full" | `sum_limit {} {…, value:20000, per:["supplier","warehouse","week"]}` | 🟡 P1 |
| 28 | Never more than 5,000 units of one product for Munich in one week. | bonus A README | `sum_limit {warehouses:[2]} {…, value:5000, per:["product","week"]}` (all suppliers together) | 🟡 P1 |
| 29 | We committed to buy at least 8,000 units from Wiszelka this quarter. | practice | `sum_limit {suppliers:[5]} {measure:"quantity", op:">=", value:8000}` | ✅ |
| 30 | Each Lotavana order must fill a container: at least 4,000 units. | practice | `order_size_min {suppliers:[1]} {min_units:4000}` | ✅ |
| 31 | Siamelle ships full pallets of 600 only. | ex-10, log | `multiple_of {suppliers:[4]} {multiple:600}` | ✅ |
| 32 | The minimum order line for Jasmine Rice from Lotavana is now 1,000. | practice | `data_change {min_order_quantity:[{supplier:1, product:13, min_order_quantity:1000}]}` (a line minimum *is* the MOQ) | ✅ |
| 33 | At least 30% of Coconut Milk must come from Brenkhof. | practice | ratio between suppliers: no checker check | ⛔ decline |

### D. Money

| # | Planner says | Source | Rule JSON | Fit |
|---|---|---|---|---|
| 34 | Spend at most 40,000 € per month. | practice | `sum_limit {} {measure:"spend", op:"<=", value:40000, per:["month"]}` | 🟡 P1 |
| 35 | Hamburg purchases in March: at most 60,000 €. | ex-06 style | `sum_limit {warehouses:[1], weeks:[9..13]} {measure:"spend", …}` | ✅ |
| 36 | At most 3 orders from Lotavana this quarter. | practice | `sum_limit {suppliers:[1]} {measure:"orders", op:"<=", value:3}` | ✅ |
| 37 | Lotavana now charges 150 € handling per order. | checker `cost_max` | `surcharge {suppliers:[1]} {measure:"orders", amount:150}` | 🟡 P7 |
| 38 | Customs adds 0.08 € per unit for everything from Thailand. | practice | `surcharge {suppliers:[1,4]} {measure:"quantity", amount:0.08}` | 🟡 P7, but ⛔ data_gap first (Mekoralis has no country, Siamelle is "TH") |
| 39 | Try to stay under 100,000 € in weeks 1–6; each euro over costs us 0.10 €. | checker penalty | `sum_limit {weeks:[1..6]} {measure:"spend", op:"<=", value:100000, penalty_per_unit:0.10}` | ✅ |
| 40 | Minimum order value 2,000 € per Lotavana order. | practice | no per-order spend check | ⛔ decline (or ask to restate in units → #30) |
| 41 | Brenkhof gives 3% off on orders over 5,000 units. | practice | quantity discount: prices are per lane and week only | ⛔ decline |

### E. Data changes

| # | Planner says | Source | Rule JSON | Fit |
|---|---|---|---|---|
| 42 | Lotavana's coconut products cost 6% more for orders from 1 February. | bonus reply | `data_change {price_pct:[{supplier:1, product:p, pct:6, weeks:[5..13]} for p in 1,7,14]}` | 🟡 P8 + P9 |
| 43 | Brenkhof: Coconut Milk 1.52 € from 1 February; trays of 400. | bonus reply | `data_change {price:[{supplier:2, product:14, price:1.52, weeks:[5..13]}]}` + `multiple_of {suppliers:[2], products:[14]} {multiple:400}` | ✅ |
| 44 | Castorella's Surface Cleaner really costs 1.95 €. | data fix | `data_change {price:[{supplier:6, product:27, price:1.95}]}` | ✅ |
| 45 | Wiszelka's Body Lotion lead time is 3 weeks. | data fix | `data_change {lead_time:[{supplier:5, product:21, lead_time_weeks:3}]}` | ✅ |
| 46 | All Lotavana lead times go up to 8 weeks (Red Sea). | practice | `data_change {lead_time:[{supplier:1, product:null, lead_time_weeks:8}]}` | 🟡 P8 (supplier-wide) |
| 47 | Koopelio runs a promotion: +30% Toothpaste in weeks 6–7. | log "retailer promotion" | `data_change {demand_pct:[{product:23, retailer:5, weeks:[6,7], pct:30}]}` | 🟡 P8 |
| 48 | Vendimora delists Lime Soda from week 6. | practice | `data_change {demand_pct:[{product:11, retailer:4, weeks:[6..13], pct:-100}]}` | 🟡 P8 |
| 49 | Munich gets new racks: +5,000 units of capacity from week 9. | practice | `data_change {capacity:[{warehouse:2, week:9..13, capacity:86000}]}` | ✅ |
| 50 | Hamburg at 40% of its capacity in weeks 7–10. | ex-15 | `data_change {capacity_pct:[{warehouse:1, weeks:[7..10], pct:-60}]}` | ✅ (P8 makes it safer) |
| 51 | Mekoralis now offers Coconut Water: 1.58 €, MOQ 1,000, 5 weeks. | bonus reply | `data_change {lane:[{supplier:3, product:7, price:1.58, lead_time_weeks:5, min_order_quantity:1000}]}` | ✅ |
| 52 | Brenkhof's order cost rises from 60 to 90 €. | practice | no `order_cost` change in the checker → `surcharge {suppliers:[2]} {measure:"orders", amount:30}` | 🟡 P7 |
| 53 | The stock count was wrong: Hamburg has 1,200 Olive Oil, not 800. | log "stock count was wrong" | no `stock` change in the checker | ⛔ decline, say why |
| 54 | Storage in Munich costs double from week 5. | practice | no storage-cost change in the checker | ⛔ decline |
| 55 | Siamelle's lead time becomes 8 weeks for orders from week 5. | practice | lead time per week: not in the checker | ⛔ decline (or question: "for all orders?") |

### F. Service level

| # | Planner says | Source | Rule JSON | Fit |
|---|---|---|---|---|
| 56 | Never run out of Mango Chips in Munich. | practice | `lost_sales_max {products:[2], warehouses:[2]} {max_units:0}` is impossible: 953 units are lost before week 7 in **every** plan | 🟡 P10 → ⛔ question "from week 7 on?" |
| 57 | Lose at most 2% of drinks demand. | practice | `lost_sales_max {products:[7..12]} {max_share:0.02}` (= 1,005 units) | 🟡 P5 |
| 58 | Lost sales of Personal Care in Munich at most 500 units this quarter. | checker | `lost_sales_max {products:[19..24], warehouses:[2]} {max_units:500}` | ✅ |

### G. Deliberate non-proposals (besides those above)

| # | Planner says | Answer | Why |
|---|---|---|---|
| 59 | Move 500 units of Shampoo from Hamburg to Munich. | decline | the model has no transfers between warehouses |
| 60 | Prefer Brenkhof over Wiszelka. | question: "how much more per unit may Brenkhof cost?" → then #37-style `surcharge` on Wiszelka | a preference without a number has many readings |

Known data traps a rule can hit (all found again with a full scan of `db.sqlite`; no other nulls, negatives, outliers,
duplicate names or orphan rows): Mekoralis country NULL, Siamelle country "TH", Wiszelka × Body Lotion lead time NULL,
Castorella × Surface Cleaner price 195.0, Kitchen Roll shelf life 0.

## 3. Proposed schema changes

All additive: every v0.2 rule stays valid and expands to the same checks. Prototype: `rules_ext.py`.
Evidence: lines of `verify_extensions.py` output.

| Id | Change | Exact shape | Why | Evidence (real checker) |
|---|---|---|---|---|
| **P1** | `sum_limit.params.per` | `null` (one total, as now) or a list from `supplier`, `product`, `warehouse`, `week`, `month`. One `sum` check per group. | #22, 25–28, 34. Per-week and per-month caps are the most common supplier constraint (2 of 6 bonus replies). | 13 checks for per week; 867 + 700 in one week → 1 violation, 1,400 in another week → none; months = README weeks; 156 truck groups |
| **P2** | `stock_min.params.at` | `"end"` (default) or `"start"` → `start_stock_min` | #7; the only checker check with no type. README: "conditions on stock use the start of the week, after deliveries" | maps to `start_stock_min`, trimmed to the first arrival week |
| **P3** | `stock_min.params.cover_weeks` | `N` instead of `days`/`units`: end stock of week k ≥ forecast of weeks k+1..k+N | #6; "next week's demand" is common wording and is **not** "7 days" (days use the 13-week average) | threshold equals the next week's forecast |
| **P4** | `line_max.params.week_basis` | `"order"` (default) or `"arrival"`: `scope.weeks` are delivery weeks, order week = arrival − lead time per lane | #17; receiving closures. README: rules count order weeks, so the parser must flag the other case | 9 − lead time per supplier; arrival in week 9 → violation, order in week 9 → none |
| **P5** | `lost_sales_max.params.max_share` | `0..1` instead of `max_units`; units = floor(share × demand in scope) | #57; service level wording | 2% of drinks = 1,005 units |
| **P6** | new type `stock_value_max` | `params: {max_value: €, unit_value: "lowest_price"}`; scope products / warehouses / weeks | #11; checker check with no type | runs; basic plan is over 60,000 € in Hamburg in 7 weeks |
| **P7** | new type `surcharge` | `params: {measure: "quantity"\|"spend"\|"orders", amount: €, above: 0}` → `sum` check `<= above` with `penalty = amount` | #37, 38, 52; INTERFACE.md: "a rule that only adds a cost gets a check on the total cost". The solver must add the same cost term. | 3 Lotavana orders → 450 € penalty, no violation; 5% of Mekoralis spend exact |
| **P8** | relative data changes | `price_pct {supplier, product\|null, pct, weeks?}`, `demand_pct {product, warehouse\|null, retailer?, weeks?, pct}`, `capacity_pct {warehouse, weeks?, pct}`; `lead_time`/`min_order_quantity` with `product: null` = every lane of the supplier. `rules.to_absolute()` turns them into checker kinds against the data **as changed by earlier rules**. | #42, 46–48, 50. The LLM should copy the planner's numbers, not multiply 27 prices. A retailer's change needs the retailer's forecast, which the checker does not have. | +6% → 1.35 becomes 1.431 from week 5 only; Koopelio +30% → Munich 278 → 305; 40% of Hamburg = 34,400 (ex-15); 7 Lotavana lanes; checker then rejects late orders |
| **P9** | calendar helpers in `rules.py` | `MONTH_WEEKS`, `week_of_date(d)`, `weeks_overlapping(first, last)`, `month_of_week(w)` | dates in emails (ex-08, all bonus replies). One place, README sentence quoted. | 25 Jan–7 Feb = 4, 5; first half of Feb = 5, 6; 15–28 Feb = 7, 8 |
| **P10** | `min_lost_sales(data, products, warehouses, weeks)` | exact lower bound: lost sales before the first week a new order can arrive | #56: 4,483 units are lost in every plan (8 product × warehouse pairs). A zero-lost-sales rule on them is impossible. Same idea for P6 (stock value without any order). | 953 units for Mango Chips in Munich; from week 7 on, the basic plan obeys |

Not proposed (considered and dropped): an `end_stock_max` type (README defines maximum stock only "on arrival"),
a share-between-suppliers type and minimum order value (the checker cannot grade them), an `op: "replace"` (remove +
add already works and is explicit).

**Parser rewrites to document in CONTRACT.md §3** (no schema change, but the LLM needs them spelled out):
"only from X" → ban the other suppliers of those products; "minimum line" → MOQ change; "the warehouse may hold at most"
→ capacity; any "maximum stock" → `stock_max_on_arrival`; "N weeks of stock" → `days = 7N`; "this quarter" → `weeks: null`;
excluded groups ("drinks don't count") → explicit product lists; dates → weeks with P9.

## 4. Conversation side (step 4)

### 4.1 When is it a conflict?

Ground rule (brief): *"It replaces an earlier rule only if the planner says so. If both cannot hold, the system asks."*

| Situation | Answer |
|---|---|
| New rule and an active rule **cannot both hold** for some product / warehouse / week (min > max, `>=` total above a `<=` total on the same selection, a closure that makes an active minimum impossible) | `question`, naming the active rule's value and scope ("the active 45-day snack minimum") |
| New rule **cannot hold on its own** (capacity, unavoidable lost sales, stock value) | `decline` (or `question` with a possible variant, as ex-13 accepts both) |
| New rule is **stricter or looser** than an active rule of the same type and both can hold (30 days active, now 40) | `proposal`; both stay active, and the text says which one binds. Not a conflict. |
| New `data_change` sets a value that an earlier one set | `proposal`; later wins (already `data_changes_of`); the text names the old value |
| Planner says "replace", "instead", "change … to", "no longer" | `proposal` with `remove` + `add` |

Deterministic detection: extend `find_conflicts` with the pairs above. If the solver still says infeasible: solve
without the new rule's partners one at a time (each solve has a time budget) to blame an active rule; if none is to
blame, it is a decline.

### 4.2 `ParseResult` changes

```json
{
  "type": "question",
  "text": "The active rule R1 keeps 45 days of snacks, but the new maximum is 30 days. Should the maximum skip snacks, or replace R1?",
  "ops": [],
  "cause": { "kind": "conflict", "rules": ["R1"], "products": [1,2,3,4,5,6], "field": null,
             "mention": ["R1", "45 days", "Snacks"] },
  "pending": {
    "original_text": "Never hold more than 30 days of stock of any product.",
    "files": ["policy.pdf"],
    "question": "...",
    "options": [ {"label": "skip snacks", "ops": [ {"op": "add", "rule": {"...": "max 30 days, products 7..30"}} ]},
                 {"label": "replace R1",  "ops": [ {"op": "remove", "rule_id": "R1"}, {"op": "add", "rule": {"...": "..."}} ]} ],
    "literal_ops": [ {"op": "add", "rule": {"...": "max 30 days, all products"}} ],
    "missing": [],
    "questions_asked": 1
  }
}
```

New fields and why:

- `cause.kind` adds `out_of_horizon` (rule only acts after week 13; see D8).
- `cause.mention`: the names and values the reply must contain. **The service checks that each appears in `text` and
  appends any that is missing** before answering. The grader scores the cause by words (`mention` in the case files),
  so this turns a 0.5 into a 1 without relying on the LLM's wording.
- `pending.files`: the service keeps the attachments (by name, content stored server-side). The planner's answer
  arrives **without** the file, and the parser needs it again to build the rule.
- `pending.options`: the readings offered, each with its ops. A follow-up such as "the first one" or "skip snacks"
  picks one without a second LLM round trip.
- `pending.literal_ops`: the literal reading. When the test script answers **"Apply the rule exactly as I wrote it."**
  (INTERFACE.md §3, after an unneeded question) the parser returns these as a proposal and must not ask again.
- `pending.missing` (data_gap): `[{"entity": "supplier", "id": 3, "field": "country"}]`. An answer that supplies the
  value becomes a `data_change` (`attribute`, `price`, `lead_time`, …) **plus** the original rule, in one proposal (ex-11).
- `pending.questions_asked`: the script answers at most two questions per turn; at 2, propose the best reading.

### 4.3 Follow-up handling (the parser's decision order when `pending` is set)

1. The answer is "apply as written" / "yes, as I said" → `literal_ops`.
2. It picks an option → that option's ops.
3. It gives a missing value → `data_change` + original rule (re-resolve scopes with the fixed value).
4. It changes the rule → parse it again with `original_text` + answer.
5. It is unrelated to the question → drop `pending`, parse as a new message.

## 5. Open decisions for Iram

| # | Decision | Recommendation |
|---|---|---|
| D1 | Adopt P1–P10 as v0.3? | Yes for P1, P4, P7, P8, P9, P10 (most likely in the final test); P2, P3, P5, P6 are cheap to keep since the checker has them |
| D2 | Unit value for `stock_value_max` (the checker takes it from the case file; we must guess) | lowest purchase price (the README's remaining-stock basis without 80%); if the planner says "at cost" or "at sales price", ask |
| D3 | Closure that covers part of a week (Wednesday to Friday) | block the week ("any_day"): an order placed that week can't be taken; the text says so |
| D4 | `cover_weeks` in week 13 (no forecast after the plan) | no minimum in week 13 |
| D5 | "Never run out" when some lost sales are unavoidable | `question` naming the product, warehouse, units and the first possible week ("apply from week 7?"); ex-13 shows a question is accepted for impossible rules |
| D6 | Rounding of relative changes | prices to 6 decimals, demand to whole units (round), capacity down (floor), shares down (floor) |
| D7 | Conflict definition | "cannot both hold" only; redundant or stricter rules are proposals (4.1) |
| D8 | A rule that only acts after week 13 ("+10% from April") | `proposal` with no plan change, and say so in the text; no rule is wrong for being outside the horizon |

## 6. Adoption (contract process)

1. Iram approves or edits D1–D8 in this PR.
2. One commit: move `rules_ext.py` into `shared/rules.py`, update `CONTRACT.md` §2–3 to v0.3 with the changelog,
   add fixtures for the 🟡 rules to `shared/rules_fixtures.json` and turn `verify_extensions.py` into
   `shared/tools/verify_extensions.py`, append to `DECISIONS.md`.
3. Solver: P1 (groups of the existing sum), P2, P3 (thresholds), P4 (items), P6, P7 (objective term). If the solver
   builds every constraint from `rule_to_checks` (CONTRACT §2), P1–P5 cost it nothing.
4. Parser: the 60 rules in section 2 are a ready-made eval set; add them to `eval/` as reworded cases where they fit.

Reproduce: `python planner/planner.py --db data/db.sqlite --out /tmp/base_plan.json`, then
`python docs/contract-v0.3/verify_extensions.py /tmp/base_plan.json` and `python shared/tools/validate_fixtures.py`.
