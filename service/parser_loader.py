"""Which parse() the service calls: one switch, so parser changes never need a service change.

    PARSER=real   (default) the `parsing` package at the repo root, whatever its version on this branch:
                  on main that is the stub until the Parser role merges the real parser, then the real one.
    PARSER=stub   the fixture stub (service/stub_parser.py): answers the 17 example messages only.
                  The escape hatch if the real parser misbehaves on the day: set it, no code change.

The contract (CONTRACT.md section 3) is the only thing the service relies on:
    parse(text, files, active_rules, db_path, pending=None, history=None) -> ParseResult dict
Everything else (prompts, models, slices) is the parser's business.

Safety: if `parsing` cannot be imported (syntax error, missing dependency, ...), the service does not crash:
it logs the error once and falls back to the stub, so every call still gets a valid answer.
Crashes, hangs and bad answers of parse() itself are handled by server.handle_message (timeout + safe question).
"""

from __future__ import annotations

import importlib
import os
import sys
import time
import traceback

CHOICES = ("real", "stub")

_import_failed = False   # set once when `parsing` could not be imported: then the stub answers


def choice() -> str:
    value = os.environ.get("PARSER", "real").strip().lower() or "real"
    if value not in CHOICES:
        print(f"PARSER={value!r} is not one of {CHOICES}: using 'real'.", flush=True)
        return "real"
    return value


def _stub():
    import stub_parser  # service/stub_parser.py (service/ is on sys.path)
    return stub_parser.parse


def get_parse():
    """The parse() to call for this message. Looked up per call (a dict lookup in sys.modules), so the
    guard tests can swap in a fake `parsing` module."""
    global _import_failed
    if choice() == "stub" or _import_failed:
        return _stub()
    try:
        return importlib.import_module("parsing").parse
    except Exception:
        _import_failed = True
        print("PARSER: importing the `parsing` package failed; the stub answers from now on:", flush=True)
        traceback.print_exc()
        return _stub()


def describe() -> str:
    """One line for the startup log: which parser answers. Also imports it now, so a broken import shows at
    startup and the import time is not spent inside the first /message."""
    started = time.monotonic()
    parse = get_parse()
    module = sys.modules.get(getattr(parse, "__module__", ""), None)
    where = getattr(module, "__file__", "?")
    if _import_failed:
        label = "stub (fallback: `parsing` failed to import, see above)"
    elif choice() == "stub":
        label = "stub (PARSER=stub)"
    elif module is not None and hasattr(module, "_BY_SAY"):
        label = "real slot, but parsing/ is still the fixture stub on this branch"
    else:
        label = "real"
    return f"Parser: {label} -> {where} (loaded in {time.monotonic() - started:.1f} s)"
