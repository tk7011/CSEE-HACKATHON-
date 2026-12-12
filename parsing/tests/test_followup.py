"""T2: replies to our own questions (CONTRACT §3 follow-up order), and T7: batches keep their clear rules.
Invented scenarios only (DECISIONS 13:35)."""

import json
from dataclasses import dataclass

from conftest import DB
from parsing.deps import rules
from parsing.parse import parse
from parsing.prompt import _change, _row, _table

DATA = rules.load_data(DB)


@dataclass
class Result:
    data: object


def fake(*tables, seen=None):
    seq = [json.loads(json.dumps(t)) for t in tables]

    def call(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        if seen is not None:
            seen.append(messages)
        return Result(seq.pop(0) if len(seq) > 1 else seq[0])
    return call


ORIGINAL = "Hold three weeks of stock for everything we source from Vietnam."
VIETNAM_RULE = _row("stock_min", "Hold three weeks of stock for everything we source from Vietnam",
                    selector={"product_supplier_country": ["Vietnam"]}, params={"days": 21}, source="original message")
# The rule as asked about: on the original data "from Vietnam" selects nothing yet (Mekoralis has no country).
LITERAL = {"op": "add", "rule": {"type": "stock_min", "description": "literal", "label": "literal",
                                 "scope": {"suppliers": None, "products": [], "warehouses": None, "weeks": None,
                                           "selector": {"product_supplier_country": ["Vietnam"]}},
                                 "params": {"days": 21}}}
PENDING_GAP = {"original_text": ORIGINAL, "question": "Mekoralis Trading has no country in the data. Which country?",
               "options": [], "literal_ops": [LITERAL], "missing": [{"entity": "supplier", "id": 3, "field": "country"}],
               "draft_ops": [], "questions_asked": 1, "files": []}


def adds(out):
    return [op["rule"] for op in out["ops"] if op["op"] == "add"]


def test_as_written_returns_the_literal_ops():
    # the model's reply.kind decides "as written" (no word pattern in code)
    out = parse("Apply the rule exactly as I wrote it.", [], [], DB, pending=PENDING_GAP,
                _call=fake(_table([], reply="as_written")))
    assert out["type"] == "proposal" and out["ops"] == [LITERAL]


def test_value_given_becomes_data_change_plus_original_rule():
    reply = "They're a Vietnamese company."
    t = _table([_row("data_change", "They're a Vietnamese company",
                     changes=[_change("attribute", supplier="Mekoralis Trading", field="country", value="Vietnam")]),
                VIETNAM_RULE], reply="value")
    seen = []
    out = parse(reply, [], [], DB, pending=PENDING_GAP, _call=fake(t, seen=seen))
    assert out["type"] == "proposal", out
    kinds = [r["type"] for r in adds(out)]
    assert kinds[0] == "data_change"
    assert adds(out)[0]["params"]["changes"] == {"attribute": [{"entity": "supplier", "id": 3, "field": "country",
                                                                "value": "Vietnam"}]}
    stock = adds(out)[1]
    mekoralis_products = {p for (s, p) in DATA["lanes"] if s == 3}
    assert mekoralis_products <= set(stock["scope"]["products"])      # re-resolved on the CHANGED data
    assert ORIGINAL in seen[0][-1]["content"] and "Which country?" in seen[0][-1]["content"]


def test_value_not_in_the_reply_is_rejected():
    reply = "They're a Vietnamese company."
    t = _table([_row("data_change", "They're a Vietnamese company",
                     changes=[_change("attribute", supplier="Mekoralis Trading", field="country", value="Laos")]),
                VIETNAM_RULE], reply="value")
    out = parse(reply, [], [], DB, pending=PENDING_GAP, _call=fake(t, t))
    assert out["type"] != "proposal" or "Laos" not in json.dumps(out["ops"])


def test_option_picked():
    opt_a = [{"op": "add", "rule": dict(LITERAL["rule"], description="A")}]
    opt_b = [{"op": "add", "rule": dict(LITERAL["rule"], description="B", params={"days": 14})}]
    pending = dict(PENDING_GAP, options=[{"label": "any supplier there", "ops": opt_a},
                                         {"label": "only supplied from there", "ops": opt_b}])
    out = parse("The second one, please.", [], [], DB, pending=pending, _call=fake(_table([], reply="option", option=2)))
    assert out["type"] == "proposal" and out["ops"] == opt_b


def test_changed_rule():
    reply = "Make it two weeks instead."
    t = _table([_row("stock_min", "Make it two weeks instead", selector={"category": ["Drinks"]}, params={"days": 14})],
               reply="changed")
    from parsing.resolve import row_to_rule
    drinks21, _, _ = row_to_rule(_row("stock_min", "Hold three weeks of stock for all drinks",
                                      selector={"category": ["Drinks"]}, params={"days": 21}), DATA, "")
    pending = dict(PENDING_GAP, original_text="Hold three weeks of stock for all drinks.",
                   literal_ops=[{"op": "add", "rule": drinks21}])
    out = parse(reply, [], [], DB, pending=pending, _call=fake(t))
    assert out["type"] == "proposal" and [r["params"]["days"] for r in adds(out)] == [14]   # replaces, not adds


def test_unrelated_reply_is_parsed_as_new():
    reply = "Also, no orders from Lotavana in week 9."
    first = _table([], reply="unrelated")
    new = _table([_row("line_max", "no orders from Lotavana in week 9", selector={"supplier_names": ["Lotavana Foods"]},
                       when={"mode": "during", "weeks": [9]}, params={"max_units": 0})])
    out = parse(reply, [], [], DB, pending=PENDING_GAP, _call=fake(first, new))
    assert out["type"] == "proposal" and adds(out)[0]["scope"]["suppliers"] == [1]
    assert "pending" not in out or not out.get("pending")


def test_value_and_change_together():
    reply = "Vietnam. And make it 30 days for those."
    t = _table([_row("data_change", "Vietnam",
                     changes=[_change("attribute", supplier="Mekoralis Trading", field="country", value="Vietnam")]),
                _row("stock_min", "make it 30 days for those", selector={"product_supplier_country": ["Vietnam"]},
                     params={"days": 30})], reply="value")
    out = parse(reply, [], [], DB, pending=PENDING_GAP, _call=fake(t))
    assert out["type"] == "proposal" and [r["type"] for r in adds(out)] == ["data_change", "stock_min"]
    assert adds(out)[1]["params"]["days"] == 30


def test_third_question_proposes_the_literal_reading():
    pending = dict(PENDING_GAP, questions_asked=2)
    t = _table([_row("stock_min", "Zebra Juice please", selector={"product_names": ["Zebra Juice"]}, params={"days": 9})],
               reply="changed")
    out = parse("Zebra Juice please", [], [], DB, pending=pending, _call=fake(t, t))
    assert out["type"] == "proposal" and out["ops"] == [LITERAL]


# ---- T7 batches keep their clear rules

BATCH = "25 days for drinks, 10 days for Zebra Snacks, and no orders from Siamelle in week 4."
DRINKS = _row("stock_min", "25 days for drinks", selector={"category": ["Drinks"]}, params={"days": 25})
ZEBRA = _row("stock_min", "10 days for Zebra Snacks", selector={"product_names": ["Zebra Snacks"]}, params={"days": 10})
SIAM = _row("line_max", "no orders from Siamelle in week 4", selector={"supplier_names": ["Siamelle Naturals"]},
            when={"mode": "during", "weeks": [4]}, params={"max_units": 0})


def test_batch_asks_only_about_the_unclear_part_and_keeps_the_rest():
    out = parse(BATCH, [], [], DB, _call=fake(_table([DRINKS, ZEBRA, SIAM]), _table([DRINKS, ZEBRA, SIAM])))
    assert out["type"] == "question" and "Zebra Snacks" in out["text"]
    kept = out["pending"]["draft_ops"]
    assert [op["rule"]["type"] for op in kept] == ["stock_min", "line_max"]

    reply = "I meant Cashew Mix."
    fixed = _row("stock_min", "I meant Cashew Mix", selector={"product_names": ["Cashew Mix 200 g"]}, params={"days": 10})
    fixed["quote"] = "I meant Cashew Mix"
    t2 = _table([dict(fixed, params=dict(fixed["params"]))], reply="changed")
    # the 10 days comes from the original message: quote it from there
    t2["rows"][0]["quote"] = "10 days for Zebra Snacks"
    t2["rows"][0]["source"] = "original message"
    out2 = parse(reply, [], [], DB, pending=out["pending"], _call=fake(t2))
    assert out2["type"] == "proposal"
    assert [r["type"] for r in adds(out2)] == ["stock_min", "line_max", "stock_min"]


# ---- T1 wired: a data gap, then the planner gives the value (whole turn, invented)

def test_gap_then_value_gives_change_plus_rule_once():
    t1 = _table([VIETNAM_RULE, DRINKS])
    VIETNAM_RULE_MSG = dict(VIETNAM_RULE, source="message")
    first = parse(ORIGINAL + " And 25 days for drinks.", [], [], DB, _call=fake(_table([VIETNAM_RULE_MSG, DRINKS])))
    assert first["type"] == "data_gap" and "Mekoralis Trading" in first["text"]
    p = first["pending"]
    assert [op["rule"]["params"]["days"] for op in p["draft_ops"]] == [25]
    assert [op["rule"]["params"]["days"] for op in p["literal_ops"]] == [21]
    assert p["missing"]
    t2 = _table([_row("data_change", "They're a Vietnamese company",
                      changes=[_change("attribute", supplier="Mekoralis Trading", field="country", value="Vietnam")])],
                reply="value")
    out = parse("They're a Vietnamese company.", [], [], DB, pending=p, _call=fake(t2))
    assert out["type"] == "proposal", out
    kinds = [(r["type"], r["params"].get("days")) for r in adds(out)]
    assert sorted(kinds, key=str) == sorted([("data_change", None), ("stock_min", 21), ("stock_min", 25)], key=str)
    stock21 = [r for r in adds(out) if r["params"].get("days") == 21][0]
    assert {p_ for (s, p_) in DATA["lanes"] if s == 3} <= set(stock21["scope"]["products"])
