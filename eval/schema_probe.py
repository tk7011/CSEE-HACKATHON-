"""Find which part of a JSON Schema OpenAI's strict structured output rejects. Needs OPENAI_API_KEY and internet.

    python eval/schema_probe.py                                        # shared/schema/parse_result.openai.json
    python eval/schema_probe.py path/to/schema.json

OpenAI answers a bad schema with one generic 400 ("Invalid schema for response_format ..."). This script sends the
whole schema first, then each top-level property and each $defs entry on its own (with only the definitions it
refers to), and prints which pieces fail and OpenAI's message for each. About one short call per piece.
"""

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "service"))
import llm  # noqa: E402

PROMPT = [{"role": "user", "content": "Return any valid answer for this schema. Keep it short."}]


def refs(node, found):
    if isinstance(node, dict):
        if "$ref" in node:
            found.add(node["$ref"].split("/")[-1])
        for value in node.values():
            refs(value, found)
    elif isinstance(node, list):
        for value in node:
            refs(value, found)
    return found


def closure(node, defs):
    names, todo = set(), refs(node, set())
    while todo:
        name = todo.pop()
        if name not in names and name in defs:
            names.add(name)
            todo |= refs(defs[name], set())
    return {name: defs[name] for name in sorted(names)}


def wrap(sub, defs):
    schema = {"type": "object", "properties": {"x": sub}, "required": ["x"], "additionalProperties": False}
    used = closure(sub, defs)
    if used:
        schema["$defs"] = used
    return {"name": "probe", "strict": True, "schema": schema}


def attempt(label, wrapper):
    try:
        result = llm.chat_json(PROMPT, schema=wrapper, deadline_s=60)
        print(f"ok    {label}  ({result.model}, {result.seconds} s)")
        return True
    except llm.LLMError as error:
        print(f"FAIL  {label}: {error}")
        return False


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "shared" / "schema" / "parse_result.openai.json"
    wrapper = json.loads(path.read_text(encoding="utf-8"))
    schema = wrapper["schema"]
    defs = schema.get("$defs", {})
    print(f"model {llm.model_order()[0]}, schema {path.name}")
    if attempt("whole schema", wrapper):
        return
    for name, sub in schema.get("properties", {}).items():
        attempt(f"property {name}", wrap(sub, defs))
    for name, sub in defs.items():
        attempt(f"$defs/{name}", wrap(sub, defs))


if __name__ == "__main__":
    main()
