"""Print what the model answered, call by call, for the first turn of one case (debugging a live miss).

    python parsing/tools/dump_case.py x-310            # an extended case
    python parsing/tools/dump_case.py ex-08 --set kit  # a kit example

Needs OPENAI_API_KEY. Prints each model call's form name (rule_extraction, rule_weeks, ...) and its JSON answer,
then the parser's final answer. Never prints the key.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __name__ == "__main__" and sys.platform == "win32" and not sys.flags.utf8_mode:
    import subprocess
    sys.exit(subprocess.run([sys.executable, "-X", "utf8", *sys.argv]).returncode)

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "shared"), str(ROOT / "service")]

import llm  # noqa: E402
from parsing.parse import parse  # noqa: E402

DB = str(ROOT / "data" / "db.sqlite")


def load_case(case_id: str, which: str) -> tuple[dict, Path]:
    if which == "kit":
        return json.loads((ROOT / "examples" / "cases" / f"{case_id}.json").read_text(encoding="utf-8")), \
            ROOT / "examples" / "attachments"
    return json.loads((ROOT / "eval" / "extended" / "cases" / f"{case_id}.json").read_text(encoding="utf-8")), \
        ROOT / "eval" / "extended" / "documents"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("case")
    ap.add_argument("--set", choices=["kit", "extended"], default="extended")
    a = ap.parse_args()
    case, docs = load_case(a.case, a.set)
    turn = case["turns"][0]
    text = turn.get("say") or turn.get("message") or ""
    files = []
    for f in turn.get("files") or turn.get("attachments") or []:
        name = f if isinstance(f, str) else f.get("name")
        path = docs / name
        if not path.exists():
            path = ROOT / "examples" / "attachments" / name
        files.append({"name": name, "content": path.read_bytes()})

    def spy(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        result = llm.chat_json(messages, schema=schema, model=model, deadline_s=deadline_s,
                               max_output_tokens=max_output_tokens)
        print(f"\n=== model call: {(schema or {}).get('name')} ({result.model}, {result.seconds} s)")
        print(json.dumps(result.data, indent=1, ensure_ascii=False)[:6000])
        return result

    print(f"planner: {text}  files: {[f['name'] for f in files]}")
    out = parse(text, files, [], DB, _call=spy)
    print(f"\n=== parser answer: {out.get('type')}\n{out.get('text')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
