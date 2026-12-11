# Independent review of the rule contract (v0.4)

Reviewer: a fresh session that did not write the contract. Goal: find real problems, not confirm.
Date: 2026-12-11. Reviewed: `CONTRACT.md`, `docs/RULE_MANUAL.md`, `shared/` (rules.py, schema, fixtures, tools)
on the PR #2 branch at `87b7a32`.

## Status after v0.5

Every finding below is addressed in CONTRACT.md v0.5 (decisions in `DECISIONS.md`): H1/H3 in `validate_rule` and the
schema, H2 in CONTRACT §3/§5, M1 in `rule_to_checks` (scratch solver: "Brenkhof every week" with `weeks: null` is now
feasible, 269,887 €), M2 by skipping missing lead times and `rules.suspect_values()`, M3 and L1–L4 in RULE_MANUAL.md
and the new `cost_max` type / `lead_time_delta` kind (scratch solver: drinks 30 days + `cost_max` 276,000 € feasible
and graded by the real `cost_max` check). Regression checks: `shared/tools/check_validate_rule.py`.

## Bottom line

The contract is in good shape. The core is right: every rule type expands to the real `checker.py` checks, both
validation scripts pass when re-run (not just read), and a scratch solver built only from `rules.rule_to_checks`
produced plans that the real checker accepted for 10 rule types. Of 36 rules written blind from the kit, 26 map
cleanly. The real risks are a few holes where a plausible LLM output **silently changes meaning** (fixed in a separate
commit), one inconsistency that would turn a 1-point `question` into a 0-point `decline`, and some uncovered phrasings.

| # | Severity | Finding | Status |
|---|---|---|---|
| H1 | High | A supplier filter on a stock / lost-sales / stock-value rule was ignored, so the rule hit **every product** | Fixed (`validate_rule` rejects it) |
| H2 | High | Infeasible-only-with-an-active-rule is a `question` in §3 but a `decline` in the §5 service flow; `find_conflicts` misses the common cases | Recommendation |
| H3 | Medium-high | `validate_rule` (used by the service) was far laxer than the JSON Schema: week 14, unknown ids, empty lists, negative values, unknown change kinds and changes on non-existent lanes all passed, and some crash `checker.py` | Fixed |
| M1 | Medium | `>=` totals "per week" with `weeks: null` include weeks where no order can arrive, so a clear rule becomes infeasible | Recommendation |
| M2 | Medium | Supplier-wide data changes silently touch the known bad lanes (195 € Surface Cleaner, missing Body Lotion lead time) | Recommendation |
| M3 | Medium | Phrasings the manual doesn't cover: totals across warehouses, a total-cost cap, a new supplier not in the data, "only from X" where X doesn't sell it, an unknown name | Recommendation |
| L1 | Low | No relative lead-time change ("one week longer"): the parser must do the arithmetic | Recommendation |
| L2 | Low | "2 weeks of cover" can mean `days: 14` or `cover_weeks: 2`; the manual only draws the line for "next week's demand" | Recommendation |
| L3 | Low | `stock_value_max` value basis is our guess (D2) and ignores weekly price changes | Recommendation |
| L4 | Low | `invert_ops` needs the assigned id on `add` ops in `history`; the contract doesn't say the service writes it there | Recommendation |
| S1 | Info (solver role) | The reference plan for ex-04 (265,415 €) is cheaper than the kit planner's basic plan at a 20 s budget (265,786 €) | For the solver |

## How this was checked

1. **Blind rules first.** Before opening the contract, I read only the kit (README, INTERFACE, brief, example `say`
   texts, bonus folders, checker) and wrote 36 planner-style rules, then mapped each one to the contract. Table below.
2. **Re-ran the proofs.** `shared/tools/validate_fixtures.py` → "ALL FIXTURES MATCH THE CASE CHECKS";
   `shared/tools/validate_conversations.py` → "ALL CONVERSATION FIXTURES HOLD". Both still pass after the fix commit.
3. **Probed the edges.** Fed ~20 malformed or borderline rules to `validate_rule`, the JSON Schema, `rule_to_checks`
   and `check_plan` (results in H1, H3).
4. **Scratch solver.** `docs/contract-review/scratch_solve.py` (not team code) loads the kit `planner.py` model, turns
   every check from `rules.rule_to_checks` into a CP-SAT constraint, solves for 20 s of deterministic time on 4 CPUs,
   and grades the plan with `rules.check_plan` (the real `checker.py`).
