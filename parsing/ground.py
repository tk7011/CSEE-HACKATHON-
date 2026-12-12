"""Grounding: evidence for every rule (design §5.3, DECISIONS 2026-12-12 04:05).

1. The quote the model gave must really be in the message or a file: exact after normalising case, spaces and
   quote marks, else the most similar window with a difflib ratio of at least 0.90 (small copying slips).
   The match gives the span, which the UI can highlight.
2. Every number the model put in a row must appear in its quote (as digits, as words, or as weeks for days).
   A number not in the quote was invented: the row is sent back once, then we ask.
"""

from __future__ import annotations

import difflib
import re

MIN_RATIO = 0.90

_QUOTE_MARKS = str.maketrans({"“": '"', "”": '"', "„": '"', "‘": "'", "’": "'", "–": "-", "—": "-"})


def _normalise(text: str) -> tuple[str, list[int]]:
    """Lower case, straight quotes, single spaces; plus the original index of every kept character."""
    out, index, prev_space = [], [], False
    for i, ch in enumerate(text.translate(_QUOTE_MARKS)):
        if ch.isspace():
            if prev_space or not out:
                continue
            out.append(" ")
            index.append(i)
            prev_space = True
            continue
        out.append(ch.lower())
        index.append(i)
        prev_space = False
    return "".join(out).rstrip(), index


def _clean_quote(quote: str) -> str:
    q, _ = _normalise(quote or "")
    return q.strip(" \"'.,;:")


def _best_window(q: str, src: str) -> tuple[float, int, int]:
    """Most similar window of src to q, over window lengths 80–120 % of the quote."""
    n = len(q)
    best = (0.0, 0, 0)
    matcher = difflib.SequenceMatcher(autojunk=False)
    matcher.set_seq2(q)
    step = max(1, n // 20)
    for length in range(max(1, int(n * 0.8)), int(n * 1.2) + 2, step):
        for start in range(0, max(1, len(src) - length + 1)):
            matcher.set_seq1(src[start:start + length])
            if matcher.real_quick_ratio() < MIN_RATIO or matcher.quick_ratio() < MIN_RATIO:
                continue
            r = matcher.ratio()
            if r > best[0]:
                best = (r, start, start + length)
    return best


def find_quote(quote: str, sources: dict[str, str]) -> dict | None:
    """Where the quote sits: {"source", "start", "end", "score"} (offsets into the original text), or None."""
    q = _clean_quote(quote)
    if len(q) < 4:
        return None
    best = None
    for name, text in sources.items():
        src, index = _normalise(text or "")
        pos = src.find(q)
        if pos >= 0:
            return {"source": name, "start": index[pos], "end": index[pos + len(q) - 1] + 1, "score": 1.0}
        score, a, b = _best_window(q, src)
        if score >= MIN_RATIO and (best is None or score > best["score"]):
            best = {"source": name, "start": index[a], "end": index[b - 1] + 1, "score": round(score, 3)}
    return best


# ---------------------------------------------------------------- numbers

_UNITS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                     "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if w != "_"}
_ORDINALS = {"first": 1, "second": 2, "other": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7,
             "eighth": 8, "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12, "thirteenth": 13}
_SCALES = {"hundred": 100, "thousand": 1000}


def _numbers_in(text: str) -> set[float]:
    """Every number the text states: digits (with , or . thousands separators, decimals), words, ordinals."""
    t = text.lower().translate(_QUOTE_MARKS)
    found: set[float] = set()
    for m in re.finditer(r"\d[\d.,']*\d|\d", t):
        raw = m.group()
        plain = raw.replace("'", "")
        if re.fullmatch(r"\d{1,3}([.,]\d{3})+", plain):          # 90,000 / 90.000 = ninety thousand
            found.add(float(re.sub(r"[.,]", "", plain)))
        if re.fullmatch(r"\d+[.,]\d+", plain):                    # 0.10 / 2,5 = a decimal
            found.add(float(plain.replace(",", ".")))
        if re.fullmatch(r"\d+", plain):
            found.add(float(plain))
    words = re.findall(r"[a-z]+", t)
    total, current, seen_word = 0, 0, False
    for w in words + ["_end"]:
        if w in _UNITS:
            current += _UNITS[w]; seen_word = True
        elif w in _TENS:
            current += _TENS[w]; seen_word = True
        elif w in _SCALES and seen_word:
            current = max(current, 1) * _SCALES[w]
            if _SCALES[w] == 1000:
                total += current; current = 0
        else:
            if seen_word:
                found.add(float(total + current))
            total, current, seen_word = 0, 0, False
        if w in _ORDINALS:
            found.add(float(_ORDINALS[w]))
    if re.search(r"\b(a|an|one|next|each|every)\s+(week|day|month)", t):
        found.add(1.0)
    return found


def _stated_values(row: dict) -> list[float]:
    vals = []
    for key, v in (row.get("params") or {}).items():
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            continue
        if v == 0 and key in ("max_units", "above", "unless_days_below"):
            continue                       # "do not order" = 0 without the digit
        vals.append(float(v))
    when = row.get("when") or {}
    for key in ("from_week", "to_week", "every_n_weeks", "start_week"):
        if isinstance(when.get(key), int):
            vals.append(float(when[key]))
    return vals


def _week_list_grounded(weeks: list[int], nums: set[float]) -> list[int]:
    """Weeks given as a list are grounded if each is stated or lies inside a stated range ("weeks 4 to 6")."""
    stated = sorted(int(n) for n in nums if n == int(n) and 1 <= n <= 13)
    missing = []
    for w in weeks:
        if w in stated:
            continue
        if stated and stated[0] <= w <= stated[-1]:
            continue
        missing.append(w)
    return missing


def _present(v: float, nums: set[float], quote: str) -> bool:
    if any(abs(v - n) < 1e-9 for n in nums):
        return True
    q = quote.lower()
    if "week" in q and any(abs(v - 7 * n) < 1e-9 for n in nums):      # days given as weeks
        return True
    if "%" in q or "percent" in q:
        if any(abs(v * 100 - n) < 1e-6 for n in nums):                 # shares given as percent
            return True
    return False


def _fmt(v: float) -> str:
    return str(int(v)) if v == int(v) else str(v)


def missing_numbers(row: dict, quote: str) -> list[str]:
    """The numbers of a row that its quote doesn't state ([] = all grounded)."""
    nums = _numbers_in(quote or "")
    missing = [_fmt(v) for v in _stated_values(row) if not _present(v, nums, quote or "")]
    weeks = (row.get("when") or {}).get("weeks")
    if isinstance(weeks, list):
        missing += [_fmt(w) for w in _week_list_grounded(weeks, nums)]
    return missing
