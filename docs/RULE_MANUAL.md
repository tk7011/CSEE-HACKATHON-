# Rule manual

How a planner's sentence becomes a rule, in plain language. One section per rule type, each with example sentences,
the JSON they become, the edge cases, and when to ask or decline instead.

- **For people:** read it to see what the system can and can't do, and why.
- **For the parser:** the whole file can go into the LLM prompt as reference. Everything here follows `CONTRACT.md` v0.5,
  which is the source of truth. `shared/rules.py` `validate_rule()` checks the JSON, and `shared/schema/` has it as a
  formal JSON Schema (`shared/schema/parse_result.openai.json` is reference only: OpenAI rejects it as too deeply nested, see CONTRACT.md v0.6.1).
- **Worked examples:** `shared/conversation_fixtures.json` (questions, data gaps, declines, follow-ups, batches, undo)
  and `shared/reword_fixtures.json` (each example rule said three other ways).

---

## 1. The basics

### 1.1 The world

- **Products** (id: name, category):
  - Snacks: 1 Coconut Chips 100 g, 2 Mango Chips 80 g, 3 Rice Crackers 150 g, 4 Cashew Mix 200 g, 5 Banana Chips 120 g, 6 Seaweed Snack 40 g
  - Drinks: 7 Coconut Water 500 ml, 8 Ginger Shot 60 ml, 9 Iced Green Tea 500 ml, 10 Oat Drink 1 l, 11 Lime Soda 330 ml, 12 Cold Brew Coffee 250 ml
  - Pantry: 13 Jasmine Rice 1 kg, 14 Coconut Milk 400 ml, 15 Red Curry Paste 200 g, 16 Peanut Butter 350 g, 17 Olive Oil 500 ml, 18 Tomato Passata 700 g
  - Personal Care: 19 Shampoo 300 ml, 20 Conditioner 300 ml, 21 Body Lotion 250 ml, 22 Hand Soap 300 ml, 23 Toothpaste 75 ml, 24 Deodorant 50 ml
  - Household: 25 Dish Soap 500 ml, 26 Laundry Detergent 1 l, 27 Surface Cleaner 750 ml, 28 Cleaning Sponges 5-pack, 29 Kitchen Roll 4-pack, 30 Waste Bags 30-pack
- **Suppliers:** 1 Lotavana Foods (Thailand), 2 Brenkhof Produktion (Germany), 3 Mekoralis Trading (**country missing**),
  4 Siamelle Naturals (**country "TH"**), 5 Wiszelka Partners (Poland), 6 Castorella Alimentos (Spain).
- **Warehouses:** 1 Hamburg (capacity 86,000), 2 Munich (81,000).
- **Retailers:** 1 Nordkorba, 2 Frischwella, 3 Drogarina (supplied from Hamburg); 4 Vendimora, 5 Koopelio (supplied from Munich).
- **Plan:** weeks 1–13 of 2027. Week 1 starts on Monday 4 January 2027.

Always look values up in `db.sqlite` (read only). Don't trust this list for prices, lead times or which supplier
sells what.

**Names.** `rules.resolve_name(text)` maps any name, alias, SKU or typo to ids, using `shared/names.json`
("München", "HH", "Lotavana", "oat drink", "Olive Oil 500ml", "SNK-004", "toiletries", "beverages"). An exact hit:
use it. Only a close spelling ("Lotavanna"): use it and name the match in the reply. Two hits, or a group the data
doesn't name ("coconut products"): resolve it from the product names, and ask if it's still unclear.

### 1.2 The rule envelope

```json
{
  "type": "stock_min",
  "description": "Each drink has at least 30 days of stock at the end of each week.",
  "scope": { "suppliers": null, "products": [7,8,9,10,11,12], "warehouses": null, "weeks": null },
  "params": { "days": 30 }
}
```

- **scope:** each key is `null` (meaning all) or a list of ids. The filters combine with AND: `suppliers:[2], products:[14]`
  means "Coconut Milk from Brenkhof". Resolve every name, category and country to ids yourself.
- **Exclusions** ("drinks don't count") become explicit lists of what *does* count.
- **"Products from Siamelle"** in a stock, lost-sales or stock-value rule = the products Siamelle offers, listed in
  `products` (look them up in `Supplier_Product`). These types have no supplier filter: `validate_rule` rejects one.
  In an order rule (closure, cap, total, pack size) `suppliers` is right: it limits the order lines of that supplier.
