"""Contract v0.3 extensions: does tests/checker.py measure each of them the way CONTRACT.md says?

For each proposed rule shape: expand it with rules.rule_to_checks, grade the kit's basic plan with
the real checker, then grade a small hand-made change of that plan that should (or should not) break it.
Every line printed is a claim with its evidence; the script exits 1 if any expectation fails.

Run from the repo root (needs a basic plan; the planner writes one in about 1 minute):
    python planner/planner.py --db data/db.sqlite --out /tmp/base_plan.json
    python shared/tools/verify_extensions.py /tmp/base_plan.json
"""
import copy
import json
import os
import sys

from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import rules as R  # noqa: E402  shared/rules.py
import checker  # noqa: E402

DB = os.path.join(HERE, "..", "..", "data", "db.sqlite")
FAILS = 0


def rule(t, scope=None, **params):
    sc = {"suppliers": None, "products": None, "warehouses": None, "weeks": None}
    sc.update(scope or {})
    r = {"id": "T", "type": t, "description": "", "scope": sc, "params": params}
    probs = R.validate_rule(r)
    assert not probs, probs
    return r


def grade(orders, rules):
    res = R.check_plan(DB, orders, rules)
    r = res["rules"].get("T", {"obeyed": True, "violation_count": 0, "violations": []})
    return res, r


def expect(name, cond, evidence):
    global FAILS
    FAILS += not cond
    print(f"{'ok  ' if cond else 'FAIL'} {name}: {evidence}")


def add(orders, s, p, w, wk, q):
    return orders + [{"SupplierId": s, "ProductId": p, "WarehouseId": w, "OrderWeek": wk, "Quantity": q}]


