"""Fixes from the first live run with the real model (Iram, 2026-12-12 10:28, --reworded: 42/44).

1. ex-04 reword 1, "only in odd weeks (1, 3, 5, ...)": the model listed weeks 1, 3, 5 and the rule blocked 7-13.
   Code now reads a list that goes on ("...", "etc.") and "odd / even weeks" as a rhythm up to week 13.
2. ex-05 reword 2, "München": not a parser bug. live_check.py read the JSON files with Windows' default encoding
   (cp1252), so the parser got "MÃ¼nchen". The tool now reads UTF-8; the service gets UTF-8 JSON anyway."""

import pytest

from conftest import DB
from parsing.parse import parse
from parsing.prompt import _row
from parsing.resolve import weeks_of
from test_parse_offline import fake_returning, table
from test_resolve import expected_rules, same_checks

ODD = "Brenkhof gets orders only in odd weeks (1, 3, 5, ...), unless a product is down to less than 10 days of stock."


# (removed 2026-12-12 17:30: time is checked by the time agent's second reading, not by words;
#  see test_timeagent.py)


# (removed: rhythm words are no longer read by code; the time agent's second reading checks weeks)