- **selector** (optional, v0.6): say how you chose the ids, in the data's names, e.g.
  `"selector": {"category": ["Drinks"]}`, `{"exclude": {"category": ["Drinks"]}}` for "drinks don't count",
  `{"product_name_contains": ["coconut"], "supplier_names": ["Lotavana Foods"]}`,
  `{"product_supplier_country": ["Thailand"]}` for "products from Thailand". The ids must match it exactly
  (`validate_rule` checks); leave it out when the planner named nothing to group by.
- **description:** one plain sentence for the planner, with names, not ids.
- **One rule per graded statement.** "25 days in Hamburg, 15 in Munich" is two rules.

### 1.3 Words → numbers (README definitions, applied literally)

| Planner says | Means |
|---|---|
| "N days of stock" | `days: N`. Code converts to units per product and warehouse: S × 91 ≥ N × (sum of 13 weekly forecasts). Never convert it yourself. |
| "N weeks of stock", "N weeks of cover", "N weeks of supply" | `days: 7N` (the README's days of stock; the forecast average, not the coming weeks) |
| "X% of (average) weekly demand" as a stock level | `days: 7 × X/100` (10% → `days: 0.7`) |
| "next week's demand", "the coming N weeks' forecast" | `cover_weeks: N`. This is **not** 7 days, because days use the 13-week average. |
| "this quarter", "until end of March", no time given | `weeks: null` (weeks 1–13) |
| "January" / "February" / "March" | weeks 1–4 / 5–8 / 9–13. A week belongs to the month of its Monday. |
| "from week 8 (on)" | `[8..13]` |
| "every second week, starting in week 1" | order weeks 1, 3, 5, …, so ban the even weeks |
| a date or date range | `rules.weeks_overlapping(first, last)`. A closure blocks **every week it touches**. Example: 25 Jan – 7 Feb = weeks 4, 5; Wednesday 13 to Friday 15 January = week 2. |
| a month **name** vs. explicit **dates** | "in April" uses the README month rule, so it has no plan week (week 13 starts 29 March). "Closed 1 to 30 April" uses the dates, so it blocks week 13 (29 March – 4 April). |
| "from 1 February" (orders) | weeks 5–13 (`rules.week_of_date`) |
| "less than N days of stock" (a condition) | start-of-week stock after deliveries < N days (`unless_days_below: N`) |
| a percentage of a data value ("40% of capacity", "+6%") | a relative data change (section 3.8). Never multiply it out yourself. |
| "lead time one week longer", "two weeks faster" | `lead_time_delta` (section 3.8). Never add it up yourself. |
| "every week" for a `>=` rule ("order from Brenkhof every week") | `weeks: null` with `per: ["week"]`; code counts only the weeks an order can still arrive by week 13 |

An order **counts in the week it is placed**, not the week it arrives, for every rule about orders, quantities or spend.
Spend = quantity × price of the order week, with no order cost and no open orders.

---

## 2. Which answer?

Work through these in order:

1. **Data gap**: the rule needs a value that is missing or clearly wrong → `data_gap`, naming the value, its supplier
   or product and the field. Known traps:
   - "from Thailand" or another country: Mekoralis has no country, and Siamelle has "TH".
   - Body Lotion from Wiszelka: no lead time.
   - Surface Cleaner from Castorella: price 195 €, while other lanes cost about 1.7 €.
   - Kitchen Roll: shelf life 0 days.
   A gap that the rule does not touch does not matter: then propose.
2. **Conflict**: the rule **cannot hold together with** an active rule → `question`, naming the active rule and its
   value ("the active 45-day snack minimum"). A rule that is merely stricter or looser than an active one is **not** a
   conflict: propose it, keep both, and say which binds. Conflicts you can't see from the rules (a ban that leaves a
   product with no supplier while a minimum needs it) are caught by the service: when the solver finds no plan, it
   solves again without the active rules, and if that works it answers `question` naming them (CONTRACT.md §5).
3. **Impossible on its own** (`rules.impossible_reason`, or the solver finds no plan): `decline`, saying why. When a
   possible variant exists ("from week 7 on"), you may ask instead.
4. **Unclear**: two readings give different plans → `question` that offers both readings (`pending.options`).
   If the rule has one clear literal reading, **use it**. An unnecessary question scores 0, and a wrong guess scores −0.5.
