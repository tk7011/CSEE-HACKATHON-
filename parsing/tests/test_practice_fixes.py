"""Fixes after live practice 14:31 (117/132). Invented sentences, never the kit's wording (DECISIONS 13:35)."""

import json
from dataclasses import dataclass

from conftest import DB
from parsing.deps import rules
from parsing.parse import parse
from parsing.prompt import _change, _row, _table
from parsing.resolve import row_to_rule, weeks_of

DATA = rules.load_data(DB)


@dataclass
class Result:
    data: object


def fake(*tables):
    seq = [json.loads(json.dumps(t)) for t in tables]
    return lambda *a, **k: Result(seq.pop(0) if len(seq) > 1 else seq[0])


def adds(out):
    return [op["rule"] for op in out["ops"] if op["op"] == "add"]


def active(row, rid):
    r, issues, _ = row_to_rule(row, DATA, row["quote"])
    assert not issues, issues
    return dict(r, id=rid)


# ---- odd weeks inside a range: the rhythm INSIDE the span, not the union

def test_even_weeks_2_to_8_only():
    q = "Lotavana may only deliver in the even weeks 2 to 8"
    for when in ({"mode": "only_in", "from_week": 2, "to_week": 8, "every_n_weeks": 2, "start_week": 2},
                 {"mode": "only_in", "weeks": [2, 4, 6, 8]}):
        weeks, _ = weeks_of(when)
        assert weeks == [1, 3, 5, 7, 9, 10, 11, 12, 13]


def test_every_third_week_after_week_3():
    weeks, _ = weeks_of({"mode": "during", "after_week": 3, "every_n_weeks": 3, "start_week": 4})
    assert weeks == [4, 7, 10, 13]


# (removed: rhythm words are no longer read by code; the time agent's second reading checks weeks)


# ---- C: a 13-week list is "all weeks"

def test_weeks_1_to_13_are_all_weeks():
    row = _row("sum_limit", "at most 4,000 units of drinks from Brenkhof in weeks 1 to 13",
               selector={"category": ["Drinks"], "supplier_names": ["Brenkhof Produktion"]},
               when={"mode": "during", "from_week": 1, "to_week": 13},
               params={"measure": "quantity", "op": "<=", "value": 4000})
    rule, issues, _ = row_to_rule(row, DATA, row["quote"])
    assert not issues and rule["scope"]["weeks"] is None


# ---- B: a replace that names no products keeps the old rule's products

SHAMPOO = active(_row("stock_min", "15 days of shampoo and conditioner",
                      selector={"product_names": ["Shampoo 300 ml", "Conditioner 300 ml"]}, params={"days": 15}), "R1")


def test_replace_without_products_keeps_the_old_products():
    msg = "Swap the hair care rule for 25 days, Munich only."
    row = _row("stock_min", "25 days, Munich only", action="replace", target="R1",
               selector={"warehouse_names": ["Munich"]}, params={"days": 25})
    out = parse(msg, [], [SHAMPOO], DB, _call=fake(_table([row])))
    assert out["type"] == "proposal", out["text"]
    new = adds(out)[0]
    assert sorted(new["scope"]["products"]) == sorted(SHAMPOO["scope"]["products"])
    assert new["scope"]["warehouses"] == [2] and out["ops"][0] == {"op": "remove", "rule_id": "R1"}
    assert "stays active" not in out["text"]          # a removed rule isn't "still active"


def test_replace_that_names_products_uses_them():
    msg = "Replace the hair care rule: 25 days for shampoo only."
    row = _row("stock_min", "25 days for shampoo only", action="replace", target="R1",
               selector={"product_names": ["Shampoo 300 ml"]}, params={"days": 25})
    out = parse(msg, [], [SHAMPOO], DB, _call=fake(_table([row])))
    assert adds(out)[0]["scope"]["products"] == [19]


# ---- A: a sentence that is no rule doesn't block the clear rule

def test_no_rule_sentence_is_noted_not_asked():
    msg = "Brenkhof can send at most 2,000 units of oat drink this quarter. Fill the gap with whoever is cheapest."
    clear = _row("sum_limit", "Brenkhof can send at most 2,000 units of oat drink this quarter",
                 selector={"supplier_names": ["Brenkhof Produktion"], "product_names": ["Oat Drink 1 l"]},
                 params={"measure": "quantity", "op": "<=", "value": 2000})
    vague = _row("unsupported", "Fill the gap with whoever is cheapest")
    out = parse(msg, [], [], DB, _call=fake(_table([clear, vague])))
    assert out["type"] == "proposal" and len(adds(out)) == 1
    assert "Fill the gap with whoever is cheapest" in out["text"]


