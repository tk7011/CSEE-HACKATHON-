"""A document value that differs from our data (CONTRACT §3 "Document versus data"). Invented documents only."""

import json
from dataclasses import dataclass

from conftest import DB
from parsing.deps import rules
from parsing.parse import parse
from parsing.prompt import _change, _row, _table

DATA = rules.load_data(DB)
FILE = "wiszelka_prices_2027.txt"
DOC = ("Wiszelka Partners - price list 2027\nOat Drink 1 l: 1.52 EUR per unit\nPeanut Butter 350 g: 2.30 EUR per unit\n"
       "Valid from 4 January 2027.")


@dataclass
class Result:
    data: object


def fake(tables, decisions, seen=None):
    tables = [json.loads(json.dumps(t)) for t in tables]
    decisions = list(decisions)

    def call(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        name = (schema or {}).get("name")
        if seen is not None:
            seen.append((name, messages))
        if name == "document_values":
            return Result(decisions.pop(0) if len(decisions) > 1 else decisions[0])
        return Result(tables.pop(0) if len(tables) > 1 else tables[0])
    return call


def adds(out):
    return [op["rule"] for op in out["ops"] if op["op"] == "add"]


OAT = _row("data_change", "Oat Drink 1 l: 1.52 EUR per unit", source=FILE,
           changes=[_change("price", supplier="Wiszelka Partners", product="Oat Drink 1 l", value=1.52)])
PEANUT = _row("data_change", "Peanut Butter 350 g: 2.30 EUR per unit", source=FILE,
              changes=[_change("price", supplier="Wiszelka Partners", product="Peanut Butter 350 g", value=2.30)])
FILES = [{"name": FILE, "content": DOC.encode()}]


def test_planner_asks_to_use_the_document_values_old_and_new_named():
    msg = "Wiszelka sent their 2027 prices. Please plan with them."
    seen = []
    out = parse(msg, FILES, [], DB, _call=fake([_table([OAT, PEANUT])], [{"decision": "use", "because": "plan with them"}],
                                               seen))
    assert out["type"] == "proposal", out["text"]
    changes = adds(out)[0]["params"]["changes"]["price"]
    assert changes == [{"supplier": 5, "product": 10, "price": 1.52}]        # Peanut Butter is already 2.30
    assert "1.44 in our data, 1.52 in the document" in out["text"]
    sent = [m for n, m in seen if n == "document_values"][0][-1]["content"]
    assert "Please plan with them" in sent and "1.44 in our data" in sent


def test_values_only_mentioned_are_asked_about_with_both_values():
    msg = "Here is Wiszelka's letter, just for your information about their new contact person."
    out = parse(msg, FILES, [], DB, _call=fake([_table([OAT])], [{"decision": "not_asked", "because": ""}]))
    assert out["type"] == "question"
    assert "1.44" in out["text"] and "1.52" in out["text"] and FILE in out["text"]
    assert out["cause"]["kind"] == "document_vs_data"
    p = out["pending"]
    assert [o["label"] for o in p["options"]] == ["use the document's values", "keep our data"]
    again = parse("Yes, use the document's prices.", [], [], DB, pending=p,
                  _call=fake([_table([], reply="option", option=1)], [{"decision": "unclear", "because": ""}]))
    assert again["type"] == "proposal" and adds(again)[0]["params"]["changes"]["price"][0]["price"] == 1.52


def test_document_repeating_our_data_changes_nothing():
    msg = "Wiszelka sent their 2027 prices. Please plan with them."
    out = parse(msg, FILES, [], DB, _call=fake([_table([PEANUT])], [{"decision": "use", "because": "x"}]))
    assert out["type"] in ("question", "proposal")
    assert not adds(out)


def test_a_value_the_planner_writes_in_the_message_is_not_a_document_value():
    msg = "Wiszelka's oat drink now costs 1.52 euros."
    row = _row("data_change", "Wiszelka's oat drink now costs 1.52 euros",
               changes=[_change("price", supplier="Wiszelka Partners", product="Oat Drink 1 l", value=1.52)])
    seen = []
    out = parse(msg, [], [], DB, _call=fake([_table([row])], [{"decision": "not_asked", "because": ""}], seen))
    assert out["type"] == "proposal" and not [n for n, _ in seen if n == "document_values"]


def test_agent_failure_asks_instead_of_overwriting_data():
    msg = "Wiszelka sent their 2027 prices. Please plan with them."
    out = parse(msg, FILES, [], DB, _call=fake([_table([OAT])], [{"garbage": 1}]))
    assert out["type"] == "question" and "1.52" in out["text"]