5. **Not expressible** (section 4) → `decline`, saying what we can't model.
6. Otherwise → `proposal`.

Names and suppliers that don't fit the data (v0.5):
- **A name with no match** (`rules.resolve_name` returns nothing: "Nordvik is closed in weeks 2–3") → `question` naming
  it: "I don't know a supplier called Nordvik. Did you mean …?" (list the suppliers). Never drop the rule silently.
- **"Only from X" when X doesn't sell the product** ("Body Lotion only from Mekoralis") → `question` naming both
  ("Mekoralis Trading doesn't supply Body Lotion 250 ml in our data"). Banning the others would leave no supplier.
- **A new supplier that isn't in the data** ("Fernhagen now offers Olive Oil at 4.10 €") → `data_gap`: a supplier needs
  a row with an order cost, and the checker can't add suppliers. Name the supplier and the missing order cost. A new
  product from a **known** supplier is a `lane` data change (3.8): ask for price, lead time or minimum if one is missing.
- **A rule that touches a suspect value** (`rules.suspect_values`): `data_gap`, as in step 1. A supplier-wide change
  ("all Castorella prices +8%") touches every lane of the supplier: scaling the 195 € Surface Cleaner price changes
  nothing that matters (that lane is never cheapest), so propose it and mention the suspect price in the text. A
  supplier-wide lead time skips the lane with no lead time (code does this); say so in the text.

Special messages:
- **Several rules at once** (a CSV list, "three things: …"): one proposal with one `add` per rule. Leave out rows the
  document marks as draft or cancelled, and say so. If one part needs a question or data gap, ask about that part only
  and keep the clear rules in `pending.draft_ops`.
- **A document contradicts the data** (an email gives 4.20 € where the data says 4.60 €). If the planner says to use
  the document ("plan with the attached prices"), propose the `data_change` and name the old value. If the email only
  mentions it in passing, ask, naming both values (`cause.kind: "document_vs_data"`). Never overwrite the data silently.
- **"Never mind" / "forget that"** while a proposal is open → `decline` with `cause.kind: "withdrawn"` and no ops.
- **"Undo the last change"** → `rules.invert_ops(history[-1])`: remove what the last approval added, and bring back
  what it removed.
- **Pointing at a rule** ("drop the Hamburg spend cap", "the Castorella rule") → match the active rules' `label`,
  description and scope. If exactly one fits, remove it by id. If two fit, ask which.

Replace or remove a rule only when the planner says so ("replace", "instead", "change … to", "no longer", "remove").
Replacing is `remove` + `add`. Changing part of a rule (ex-16: "30 days in Hamburg, none in Munich") is also
remove the old rule + add the new one.

When we ask, the planner's answer comes back with `pending`:
- "Apply the rule exactly as I wrote it" → propose the literal reading and never ask again.
- They pick an option → use that option.
- They give the missing value → a `data_change` for the value plus the original rule, in one proposal.

---

## 3. Rule types

### 3.1 `stock_min`: minimum stock (safety stock)

The stock at the end of every week must be at least N days, N units, or the next N weeks of forecast.
It only applies from the first week a new order of that product can arrive. Before that, nothing the plan does can
change the stock. Code applies that limit; you don't.

| Planner says | JSON |
|---|---|
| Keep 30 days of safety stock for all drinks. | `{"type":"stock_min","scope":{"products":[7,8,9,10,11,12]},"params":{"days":30}}` |
| We always want at least 500 units of Olive Oil 500 ml in each warehouse. | `{"type":"stock_min","scope":{"products":[17]},"params":{"units":500}}` |
| From week 8 on, snacks need 35 days in Munich. | `{"type":"stock_min","scope":{"products":[1,2,3,4,5,6],"warehouses":[2],"weeks":[8,9,10,11,12,13]},"params":{"days":35}}` |
| Always have next week's demand of Ginger Shot on hand. | `{"type":"stock_min","scope":{"products":[8]},"params":{"cover_weeks":1}}` |
| At least 400 units of Shampoo must be there at the start of each week. | `{"type":"stock_min","scope":{"products":[19]},"params":{"units":400,"at":"start"}}` |

Edge cases:
- "45 days for Thai products, 20 for all others" is **two rules**, and "others" means the complement list.
  If a product has a Thai and a non-Thai supplier, ask which applies, unless the planner says ("at least one supplier in Thailand").