def test_as_written_after_a_question_with_only_kept_rules():
    kept = [{"op": "add", "rule": {"type": "stock_min", "description": "9 days", "params": {"days": 9}}}]
    pending = {"original_text": "x", "question": "q", "questions_asked": 1, "files": [], "literal_ops": [],
               "draft_ops": kept, "options": []}
    out = parse("Apply the rule exactly as I wrote it.", [], [], DB, pending=pending,
                _call=fake(_table([], reply="as_written")))
    assert out["type"] == "proposal" and out["ops"] == kept


# ---- D: a reply doesn't add a kept rule a second time

VIET = _row("stock_min", "Hold three weeks of stock for everything we source from Vietnam",
            selector={"product_supplier_country": ["Vietnam"]}, params={"days": 21})
OTHERS = _row("stock_min", "two weeks for everything else", params={"days": 14},
              selector={"exclude": {"product_supplier_country": ["Vietnam"]}})
FIRST = "Hold three weeks of stock for everything we source from Vietnam, two weeks for everything else."


def test_reply_copy_of_a_kept_rule_is_dropped_even_if_the_copy_lost_its_exclude():
    first = parse(FIRST, [], [], DB, _call=fake(_table([VIET, OTHERS])))
    assert first["type"] == "data_gap"
    copy_without_exclude = _row("stock_min", "two weeks for everything else", params={"days": 14},
                                source="original message")
    t2 = _table([_row("data_change", "Mekoralis is Vietnamese",
                      changes=[_change("attribute", supplier="Mekoralis Trading", field="country", value="Vietnam")]),
                 dict(VIET, source="original message"), copy_without_exclude], reply="value")
    out = parse("Mekoralis is Vietnamese.", [], [], DB, pending=first["pending"], _call=fake(t2))
    stock = [r for r in adds(out) if r["type"] == "stock_min"]
    assert sorted(r["params"]["days"] for r in stock) == [14, 21]
    fourteen = [r for r in stock if r["params"]["days"] == 14][0]
    mek = {p for (s, p) in DATA["lanes"] if s == 3}
    assert not (mek & set(fourteen["scope"]["products"]) - {p for (s, p) in DATA["lanes"] if s != 3})


def test_reply_that_changes_a_kept_rule_replaces_it():
    first = parse(FIRST, [], [], DB, _call=fake(_table([VIET, OTHERS])))
    t2 = _table([_row("data_change", "Mekoralis is Vietnamese",
                      changes=[_change("attribute", supplier="Mekoralis Trading", field="country", value="Vietnam")]),
                 dict(VIET, source="original message"),
                 _row("stock_min", "make everything else 10 days", params={"days": 10},
                      selector={"exclude": {"product_supplier_country": ["Vietnam"]}})], reply="value")
    out = parse("Mekoralis is Vietnamese, and make everything else 10 days.", [], [], DB,
                pending=first["pending"], _call=fake(t2))
    stock = sorted(r["params"]["days"] for r in adds(out) if r["type"] == "stock_min")
    assert stock == [10, 21]


# ---- live 14:46: a value change given as dates; the rule we asked about kept when the reply restates another

def test_value_change_with_dates_gets_the_weeks_of_those_dates():
    msg = "Between 1 March and 14 March demand for Lime Soda 330 ml in Munich is up 25% because of a festival."
    row = _row("data_change", "Between 1 March and 14 March demand for Lime Soda 330 ml in Munich is up 25%",
               when={"mode": "during", "from_date": "2027-03-01", "to_date": "2027-03-14"},
               changes=[_change("demand_pct", product="Lime Soda 330 ml", warehouse="Munich", value=25, change="up")])
    out = parse(msg, [], [], DB, _call=fake(_table([row])))
    assert out["type"] == "proposal", out["text"]
    item = adds(out)[0]["params"]["changes"]["demand_pct"][0]
    assert item["weeks"] == rules.weeks_overlapping(rules.date(2027, 3, 1), rules.date(2027, 3, 14), "any_day")


