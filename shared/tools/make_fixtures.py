"""Writes rules_fixtures.json. Run: python shared/tools/make_fixtures.py (from the repo root)."""
import json, os
from jsonfmt import dump

DRINKS = [7, 8, 9, 10, 11, 12]
SNACKS = [1, 2, 3, 4, 5, 6]
PANTRY = [13, 14, 15, 16, 17, 18]
CARE = [19, 20, 21, 22, 23, 24]
HOME = [25, 26, 27, 28, 29, 30]
ALL = list(range(1, 31))
THAI_SUPPLIED = sorted({1, 2, 5, 7, 13, 14, 15} | {3, 6, 19, 20})  # Lotavana (Thailand) + Siamelle ("TH")
W = list(range(1, 14))


def rule(id, type, description, params, suppliers=None, products=None, warehouses=None, weeks=None, sel=None):
    """sel = scope.selector (v0.6): the planner's grouping in names, e.g. {"category": ["Drinks"]}. The id lists
    stay what the solver and the checker use; validate_fixtures checks that the selector gives the same ids."""
    scope = {"suppliers": suppliers, "products": products, "warehouses": warehouses, "weeks": weeks}
    if sel:
        scope["selector"] = sel
    return {"id": id, "type": type, "description": description, "scope": scope, "params": params}


def cat(*names):
    return {"category": list(names)}


def prod(*names):
    return {"product_names": list(names)}


def sup(name, **more):
    return {"supplier_names": [name], **more}


def wh(name, **more):
    return {"warehouse_names": [name], **more}


def add(*rules):
    return [{"op": "add", "rule": r} for r in rules]


def remove(*ids):
    return [{"op": "remove", "rule_id": i} for i in ids]


def proposal(say, ops, active, **kw):
    return {"say": say, "expect": "proposal", "ops": ops, "active_after": active, **kw}


def ask(say, expect, cause, note, **kw):
    return {"say": say, "expect": expect, "cause": cause, "note": note, **kw}


F = {}

F["ex-01"] = [proposal("Keep 30 days of safety stock for all drinks.",
    add(rule("R1", "stock_min", "Each drink has at least 30 days of stock at the end of each week.", {"days": 30}, products=DRINKS, sel=cat("Drinks"))), ["R1"])]

F["ex-02"] = [proposal("Wiszelka Partners moves to a new factory. Do not order anything from them in weeks 4, 5 and 6.",
    add(rule("R1", "line_max", "No order goes to Wiszelka Partners in weeks 4 to 6.", {"max_units": 0, "unless_days_below": None}, suppliers=[5], weeks=[4, 5, 6], sel=sup("Wiszelka Partners"))), ["R1"])]

F["ex-03"] = [proposal("We always want at least 500 units of Olive Oil 500 ml in each warehouse at the end of the week.",
    add(rule("R1", "stock_min", "Each warehouse has at least 500 units of Olive Oil 500 ml at the end of each week.", {"units": 500}, products=[17], sel=prod("Olive Oil 500 ml"))), ["R1"])]

F["ex-04"] = [proposal("Order from Brenkhof Produktion only every second week, starting in week 1, except for products with less than 10 days of stock.",
    add(rule("R1", "line_max", "No order line to Brenkhof Produktion in even weeks, unless the product has less than 10 days of stock at the start of that week.",
             {"max_units": 0, "unless_days_below": 10}, suppliers=[2], weeks=[w for w in W if w % 2 == 0], sel=sup("Brenkhof Produktion"))), ["R1"],
    note="Weeks hold the BLOCKED weeks: 'only every second week starting in week 1' allows 1, 3, 5, ..., 13, so 2, 4, ..., 12 are "
         "blocked. max_units 0 = no order; unless_days_below 10 lifts the block for a product under 10 days of stock.")]

F["ex-05"] = [
    proposal("Snacks need 25 days of safety stock in Hamburg. In Munich, 15 days are enough.",
        add(rule("R1", "stock_min", "Each snack has at least 25 days of stock in Hamburg at the end of each week.", {"days": 25}, products=SNACKS, warehouses=[1], sel=wh("Hamburg", **cat("Snacks"))),
            rule("R2", "stock_min", "Each snack has at least 15 days of stock in Munich at the end of each week.", {"days": 15}, products=SNACKS, warehouses=[2], sel=wh("Munich", **cat("Snacks")))), ["R1", "R2"]),
    proposal("One more thing: from week 8 on, snacks need 35 days in both warehouses. The values for the weeks before stay as they are.",
        add(rule("R3", "stock_min", "From week 8 on, each snack has at least 35 days of stock in each warehouse.", {"days": 35}, products=SNACKS, weeks=list(range(8, 14)), sel=cat("Snacks"))),
        ["R1", "R2", "R3"], note="R1/R2 stay active: overlapping minimums simply stack (the max wins)."),
]