- Very high minimums can exceed warehouse capacity (90 days for every product does) → `decline` and give the numbers.
- "Keep at least 10,000 units of snacks in total" (a sum over products) has no check → ask "per product?";
  if they mean in total, decline.
- The same across warehouses: "800 units of Shampoo across both warehouses" → ask "800 in each warehouse?";
  if they mean the two together, decline (no check adds stock across warehouses).

### 3.2 `stock_max_on_arrival`: maximum stock

In a week where a **new** order arrives, the stock at the start of the week (after deliveries) must not be above N days
or units. Existing stock and open orders alone never break it. Every "maximum stock" rule is this type.

| Planner says | JSON |
|---|---|
| Never hold more than 30 days of stock of any product. | `{"type":"stock_max_on_arrival","scope":{},"params":{"days":30}}` |
| No Household product may have more than 28 days when a new order arrives. | `{"type":"stock_max_on_arrival","scope":{"products":[25,26,27,28,29,30]},"params":{"days":28}}` |
| Don't let Laundry Detergent go above 2,000 units in Hamburg. | `{"type":"stock_max_on_arrival","scope":{"products":[26],"warehouses":[1]},"params":{"units":2000}}` |

Edge cases:
- A maximum below an active minimum for the same product is a **conflict** → `question` naming the minimum (ex-12).
- "The warehouse may hold at most 70,000 units" is about the warehouse total, not a product, so it is a
  **capacity change** (3.8).
- A shelf-life maximum ("no more than half the shelf life") uses `ShelfLifeDays`. Kitchen Roll has 0 → `data_gap`.

### 3.3 `line_max`: cap or ban on order lines (closures, rhythms, "only from")

Each order line (one supplier, product, warehouse and week) must be at most `max_units`. `0` means don't order.
Optional: `unless_days_below: N` lifts the cap when the product's start-of-week stock is below N days.
Optional: `week_basis: "arrival"` means the weeks are **delivery** weeks.

| Planner says | JSON |
|---|---|
| Do not order from Wiszelka Partners in weeks 4, 5 and 6. | `{"type":"line_max","scope":{"suppliers":[5],"weeks":[4,5,6]},"params":{"max_units":0,"unless_days_below":null}}` |
| Order from Brenkhof only every second week, starting in week 1, except for products with less than 10 days of stock. | `{"type":"line_max","scope":{"suppliers":[2],"weeks":[2,4,6,8,10,12]},"params":{"max_units":0,"unless_days_below":10}}` |
| Oat Drink only from Brenkhof. | ban the other suppliers of Oat Drink: `{"type":"line_max","scope":{"suppliers":[5],"products":[10]},"params":{"max_units":0}}` |
| Jasmine Rice is discontinued: no orders after week 6. | `{"type":"line_max","scope":{"products":[13],"weeks":[7,8,9,10,11,12,13]},"params":{"max_units":0}}` |
| No order line to Brenkhof above 3,000 units. | `{"type":"line_max","scope":{"suppliers":[2]},"params":{"max_units":3000}}` |
| Munich cannot receive deliveries in week 9. | `{"type":"line_max","scope":{"warehouses":[2],"weeks":[9]},"params":{"max_units":0,"week_basis":"arrival"}}` |

Edge cases:
- Supplier closures in emails: take the dates the supplier gives and convert them with `weeks_overlapping`.
  A closure "around Tet" with no dates → `question`.
- "We accept no orders" or "closed" means order weeks. "Cannot receive", "no deliveries arrive" or "dock closed" means `arrival`.
- "Only from X" for a product with one supplier changes nothing: still propose it.
- A ban that leaves a product with no possible supplier while an active minimum needs it can make the plan
  impossible → conflict (`question`) if an active rule is to blame, else `decline`.

### 3.4 `sum_limit`: totals of quantity, spend or number of orders

A total over all order lines in scope, counted in the order week: `quantity` (units), `spend` (euros) or `orders`
(one supplier × warehouse × week counts once). `op` is `<=` or `>=`. `per` splits it into one total per group.
`penalty_per_unit` makes it soft: going over is allowed, and costs that many euros per unit over.

