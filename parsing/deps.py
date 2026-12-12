"""Shared imports for the parser: `rules` (shared/rules.py) and `llm` (service/llm.py).

The service puts shared/ and service/ on sys.path before it imports the parser; this module does the same so
the parser also works from tests and tools.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / "service", ROOT / "shared", ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import llm  # noqa: E402  (service/llm.py: chat_json, LLMError, fallback_answer)
import rules  # noqa: E402  (shared/rules.py: the contract's helpers)

__all__ = ["ROOT", "llm", "rules"]