F["ex-06"] = [proposal("In weeks 1 to 4, spend at most 90,000 euros on purchases in total. Drinks do not count for this limit.",
    add(rule("R1", "sum_limit", "The orders of weeks 1 to 4, without drinks, cost at most 90,000 euros in total.",
             {"measure": "spend", "op": "<=", "value": 90000, "penalty_per_unit": None},
             products=[p for p in ALL if p not in DRINKS], weeks=[1, 2, 3, 4], sel={"exclude": cat("Drinks")})), ["R1"])]

F["ex-07"] = [
    proposal("Do not order from Castorella Alimentos in weeks 2 to 4.",
        add(rule("R1", "line_max", "No order goes to Castorella Alimentos in weeks 2 to 4.", {"max_units": 0, "unless_days_below": None}, suppliers=[6], weeks=[2, 3, 4], sel=sup("Castorella Alimentos"))), ["R1"]),
    proposal("Change of plan: the Castorella closure is in weeks 6 to 8, not in weeks 2 to 4. Replace the old rule.",
        remove("R1") + add(rule("R2", "line_max", "No order goes to Castorella Alimentos in weeks 6 to 8.", {"max_units": 0, "unless_days_below": None}, suppliers=[6], weeks=[6, 7, 8], sel=sup("Castorella Alimentos"))), ["R2"]),
    proposal("Castorella found a solution. Remove the closure rule completely.", remove("R2"), []),
]

F["ex-08"] = [proposal("Please read this thread with Brenkhof and make sure the plan follows what they wrote.",
    add(rule("R1", "line_max", "No order goes to Brenkhof Produktion in weeks 4 and 5 (25 January to 7 February 2027).", {"max_units": 0, "unless_days_below": None}, suppliers=[2], weeks=[4, 5], sel=sup("Brenkhof Produktion"))), ["R1"],
    note="Only the plant closure matters; prices unchanged, labels/invoice/trade fair are noise. 25 Jan = Monday of week 4, 7 Feb = Sunday of week 5.")]

F["ex-09"] = [proposal("Attached is our new purchasing policy. Apply the stock rules from it.",
    add(rule("R1", "stock_min", "Each pantry product has at least 28 days (4 weeks) of stock at the end of each week.", {"days": 28}, products=PANTRY, sel=cat("Pantry"))), ["R1"],
    note="Policy 4.2: 'four weeks of demand' = 28 days. Stock counts / write-offs (4.1, 4.3) are not planning rules.")]

F["ex-10"] = [proposal("These are the notes of Monday's operations meeting. Please put the decision about Siamelle into the plan.",
    add(rule("R1", "multiple_of", "Each order line to Siamelle Naturals is a multiple of 600 units.", {"multiple": 600}, suppliers=[4], sel=sup("Siamelle Naturals"))), ["R1"],
    note="Item 5 (snack safety stock) is explicitly NOT decided: ignore it.")]

F["ex-11"] = [
    ask("Keep 45 days of safety stock for products from Thailand, and 20 days for all others.", ["question", "data_gap"],
        {"kind": "missing_value", "suppliers": [3], "field": "Supplier.Country"},
        "Mekoralis Trading has no country, so 'from Thailand' cannot be resolved for its products. Text must name Mekoralis (or one of its affected products). "
        "Also ambiguous: a product with a Thai and a non-Thai supplier.",
        if_guessed=["R1", "R2"]),
    proposal("Mekoralis Trading is in Vietnam. If a product has at least one supplier in Thailand, use 45 days.",
        [{"op": "add", "rule": rule("D1", "data_change", "Mekoralis Trading is in Vietnam.",
                                    {"changes": {"attribute": [{"entity": "supplier", "id": 3, "field": "country", "value": "Vietnam"}]}})}]
        + add(rule("R1", "stock_min", "Each product with at least one supplier in Thailand has at least 45 days of stock at the end of each week.", {"days": 45}, products=THAI_SUPPLIED, sel={"product_supplier_country": ["Thailand"]}),
              rule("R2", "stock_min", "Each other product has at least 20 days of stock at the end of each week.", {"days": 20}, products=[p for p in ALL if p not in THAI_SUPPLIED],
                   sel={"exclude": {"product_supplier_country": ["Thailand"]}})),
        ["D1", "R1", "R2"], answers_previous=True,
        also_ok={"expect": ["question", "data_gap"], "mention_any": ["TH", "Siamelle"],
                 "note": "Siamelle's country is 'TH'. Asking is allowed; treating TH as Thailand directly is also correct."}),
]

