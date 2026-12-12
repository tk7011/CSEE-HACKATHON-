"""Score a supplier-reply reader on our labelled corpus (corpus/reply_corpus.py), dev and holdout split apart.

    python bonus_work/track_b/eval_replies.py                     # offline reader (replies.py), no key
    python bonus_work/track_b/eval_replies.py --reader parser     # the real parser (parsing.parse), needs OPENAI_API_KEY
    python bonus_work/track_b/eval_replies.py --reader llm        # track B's own OpenAI path (track_b_llm.py), needs the key
    python bonus_work/track_b/eval_replies.py --show r07,r22      # print what was read for some replies

A reply is right when the reader finds exactly the expected rules (no more, no fewer), asks when a question is
expected, and says "nothing useful" when nothing is. Two rules are the same when they give the same checker checks
(rules.rule_to_checks) or, for data changes, the same changes: so JSON spelling does not matter, meaning does.

The parser path sends each reply the way a planner would in the chat: the reply as an attached .eml file and the
message "Please apply what the supplier says in this reply." Level-5 rules in the final test look like these replies
(a group of products, per-month caps, prices from a date), so this score is also a parser test.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE / "corpus"), str(REPO), str(REPO / "shared")]

from world import DB_PATH, Document, load_world, rules  # noqa: E402

MESSAGE = "Please apply what the supplier says in this reply."


def key_of(rule: dict, data: dict) -> str:
    """What a rule means, for comparing: checker checks, or the data changes (rounded, sorted)."""
    r = rules.normalize_rule({k: v for k, v in rule.items() if k in ("type", "scope", "params")})
    if r["type"] == "data_change":
        changes = {}
        for kind, items in (r["params"].get("changes") or {}).items():
            rows = []
            for it in items:
                it = {k: (round(float(v), 4) if isinstance(v, (int, float)) and k not in ("supplier", "product", "warehouse")
                          else v) for k, v in it.items()}
                if isinstance(it.get("weeks"), list) and it["weeks"] == list(range(1, 14)):
                    it["weeks"] = None  # all weeks
                rows.append(json.dumps(it, sort_keys=True))
            changes[kind] = sorted(rows)
        return "dc:" + json.dumps(changes, sort_keys=True)
    try:
        checks = rules.rule_to_checks(r, data)
        for c in checks:
            if isinstance(c.get("items"), list):
                c["items"] = sorted(map(list, c["items"]))
        return "ck:" + json.dumps(checks, sort_keys=True, default=str)
    except Exception:
        return "js:" + json.dumps(r, sort_keys=True)


def read_offline(item: dict, world) -> dict:
    import replies
    res = replies.read_reply(_doc(item), world)
    return {"rules": [op for f in res["findings"] if f["kind"] == "rule" for op in f["ops"]],
            "questions": sum(1 for f in res["findings"] if f["kind"] == "question"),
            "nothing": res["nothing_useful"], "texts": [f["text"] for f in res["findings"] if f["kind"] != "noise"]}


def read_llm(item: dict, world) -> dict:
    import track_b_llm as llm
    sid = world.supplier_of_reply(item["sender"])
    res = llm.read_reply(_doc(item), world, sid)
    props = [f for f in res["findings"] if f["ops"]]
    return {"rules": [op for f in props if f["kind"] != "question" for op in f["ops"]],
            "questions": sum(1 for f in res["findings"] if f["kind"] == "question"),
            "nothing": not props and not any(f["kind"] == "question" for f in res["findings"]),
            "texts": [f["text"] for f in res["findings"]]}


def read_parser(item: dict, world) -> dict:
    sys.path.insert(0, str(REPO / "service"))
    import parser_loader
    parse = parser_loader.get_parse()
    eml = (f"From: {item['sender']}\nSubject: {item['subject']}\nContent-Type: text/plain; charset=utf-8\n\n"
           f"{item['body']}\n").encode("utf-8")
    ans = parse(MESSAGE, [{"name": f"{item['id']}.eml", "content": eml}], [], str(DB_PATH), None, [])
    ops = [op["rule"] for op in ans.get("ops") or [] if op.get("op") == "add"]
    kind = ans.get("type")
    return {"rules": ops if kind == "proposal" else [], "questions": int(kind in ("question", "data_gap")),
            "nothing": kind == "decline" or (kind == "question" and not ops and "no rule" in ans.get("text", "").lower()),
            "texts": [f"{kind}: {ans.get('text', '')}"]}


def _doc(item: dict) -> Document:
    return Document(f"{item['id']}.txt", item["subject"], item["sender"], "", item["body"])


def score(item: dict, got: dict, data: dict) -> dict:
    want = [key_of(r, data) for r in item["expect"]]
    have = [key_of(r, data) for r in got["rules"]]
    found = [k for k in want if k in have]
    extra = [k for k in have if k not in want]
    q_ok = (got["questions"] > 0) == bool(item.get("questions"))
    n_ok = bool(got["nothing"]) == bool(item.get("nothing"))
    return {"id": item["id"], "split": item["split"], "expected": len(want), "found": len(found),
            "extra": len(extra), "question_ok": q_ok, "nothing_ok": n_ok,
            "right": len(found) == len(want) and not extra and q_ok and n_ok}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reader", choices=["offline", "llm", "parser"], default="offline")
    ap.add_argument("--show", default="", help="comma-separated reply ids to print in detail")
    ap.add_argument("--json", default="", help="write the per-reply results here")
    args = ap.parse_args()
    from reply_corpus import REPLIES
    world, data = load_world(), rules.load_data(str(DB_PATH))
    reader = {"offline": read_offline, "llm": read_llm, "parser": read_parser}[args.reader]
    show = set(filter(None, args.show.split(",")))
    results = []
    for item in REPLIES:
        started = time.monotonic()
        try:
            got = reader(item, world)
        except Exception as error:  # a crash counts as a wrong reading, never stops the run
            got = {"rules": [], "questions": 0, "nothing": False, "texts": [f"error: {error}"]}
        res = score(item, got, data)
        res["seconds"] = round(time.monotonic() - started, 1)
        results.append(res)
        if item["id"] in show or (show == {"all"}):
            print(f"--- {item['id']} ({'right' if res['right'] else 'WRONG'}): expected {res['expected']}, "
                  f"found {res['found']}, extra {res['extra']}")
            for t in got["texts"]:
                print("   ", t)
    for split in ("dev", "holdout"):
        rs = [r for r in results if r["split"] == split]
        exp = sum(r["expected"] for r in rs)
        print(f"{split:8s} replies right {sum(r['right'] for r in rs)}/{len(rs)} · rules found "
              f"{sum(r['found'] for r in rs)}/{exp} · extra rules {sum(r['extra'] for r in rs)} · "
              f"questions ok {sum(r['question_ok'] for r in rs)}/{len(rs)} · nothing-useful ok "
              f"{sum(r['nothing_ok'] for r in rs)}/{len(rs)}")
    wrong = [r["id"] for r in results if not r["right"]]
    print(f"reader={args.reader} · wrong: {', '.join(wrong) or 'none'}")
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