5. **Data scan.** Looked for errors beyond the five listed: forecast and stock outliers, open orders, history lead
   times and minimum quantities against `Supplier_Product`. Found nothing new, so the list in CONTRACT.md §3 looks complete.

## Scratch solver results

All plans valid, the rule obeyed, and the checker's cost equal to the solver's (one exception explained below).
Basic plan at the same budget: 265,786 €.

| Rule | Type | Result | Cost (€) |
|---|---|---|---|
| 30 days for all drinks (ex-01) | `stock_min` days | ✓ obeyed | 274,231 (reference 271,712: +0.9%) |
| Brenkhof every 2nd week unless < 10 days (ex-04) | `line_max` + `unless_days_below` | ✓ | 267,036 |
| Every Lotavana order ≥ 4,000 units | `order_size_min` | ✓ | 268,009 |
| Lotavana +150 € per order | `surcharge` orders | ✓, penalty 600 € in the checker | 269,637 (solver said 269,957: not optimal in 20 s) |
| Mekoralis ≤ 2,500 Coconut Chips per month | `sum_limit` per month | ✓ | 267,192 |
| Hamburg stock value ≤ 110,000 € | `stock_value_max` | ✓ | 270,286 |
| Hamburg stock value ≤ 90,000 € | `stock_value_max` | infeasible, and `impossible_reason` correctly says why (92,247 € in week 2 before any order can arrive) | n/a |
| Ginger Shot: next 2 weeks of forecast | `stock_min` cover_weeks | ✓ | 267,630 |
| Munich receives nothing in week 9 | `line_max` arrival basis | ✓ | 266,508 |
| Lose ≤ 0.5% of drinks demand | `lost_sales_max` share | ✓ | 269,713 |
| Order from Brenkhof every week, `weeks: null` | `sum_limit` orders ≥ 1 per week | **infeasible**, `impossible_reason` says nothing (M1) | n/a |
| The same with weeks 1–11 | | ✓ | 269,887 |

So the solver side can implement what the contract promises by translating the checks one-to-one.

## Findings in detail

### H1: supplier filter silently dropped on product-level rules (fixed)

`rule_to_checks` ignores `scope.suppliers` for `stock_min`, `stock_max_on_arrival`, `lost_sales_max` and
`stock_value_max`, and neither `validate_rule` nor the schema rejected it. "Keep 20 days for everything from
Siamelle" written as `{"suppliers":[4]}` became 20 days for **all 30 products** (572 check items).
"Lose no Lotavana sales" became "lose nothing anywhere", which is impossible. That gives a wrong proposal (−0.5) or a
wrong decline. It is a natural thing for an LLM to write.

**Fix (commit 2):** `validate_rule` now rejects it with "list the products instead", so the parser can retry.
**Design choice for Iram:** keep the rejection (simple, explicit), or make `rule_to_checks` turn a supplier filter
into "the products this supplier offers". I'd keep the rejection and also make it impossible in the OpenAI schema by
giving these types a scope without `suppliers`. That needs a `make_schema.py` change, so it goes through the contract process.

### H2: conflicts found by the solver become declines

- CONTRACT §3 says a conflict includes "the solver is infeasible only together with an active rule", and conflicts get
  a `question`. The manual §3.3 says the same for bans.
- CONTRACT §5 says `if s.status != "ok": answer decline`. The service will follow §5. INTERFACE: a rule that conflicts
  with an active rule is a `question`. A decline there scores 0 and a question scores 1.
- `find_conflicts` only knows min-above-max stock and `>=`-above-`<=` totals. Checked and missed:
  - an active ban on Castorella + "500 units of Olive Oil" (Castorella is its only supplier): no conflict reported,
    `impossible_reason` says nothing either;
  - an active "≤ 3,000 Lotavana units" + "each Lotavana order ≥ 4,000 units": no conflict reported (that one is
    actually satisfiable by ordering nothing, which shows how hard the static rules are to get right).

**Recommendation:** make §5 say: on infeasible, solve once more with the active rules removed (data changes kept).
If the new rule alone is feasible → `question` naming the active rules it clashes with (try dropping them one at a time
if there are few); otherwise → `decline`. That uses the solver as the conflict detector and needs no new static
rules. Budget: one extra solve, only on the rare infeasible path. A solver run with a small budget is enough to prove
feasibility.