def test_reply_restating_the_kept_rule_keeps_the_rule_we_asked_about():
    first = parse(FIRST, [], [], DB, _call=fake(_table([VIET, OTHERS])))
    assert first["type"] == "data_gap"
    asked = [op["rule"]["params"]["days"] for op in first["pending"]["literal_ops"]]
    kept = [op["rule"]["params"]["days"] for op in first["pending"]["draft_ops"]]
    restate = VIET if 21 in kept else OTHERS
    t2 = _table([_row("data_change", "Mekoralis is Vietnamese",
                      changes=[_change("attribute", supplier="Mekoralis Trading", field="country", value="Vietnam")]),
                 dict(restate, source="original message")], reply="value")
    out = parse("Mekoralis is Vietnamese.", [], [], DB, pending=first["pending"], _call=fake(t2))
    days = sorted(r["params"]["days"] for r in adds(out) if r["type"] == "stock_min")
    assert days == [14, 21], (asked, kept, days)


# ---- live 15:01: a kept rule that re-resolves to no product must not crash the turn

def test_kept_rule_that_selects_nothing_is_left_out_not_a_crash():
    nothing = {"op": "add", "rule": {"type": "stock_min", "description": "x", "label": "x",
               "source": {"kind": "planner", "text": "", "file": None, "quote": "20 days for Zebra things"},
               "scope": {"suppliers": None, "products": [], "warehouses": None, "weeks": None,
                         "selector": {"product_name_contains": ["zebra"]}}, "params": {"days": 20}}}
    pending = {"original_text": FIRST, "question": "q", "questions_asked": 1, "files": [], "options": [],
               "literal_ops": [nothing], "draft_ops": [], "missing": []}
    t2 = _table([_row("data_change", "Mekoralis is Vietnamese",
                      changes=[_change("attribute", supplier="Mekoralis Trading", field="country", value="Vietnam")]),
                 VIET], reply="value")
    out = parse("Mekoralis is Vietnamese. Hold three weeks of stock for everything we source from Vietnam.", [], [],
                DB, pending=pending, _call=fake(t2))
    assert out["type"] == "proposal", out["text"]
    assert "20 days for Zebra things" in out["text"]
    assert all(r["scope"]["products"] != [] for r in adds(out))


# ---- exam fixes 2, 3, 4, 7 (invented sentences)

def test_value_reply_takes_supplier_and_product_from_the_gap_we_asked_about():
    pending = {"original_text": "x", "question": "Lotavana's price for Mango Chips looks wrong. What is it?",
               "questions_asked": 1, "files": [], "options": [], "literal_ops": [], "draft_ops": [],
               "missing": [{"entity": "lane", "id": [1, 2], "field": "price"}]}
    t2 = _table([_row("data_change", "It is 0.85 per bag", changes=[_change("price", value=0.85)])], reply="value")
    out = parse("It is 0.85 per bag.", [], [], DB, pending=pending, _call=fake(t2))
    assert out["type"] == "proposal", out["text"]
    assert adds(out)[0]["params"]["changes"]["price"] == [{"supplier": 1, "product": 2, "price": 0.85}]


def test_changed_rule_in_a_reply_does_not_bring_back_the_old_reading():
    from parsing.resolve import row_to_rule
    hh, _, _ = row_to_rule(_row("lost_sales_max", "no lost sales of Deodorant in Hamburg",
                                selector={"product_names": ["Deodorant 50 ml"], "warehouse_names": ["Hamburg"]},
                                params={"max_units": 0}), DATA, "")
    pending = {"original_text": "No lost sales of Deodorant in Hamburg.", "question": "q", "questions_asked": 1,
               "files": [], "options": [], "literal_ops": [{"op": "add", "rule": hh}], "draft_ops": [], "missing": []}
    t2 = _table([_row("lost_sales_max", "then no lost sales of Deodorant in Munich",
                      selector={"product_names": ["Deodorant 50 ml"], "warehouse_names": ["Munich"]},
                      params={"max_units": 0})], reply="changed")
    out = parse("OK, then no lost sales of Deodorant in Munich.", [], [], DB, pending=pending, _call=fake(t2))
    assert [r["scope"]["warehouses"] for r in adds(out)] == [[2]]


def test_both_warehouses_named_are_stored_as_all():
    row = _row("sum_limit", "at most 30,000 euros per week for Hamburg and Munich",
               selector={"warehouse_names": ["Hamburg", "Munich"]},
               params={"measure": "spend", "op": "<=", "value": 30000, "per": ["week"]})
    rule, issues, _ = row_to_rule(row, DATA, row["quote"])
    assert not issues and rule["scope"]["warehouses"] is None


