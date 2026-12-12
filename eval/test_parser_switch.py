"""Tests of the PARSER switch (service/parser_loader.py), offline, no key needed.

    python eval/test_parser_switch.py

Always:      PARSER=stub gives the service's stub, the default gives the `parsing` package, a broken `parsing`
             import falls back to the stub without raising, an unknown PARSER value means `real`.
If parsing/ holds the real parser (not the fixture stub): recorded model answers (no network) go through
             server.call_with_timeout like a /message does, and the answers keep the contract's shape;
             a model failure (no key, network) still gives a valid answer type.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
for p in (REPO, REPO / "shared", REPO / "service"):
    sys.path.insert(0, str(p))

import parser_loader  # noqa: E402
import rules  # noqa: E402
import server  # noqa: E402

ANSWER_TYPES = ("proposal", "question", "data_gap", "decline")
FAILED = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"{'ok  ' if ok else 'FAIL'} {name} {'' if ok else detail}")
    if not ok:
        FAILED.append(name)


def valid(answer) -> bool:
    return isinstance(answer, dict) and answer.get("type") in ANSWER_TYPES and isinstance(answer.get("text"), str)


def loader_tests() -> None:
    os.environ["PARSER"] = "stub"
    parse = parser_loader.get_parse()
    check("PARSER=stub -> service/stub_parser.py", parse.__module__ == "stub_parser", parse.__module__)
    answer = parse("hello", [], [], str(REPO / "data" / "db.sqlite"))
    check("stub answers validly", valid(answer), str(answer))

    os.environ.pop("PARSER")
    parse = parser_loader.get_parse()
    check("default -> parsing package", parse.__module__.startswith("parsing"), parse.__module__)
    print("     " + parser_loader.describe())

    os.environ["PARSER"] = "nonsense"
    check("unknown PARSER value -> real", parser_loader.choice() == "real")
    os.environ.pop("PARSER")

    saved = sys.modules.get("parsing")
    sys.modules["parsing"] = None  # makes `import parsing` raise ImportError, like a broken parser would
    try:
        parse = parser_loader.get_parse()
        check("broken parsing import -> stub, no exception", parse.__module__ == "stub_parser", parse.__module__)
        check("describe() says fallback", "fallback" in parser_loader.describe())
    finally:
        sys.modules["parsing"] = saved
        parser_loader._import_failed = False


def real_parser_tests() -> None:
    import parsing  # noqa: F401
    module = sys.modules["parsing.parse"]  # not `import parsing.parse`: that name is the function itself
    if hasattr(module, "_BY_SAY"):
        print("skip: parsing/ is still the fixture stub on this branch (no real-parser checks)")
        return
    import llm  # service/llm.py, the same module the parser's deps.py imports
    db = str(REPO / "data" / "db.sqlite")
    parse = parser_loader.get_parse()

    # A recorded model answer (the extraction table of ex-01's message), built with the parser's own row helper
    # (parsing/prompt.py), so this test follows the parser's table format as it changes.
    try:
        from parsing.prompt import _row
        rows = [_row("stock_min", "Keep 30 days of safety stock for all drinks",
                     selector={"category": ["Drinks"]}, params={"days": 30})]
    except Exception as error:  # the helper moved: the shape check below still runs on the failure path
        print(f"     note: no parsing.prompt._row ({error!r}); recorded-answer check uses an empty table")
        rows = []
    table = {"intent": "new_rules", "targets": [], "rows": rows}
    real_call = llm.chat_json

    def fake_call(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        return llm.LLMResult(data=table, text="", model="recorded", attempts=1, seconds=0.0)

    llm.chat_json = fake_call
    try:
        answer = server.call_with_timeout(parse, server.PARSE_TIMEOUT_S, "Keep 30 days of safety stock for all drinks.",
                                          [], [], db, None, [])
    finally:
        llm.chat_json = real_call
    check("real parser, recorded answer -> valid answer", valid(answer), str(answer)[:300])
    if answer.get("type") == "proposal":
        adds = [op["rule"] for op in answer.get("ops", []) if op.get("op") == "add"]
        errors = [e for r in adds for e in (rules.validate_rule(dict(r, id="R1")) or [])]
        check("proposal rules pass rules.validate_rule", adds and not errors, str(errors or answer)[:300])
    else:
        print(f"     note: answer was {answer.get('type')}: {answer.get('text')!r} (shape still valid)")

    def failing_call(*a, **k):
        raise llm.LLMError("no_key", "OPENAI_API_KEY is not set")

    llm.chat_json = failing_call
    try:
        answer = server.call_with_timeout(parse, server.PARSE_TIMEOUT_S, "Never order from Wiszelka in week 4.",
                                          [], [], db, None, [])
    finally:
        llm.chat_json = real_call
    check("real parser, model failure -> still a valid answer", valid(answer), str(answer)[:300])


def main() -> int:
    loader_tests()
    real_parser_tests()
    print(f"\n{'ALL OK' if not FAILED else f'{len(FAILED)} FAILED: ' + ', '.join(FAILED)}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
