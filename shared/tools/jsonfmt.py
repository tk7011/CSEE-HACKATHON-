"""Readable JSON for the generated fixture files: indented objects, but short lists of plain values on one line,
so `"products": [7, 8, 9, 10, 11, 12]` is one line instead of eight. Same data as json.dump(indent=1)."""
import json


def dumps(obj, indent: int = 1, width: int = 110, _level: int = 0) -> str:
    pad, inner = " " * (indent * _level), " " * (indent * (_level + 1))
    if isinstance(obj, dict):
        if not obj:
            return "{}"
        items = [f"{inner}{json.dumps(k, ensure_ascii=False)}: {dumps(v, indent, width, _level + 1)}" for k, v in obj.items()]
        return "{\n" + ",\n".join(items) + "\n" + pad + "}"
    if isinstance(obj, list):
        flat = json.dumps(obj, ensure_ascii=False)
        if all(not isinstance(x, (dict, list)) for x in obj) and len(flat) + len(inner) <= width:
            return ", ".join(json.dumps(x, ensure_ascii=False) for x in obj).join("[]")
        if not obj:
            return "[]"
        return "[\n" + ",\n".join(inner + dumps(x, indent, width, _level + 1) for x in obj) + "\n" + pad + "]"
    return json.dumps(obj, ensure_ascii=False)


def dump(obj, f, **kw):
    f.write(dumps(obj, **kw))