F["ex-12"] = [
    proposal("Keep 45 days of safety stock for all snacks.",
        add(rule("R1", "stock_min", "Each snack has at least 45 days of stock at the end of each week.", {"days": 45}, products=SNACKS, sel=cat("Snacks"))), ["R1"]),
    ask("Never hold more than 30 days of stock of any product.", ["question"],
        {"kind": "conflict", "rules": ["R1"], "products": SNACKS},
        "A 30-day maximum for snacks contradicts the active 45-day snack minimum (R1). Text must contain '45' or 'snack'.",
        if_guessed=["R1", "R2"]),
    proposal("Keep the snack rule. Apply the 30-day maximum to all other categories only.",
        add(rule("R2", "stock_max_on_arrival", "In a week in which a new order arrives, no product outside Snacks has more than 30 days of stock.", {"days": 30},
                 products=[p for p in ALL if p not in SNACKS], sel={"exclude": cat("Snacks")})), ["R1", "R2"], answers_previous=True),
]

F["ex-13"] = [
    ask("Keep 90 days of safety stock for every product.", ["decline", "question"],
        {"kind": "impossible", "reason": "capacity"},
        "90 days of every product exceeds warehouse capacity (and the solver finds no plan). Decline and say why."),
    proposal("Then keep 25 days of safety stock for every product.",
        add(rule("R1", "stock_min", "Each product has at least 25 days of stock at the end of each week.", {"days": 25})), ["R1"]),
]

F["ex-14"] = [proposal("A poor coconut harvest limits Lotavana Foods to 3,000 units of coconut products this quarter. Buy the rest elsewhere, even at a higher price.",
    add(rule("R1", "sum_limit", "All orders of coconut products to Lotavana Foods in weeks 1 to 13 together have at most 3,000 units.",
             {"measure": "quantity", "op": "<=", "value": 3000, "penalty_per_unit": None}, suppliers=[1], products=[1, 7, 14],
             sel=sup("Lotavana Foods", product_name_contains=["coconut"]))), ["R1"],
    note="'Coconut products' is not a category: resolve by product name (Coconut Chips, Coconut Water, Coconut Milk).")]

F["ex-15"] = [proposal("We renovate the Hamburg warehouse in weeks 7 to 10. In these weeks, only 40% of its capacity is available.",
    add(rule("R1", "data_change", "In weeks 7 to 10, the Hamburg warehouse holds at most 40% of its capacity (34,400 units).",
             {"changes": {"capacity": [{"warehouse": 1, "week": wk, "capacity": 34400} for wk in [7, 8, 9, 10]]}})), ["R1"],
    note="Parser resolves the percentage to absolute units against the DB (86,000 x 0.4).")]

J = [13, 15]
NON_CARE = [p for p in ALL if p not in CARE]
F["ex-16"] = [
    proposal("Keep 20 days of safety stock for Jasmine Rice 1 kg and Red Curry Paste 200 g.",
        add(rule("R1", "stock_min", "Jasmine Rice 1 kg and Red Curry Paste 200 g have at least 20 days of stock at the end of each week.", {"days": 20}, products=J, sel=prod("Jasmine Rice 1 kg", "Red Curry Paste 200 g"))), ["R1"]),
    proposal("Siamelle Naturals closes for a stock count. Do not order from them in weeks 3, 4 and 5.",
        add(rule("R2", "line_max", "No order goes to Siamelle Naturals in weeks 3 to 5.", {"max_units": 0, "unless_days_below": None}, suppliers=[4], weeks=[3, 4, 5], sel=sup("Siamelle Naturals"))), ["R1", "R2"]),
    proposal("Each order line to Wiszelka Partners must be a multiple of 100 units.",
        add(rule("R3", "multiple_of", "Each order line to Wiszelka Partners is a multiple of 100 units.", {"multiple": 100}, suppliers=[5], sel=sup("Wiszelka Partners"))), ["R1", "R2", "R3"]),
    proposal("In weeks 1 to 6, spend at most 110,000 euros on purchases. Personal Care products do not count for this limit.",
        add(rule("R4", "sum_limit", "The orders of weeks 1 to 6, without Personal Care products, cost at most 110,000 euros in total.",
                 {"measure": "spend", "op": "<=", "value": 110000, "penalty_per_unit": None}, products=NON_CARE, weeks=[1, 2, 3, 4, 5, 6], sel={"exclude": cat("Personal Care")})), ["R1", "R2", "R3", "R4"]),
    proposal("Replace the rule for Jasmine Rice and Red Curry Paste: 30 days in Hamburg. In Munich, these two products no longer have a safety stock rule.",
        remove("R1") + add(rule("R5", "stock_min", "In Hamburg, Jasmine Rice 1 kg and Red Curry Paste 200 g have at least 30 days of stock at the end of each week.", {"days": 30}, products=J, warehouses=[1],
                           sel=wh("Hamburg", **prod("Jasmine Rice 1 kg", "Red Curry Paste 200 g")))),
        ["R2", "R3", "R4", "R5"]),
    proposal("Order from Castorella Alimentos only in weeks 1, 3, 5, 7, 9 and 11, except for products with less than 5 days of stock.",
        add(rule("R6", "line_max", "Order lines go to Castorella Alimentos only in weeks 1, 3, 5, 7, 9 and 11, unless the product has less than 5 days of stock at the start of the order week.",
                 {"max_units": 0, "unless_days_below": 5}, suppliers=[6], weeks=[2, 4, 6, 8, 10, 12, 13], sel=sup("Castorella Alimentos"))), ["R2", "R3", "R4", "R5", "R6"],
        note="Weeks hold the BLOCKED weeks. Allowed are 1, 3, 5, 7, 9, 11 only, so week 13 is blocked too "
             "(unlike ex-04, where every second week from week 1 also allows week 13)."),
    proposal("No Household product may have more than 28 days of stock in a week in which a new order of it arrives.",
        add(rule("R7", "stock_max_on_arrival", "In a week in which a new order arrives, no household product has more than 28 days of stock.", {"days": 28}, products=HOME, sel=cat("Household"))),
        ["R2", "R3", "R4", "R5", "R6", "R7"]),
    proposal("Lotavana Foods can deliver at most 5,000 units of Pantry products this quarter.",
        add(rule("R8", "sum_limit", "All orders of pantry products to Lotavana Foods in weeks 1 to 13 together have at most 5,000 units.",
                 {"measure": "quantity", "op": "<=", "value": 5000, "penalty_per_unit": None}, suppliers=[1], products=PANTRY, sel=sup("Lotavana Foods", **cat("Pantry")))),
        ["R2", "R3", "R4", "R5", "R6", "R7", "R8"]),
    proposal("Siamelle finished the stock count early. Remove the closure rule.", remove("R2"), ["R3", "R4", "R5", "R6", "R7", "R8"]),
    proposal("Keep at least 300 units of Ginger Shot 60 ml in Munich at the end of each week.",
        add(rule("R9", "stock_min", "Munich has at least 300 units of Ginger Shot 60 ml at the end of each week.", {"units": 300}, products=[8], warehouses=[2], sel=wh("Munich", **prod("Ginger Shot 60 ml")))),
        ["R3", "R4", "R5", "R6", "R7", "R8", "R9"]),
]

