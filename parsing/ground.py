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
import time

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


def _best_window(q: str, src: str, starts=None) -> tuple[float, int, int]:
    """Most similar window of src to q, over window lengths 80–120 % of the quote.
    `starts`: only these start positions (long files, see _anchor_starts); None = every position."""
    n = len(q)
    best = (0.0, 0, 0)
    matcher = difflib.SequenceMatcher(autojunk=False)
    matcher.set_seq2(q)
    step = max(1, n // 20)
    for length in range(max(1, int(n * 0.8)), int(n * 1.2) + 2, step):
        positions = range(0, max(1, len(src) - length + 1)) if starts is None else \
            [p for p in starts if p + length <= len(src)] or [0]
        for start in positions:
            matcher.set_seq1(src[start:start + length])
            if matcher.real_quick_ratio() < MIN_RATIO or matcher.quick_ratio() < MIN_RATIO:
                continue
            r = matcher.ratio()
            if r > best[0]:
                best = (r, start, start + length)
    return best


LONG_SOURCE = 3000      # chars: above this, the near-match search only looks around words of the quote (review 8d)


def _anchor_starts(q: str, src: str) -> list[int]:
    """Start positions worth trying in a long text: wherever one of the quote's longer words occurs, shifted back
    by that word's place in the quote (±20 % of the quote for inserted or dropped words). A window that is 90 %
    similar to the quote shares most of its words, so it contains at least one anchor exactly. This turns a search
    over every position of a 60 kB file (seconds per quote) into a few hundred positions (milliseconds)."""
    n = len(q)
    slack = max(2, n // 5)
    starts: set[int] = set()
    for m in re.finditer(r"[a-z0-9]{5,}", q):
        word, offset = m.group(), m.start()
        for hit in re.finditer(re.escape(word), src):
            base = hit.start() - offset
            starts.update(range(max(0, base - slack), max(0, base + slack) + 1))
    return sorted(starts)


def find_quote(quote: str, sources: dict[str, str], deadline: float | None = None) -> dict | None:
    """Where the quote sits: {"source", "start", "end", "score"} (offsets into the original text), or None.
    `deadline` (time.monotonic()): after it, only exact matches are tried (the near-match search is the slow part)."""
    q = _clean_quote(quote)
    if len(q) < 4:
        return None
    best = None
    for name, text in sources.items():
        src, index = _normalise(text or "")
        pos = src.find(q)
        if pos >= 0:
            return {"source": name, "start": index[pos], "end": index[pos + len(q) - 1] + 1, "score": 1.0}
        if deadline is not None and time.monotonic() > deadline:
            continue
        starts = _anchor_starts(q, src) if len(src) > LONG_SOURCE else None
        if starts == []:
            continue                       # none of the quote's words is in this long text
        score, a, b = _best_window(q, src, starts)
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


_WORD_VALUES = {"odd": [2, 1], "uneven": [2, 1], "even": [2], "alternate": [2], "alternating": [2],
                "fortnight": [14, 2], "fortnights": [14, 2], "fortnightly": [2], "biweekly": [2], "dozen": [12],
                "half": [0.5], "quarter": [0.25], "double": [2], "twice": [2], "pair": [2]}
_SCALE_SUFFIX = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mn": 1e6, "million": 1e6, "millions": 1e6}


def _numbers_in(text: str) -> set[float]:
    """Every number the text states: digits (with , . ' or space thousands separators, decimals, k/m/million
    suffixes, cents), number words and ordinals, and words like fortnight, dozen, half."""
    t = text.lower().translate(_QUOTE_MARKS).replace("€", " ").replace("per cent", "percent")
    t = re.sub(r"(?<=\d) (?=\d{3}\b)", "", t)                       # 1 200 / 90 000 = space thousands
    found: set[float] = set()
    for m in re.finditer(r"(\d+(?:[.,]\d+)?)\s*(k|m|mn|million|millions|thousand)\b", t):
        found.add(round(float(m.group(1).replace(",", ".")) * _SCALE_SUFFIX[m.group(2)], 6))
    for m in re.finditer(r"(\d+(?:[.,]\d+)?)\s*(cent|cents|ct)\b", t):
        found.add(round(float(m.group(1).replace(",", ".")) / 100, 6))
    for w, vals in _WORD_VALUES.items():
        if re.search(rf"\b{w}\b", t):
            found.update(float(v) for v in vals)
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


def _stated_values(row: dict) -> list[tuple[str, float]]:
    """(field path, value) of every number the row states outside the week fields."""
    vals = []
    for key, v in (row.get("params") or {}).items():
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            continue
        if v == 0 and key in ("max_units", "above", "unless_days_below"):
            continue                       # "do not order" = 0 without the digit
        vals.append((f"params.{key}", float(v)))
    when = row.get("when") or {}
    for key in ("every_n_weeks", "start_week"):
        if isinstance(when.get(key), int):
            vals.append((f"when.{key}", float(when[key])))
    return vals


_NUM_WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen".split())}


def _relative_weeks(quote: str) -> set[int]:
    """Weeks named relatively: 'last N weeks' (14-N..13), 'final/last week' (13), 'first N weeks' (1..N),
    'first week' (1), and n-1 for 'before / until week n'."""
    q = quote.lower()
    out: set[int] = set()
    for m in re.finditer(r"\b(last|final|first)\s+(\w+)?\s*weeks?\b", q):
        word = m.group(2)
        n = int(word) if word and word.isdigit() else _NUM_WORDS.get(word or "", 1)
        out.update(range(14 - n, 14) if m.group(1) in ("last", "final") else range(1, n + 1))
    for m in re.finditer(r"\b(before|until|till|prior to)\s+(?:week\s*)?(\d+)", q):
        out.add(int(m.group(2)) - 1)
    return out


def _present(v: float, nums: set[float], quote: str) -> bool:
    if any(abs(v - n) < 1e-9 for n in nums):
        return True
    q = quote.lower()
    if "week" in q and any(abs(v - 7 * n) < 1e-9 for n in nums):      # days given as weeks
        return True
    if "%" in q or "percent" in q or "per cent" in q or "half" in q or "quarter" in q:
        if any(abs(v * 100 - n) < 1e-6 for n in nums):                 # shares given as percent
            return True
    return False


def _fmt(v: float) -> str:
    return str(int(v)) if v == int(v) else str(v)


_TABLE_ROW = re.compile(r"^\s*row \d+:\s*(.*)$", re.S)


def _cells(line: str) -> list[str]:
    import csv as _csv
    try:
        dialect = _csv.Sniffer().sniff(line, delimiters=",;\t|")
        return next(_csv.reader([line], dialect))
    except Exception:
        try:
            return next(_csv.reader([line]))
        except Exception:
            return [line]


def _numbers_of(quote: str, table: bool = False) -> set[float]:
    """The numbers a quote states. Text from a table (a CSV/TSV file; `table` is decided by WHERE the quote was found,
    not by how the model copied it) is read cell by cell, line by line: in "Lime Soda 330 ml,Munich,6,900" the comma
    separates cells, so 6 and 900 are two values, not 6,900 (live x-310, with and without the "row N:" prefix).
    A cell with its own quotes ("6,900") keeps its thousands separator."""
    lines = (quote or "").splitlines() or [""]
    if not table and not _TABLE_ROW.match(quote or ""):
        return _numbers_in(quote or "")
    nums: set[float] = set()
    for line in lines:
        m = _TABLE_ROW.match(line)
        for cell in _cells(m.group(1) if m else line):
            nums |= _numbers_in(cell)
    return nums


def number_problems(row: dict, quote: str, also: set | None = None, table: bool = False) -> list[tuple[str, str]]:
    """(field path, value) of every number in the row that its quote doesn't state ([] = all grounded).
    `also`: numbers a second reading found in the same quote (numagent.py: numbers written in words)."""
    nums = _numbers_of(quote or "", table) | set(also or ())
    missing = [(path, _fmt(v)) for path, v in _stated_values(row) if not _present(v, nums, quote or "")]
    return missing      # weeks, dates and months: checked by the time agent's second reading, not by words


def missing_numbers(row: dict, quote: str) -> list[str]:
    """The values of number_problems (kept for the tests and the live tool)."""
    return [v.split(" ")[0] for _, v in number_problems(row, quote)]


# ---------------------------------------------------------------- scope: dates, months, names

_MONTH_NAMES = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
                "november", "december"]
_GENERIC = {"foods", "food", "trading", "partners", "produktion", "naturals", "alimentos", "ml", "g", "l", "kg",
            "the", "and", "of", "mix", "pack"}


def _name_in(name: str, text: str) -> bool:
    """A name is in the text as itself, as one of its aliases (names.json), or by its distinctive words, allowing
    small typos ("Brenkof" for Brenkhof)."""
    from .deps import rules
    n = " ".join(name.lower().split())
    if n and n in text:
        return True
    names = rules.load_names()
    targets = {tuple(x) for x in names["alias_index"].get(n, [])}
    for alias, hits in names["alias_index"].items():
        if targets & {tuple(h) for h in hits} and re.search(rf"\b{re.escape(alias)}\b", text):
            return True
    words = re.findall(r"[a-z]+", text)
    distinctive = [w for w in re.findall(r"[a-z]+", n) if len(w) >= 4 and w not in _GENERIC]
    return bool(distinctive) and all(
        any(difflib.SequenceMatcher(None, d, w).ratio() >= 0.8 for w in words) for d in distinctive)


def ungrounded_scope(row: dict, sources: dict[str, str]) -> list[str]:
    """Scope the input doesn't state: dates and months not in the quote, names not in the message or files."""
    quote = row.get("quote") or ""
    text = " ".join(" ".join((v or "").lower().translate(_QUOTE_MARKS).split()) for v in sources.values())
    problems = []
    # Dates and months are checked by the time agent's second reading (timeagent.py), not here.

    def walk(sel, prefix):
        for key, names in (sel or {}).items():
            if key == "exclude":
                walk(names, prefix + "exclude.")
                continue
            for name in names or []:
                if not _name_in(str(name), text):
                    problems.append(f"selector.{prefix}{key} = '{name}': this name is not in the message")
    walk(row.get("selector"), "")
    return problems


def change_problems(row: dict, quote: str, name_text: str, also: set | None = None, table: bool = False) -> list[str]:
    """data_change rows: each number in the quote, each text value in the quote (a stem: 'Vietnamese' states
    Vietnam), each supplier/product name in the input or in the question we asked (name_text)."""
    problems, found = [], _numbers_of(quote, table) | set(also or ())
    low = " ".join(quote.lower().translate(_QUOTE_MARKS).split())
    for i, ch in enumerate(row.get("changes") or []):
        value = ch.get("value")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if not _present(value, found, quote):
                problems.append(f"changes[{i}].value = {value}: this number is not in the quote")
        elif isinstance(value, str) and value:
            words = [w for w in re.findall(r"[a-zà-ÿ]+", value.lower()) if len(w) > 2]
            if words and not all(w[:max(4, len(w) - 2)] in low for w in words):
                problems.append(f"changes[{i}].value = '{value}': this value is not in the quote")
        for key in ("price", "lead_time_weeks", "min_order_quantity"):
            v = ch.get(key)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and not _present(v, found, quote):
                problems.append(f"changes[{i}].{key} = {v}: this number is not in the quote")
        for key in ("supplier", "product", "warehouse"):
            if ch.get(key) and not _name_in(str(ch[key]), name_text):
                problems.append(f"changes[{i}].{key} = '{ch[key]}': this name is not in the message")
    return problems