| Planner says | JSON |
|---|---|
| In weeks 1 to 4, spend at most 90,000 € on purchases. Drinks do not count. | `{"type":"sum_limit","scope":{"products":[1,2,3,4,5,6,13,…,30],"weeks":[1,2,3,4]},"params":{"measure":"spend","op":"<=","value":90000}}` |
| Lotavana can deliver at most 3,000 units of coconut products this quarter. | `{"type":"sum_limit","scope":{"suppliers":[1],"products":[1,7,14]},"params":{"measure":"quantity","op":"<=","value":3000}}` |
| Castorella can reserve at most 1,500 units of Coconut Water per week. | `{"type":"sum_limit","scope":{"suppliers":[6],"products":[7]},"params":{"measure":"quantity","op":"<=","value":1500,"per":["week"]}}` |
| Mekoralis can take up to 2,500 Coconut Chips per month. | `… "params":{"measure":"quantity","op":"<=","value":2500,"per":["month"]}` |
| A truck holds 20,000 units, so no order may be bigger. | `{"type":"sum_limit","scope":{},"params":{"measure":"quantity","op":"<=","value":20000,"per":["supplier","warehouse","week"]}}` |
| At most 3 orders from Lotavana this quarter. | `{"type":"sum_limit","scope":{"suppliers":[1]},"params":{"measure":"orders","op":"<=","value":3}}` |
| Order from Brenkhof every week. | `{"type":"sum_limit","scope":{"suppliers":[2],"weeks":[1..11]},"params":{"measure":"orders","op":">=","value":1,"per":["week"]}}` (only weeks whose orders can still arrive by week 13) |
| We committed to buy at least 8,000 units from Wiszelka this quarter. | `{"type":"sum_limit","scope":{"suppliers":[5]},"params":{"measure":"quantity","op":">=","value":8000}}` |
| Try to stay under 100,000 € in weeks 1–6; each euro over costs us 0.10 €. | `… "params":{"measure":"spend","op":"<=","value":100000,"penalty_per_unit":0.10}` |

Edge cases:
- "Coconut products", "Thai products" and similar groups are not in the data: resolve them by name or attribute
  (Coconut Chips, Coconut Water, Coconut Milk) and list the ids.
- "Per week" without saying "per warehouse" means both warehouses together.
- A `>=` total above an active `<=` total on the same selection is a **conflict**.
- A minimum **order value** in euros ("each order at least 2,000 €") has no check → `decline`, or ask to restate it in units
  (then use `order_size_min`).

### 3.5 `multiple_of`: pack sizes

Each order line in scope is a multiple of N.

| Planner says | JSON |
|---|---|
| From now on we order from Siamelle in full pallets of 600 units only. | `{"type":"multiple_of","scope":{"suppliers":[4]},"params":{"multiple":600}}` |
| Brenkhof now packs Coconut Milk in trays of 400. | `{"type":"multiple_of","scope":{"suppliers":[2],"products":[14]},"params":{"multiple":400}}` |

Edge case: the multiple and the lane's minimum order quantity combine. 600-packs with an MOQ of 800 means at least 1,200.
That is not a conflict.

### 3.6 `order_size_min`: minimum size of a whole order

Each order (one supplier, warehouse and week, all products together) has at least N units.

| Planner says | JSON |
|---|---|
| Every Lotavana order must fill a container: at least 4,000 units. | `{"type":"order_size_min","scope":{"suppliers":[1]},"params":{"min_units":4000}}` |

Edge case: a minimum for **one order line** ("order at least 1,000 Jasmine Rice from Lotavana") is the lane's
minimum order quantity → `data_change` `min_order_quantity` (3.8).

### 3.7 `lost_sales_max`, `stock_value_max`, `surcharge`

**`lost_sales_max`**: the lost sales of the selection together are at most N units, or at most a share of its forecast.

| Planner says | JSON |
|---|---|
| Lose at most 500 units of Personal Care in Munich this quarter. | `{"type":"lost_sales_max","scope":{"products":[19,20,21,22,23,24],"warehouses":[2]},"params":{"max_units":500}}` |
| Lose at most 2% of drinks demand. | `{"type":"lost_sales_max","scope":{"products":[7,8,9,10,11,12]},"params":{"max_share":0.02}}` |
| Never run out of Ginger Shot after week 3. | `{"type":"lost_sales_max","scope":{"products":[8],"weeks":[4,5,6,7,8,9,10,11,12,13]},"params":{"max_units":0}}` |