### H3: `validate_rule` much laxer than the schema (fixed)

The service validates with `rules.validate_rule` (`service/server.py:83`), not with the JSON Schema. These passed it:

| Rule | What happened next |
|---|---|
| `scope.weeks: [14]` | `check_plan` crashed with `KeyError (8, 1, 14)`: a failed call zeroes the rest of the case |
| `price` change on a supplier + product pair that doesn't exist | `check_plan` crashed with `KeyError (1, 30)` |
| `scope.products: [99]`, `[]`, `weeks: [0]` | the rule silently selected nothing: a proposal that changes nothing |
| `max_units: -1`, `days: -5` | accepted |
| `surcharge.amount: -50` | accepted: a negative penalty rewards the solver for placing more orders |
| `changes: {"order_cost": [...]}` | accepted, then silently dropped (`to_wire` also drops unknown kinds, so the schema never sees it) |
| an unknown params key (`except_products`) | silently ignored |

**Fix (commit 2):** ranges and known ids, no empty lists, non-negative amounts, positive surcharges, known change
kinds and fields, and (when `data` is passed, a new optional argument) changes only on lanes that exist.
`shared/tools/check_validate_rule.py` holds the regression checks. Unknown params keys are still ignored: the OpenAI strict
schema already rejects them, so I left it.

### M1: `>=` per-week totals in weeks where no order can arrive

"Order from Brenkhof every week" with `weeks: null` makes 13 groups. Brenkhof's lead time is 2 weeks, so orders in
weeks 12 and 13 cannot arrive and the plan is infeasible. The manual's example writes weeks 1–11 by hand, which means
the parser must look up lead times. **Recommendation:** `rule_to_checks` drops `>=` groups whose order weeks can't
arrive by week 13 for any lane in scope, and `describe` says so. Optionally, `impossible_reason` flags the rest.

### M2: supplier-wide changes touch the bad lanes

`price_pct` with `product: null` on Castorella also scales the 195 € Surface Cleaner price. `lead_time` with
`product: null` on Wiszelka fills in the **missing** Body Lotion lead time without anyone saying so. The manual says
"a gap the rule does not touch does not matter", but these do touch it. **Recommendation:** decide and write it down:
either (a) supplier-wide changes skip known-bad lanes and the reply says so, or (b) they count as touching the gap →
`data_gap`. I'd pick (a) for prices (the planner didn't ask about Surface Cleaner) and (b) for a lead time that fills
a null.

### M3: phrasings with no answer in the manual

From the blind set (table below):
- "800 units of Shampoo across both warehouses": a stock total over **warehouses** has no check, like the
  over-products case that §3.1 covers. Add it to the same rule: ask "per warehouse?", decline if they mean the total.
- "Total plan cost must stay under 1 million": `checker.py` has a `cost_max` check type, but the contract doesn't
  mention it. Say whether it's a `decline` or a new type (the solver can model it easily).
- "New supplier Fernhagen offers Olive Oil …": `lane` needs an existing supplier id, and the checker charges no order
  cost for unknown suppliers. Say: `decline` (or `data_gap` for the order cost).