def main(plan_path):
    base_orders = json.load(open(plan_path))["orders"]
    data = R.load_data(DB)
    base_res, _ = grade(base_orders, [])
    base_cost = base_res["cost"]
    print(f"basic plan: {len(base_orders)} lines, cost {base_cost:,.2f}, valid={base_res['valid']}\n")

    # P1 sum per week: "Castorella can reserve at most 1,500 units of Coconut Water per week for us."
    r = rule("sum_limit", {"suppliers": [6], "products": [7]}, measure="quantity", op="<=", value=1500, per=["week"])
    checks = R.rule_to_checks(r, data)
    expect("P1 per week makes one check per week", len(checks) == 13, f"{len(checks)} sum checks")
    _, g = grade(base_orders, [r])
    expect("P1 basic plan obeys (max line 867)", g["obeyed"], g["violations"])
    bad = add(base_orders, 6, 7, 1, 1, 700)  # week 1: 867 (Munich) + 700 (Hamburg) = 1,567 > 1,500
    _, g = grade(bad, [r])
    expect("P1 sums both warehouses inside one week", g["violation_count"] == 1, g["violations"])
    ok = add(base_orders, 6, 7, 1, 2, 1400)  # other week: 1,400 alone is fine
    _, g = grade(ok, [r])
    expect("P1 does not mix weeks", g["obeyed"], g["violations"])

    # P1 per month on orders: "At most 2 orders from Brenkhof per month."
    r = rule("sum_limit", {"suppliers": [2]}, measure="orders", op="<=", value=2, per=["month"])
    checks = R.rule_to_checks(r, data)
    expect("P1 per month uses README months", [c["weeks"] for c in checks] == list(R.MONTH_WEEKS.values()),
           [c["weeks"] for c in checks])
    _, g = grade(base_orders, [r])
    expect("P1 orders per month binds on the basic plan", not g["obeyed"], g["violations"][:2])

    # P1 per supplier x warehouse x week: "A truck holds 6,000 units" (order size max).
    r = rule("sum_limit", {}, measure="quantity", op="<=", value=6000, per=["supplier", "warehouse", "week"])
    expect("P1 truck limit expands to 6x2x13 groups", len(R.rule_to_checks(r, data)) == 156, len(R.rule_to_checks(r, data)))
    _, g = grade(base_orders, [r])
    print(f"     truck 6,000 on basic plan: {g['violation_count']} orders over the limit")

    # P1 standing order: "Order from Brenkhof every week" -> orders >= 1 per week.
    r = rule("sum_limit", {"suppliers": [2], "weeks": list(range(1, 12))}, measure="orders", op=">=", value=1, per=["week"])
    _, g = grade(base_orders, [r])
    expect("P1 '>= 1 order per week' is measurable", g["violation_count"] >= 1, g["violations"][:2])

    # P2 start-of-week minimum.
    r = rule("stock_min", {"products": [17]}, units=500, at="start")
    c = R.rule_to_checks(r, data)[0]
    expect("P2 maps to start_stock_min, trimmed to first arrival", c["type"] == "start_stock_min" and min(i[2] for i in c["items"]) == 4,
           f"{c['type']}, first week {min(i[2] for i in c['items'])}")
    _, g = grade(base_orders, [r])
    print(f"     500 units Olive Oil at start of week on basic plan: obeyed={g['obeyed']} {g['violations'][:1]}")

    # P3 cover_weeks: "Always keep next week's forecast in stock."
    r = rule("stock_min", {"products": [8]}, cover_weeks=1)
    c = R.rule_to_checks(r, data)[0]
    wk5 = [i for i in c["items"] if i[1] == 1 and i[2] == 5][0]
    expect("P3 threshold = forecast of the next week", wk5[3] == data["demand"][8, 1, 6], f"item {wk5}, forecast wk6 {data['demand'][8, 1, 6]}")

    # P4 arrival basis: "Munich cannot receive deliveries in week 9."
    r = rule("line_max", {"warehouses": [2], "weeks": [9]}, max_units=0, unless_days_below=None, week_basis="arrival")
    items = R.rule_to_checks(r, data)[0]["items"]
    expect("P4 order week = 9 - lead time per lane",
           {(i[0], i[3]) for i in items} == {(1, 3), (2, 7), (3, 4), (4, 3), (5, 6), (6, 6)},
           sorted({(i[0], i[3]) for i in items}))
    clean = [o for o in base_orders if not (o["WarehouseId"] == 2 and (o["SupplierId"], o["OrderWeek"]) in {(1, 3), (2, 7), (3, 4), (4, 3), (5, 6), (6, 6)})]
    _, g = grade(add(clean, 2, 8, 2, 7, 500), [r])
    expect("P4 an order arriving in week 9 breaks it", g["violation_count"] == 1, g["violations"])
    _, g = grade(add(clean, 2, 8, 2, 9, 500), [r])
    expect("P4 an order placed in week 9 does not", g["obeyed"], g["violations"])

    # P5 + P10 lost sales: "Never run out of Mango Chips in Munich."
    lost = R.min_lost_sales(data, [2], [2])
    expect("P10 unavoidable lost sales found (Mango Chips, Munich)", lost == 953, f"{lost} units before week 7")
    r = rule("lost_sales_max", {"products": [2], "warehouses": [2]}, max_units=0)
    _, g = grade(base_orders, [r])
    expect("P10 so 'no lost sales' fails every plan", not g["obeyed"], g["violations"])
    r = rule("lost_sales_max", {"products": [2], "warehouses": [2], "weeks": list(range(7, 14))}, max_units=0)
    _, g = grade(base_orders, [r])
    expect("P10 from the first arrival week on, it is possible", g["obeyed"], g["violations"])
    r = rule("lost_sales_max", {"products": list(range(7, 13))}, max_share=0.02)
    print(f"     2% of drinks demand = {R.rule_to_checks(r, data)[0]['value']} units")

    # P6 stock value.
    r = rule("stock_value_max", {"warehouses": [1]}, max_value=60000)
    _, g = grade(base_orders, [r])
    c = R.rule_to_checks(r, data)[0]
    expect("P6 stock_value_max runs in the checker", "violation_count" in g, f"{g['violation_count']} weeks over 60,000; {g['violations'][:1]}")

    # P7 surcharge: "Lotavana adds a 150 euro handling fee per order."
    r = rule("surcharge", {"suppliers": [1]}, measure="orders", amount=150)
    res, g = grade(base_orders, [r])
    n = len({(o["SupplierId"], o["WarehouseId"], o["OrderWeek"]) for o in base_orders if o["SupplierId"] == 1})
    expect("P7 adds amount x orders to the cost, no violation", g["obeyed"] and abs(res["cost_parts"]["penalties"] - 150 * n) < 1e-6,
           f"{n} Lotavana orders, penalties {res['cost_parts']['penalties']:,.2f}")
    r = rule("surcharge", {"suppliers": [3]}, measure="spend", amount=0.05)
    res, _ = grade(base_orders, [r])
    spend = sum(o["Quantity"] * data["lanes"][3, o["ProductId"]]["price"] for o in base_orders if o["SupplierId"] == 3)
    expect("P7 5% surcharge on spend", abs(res["cost_parts"]["penalties"] - 0.05 * spend) < 1e-6, f"{res['cost_parts']['penalties']:,.2f} = 5% of {spend:,.2f}")

    # P8 relative changes: "Lotavana coconut products +6% for orders from 1 February."
    feb = R.week_of_date(date(2027, 2, 1))
    r = rule("data_change", changes={"price_pct": [{"supplier": 1, "product": p, "pct": 6, "weeks": list(range(feb, 14))} for p in (1, 7, 14)]})
    d2, ch = R.apply_rule_changes(data, [r]), R.absolute_changes(data, [r])
    expect("P8 price_pct -> absolute weekly prices", checker.price_in_week(d2["lanes"][1, 14], 5) == round(1.35 * 1.06, 6)
           and checker.price_in_week(d2["lanes"][1, 14], 4) == 1.35, f"week 4 {checker.price_in_week(d2['lanes'][1, 14], 4)}, week 5 {checker.price_in_week(d2['lanes'][1, 14], 5)}, {len(ch['price'])} entries")
    r = rule("data_change", changes={"demand_pct": [{"product": 23, "retailer": 5, "weeks": [6, 7], "pct": 30}]})
    d2, ch = R.apply_rule_changes(data, [r]), R.absolute_changes(data, [r])
    expect("P8 retailer promotion changes only that retailer's share", ch["demand"][0]["quantity"] > data["demand"][23, 2, 6],
           f"Munich toothpaste week 6: {data['demand'][23, 2, 6]} -> {ch['demand'][0]['quantity']}")
    r = rule("data_change", changes={"capacity_pct": [{"warehouse": 1, "weeks": [7, 8, 9, 10], "pct": -60}]})
    ch = R.absolute_changes(data, [r])
    expect("P8 capacity_pct reproduces ex-15 (40% of Hamburg)", all(c["capacity"] == 34400 for c in ch["capacity"]), ch["capacity"][0])
    r = rule("data_change", changes={"lead_time": [{"supplier": 1, "product": None, "lead_time_weeks": 10}]})
    d2, ch = R.apply_rule_changes(data, [r]), R.absolute_changes(data, [r])
    expect("P8 supplier-wide lead time covers all 7 Lotavana lanes", len(ch["lead_time"]) == 7, f"{len(ch['lead_time'])} lanes")
    res, _ = grade(base_orders, [r])
    expect("P8 the checker then rejects Lotavana orders that now arrive after week 13", not res["valid"], res["basic_violations"][:1])

    # Conflict and impossibility pre-checks.
    lo = rule("sum_limit", {"suppliers": [5]}, measure="quantity", op=">=", value=8000)
    hi = dict(rule("sum_limit", {"suppliers": [5]}, measure="quantity", op="<=", value=5000), id="R1")
    expect("conflict: >= 8,000 vs active <= 5,000 on Wiszelka", R.find_conflicts(lo, [hi], data) == ["R1"], R.find_conflicts(lo, [hi], data))
    ok_hi = dict(hi, params={**hi["params"], "value": 9000})
    expect("no conflict when both can hold", R.find_conflicts(lo, [ok_hi], data) == [], "")
    r = rule("lost_sales_max", {"products": [2], "warehouses": [2]}, max_units=0)
    expect("impossible_reason names unavoidable lost sales", "953" in (R.impossible_reason([r], data) or ""), R.impossible_reason([r], data))
    r = rule("stock_value_max", {"warehouses": [1]}, max_value=90000)
    expect("impossible_reason names stock value before any arrival", "Hamburg" in (R.impossible_reason([r], data) or ""), R.impossible_reason([r], data))

    # P9 calendar.
    expect("P9 25 Jan - 7 Feb = weeks 4, 5 (ex-08)", R.weeks_overlapping(date(2027, 1, 25), date(2027, 2, 7)) == [4, 5], "")
    expect("P9 'first half of February' = weeks 5, 6", R.weeks_overlapping(date(2027, 2, 1), date(2027, 2, 14)) == [5, 6], "")
    expect("P9 Wiszelka winter break 15-28 Feb = weeks 7, 8", R.weeks_overlapping(date(2027, 2, 15), date(2027, 2, 28)) == [7, 8], "")
    expect("P9 months by Monday", [R.month_of_week(w) for w in (4, 5, 8, 9, 13)] == [1, 2, 2, 3, 3], "")

    print("\nALL EXTENSIONS MEASURED AS INTENDED" if not FAILS else f"\n{FAILS} FAILED")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/base_plan.json"))
