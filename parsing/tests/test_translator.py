"""The translator: a rule that fits no rule type directly, expressed with the existing blocks; code checks derived
numbers against the data and added names against the lanes. Invented sentences only."""

import json
from dataclasses import dataclass

from conftest import DB
from parsing.deps import rules
from parsing.parse import parse
from parsing.prompt import _change, _row, _table
from parsing.translator import apply_derived, facts_text

DATA = rules.load_data(DB)


@dataclass
class Result:
    data: object


def fake(tables, translations, seen=None):
    tables = [json.loads(json.dumps(t)) for t in tables]
    translations = [json.loads(json.dumps(t)) for t in translations]

    def call(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        name = (schema or {}).get("name")
        if seen is not None:
            seen.append((name, messages[-1]["content"]))
        if name == "rule_translation":
            return Result(translations.pop(0) if len(translations) > 1 else translations[0])
        return Result(tables.pop(0) if len(tables) > 1 else tables[0])
    return call


def adds(out):
    return [op["rule"] for op in out["ops"] if op["op"] == "add"]


def unsupported(quote):
    return _table([_row("unsupported", quote)])


ONLY_FROM = "Get all our Shampoo 300 ml from Siamelle Naturals from now on."
ONLY_FROM_Q = "Get all our Shampoo 300 ml from Siamelle Naturals from now on"


def test_only_from_becomes_a_ban_on_the_other_suppliers():
    row = _row("line_max", ONLY_FROM_Q, params={"max_units": 0},
               selector={"product_names": ["Shampoo 300 ml"], "supplier_names": ["Brenkhof Produktion"]})
    seen = []
    tr = {"result": "rules", "how": "no order lines of Shampoo 300 ml to its other supplier, Brenkhof Produktion",
          "rows": [row], "derived": []}
    out = parse(ONLY_FROM, [], [], DB, _call=fake([unsupported(ONLY_FROM_Q)], [tr], seen))
    assert out["type"] == "proposal", out["text"]
    r = adds(out)[0]
    assert r["type"] == "line_max" and r["scope"]["suppliers"] == [2] and r["scope"]["products"] == [19]
    assert "other supplier" in out["text"]
    sent = [c for n, c in seen if n == "rule_translation"][0]
    assert "Shampoo 300 ml: Personal Care, shelf life 900 days" in sent and ONLY_FROM_Q in sent


def test_added_supplier_that_does_not_supply_the_product_is_not_accepted():
    row = _row("line_max", ONLY_FROM_Q, params={"max_units": 0},
               selector={"product_names": ["Shampoo 300 ml"], "supplier_names": ["Lotavana Foods"]})
    tr = {"result": "rules", "how": "x", "rows": [row], "derived": []}
    out = parse(ONLY_FROM, [], [], DB, _call=fake([unsupported(ONLY_FROM_Q)], [tr]))
    assert out["type"] == "decline"


SHARE = "On arrival, no personal care product may hold more than a tenth of its shelf life in stock."
SHARE_Q = "no personal care product may hold more than a tenth of its shelf life in stock"


def test_share_of_shelf_life_is_computed_by_code():
    row = _row("stock_max_on_arrival", SHARE_Q, selector={"category": ["Personal Care"]}, params={"days": 95})
    tr = {"result": "rules", "how": "at most 90 days on arrival (10% of 900 days)", "rows": [row],
          "derived": [{"row": 0, "field": "params.days", "factor": 0.1, "fact": "shelf_life_days",
                       "product": None, "supplier": None}]}
    out = parse(SHARE, [], [], DB, _call=fake([unsupported(SHARE_Q)], [tr]))
    assert out["type"] == "proposal", out["text"]
    assert adds(out)[0]["params"]["days"] == 90          # the model's 95 is replaced by code's 0.1 x 900


HOUSE = "When household goods are delivered, their stock may not exceed 5% of their shelf life."
HOUSE_Q = "When household goods are delivered, their stock may not exceed 5% of their shelf life"
HOUSE_TR = {"result": "rules", "how": "at most 5% of shelf life in days on arrival",
            "rows": [_row("stock_max_on_arrival", HOUSE_Q, selector={"category": ["Household"]}, params={"days": 54})],
            "derived": [{"row": 0, "field": "params.days", "factor": 0.05, "fact": "shelf_life_days",
                         "product": None, "supplier": None}]}


def test_a_zero_shelf_life_is_a_data_gap_then_the_value_finishes_the_rule():
    first = parse(HOUSE, [], [], DB, _call=fake([unsupported(HOUSE_Q)], [HOUSE_TR]))
    assert first["type"] == "data_gap"
    assert "Kitchen Roll 4-pack" in first["text"] and "shelf life" in first["text"]
    assert first["pending"]["translate"] == [HOUSE_Q]
    reply = "Kitchen Roll 4-pack keeps 720 days."
    t2 = _table([_row("data_change", "Kitchen Roll 4-pack keeps 720 days", changes=[
        _change("attribute", product="Kitchen Roll 4-pack", field="shelf life", value=720)])], reply="value")
    out = parse(reply, [], [], DB, pending=first["pending"], _call=fake([t2], [HOUSE_TR]))
    assert out["type"] == "proposal", out["text"]
    stock = sorted((r["params"]["days"], tuple(r["scope"]["products"])) for r in adds(out)
                   if r["type"] == "stock_max_on_arrival")
    kitchen = 29
    assert (36, (kitchen,)) in stock                      # 5% of 720
    assert any(d == 54 and kitchen not in ps for d, ps in stock)   # 5% of 1,080 for the others


def test_cannot_is_a_decline_with_the_reason():
    q = "At least a third of our olive oil must come from Castorella"
    tr = {"result": "cannot", "how": "no rule type limits one supplier's share of a product's purchases",
          "rows": [], "derived": []}
    out = parse(q + ".", [], [], DB, _call=fake([unsupported(q)], [tr]))
    assert out["type"] == "decline" and "share" in out["text"]


def test_translator_failure_keeps_the_old_decline():
    q = "Something odd about pallets"
    out = parse(q + ".", [], [], DB, _call=fake([unsupported(q)], [{"garbage": 1}]))
    assert out["type"] == "decline"


def test_products_with_different_facts_get_one_rule_each():
    row = _row("stock_max_on_arrival", "x", selector={"product_names": ["Shampoo 300 ml", "Dish Soap 500 ml"]},
               params={"days": 1})
    rows, problems, gaps = apply_derived([row], [{"row": 0, "field": "params.days", "factor": 0.05,
                                                   "fact": "shelf_life_days", "product": None, "supplier": None}], DATA)
    assert not problems and not gaps and len(rows) == 2
    assert sorted((r["params"]["days"], tuple(r["selector"]["product_names"])) for r in rows) == [
        (45, ("Shampoo 300 ml",)), (54, ("Dish Soap 500 ml",))]


def test_facts_name_retailers_and_their_warehouse():
    assert "retailer Vendimora: supplied from Munich" in facts_text(DATA)
