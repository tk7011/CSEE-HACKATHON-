"""parsing/tools/live_check.py with a fake parse() (no network, no key): whole conversations are played like the kit
runner plays them, ids/removes/pending/history are kept like the service keeps them, checks are compared."""

import json
import sys

import pytest

from conftest import DB, FIXTURES, ROOT
from parsing.deps import rules

sys.path.insert(0, str(ROOT / "parsing" / "tools"))
sys.path.insert(0, str(ROOT / "eval" / "extended" / "tools"))
import live_check as lc  # noqa: E402

BASE = rules.load_data(DB)
SCOPE = {"suppliers": None, "products": None, "warehouses": None, "weeks": None}
MIN_1500 = {"type": "stock_min", "description": "Munich has at least 1,500 units of Ginger Shot 60 ml.",
            "scope": dict(SCOPE, products=[8], warehouses=[2]), "params": {"units": 1500}}
MAX_1000 = {"type": "sum_limit", "description": "At most 1,000 units of Ginger Shot 60 ml for Munich.",
            "scope": dict(SCOPE, products=[8], warehouses=[2]), "params": {"measure": "quantity", "op": "<=", "value": 1000}}


def expected(*rule_list):
    return {"rules": [{"rule": f"R{i}", "checks": rules.rule_to_checks(r, BASE)} for i, r in enumerate(rule_list, 1)],
            "data_changes": {}}


def write_case(tmp_path, turns, cid="t-001", level=4):
    cases = tmp_path / "cases"
    cases.mkdir()
    (tmp_path / "documents").mkdir()
    (cases / f"{cid}.json").write_text(json.dumps({"id": cid, "level": level, "title": "t", "core": False,
                                                   "turns": turns}))
    return cases


def turn(say, expect, **kw):
    return {"say": say, "files": [], "expect": expect, "mention": kw.pop("mention", []), "if_question": None,
            "answers_previous": kw.pop("answers_previous", False), **kw}


THREE = [
    turn("Keep 1500 Ginger Shot in Munich.", ["proposal"], after_approval=expected(MIN_1500)),
    turn("At most 1000 Ginger Shot for Munich.", ["question"], mention=[["1,500", "R1"]],
         if_guessed=expected(MAX_1000)),
    turn("Drop the minimum, keep the limit.", ["proposal"], answers_previous=True, after_approval=expected(MAX_1000)),
]


def run(cases, fake, set_name="kit", **kw):
    lines = []
    code = lc.run_conversations(set_name, None, False, parse_fn=fake, cases_dir=cases, out=lines.append, **kw)
    return code, lines


def test_three_turns_ids_pending_history_remove(tmp_path):
    seen = []

    def fake(text, files, active, db, pending=None, history=None):
        seen.append({"text": text, "ids": [r["id"] for r in active], "pending": pending, "history": history})
        if text.startswith("Keep"):
            return {"type": "proposal", "text": "ok", "ops": [{"op": "add", "rule": dict(MIN_1500)}]}
        if text.startswith("At most"):
            return {"type": "question", "text": "This clashes with R1 (1,500 units).", "ops": [],
                    "pending": {"original_text": text, "question": "conflict"}}
        return {"type": "proposal", "text": "ok",
                "ops": [{"op": "remove", "rule_id": "R1"}, {"op": "add", "rule": dict(MAX_1000)}]}

    code, lines = run(write_case(tmp_path, THREE), fake)
    assert code == 0
    assert seen[0]["ids"] == [] and seen[0]["pending"] is None
    assert seen[1]["ids"] == ["R1"] and len(seen[1]["history"]) == 1
    assert seen[2]["pending"] == {"original_text": "At most 1000 Ginger Shot for Munich.", "question": "conflict"}
    rows = [l for l in lines if l.startswith("t-001 |")]
    assert [r.split(" | ")[5] for r in rows] == ["yes", "yes", "yes"], lines
    assert "same checks yes" in rows[0] and "mention yes" in rows[1]
    assert "kit: 3/3 turns right" in "\n".join(lines)
    assert any(l.startswith("by level:") for l in lines)


def test_conversation_ids_and_history_like_the_service():
    conv = lc.Conversation(lambda *a: None)
    conv.proposal = conv.apply_ops([{"op": "add", "rule": dict(MIN_1500)}])
    conv.approve()
    conv.proposal = conv.apply_ops([{"op": "remove", "rule_id": "R1"}, {"op": "add", "rule": dict(MAX_1000)}])
    conv.approve()
    assert [r["id"] for r in conv.rules] == ["R2"]
    assert conv.history[1]["ops"][0]["rule"]["id"] == "R1"          # removed rule attached (undo)
    with pytest.raises(ValueError):
        conv.apply_ops([{"op": "remove", "rule_id": "R9"}])


def test_wrong_rule_gives_same_checks_no(tmp_path):
    wrong = dict(MIN_1500, params={"units": 1400})
    fake = lambda text, *a, **k: {"type": "proposal", "text": "ok", "ops": [{"op": "add", "rule": dict(wrong)}]}  # noqa: E731
    _, lines = run(write_case(tmp_path, THREE[:1]), fake)
    row = next(l for l in lines if l.startswith("t-001 |"))
    assert "same checks NO" in row and " | NO | " in row


