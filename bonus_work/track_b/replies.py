"""Steps 3 and 4: read each supplier reply, find the constraints in it and turn them into rule proposals
in the contract's JSON (CONTRACT.md section 2), which the planner approves one by one.

Deterministic extractor (works offline, no key). It reads the reply sentence by sentence and keeps the
product the reply is talking about ("this product", "it") until another product is named. Each pattern below
is a constraint a supplier commonly states; dates are turned into plan weeks with the contract's calendar
helpers (README: a week belongs to the month of its Monday; a closure blocks every week it touches).

| Pattern in the reply                                | Rule (contract type)                                  |
|-----------------------------------------------------|-------------------------------------------------------|
| "at most / up to N units ... per week / per month"  | sum_limit quantity <= N, per week / month             |
| "at most N units in total until the end of March"   | sum_limit quantity <= N over the weeks up to March    |
| "costs X euros per unit from <date>"                | data_change price, weeks from the order week of <date>|
| "prices rise by N percent from <date>"              | data_change price_pct                                 |
| "order in multiples of N"                           | multiple_of N                                         |
| "closure / closed / break from <d1> to <d2>"        | line_max 0 for the supplier in the weeks it touches   |
| a product the supplier does not sell yet + price,   | data_change lane (new supplier-product pair)          |
|   minimum and lead time                             |                                                       |
| "first possible order: week N"                      | line_max 0 for that lane in weeks 1..N-1              |
| "minimum ... and price stay unchanged"              | no rule: compared with db.sqlite and reported         |
| "we do not make X", "available as usual", "second   | no rule (information / outside the plan)              |
|   half of the year"                                 |                                                       |

When a reply is vague ("closed in the first half of February") the proposal is still made with the most
literal reading, but marked `ask: true` with the question the planner should confirm. A reply that yields no
proposal is reported as "nothing useful", with the reasons.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from world import Document, World, rules

MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july",
                                       "august", "september", "october", "november", "december"], 1)}
MONTH_RE = "(" + "|".join(MONTHS) + ")"
YEAR = 2027
SIGN_OFF = re.compile(r"^(best regards|kind regards|best wishes|regards|sincerely)", re.I)


# ---------------------------------------------------------------- small readers

def _num(text: str) -> float:
    return float(text.replace(",", ""))


def _int(text: str) -> int:
    return int(round(_num(text)))


def _day(day: str, month: str) -> date:
    return date(YEAR, MONTHS[month.lower()], int(day))


def _from_week(low: str) -> int | None:
    """'from 1 February' / 'orders from 1 February' -> the plan week of that day (orders count in their order
    week, README). None when the sentence gives no start date."""
    m = re.search(r"\bfrom (\d{1,2}) " + MONTH_RE, low)
    if m:
        return max(1, rules.week_of_date(_day(m.group(1), m.group(2))))
    m = re.search(r"\bfrom (?:week )(\d{1,2})\b", low)
    return int(m.group(1)) if m else None


def _date_range(low: str):
    """(first, last, vague) for '25 January to 7 February', 'from 15 to 28 February', 'first half of February'."""
    m = re.search(r"(\d{1,2})\s+" + MONTH_RE + r"\s+(?:to|until|-|–)\s+(\d{1,2})\s+" + MONTH_RE, low)
    if m:
        return _day(m.group(1), m.group(2)), _day(m.group(3), m.group(4)), False
    m = re.search(r"(\d{1,2})\s+(?:to|until|-|–)\s+(\d{1,2})\s+" + MONTH_RE, low)
    if m:
        return _day(m.group(1), m.group(3)), _day(m.group(2), m.group(3)), False
    m = re.search(r"(first|second) half of " + MONTH_RE, low)
    if m:
        month = MONTHS[m.group(2)]
        if m.group(1) == "first":
            return date(YEAR, month, 1), date(YEAR, month, 14), True
        nxt = date(YEAR + (month == 12), month % 12 + 1, 1)
        return date(YEAR, month, 15), nxt - timedelta(days=1), True
    return None


def _until_weeks(low: str) -> list[int] | None:
    """'until the end of March' -> weeks 1..13 (README month rule: March = weeks 9-13)."""
    m = re.search(r"until the end of " + MONTH_RE, low)
    if not m:
        return None
    month = MONTHS[m.group(1)]
    last = max((w for mo, ws in rules.MONTH_WEEKS.items() if mo <= month for w in ws), default=13)
    return list(range(1, last + 1))


def _sentences(body: str) -> list[str]:
    out = []
    for line in body.splitlines():
        line = line.strip()
        if SIGN_OFF.match(line):
            break  # the signature follows
        line = re.sub(r"^(\d+\.|-|\*)\s+", "", line)
        if line:
            out += [s.strip() for s in re.split(r"(?<=[a-z0-9)%][.!?])\s+(?=[A-Z0-9])", line) if s.strip()]
    return out


# ---------------------------------------------------------------- the extractor

class Reader:
    def __init__(self, doc: Document, world: World):
        self.doc, self.w = doc, world
        self.sid = world.supplier_of_reply(doc.source) or world.supplier_of_reply(doc.body)
        self.context: list[int] = []   # the products the reply is talking about
        self.findings: list[dict] = []
        self.offers: dict[int, dict] = {}  # new product offers: pid -> {price, moq, lead, first_week, quotes}
        self.last_closure = None

    # products named in a sentence, or the ones the reply is still talking about
    def products(self, s: str) -> list[int]:
        named = self.w.product_ids_in(s)
        group = re.search(r"\b(?:the (?:\w+ )?)?(\w+) products\b", s.lower())
        if group and group.group(1) not in ("other", "all", "these", "our", "three", "two"):
            word = group.group(1)
            own = [p for (sid, p) in self.w.lanes if sid == self.sid
                   and self.w.products[p]["core"].lower().startswith(word + " ")]
            named = named or sorted(own)
        elif group and group.group(1) in ("three", "two") and self.context:
            named = named or self.context
        if named:
            self.context = named
            return named
        return self.context

    def add(self, kind: str, quote: str, text: str, ops=None, ask: str | None = None):
        self.findings.append({"kind": kind, "quote": quote, "text": text, "ops": ops or [], "ask": ask})

    def rule(self, rtype, quote, scope, params, label) -> dict:
        r = {"type": rtype, "scope": {"suppliers": None, "products": None, "warehouses": None, "weeks": None, **scope},
             "params": params, "label": label,
             "source": {"kind": "supplier_reply", "file": self.doc.name, "quote": quote, "text": None, "evidence": None}}
        r = rules.normalize_rule(r)
        try:
            r["description"] = rules.describe(r)
        except Exception:
            r["description"] = label
        return r

    def read(self) -> dict:
        if self.sid is None:
            self.add("info", self.doc.source, "Sender is not one of our suppliers: nothing read.")
            return self.result()
        for s in _sentences(self.doc.body):
            self.sentence(s)
        self.finish_offers()
        return self.result()

    def sentence(self, s: str):
        low = s.lower()
        sname = self.w.suppliers[self.sid]["name"]
        pids = self.products(s)
        hit = False

        # --- statements that carry no rule
        if re.search(r"\b(do not|does not|don't|cannot|can't|not in our range)\b.*\b(make|produce|offer|range|deliver)\b"
                     r"|\bnot in our range\b|\bwe cannot offer\b", low) and not re.search(r"\b\d", low):
            group = re.search(r"\b(\w+ products)\b", low)
            names = (", ".join(self.w.products[p]["name"] for p in self.w.product_ids_in(s))
                     or (group.group(1) if group else "these products"))
            self.add("info", s, f"{sname} does not offer {names}.")
            return
        if re.search(r"second half of the year|after the summer|next year|in the autumn", low):
            self.add("out_of_horizon", s, f'"{_short(s)}" is about a time after this plan (weeks 1-13): no rule.')
            return
        if re.search(r"\bno quantity limit\b|\bnot affected\b|\bas usual\b|\bdoes not affect\b", low):
            self.add("confirmed", s, f'Confirms no change ("{_short(s)}"): no rule.')
            return
        if re.search(r"\b(unchanged|stays? as (?:they|it) (?:are|is)|stays? the same)\b", low):
            self.confirm(s, low, pids)
            return

        # --- quantity caps
        m = re.search(r"(?:at most|up to|maximum of|no more than)\s+([\d,]+)\s+units", low)
        if m and pids:
            value = _int(m.group(1))
            per = ["week"] if re.search(r"per week|a week|each week|weekly", low) else \
                  ["month"] if re.search(r"per month|a month|each month|monthly", low) else None
            weeks = _until_weeks(low)
            names = ", ".join(self.w.products[p]["name"] for p in pids)
            period = f"per {per[0]}" if per else (f"in total in weeks {weeks[0]}-{weeks[-1]}" if weeks else "in total")
            r = self.rule("sum_limit", s, {"suppliers": [self.sid], "products": pids, "weeks": weeks},
                          {"measure": "quantity", "op": "<=", "value": value, "per": per},
                          f"{sname.split()[0]}: max {value:,} {period}")
            self.add("rule", s, f"At most {value:,} units of {names} from {sname} {period} (counted in the order week).", [r])
            hit = True

        # --- percentage price change
        m = re.search(r"\b(rise|increase|go up|raise|fall|drop|decrease|go down)s?\s+by\s+([\d.,]+)\s*(?:percent|%)", low)
        if m and pids:
            pct = _num(m.group(2)) * (-1 if m.group(1) in ("fall", "drop", "decrease", "go down") else 1)
            start = _from_week(low) or 1
            weeks = list(range(start, 14))
            items = [{"supplier": self.sid, "product": p, "pct": pct, "weeks": weeks}
                     for p in pids if (self.sid, p) in self.w.lanes]
            if items:
                r = self.rule("data_change", s, {}, {"changes": {"price_pct": items}},
                              f"{sname.split()[0]}: prices {pct:+g}% from week {start}")
                old = ", ".join(f"{self.w.products[i['product']]['name']} {self.w.lanes[(self.sid, i['product'])]['price']:.2f}"
                                f" -> {self.w.lanes[(self.sid, i['product'])]['price'] * (1 + pct / 100):.4f}" for i in items)
                self.add("rule", s, f"Prices {pct:+g}% for orders from week {start} on ({old} EUR).", [r])
                hit = True

        # --- absolute price
        m = re.search(r"([\d]+[.,]\d+)\s*(?:euros?|eur|€)\s*(?:per unit|each|a unit)", low)
        if m and pids:
            price = _num(m.group(1))
            pid = pids[0]
            if (self.sid, pid) in self.w.lanes:
                start = _from_week(low) or 1
                old = self.w.lanes[(self.sid, pid)]["price"]
                r = self.rule("data_change", s, {}, {"changes": {"price": [
                    {"supplier": self.sid, "product": pid, "price": price, "weeks": list(range(start, 14))}]}},
                    f"{sname.split()[0]}: {self.w.products[pid]['core']} {price:.2f} EUR from week {start}")
                self.add("rule", s, f"New price for {self.w.products[pid]['name']}: {price:.2f} EUR (was {old:.2f}) "
                                    f"for orders from week {start} on.", [r])
            else:
                self.offer(pid, "price", price, s)
            hit = True

        # --- new product offer details (only for products the supplier does not sell yet)
        for pid in pids[:1]:
            if (self.sid, pid) in self.w.lanes:
                break
            m = re.search(r"minimum(?: order quantity)?(?: is| of)?\s+([\d,]+)\s+units", low)
            if m:
                self.offer(pid, "moq", _int(m.group(1)), s)
                hit = True
            m = re.search(r"lead time(?: is)?\s+(\d+)\s+weeks?", low)
            if m:
                self.offer(pid, "lead", int(m.group(1)), s)
                hit = True
            m = re.search(r"first possible order:?\s*week\s+(\d+)", low)
            if m:
                self.offer(pid, "first_week", int(m.group(1)), s)
                hit = True
            if re.search(r"\b(new between us|we can offer|offer it)\b", low):
                self.offer(pid, "offered", True, s)

        # --- pack size
        m = re.search(r"multiples? of ([\d,]+)", low)
        if m and pids:
            mult = _int(m.group(1))
            r = self.rule("multiple_of", s, {"suppliers": [self.sid], "products": pids[:1]}, {"multiple": mult},
                          f"{sname.split()[0]}: {self.w.products[pids[0]]['core']} in multiples of {mult}")
            self.add("rule", s, f"Order {self.w.products[pids[0]]['name']} from {sname} in multiples of {mult} only.", [r])
            hit = True

        # --- closures
        if re.search(r"\b(closure|closed?|closing|break|holiday|shutdown|maintenance stop|accept no orders|no orders)\b", low):
            rng = _date_range(low)
            if rng:
                self.closure(s, low, rng)
                hit = True
            elif re.search(r"accept no orders|no orders", low) and self.last_closure:
                self.last_closure["text"] += " The supplier confirms: no orders in those weeks."
                hit = True
            else:
                self.add("question", s, f"{sname} mentions a closure without dates. Ask them for the dates.")
                hit = True

        if not hit:
            self.add("noise", s, "No constraint.")

    def confirm(self, s: str, low: str, pids: list[int]):
        """'The minimum of 750 units per order and the price stay unchanged': compare numbers with db.sqlite."""
        notes = []
        for pid in pids[:1]:
            lane = self.w.lanes.get((self.sid, pid))
            if not lane:
                continue
            m = re.search(r"minimum(?: of)?\s+([\d,]+)", low)
            if m:
                said = _int(m.group(1))
                moq = lane["moq"]
                notes.append(f"minimum {said:,} = data" if said == moq else f"minimum {said:,} differs from data ({moq:,})")
                if said != lane["moq"]:
                    self.add("question", s, f"The reply says minimum {said:,}, db.sqlite says {lane['moq']:,} for "
                                            f"{self.w.products[pid]['name']}. Which is right?")
                    return
            m = re.search(r"([\d]+[.,]\d+)\s*(?:euros?|eur)", low)
            if m and abs(_num(m.group(1)) - lane["price"]) > 1e-9:
                notes.append(f"price {m.group(1)} differs from data ({lane['price']})")
        what = "; ".join(notes) if notes else "matches db.sqlite"
        self.add("confirmed", s, f"Unchanged values ({what}): no rule.")

    def closure(self, s: str, low: str, rng):
        first, last, vague = rng
        weeks = rules.weeks_overlapping(first, last)
        sname = self.w.suppliers[self.sid]["name"]
        basis = "arrival" if re.search(r"\b(deliver|receive|arrive|dock)\w*\b", low) and not re.search(r"order", low) else "order"
        span = f"{first:%d %b} - {last:%d %b}"
        if not weeks:
            self.add("out_of_horizon", s, f"Closure {span} is outside weeks 1-13: no rule.")
            return
        r = self.rule("line_max", s, {"suppliers": [self.sid], "weeks": weeks},
                      {"max_units": 0, "week_basis": basis}, f"{sname.split()[0]} closed weeks {_weeks(weeks)}")
        ask = None
        if vague:
            phrase = re.search(r"(first|second) half of \w+", low)
            ask = (f"{sname} gives no exact dates ('{phrase.group(0) if phrase else span}'). "
                   f"I read it as {span} = weeks {_weeks(weeks)}. Is that right?")
        self.add("question" if ask else "rule", s,
                 f"No orders from {sname} in week(s) {_weeks(weeks)} ({span}; a closure blocks every week it touches).",
                 [r], ask)
        self.last_closure = self.findings[-1]

    def offer(self, pid: int, key: str, value, quote: str):
        o = self.offers.setdefault(pid, {"quotes": []})
        o[key] = value
        if quote not in o["quotes"]:
            o["quotes"].append(quote)

    def finish_offers(self):
        sname = self.w.suppliers[self.sid]["name"]
        for pid, o in self.offers.items():
            pname = self.w.products[pid]["name"]
            quote = " ".join(o["quotes"])
            missing = [k for k, name in (("price", "price"), ("moq", "minimum order quantity"), ("lead", "lead time"))
                       if k not in o]
            if missing:
                self.add("question", quote, f"{sname} offers {pname} but does not say the "
                                            f"{', '.join(missing)}. Ask before planning with it.")
                continue
            lane = {"supplier": self.sid, "product": pid, "price": o["price"], "lead_time_weeks": o["lead"],
                    "min_order_quantity": o["moq"]}
            ops = [self.rule("data_change", quote, {}, {"changes": {"lane": [lane]}},
                             f"New: {self.w.products[pid]['core']} from {sname.split()[0]}")]
            extra = ""
            if o.get("first_week", 1) > 1:
                blocked = list(range(1, o["first_week"]))
                ops.append(self.rule("line_max", quote, {"suppliers": [self.sid], "products": [pid], "weeks": blocked},
                                     {"max_units": 0}, f"{sname.split()[0]} {self.w.products[pid]['core']} not before week {o['first_week']}"))
                extra = f" First order in week {o['first_week']} (weeks {_weeks(blocked)} blocked)."
            others = ", ".join(f"{self.w.suppliers[s]['name']} {self.w.lanes[(s, pid)]['price']:.2f}"
                               for s in self.w.sellers(pid))
            self.add("rule", quote, f"New supplier for {pname}: {sname} at {o['price']:.2f} EUR, minimum {o['moq']:,}, "
                                    f"lead time {o['lead']} weeks.{extra} Today: {others} EUR.", ops)

    def result(self) -> dict:
        proposals = [f for f in self.findings if f["ops"]]
        useful = bool(proposals) or any(f["kind"] == "question" for f in self.findings)
        reasons = sorted({f["text"] for f in self.findings if f["kind"] in ("info", "out_of_horizon", "confirmed")})
        return {"file": self.doc.name, "supplier": self.sid,
                "supplier_name": self.w.suppliers[self.sid]["name"] if self.sid else self.doc.source,
                "subject": self.doc.title, "findings": self.findings, "nothing_useful": not useful,
                "verdict": (f"{len(proposals)} rule proposal(s)" if useful else
                            "Nothing useful for the plan. " + " ".join(reasons)),
                "by": "rules"}


def _short(s: str, n: int = 70) -> str:
    return s if len(s) <= n else s[: n - 3].rsplit(" ", 1)[0] + "..."


def _weeks(weeks: list[int]) -> str:
    if len(weeks) > 1 and weeks == list(range(weeks[0], weeks[-1] + 1)):
        return f"{weeks[0]}-{weeks[-1]}"
    return ", ".join(map(str, weeks))


def read_reply(doc: Document, world: World) -> dict:
    return Reader(doc, world).read()
