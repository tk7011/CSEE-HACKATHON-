"""The only module that talks to the model (design §5.2).

extract(): one structured-output call that fills the extraction table.
repair():  one more call when our checks found problems (a quote not in the input, a number not in its quote, a
           rule the contract rejects): the model sees its previous table and the list of problems, and answers a
           corrected table (OptiMUS-style repair loop, at most once per message).

`call` is injectable for tests; it is service/llm.chat_json in production (models, retries, deadline, key).
"""

from __future__ import annotations

import json

from .deps import llm, rules
from .prompt import build_messages
from .schema import EXTRACTION_SCHEMA


def _table(result) -> dict:
    data = getattr(result, "data", None)
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        raise llm.LLMError("bad_output", "the model's answer is not an extraction table")
    return data


def extract(text: str, sources: dict[str, str], active_rules: list[dict], deadline_s: float,
            call=llm.chat_json, pending: dict | None = None, history: list[dict] | None = None) -> dict:
    """The extraction table for one message. Raises llm.LLMError when the model can't be used."""
    messages = build_messages(text, sources, rules.load_names(), active_rules, pending, history)
    return _table(call(messages, schema=EXTRACTION_SCHEMA, deadline_s=deadline_s))


def repair(previous: dict, problems: list[str], text: str, sources: dict[str, str], active_rules: list[dict],
           deadline_s: float, call=llm.chat_json, pending: dict | None = None) -> dict:
    """A corrected table, given our checks' problems with the previous one."""
    messages = build_messages(text, sources, rules.load_names(), active_rules, pending)
    messages.append({"role": "assistant", "content": json.dumps(previous)})
    messages.append({"role": "user", "content": (
        "Our checks found problems with your table:\n- " + "\n- ".join(problems) +
        "\n\nAnswer the corrected table. Quotes must be copied exactly from the message or file. "
        "Numbers must be the ones stated; leave a number null if the planner didn't give it. "
        "Use only the names listed above, unless the planner introduces something the data doesn't have yet "
        "(a new supplier): then keep the planner's name exactly as written.")})
    return _table(call(messages, schema=EXTRACTION_SCHEMA, deadline_s=deadline_s))