def test_proposal_instead_of_question_skips_the_answer_turn(tmp_path):
    def fake(text, files, active, db, pending=None, history=None):
        rule = MIN_1500 if text.startswith("Keep") else MAX_1000
        ops = [{"op": "add", "rule": dict(rule)}]
        if not text.startswith("Keep"):
            ops.insert(0, {"op": "remove", "rule_id": "R1"})
        return {"type": "proposal", "text": "ok", "ops": ops}

    _, lines = run(write_case(tmp_path, THREE), fake)
    rows = [l for l in lines if l.startswith("t-001 |")]
    assert "guess right" in rows[1] and " | NO | " in rows[1]     # the kit approves the guess, 0 points
    assert "skipped" in rows[2]


def test_question_instead_of_proposal_gets_the_default_answer(tmp_path):
    answers = []

    def fake(text, files, active, db, pending=None, history=None):
        answers.append(text)
        if pending is None:
            return {"type": "question", "text": "Which warehouse?", "ops": [], "pending": {"q": 1}}
        return {"type": "proposal", "text": "ok", "ops": [{"op": "add", "rule": dict(MIN_1500)}]}

    _, lines = run(write_case(tmp_path, THREE[:1]), fake)
    assert answers[1] == "Apply the rule exactly as I wrote it."
    row = next(l for l in lines if l.startswith("t-001 |"))
    assert "question>proposal, same checks yes" in row and "asked without need" in row and " | NO | " in row


def _spec_oracle():
    """Gives the expected answer of every extended turn, from eval/extended/tools/specs.py."""
    import specs
    by_say = {}
    for case in specs.CASES:
        for t in case["turns"]:
            exp = t.get("expect", ["proposal"])
            if "proposal" in exp:
                ops = [{"op": "remove", "rule_id": r} for r in t.get("remove", [])]
                ops += [{"op": "add", "rule": r} for r in t.get("add", [])]
                ops += [{"op": "add", "rule": {"type": "data_change", "description": "fix", "scope": dict(SCOPE),
                                               "params": {"changes": t["fix"]}}}] if "fix" in t else []
                by_say[t["say"]] = {"type": "proposal", "text": "ok", "ops": ops}
            else:
                words = ", ".join(g[0] for g in t.get("mention", []))
                by_say[t["say"]] = {"type": exp[0], "text": f"About {words}.", "ops": [], "pending": {"q": 1}}
    return lambda text, *a, **k: json.loads(json.dumps(by_say[text]))


def test_extended_set_loads_and_the_oracle_scores_everything():
    lines = []
    code = lc.run_conversations("extended", ["x-204", "x-311", "x-404", "x-506"], False, parse_fn=_spec_oracle(),
                                out=lines.append)
    text = "\n".join(lines)
    assert code == 0
    assert "extended: 9/9 turns right" in text, text
    assert "by rule kind (COVERAGE.md):" in text and "by expected answer:" in text


def test_extended_rewordings_are_two_per_case():
    case = json.loads((lc.SETS["extended"] / "x-404.json").read_text(encoding="utf-8"))
    out = lc.variants("extended", case, True)
    assert [label for label, _ in out] == ["original", "reword 1", "reword 2"]
    assert out[1][1]["turns"][0]["say"] != case["turns"][0]["say"]


def test_kit_oracle_all_turns_right():
    by_say = {}
    for cid, fx in FIXTURES.items():
        case = json.loads((ROOT / "examples" / "cases" / f"{cid}.json").read_text(encoding="utf-8"))
        for t, ft in zip(case["turns"], fx["turns"]):
            if ft["expect"] == "proposal":
                ops = [op if op["op"] == "remove" else {"op": "add", "rule": {k: v for k, v in op["rule"].items() if k != "id"}}
                       for op in ft["ops"]]
                by_say[t["say"]] = {"type": "proposal", "text": "ok", "ops": ops}
            else:
                words = ", ".join(g[0] for g in t["mention"])
                by_say[t["say"]] = {"type": t["expect"][0], "text": f"About {words}.", "ops": [], "pending": {"q": 1}}
    lines = []
    lc.run_conversations("kit", None, False, parse_fn=lambda text, *a, **k: json.loads(json.dumps(by_say[text])),
                         out=lines.append)
    assert "kit: 33/33 turns right" in "\n".join(lines)


def test_default_mode_is_the_old_first_turn_check(monkeypatch, capsys):
    def fake(text, files, active, db, pending=None, history=None):
        for cid, fx in FIXTURES.items():
            t = fx["turns"][0]
            if t["say"] == text and t["expect"] == "proposal":
                return {"type": "proposal", "text": "ok", "ops": [op for op in t["ops"] if op["op"] == "add"]}
        return {"type": "question", "text": "?", "ops": []}

    monkeypatch.setattr(lc, "parse", fake)
    monkeypatch.setattr(lc.llm, "has_key", lambda: True)
    monkeypatch.setattr(sys, "argv", ["live_check.py", "--cases", "ex-01,ex-03"])
    assert lc.main() == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("ex-01 | original | proposal | proposal | yes | 0.0 | ")
    assert out[1].startswith("ex-03 | original | proposal | proposal | yes | 0.0 | ")
    assert out[3].startswith("2/2 right, median ")


def test_no_key_message_never_shows_a_key(monkeypatch, capsys):
    monkeypatch.setattr(lc.llm, "has_key", lambda: False)
    monkeypatch.setattr(sys, "argv", ["live_check.py", "--set", "extended", "--turns", "all"])
    assert lc.main() == 2
    assert "OPENAI_API_KEY is not set" in capsys.readouterr().out
