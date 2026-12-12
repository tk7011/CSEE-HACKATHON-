"""Task 1: the extraction table schema follows the contract, and the prompt carries the real names but none of
the kit's example sentences (we must not fit the wording of the 17 examples)."""

import json

from conftest import FIXTURES
from parsing.deps import rules
from parsing.prompt import build_messages
from parsing.schema import EXTRACTION_SCHEMA, PARAM_NAMES


def _all_required(node):
    """OpenAI strict mode: every object lists all its properties as required and forbids others."""
    if isinstance(node, dict):
        if node.get("type") == "object":
            assert set(node["required"]) == set(node["properties"]), node["properties"].keys()
            assert node["additionalProperties"] is False
        for v in node.values():
            _all_required(v)
    elif isinstance(node, list):
        for v in node:
            _all_required(v)


def test_schema_is_strict_and_complete():
    assert EXTRACTION_SCHEMA["strict"] is True
    _all_required(EXTRACTION_SCHEMA["schema"])
    row = EXTRACTION_SCHEMA["schema"]["properties"]["rows"]["items"]
    assert set(row["properties"]["selector"]["properties"]) == set(rules.SELECTOR_KEYS)
    assert set(row["properties"]["params"]["properties"]) == set(PARAM_NAMES)
    assert set(PARAM_NAMES) == {k for t, ks in rules.PARAM_KEYS.items() if t != "data_change" for k in ks}
    assert "unsupported" in row["properties"]["type"]["enum"]


def test_prompt_has_names_and_no_kit_sentences():
    text = "Keep 3 weeks of stock for pantry items in Munich."
    msgs = build_messages(text, {"message": text}, rules.load_names(), [])
    joined = " ".join(m["content"] for m in msgs)
    for name in ("Brenkhof Produktion", "Olive Oil 500 ml", "Drinks", "Hamburg", "Munich", "Thailand"):
        assert name in joined
    kit = [t["say"] for c in FIXTURES.values() for t in c["turns"]]
    leaked = [k for k in kit if k.strip()[:40].lower() in joined.lower()]
    assert leaked == []
    assert msgs[-1]["role"] == "user" and text in msgs[-1]["content"]


def test_prompt_lists_active_rules_for_references():
    rule = {"id": "R1", "type": "line_max", "label": "No orders to Castorella, weeks 2-4",
            "description": "No order goes to Castorella Alimentos in weeks 2 to 4.",
            "scope": {"suppliers": [6], "products": None, "warehouses": None, "weeks": [2, 3, 4]},
            "params": {"max_units": 0}}
    msgs = build_messages("Remove the closure rule.", {"message": "Remove the closure rule."}, rules.load_names(), [rule])
    assert "R1" in msgs[-1]["content"] and "Castorella" in msgs[-1]["content"]


def test_invented_examples_are_valid_tables():
    """The few-shot answers in the prompt must themselves follow the schema's keys (they teach the format)."""
    from parsing.prompt import EXAMPLES
    keys = set(EXTRACTION_SCHEMA["schema"]["properties"]["rows"]["items"]["properties"])
    for _, table in EXAMPLES:
        for row in table["rows"]:
            assert set(row) == keys
            assert set(row["params"]) == set(PARAM_NAMES)
            json.dumps(table)