- "Body Lotion only from Mekoralis" (Mekoralis doesn't sell it): banning the others leaves no supplier.
  Should be a `question` naming the supplier and product.
- An unknown name ("Nordvik is closed in weeks 2–3"): the manual covers typos and two hits, not zero hits.
  Add: `question` naming the unknown name.

### L1–L4

- **L1.** "Brenkhof's lead time goes up by one week" has no relative kind, so the parser computes 2 + 1 = 3 per lane,
  against the principle "the parser copies numbers, code does arithmetic". Add `lead_time_delta`, or accept it.
- **L2.** Add a line to §1.3: "N weeks of cover / supply" = `days: 7N` (or `cover_weeks`), whichever you decide.
  The checker grades them differently.
- **L3.** `stock_value_max` values stock at the lowest **base** price. After a weekly price change it still uses the base.
  This is a guess either way. Note it as one in the manual so nobody treats it as known.
- **L4.** Say in §3/§5 that the service writes the assigned `id` into each `add` op it stores in `history`.
  Otherwise `invert_ops` raises `KeyError`.

### S1: for the solver role

At a 20 s deterministic budget, the kit planner's basic plan (265,786 €) costs more than the organisers' reference
**with** the ex-04 rule (265,415 €), and ex-01 lands at +0.9%, just inside the 1% full-score band. The cost score
(30% of each turn) depends on solve budget and warm starts more than on the contract.

## Blind rules → contract

Written before reading the contract. "Fits" = maps cleanly to a type and the right answer type.

| # | Rule (short) | Expected | Verdict |
|---|---|---|---|
| B01 | Coconut Milk never below 2 weeks of cover in Munich | proposal | Awkward: days 14 vs cover_weeks 2 (L2) |
| B02 | 800 Shampoo across both warehouses combined | question → decline | Not covered (M3) |
| B03 | From February, 20 days for Pantry | proposal | Fits |
| B04 | No Mekoralis in March | proposal | Fits |
| B05 | Castorella +8% on all prices from week 6 | proposal | Awkward: touches the 195 € lane (M2) |
| B06 | Brenkhof lead time +1 week | proposal | Awkward: no relative lead time (L1) |
| B07 | Munich receives ≤ 10,000 units/week | decline | Fits (manual §4) |
| B08 | Each Lotavana order ≥ 2,000 units | proposal | Fits |
| B09 | ≤ 4 Siamelle orders this quarter | proposal | Fits |
| B10 | ≤ 40k € per month on drinks | proposal | Fits (`per: month`) |
| B11 | ≤ 3,000 units per product per supplier per week for Hamburg | proposal | Fits |
| B12 | Cleaning products in multiples of 48 | proposal | Fits |
| B13 | Lime Soda: lose ≤ 200 units | proposal | Fits |
| B14 | Hamburg capacity 60,000 from week 10 | proposal | Fits |
| B15 | Iced Green Tea forecast ×2 in Munich weeks 5–8 | proposal | Fits |
| B16 | 30 days for single-sourced products | proposal | Fits |
| B17 | 15 days for Kitchen Roll | proposal | Fits (no shelf-life dependence) |
| B18 | No more stock than sells before shelf life | data_gap | Fits (Kitchen Roll 0) |
| B19 | Prefer Polish suppliers | question | Fits |
| B20 | 20 days for everything from Siamelle | proposal | Awkward: was silently every product (H1, fixed) |
| B21 | Body Lotion only from Mekoralis | question | Not covered (M3) |
| B22 | 25 days drinks both warehouses + no drinks from Castorella in week 2 | proposal (batch) | Fits |
| B23 | Hamburg stock value ≤ 500k € | proposal | Fits (value basis is a guess, L3) |
| B24 | Total plan cost < 1M € | ? | Not covered (M3) |
| B25 | Wiszelka +50 € per order | proposal | Fits (`surcharge`) |
| B26 | Max 6 weeks of stock of Personal Care on arrival | proposal | Fits |
| B27 | 100 days of Olive Oil | proposal or decline | Fits (capacity pre-check) |
| B28 | Wiszelka delivers only to Munich | proposal | Fits |
| B29 | Never the same product from two suppliers in a week | decline | Fits (manual §4) |
| B30 | CSV of new Brenkhof prices from week 3 | proposal | Fits |
| B31 | Drop the drinks minimum in week 13 only | proposal | Fits (remove + add) |
| B32 | Safety stock = 10% of weekly demand | proposal? | Awkward: per-week fraction not expressible |
| B33 | Never run out of Ginger Shot in Munich | proposal | Fits (unavoidable loss is 0) |
| B34 | 5% discount above 5,000 units | decline | Fits (manual §4) |
| B35 | Unknown supplier "Nordvik" closed weeks 2–3 | question | Partly: zero-hit case not written down (M3) |
| B36 | New supplier offers Olive Oil | decline / data_gap | Not covered (M3) |

**26 fit, 5 awkward, 5 not covered.** None of the awkward or uncovered ones needs a new check type, except B24
(`cost_max`), and only if you decide to support it.

## Reproduce

```bash
pip install -r planner/requirements.txt
python shared/tools/validate_fixtures.py
python shared/tools/validate_conversations.py
python shared/tools/check_validate_rule.py
python docs/contract-review/scratch_solve.py docs/contract-review/solver_cases.json   # ~30 s per rule on 4 CPUs
```