def test_a_retailers_demand_change_goes_to_its_warehouse():
    from test_data_changes import rule_of
    r = rule_of(_change("demand_pct", product="Lime Soda 330 ml", retailer="Nordkorba", weeks=[3], value=20,
                        change="up"))
    item = r["params"]["changes"]["demand_pct"][0]
    assert item["retailer"] == 1 and item.get("warehouse") is None
    after = rules.apply_rule_changes(DATA, [r])
    assert after["demand"][(11, 2, 3)] == DATA["demand"][(11, 2, 3)]            # Munich untouched
    assert after["demand"][(11, 1, 3)] > DATA["demand"][(11, 1, 3)]             # Nordkorba is supplied from Hamburg


def test_replace_may_name_the_products_of_the_rule_it_replaces():
    # live ex-16 reword 2 (invented wording here): "the hair care rule" -> the model writes the full product names
    msg = "Replace the hair care rule with 25 days in Munich only."
    row = _row("stock_min", "Replace the hair care rule with 25 days in Munich only", action="replace", target="R1",
               selector={"product_names": ["Shampoo 300 ml", "Conditioner 300 ml"], "warehouse_names": ["Munich"]},
               params={"days": 25})
    out = parse(msg, [], [SHAMPOO], DB, _call=fake(_table([row])))
    assert out["type"] == "proposal", out["text"]
    assert sorted(adds(out)[0]["scope"]["products"]) == sorted(SHAMPOO["scope"]["products"])


def test_an_add_still_needs_its_names_in_the_message():
    msg = "Keep 25 days in Munich."
    row = _row("stock_min", "Keep 25 days in Munich", selector={"product_names": ["Shampoo 300 ml"],
               "warehouse_names": ["Munich"]}, params={"days": 25})
    out = parse(msg, [], [SHAMPOO], DB, _call=fake(_table([row]), _table([row])))
    assert out["type"] == "question"


def test_a_kept_rule_that_still_selects_nothing_is_read_again_from_the_original_message():
    # live ex-11 reword 3 (invented here): the rule asked about selects nothing even after the value is given
    original = "Hold three weeks of stock for everything we source from Vietnam, two weeks for everything else."
    broken = {"op": "add", "rule": {"type": "stock_min", "description": "broken", "label": "broken",
              "source": {"kind": "planner", "text": original, "file": None, "quote": "two weeks for everything else"},
              "scope": {"suppliers": None, "products": [], "warehouses": None, "weeks": None,
                        "selector": {"product_supplier_country": ["Vietnam"],
                                     "exclude": {"product_supplier_country": ["Vietnam"]}}},
              "params": {"days": 14}}}
    pending = {"original_text": original, "question": "Mekoralis Trading has no country. Which country?",
               "questions_asked": 1, "files": [], "options": [], "literal_ops": [broken], "draft_ops": [],
               "missing": [{"entity": "supplier", "id": 3, "field": "country"}]}
    reply = _table([_row("data_change", "Mekoralis is Vietnamese", changes=[
        _change("attribute", supplier="Mekoralis Trading", field="country", value="Vietnam")])], reply="value")
    fresh = _table([VIET, OTHERS])               # the original message read again, on the corrected data
    out = parse("Mekoralis is Vietnamese.", [], [], DB, pending=pending, _call=fake(reply, fresh))
    assert out["type"] == "proposal", out["text"]
    days = sorted(r["params"].get("days") or 0 for r in adds(out))
    assert days == [0, 14, 21]                   # the data change, and both rules


def test_csv_forecast_quoted_without_row_prefix_is_a_proposal():
    # live x-310 (invented file here): two CSV lines with "4,750" and "5,750", quoted without "row N:"
    csv_text = "Product,Warehouse,Week,Units\nMango Chips 80 g,Hamburg,4,750\nMango Chips 80 g,Hamburg,5,750\n"
    q1, q2 = "Mango Chips 80 g,Hamburg,4,750", "Mango Chips 80 g,Hamburg,5,750"
    rows = [_row("data_change", q, source="forecast.csv", when={"mode": "during", "weeks": [w]},
                 changes=[_change("demand", product="Mango Chips 80 g", warehouse="Hamburg", weeks=[w], value=750)])
            for q, w in ((q1, 4), (q2, 5))]

    def call(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        if (schema or {}).get("name") == "row_status":
            return Result({"rows": [{"row": n, "in_force": "yes", "because": "Mango Chips 80 g",
                                     "because_from": "row"} for n in (1, 2)]})
        if (schema or {}).get("name") == "document_values":
            return Result({"decision": "use", "because": "Plan with these numbers"})
        return Result(json.loads(json.dumps(_table(rows))))
    out = parse("Sales sent new numbers. Plan with these numbers.", [{"name": "forecast.csv",
                "content": csv_text.encode()}], [], DB, _call=call)
    assert out["type"] == "proposal", out["text"]