Before proposing, check `rules.min_lost_sales`. Some sales are lost in **every** plan, before the first new order can
arrive (Mango Chips in Munich: 953 units before week 7). If the limit is below that → `question` naming the product,
warehouse, units and the first possible week ("apply it from week 7?").

**`stock_value_max`**: the end-of-week stock value of a warehouse is at most € X, valued at each product's lowest
purchase price.

| Planner says | JSON |
|---|---|
| Keep the stock value in Hamburg under 120,000 €. | `{"type":"stock_value_max","scope":{"warehouses":[1]},"params":{"max_value":120000,"unit_value":"lowest_price"}}` |

If the planner values stock differently ("at sales price"), ask. If the stock already there breaks the limit before any
order can arrive (`rules.impossible_reason` says so), ask or decline.

**`surcharge`**: a rule that only adds a cost, such as a fee, customs or an order-cost increase. Each order, unit or euro of
spend in scope costs `amount` extra. Nothing is forbidden. The plan shifts to avoid the cost where it can.

| Planner says | JSON |
|---|---|
| Lotavana now charges 150 € handling per order. | `{"type":"surcharge","scope":{"suppliers":[1]},"params":{"measure":"orders","amount":150}}` |
| Customs adds 0.08 € per unit from Wiszelka. | `{"type":"surcharge","scope":{"suppliers":[5]},"params":{"measure":"quantity","amount":0.08}}` |
| Mekoralis adds a 5% surcharge. | `{"type":"surcharge","scope":{"suppliers":[3]},"params":{"measure":"spend","amount":0.05}}` |
| Brenkhof's order cost rises from 60 to 90 €. | `{"type":"surcharge","scope":{"suppliers":[2]},"params":{"measure":"orders","amount":30}}` |

A **price** change per unit is a `data_change`, not a surcharge, because the checker's spend and cost use the new price.

### 3.8 `data_change`: the data is different

The planner corrects or changes a value. All calculations use the new value, including days of stock (new demand)
and first arrival weeks (new lead time). Use the checker's absolute kinds when the planner gives the new value, and the
relative kinds when they give a change. Code does the arithmetic.

| Planner says | `params.changes` |
|---|---|
| Hamburg can only use 40% of its capacity in weeks 7 to 10. | `{"capacity_pct":[{"warehouse":1,"weeks":[7,8,9,10],"pct":-60}]}` |
| Munich gets new racks: +5,000 units of capacity from week 9. | `{"capacity":[{"warehouse":2,"week":9,"capacity":86000}, … one per week 9–13]}` |
| Lotavana's coconut products cost 6% more for orders from 1 February. | `{"price_pct":[{"supplier":1,"product":1,"pct":6,"weeks":[5..13]},{… product 7},{… product 14}]}` |
| Brenkhof: Coconut Milk costs 1.52 € from 1 February. | `{"price":[{"supplier":2,"product":14,"price":1.52,"weeks":[5..13]}]}` |
| Castorella's Surface Cleaner really costs 1.95 €. | `{"price":[{"supplier":6,"product":27,"price":1.95}]}` |
| Wiszelka's lead time for Body Lotion is 3 weeks. | `{"lead_time":[{"supplier":5,"product":21,"lead_time_weeks":3}]}` |
| All Lotavana lead times go up to 8 weeks. | `{"lead_time":[{"supplier":1,"product":null,"lead_time_weeks":8}]}` |
| Brenkhof's lead times grow by one week (strike). | `{"lead_time_delta":[{"supplier":2,"product":null,"weeks_delta":1}]}` |
| The minimum order of Jasmine Rice from Lotavana is now 1,000. | `{"min_order_quantity":[{"supplier":1,"product":13,"min_order_quantity":1000}]}` |
| Mekoralis now offers Coconut Water: 1.58 €, minimum 1,000, 5 weeks. | `{"lane":[{"supplier":3,"product":7,"price":1.58,"lead_time_weeks":5,"min_order_quantity":1000}]}` |
| Koopelio runs a promotion: +30% Toothpaste in weeks 6–7. | `{"demand_pct":[{"product":23,"retailer":5,"weeks":[6,7],"pct":30}]}` |
| Vendimora delists Lime Soda from week 6. | `{"demand_pct":[{"product":11,"retailer":4,"weeks":[6..13],"pct":-100}]}` |
| Mekoralis Trading is in Vietnam. | `{"attribute":[{"entity":"supplier","id":3,"field":"country","value":"Vietnam"}]}` |

