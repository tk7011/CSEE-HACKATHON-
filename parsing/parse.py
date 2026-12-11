"""Parser: planner message + attached files -> one answer (Contract 2 in CONTRACT.md).

STUB: it declines every rule. The Parser role replaces the body; the signature
and the return shape stay as they are.
"""

ANSWER_TYPES = ("proposal", "question", "data_gap", "decline")


def parse(text: str, files: list[dict], active_rules: list[dict], db_path: str) -> dict:
    """Return {"type": one of ANSWER_TYPES, "text": "...", "rule": {...} or None}.

    files: as POST /message sends them, [{"name": "policy.pdf", "content_base64": "..."}].
    rule: only for "proposal"; a JSON object that matches shared/rule_schema.json.
    The text of a question or data_gap must name the cause (product, supplier, rule or value):
    the test script looks for these words.
    """
    # TODO (Parser): call the OpenAI model (key only from OPENAI_API_KEY), check the data and the active rules.
    return {"type": "decline", "text": "This system cannot learn rules yet.", "rule": None}