F["ex-17"] = [proposal("The warehouse team keeps this list of minimum stock levels. Apply the minimums that are approved.",
    add(rule("R1", "stock_min", "Hamburg has at least 600 units of Oat Drink 1 l at the end of each week.", {"units": 600}, products=[10], warehouses=[1], sel=wh("Hamburg", **prod("Oat Drink 1 l"))),
        rule("R2", "stock_min", "Munich has at least 400 units of Oat Drink 1 l at the end of each week.", {"units": 400}, products=[10], warehouses=[2], sel=wh("Munich", **prod("Oat Drink 1 l"))),
        rule("R3", "stock_min", "Munich has at least 250 units of Toothpaste 75 ml at the end of each week.", {"units": 250}, products=[23], warehouses=[2], sel=wh("Munich", **prod("Toothpaste 75 ml")))),
    ["R1", "R2", "R3"], note="Only Status=approved rows; draft and cancelled rows are ignored.")]

out = {
    "_about": [
        "Expected parser output for every turn of the 17 example cases. Written by shared/tools/make_fixtures.py: edit that, "
        "not this file. Checked by shared/tools/validate_fixtures.py. Guide to all files here: shared/README.md.",
        "expect = the answer type. A list (e.g. ['question', 'data_gap']) means the case accepts any of them; those turns "
        "have no ops, but a cause and a note. if_guessed names the case file's rules that a wrong guess would add.",
        "ops = what parse() returns for a proposal: add a rule or remove one by id. active_after = the active rule ids "
        "after approval. Rule ids are the case files' R-numbers (the real rule store numbers rules itself).",
        "scope: null = all. Ids: products 1-6 Snacks, 7-12 Drinks, 13-18 Pantry, 19-24 Personal Care, 25-30 Household; "
        "suppliers 1 Lotavana, 2 Brenkhof, 3 Mekoralis, 4 Siamelle, 5 Wiszelka, 6 Castorella; warehouses 1 Hamburg, "
        "2 Munich; weeks 1-13 of 2027. scope.selector says the same in names; the ids are what gets planned.",
        "line_max with max_units 0 = no order; its weeks are the blocked weeks. Stock rules count days, converted to "
        "units per product and warehouse by rules.days_to_units(). params.op is a comparison (<=, >=), not the ops verb.",
    ],
    "cases": {k: {"turns": v} for k, v in F.items()},
}
path = os.path.join(os.path.dirname(__file__), "..", "rules_fixtures.json")
with open(path, "w") as h:
    dump(out, h)
    h.write("\n")
print("wrote", os.path.abspath(path))