Edge cases:
- A supplier reply often holds **several rules**: a new lane, a first possible order week (`line_max` 0 before it),
  a pack size and a closure. Propose each as its own rule.
- A change that only starts after week 13 ("+10% from April") → propose it, and say the plan doesn't change.
- A value set earlier is overwritten: later wins. Name the old value in the text.

### 3.9 `cost_max`: a cap on the total cost of the plan (v0.5)

The total cost of the whole plan, as the checker computes it (purchase + order + storage + shortage − remaining
stock value + surcharges), is at most € X. Scope is always all null.

| Planner says | JSON |
|---|---|
| The quarter's plan must not cost more than 280,000 €. | `{"type":"cost_max","scope":{},"params":{"max_cost":280000}}` |

Edge cases:
- A budget on **purchases** ("spend at most …") is `sum_limit` on `spend`, not this. Use `cost_max` only when the
  planner means the total cost of the plan.
- A cap below the cheapest possible plan has no plan → `decline`, naming the cheapest cost the solver found.

---

## 4. Always decline

The final test grades plans only with the checks above. A rule that none of them can express can't be an expected
proposal, so decline it and say what we can't model:

- ratios between suppliers ("at least 30% of Coconut Milk from Brenkhof"), single sourcing, "never two suppliers for
  one product in a week"
- a minimum order value in euros, or volume discounts ("3% off above 5,000 units")
- a stock total over several products ("10,000 units of snacks in total", once it's clear they mean the total)
- a correction of the starting stock ("we actually have 1,200 Olive Oil"), changes to storage or shortage costs,
  changes to open orders, or a lead time that depends on the week
- transfers between warehouses, or closing a warehouse and serving its retailers from the other
- a quantity limit counted by **arrival** week across suppliers with different lead times ("Munich can receive at most
  15,000 units a week")
- a stock total across both warehouses, once it's clear they mean the total (3.1)

A **preference without a number** ("prefer Brenkhof over Wiszelka") → `question`: "how much more per unit may Brenkhof
cost?" The answer becomes a `surcharge` on Wiszelka.

---

## 5. Writing the reply text

`rules.describe(rule)` gives the fixed sentence for every rule type. Use it, or write a clearer sentence that says the
same thing. The patterns:

| Type | Sentence |
|---|---|
| `stock_min` | "Each drink has at least 30 days of stock at the end of each week." / "Olive Oil 500 ml in Munich has at least 500 units …" |
| `stock_max_on_arrival` | "In a week in which a new order arrives, each household product has at most 28 days of stock." |
| `line_max` | "No order to Castorella Alimentos in weeks 6 to 8." / "… unless the product has less than 5 days of stock at the start of that week." / "No order for Munich arrives in week 9." |
| `sum_limit` | "Orders of all products except Drinks in January cost at most 90,000 euros in total." / "Orders of Coconut Water 500 ml to Castorella Alimentos have at most 1,500 units per week." / "At most 3 orders go to Lotavana Foods in total." |
| `multiple_of` | "Each order line to Siamelle Naturals is a multiple of 600 units." |
| `order_size_min` | "Each order to Lotavana Foods has at least 4,000 units." |
| `lost_sales_max` | "Lost sales of drinks are at most 2% of the forecast in total." |
| `stock_value_max` | "The stock in Hamburg is worth at most 120,000 euros at the end of each week." |
| `surcharge` | "Each order to Lotavana Foods costs 150 euros extra." |
| `cost_max` | "The whole plan costs at most 280,000 euros." |
| `data_change` | "Data change: Hamburg holds at most 34,400 units in weeks 7 to 10." / "… Coconut Milk 400 ml from Lotavana Foods costs 6% more from week 5 on." |

- **Proposal:** restate the rule with names and numbers: who, what, which weeks, the threshold, and anything the code
  assumed ("from week 7, the first week an order can arrive").
- **Question / data_gap / decline:** name the cause using the data's spelling: the supplier ("Mekoralis Trading"), the
  product ("Kitchen Roll 4-pack"), the field ("country", "lead time", "shelf life", "price"), and the active rule's value
  ("the active 45-day snack minimum"). Put the same words in `cause.mention`, and the service makes sure they appear.
  The grader looks for these words.
- **Decline:** say why in numbers ("90 days of every product needs 96,264 units in Hamburg at the end of week 4; its capacity is 86,000").
