"""Bonus track A: find the rules nobody wrote down, in the two-year suggestion log.

Kit brief (bonus/a_planner_changes/README.md):
  1. find patterns in the planners' changes,
  2. propose each pattern as a rule, with how many rows support it and how many speak against it,
  3. let the planner approve or reject each proposal: never activate a found rule without approval.
  "Not every change is a pattern. Some changes are one-time decisions."

How this module decides (stdlib only, deterministic, < 50 ms):
- Three detectors look for the kinds of habit a planner can have, without knowing the log's wording:
    pack size     the planner rounds one supplier's lines up to a multiple of N   -> `multiple_of`
    closure       the planner rejects every line of a supplier in the same calendar
                  week (or month) in more than one year                            -> `line_max` 0
    season uplift the planner raises one category by the same percentage in the
                  same months of more than one year                                -> `demand_pct` data change
- A habit only counts as a pattern when it recurs (MIN_YEARS different years), has MIN_SUPPORT rows behind it,
  and few rows against it (MAX_AGAINST_SHARE). Comments are evidence for the reader, never the trigger.
- Everything the detectors do not explain is grouped by comment and reported as a one-time decision, with the
  reason it is not a rule (too few rows, only one period, quantities moved both ways, no common scope).
- A pattern whose weeks fall outside the planning horizon (weeks 1-13 of 2027 = January to March) is reported but
  not proposed: a rule there would change nothing (the season uplift for drinks in May-July, an August closure).

Every proposed rule is contract JSON (CONTRACT.md section 2) with `source.kind = "suggestion_log"` and
`source.evidence = {rows_for, rows_against, note}`, and passes `shared/rules.py` `validate_rule()`.

    python bonus_work/track_a/mine.py                 # human-readable report
    python bonus_work/track_a/mine.py --json out.json  # the full result (what GET /discoveries serves)
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import sqlite3
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LOG_PATH = REPO / "bonus" / "a_planner_changes" / "suggestion_log.csv"
DB_PATH = REPO / "data" / "db.sqlite"
LOG_FILE_NAME = "bonus/a_planner_changes/suggestion_log.csv"

# What makes a habit a pattern. Chosen so that one busy week or one promotion can never become a rule.
MIN_YEARS = 2              # the habit shows in at least two different calendar years
MIN_SUPPORT = 5            # rows behind it
MAX_AGAINST_SHARE = 0.10   # rows against it, as a share of all rows it is about
PACK_SIZES = (100, 200, 250, 500, 1000, 2000)   # candidate multiples (the log's own step is 50)
WEEK_WINDOW_DAYS = 3       # a calendar week "recurs" if its Monday is within 3 days of last year's
UPLIFT_BAND = 0.03         # rows within +-3 points of the median change belong to the same uplift
UPLIFT_MIN_SHARE = 0.80    # share of a category's rows in a month that carry the uplift
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]


# ---------------------------------------------------------------- input

@dataclass(frozen=True)
class Row:
    id: int
    date: dt.date          # Monday of the week the order was suggested
    supplier: int
    product: int
    warehouse: int
    suggested: int
    action: str            # accepted | changed | rejected
    final: int | None      # None when rejected
    comment: str

    @property
    def ratio(self) -> float | None:
        return None if self.final is None else self.final / self.suggested


def load_log(path: Path | str = LOG_PATH) -> list[Row]:
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append(Row(int(r["SuggestionId"]), dt.date.fromisoformat(r["SuggestedOrderDate"]),
                            int(r["SupplierId"]), int(r["ProductId"]), int(r["WarehouseId"]),
                            int(r["SuggestedQuantity"]), r["PlannerAction"].strip(),
                            int(r["FinalQuantity"]) if r["FinalQuantity"].strip() else None,
                            (r["Comment"] or "").strip()))
    return rows


@dataclass
class Context:
    """Names and the planning calendar from db.sqlite."""
    products: dict      # id -> (name, category)
    suppliers: dict     # id -> name
    warehouses: dict    # id -> name
    plan_start: dt.date
    plan_weeks: int

    def product(self, pid: int) -> str:
        return self.products.get(pid, (f"product {pid}", ""))[0]

    def category(self, pid: int) -> str:
        return self.products.get(pid, ("", "?"))[1]

    def supplier(self, sid: int) -> str:
        return self.suppliers.get(sid, f"supplier {sid}")

    # README: "a week belongs to the month of its Monday" (KIT_README.md, Months and quarter).
    def week_monday(self, week: int) -> dt.date:
        return self.plan_start + dt.timedelta(weeks=week - 1)

    def plan_weeks_of_month(self, month: int) -> list[int]:
        return [w for w in range(1, self.plan_weeks + 1) if self.week_monday(w).month == month]

    def plan_week_of_day(self, month: int, day: int) -> int | None:
        """The plan week that contains this calendar day in the plan's year, or None outside weeks 1..N."""
        try:
            d = dt.date(self.plan_start.year, month, day)
        except ValueError:  # 29 February
            d = dt.date(self.plan_start.year, month, 28)
        week = (d - self.plan_start).days // 7 + 1
        return week if 1 <= week <= self.plan_weeks else None


def load_context(db_path: Path | str = DB_PATH) -> Context:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        products = {i: (n, c) for i, n, c in con.execute("SELECT Id, Name, Category FROM Product")}
        suppliers = dict(con.execute("SELECT Id, Name FROM Supplier"))
        warehouses = dict(con.execute("SELECT Id, Name FROM Warehouse"))
        start, weeks = con.execute("SELECT PlanningStart, PlanningWeeks FROM Settings").fetchone()
    finally:
        con.close()
    return Context(products, suppliers, warehouses, dt.date.fromisoformat(start), int(weeks))


# ---------------------------------------------------------------- helpers

def years_of(rows) -> list[int]:
    return sorted({r.date.year for r in rows})


def comments_of(rows) -> dict:
    return dict(Counter(r.comment for r in rows if r.comment).most_common())


def day_distance(a: dt.date, b: dt.date) -> int:
    """Days between two dates ignoring the year (on a 365-day circle)."""
    d = abs(a.timetuple().tm_yday - b.timetuple().tm_yday)
    return min(d, 365 - d)


def finding(kind, title, rows_for, rows_against, note, rule=None, effect=None, detector=""):
    """One result. `rule` is the contract rule to propose (None if there is nothing to propose)."""
    total = len(rows_for) + len(rows_against)
    return {
        "kind": kind,                                   # "rule" | "outside_horizon"
        "detector": detector,
        "title": title,
        "rows_for": sorted(r.id for r in rows_for),
        "rows_against": sorted(r.id for r in rows_against),
        "support": f"{len(rows_for)} for, {len(rows_against)} against",
        "agreement": round(len(rows_for) / total, 3) if total else None,
        "years": years_of(rows_for),
        "comments": comments_of(rows_for),
        "note": note,
        "effect": effect,                               # what the rule would do in weeks 1-13
        "rule": rule,
    }


def with_source(rule: dict, rows_for, rows_against, note: str, quote: str | None) -> dict:
    rule["source"] = {"kind": "suggestion_log", "text": None, "file": LOG_FILE_NAME, "quote": quote,
                      "evidence": {"rows_for": len(rows_for), "rows_against": len(rows_against), "note": note}}
    return rule


def top_comment(rows) -> str | None:
    c = comments_of(rows)
    return next(iter(c), None)


# ---------------------------------------------------------------- detector 1: pack size

def detect_pack_sizes(rows: list[Row], ctx: Context) -> tuple[list[dict], set[int]]:
    """The planner rounds every line of one supplier to a multiple of N.

    For each supplier and each candidate N (largest first): the pattern holds when
    - the final quantities are multiples of N (rows against = final lines that are not, <= MAX_AGAINST_SHARE),
    - the planner made them so: at least MIN_SUPPORT lines were changed from a non-multiple to a multiple,
      in MIN_YEARS years, and the software's suggestions alone are mostly NOT multiples of N
      (otherwise N is a property of the suggestions, not a habit of the planner).
    Returns the findings and the ids of the rows they explain."""
    out, explained = [], set()
    by_supplier = defaultdict(list)
    for r in rows:
        if r.final is not None:
            by_supplier[r.supplier].append(r)
    for sid, lines in sorted(by_supplier.items()):
        for n in sorted(PACK_SIZES, reverse=True):
            fit = [r for r in lines if r.final % n == 0]
            against = [r for r in lines if r.final % n != 0]
            rounded = [r for r in fit if r.action == "changed" and r.suggested % n != 0]
            suggested_fit = sum(r.suggested % n == 0 for r in lines) / len(lines)
            if (len(against) <= MAX_AGAINST_SHARE * len(lines) and len(rounded) >= MIN_SUPPORT
                    and len(years_of(rounded)) >= MIN_YEARS and suggested_fit < 0.5):
                ups = sum(r.final > r.suggested for r in rounded)
                note = (f"{len(fit)} of {len(lines)} ordered lines of {ctx.supplier(sid)} are multiples of {n}; "
                        f"{len(rounded)} of them were changed by the planner to get there ({ups} rounded up), "
                        f"while only {suggested_fit:.0%} of the software's suggestions were multiples of {n}. "
                        f"Lines of other suppliers are not rounded.")
                rule = with_source({
                    "type": "multiple_of",
                    "label": f"{ctx.supplier(sid)} in multiples of {n}",
                    "description": f"Every order line from {ctx.supplier(sid)} is a multiple of {n} units.",
                    "scope": {"suppliers": [sid], "products": None, "warehouses": None, "weeks": None},
                    "params": {"multiple": n},
                }, fit, against, note, top_comment(rounded))
                out.append(finding("rule", f"{ctx.supplier(sid)}: order in multiples of {n} units",
                                   fit, against, note, rule,
                                   effect=f"Every {ctx.supplier(sid)} line in weeks 1-{ctx.plan_weeks} becomes a "
                                          f"multiple of {n}.", detector="pack_size"))
                explained.update(r.id for r in rounded)
                break  # the largest N that fits; smaller ones are implied
    return out, explained


# ---------------------------------------------------------------- detector 2: recurring closure

def detect_closures(rows: list[Row], ctx: Context) -> tuple[list[dict], set[int]]:
    """The planner rejects every suggestion of a supplier in the same calendar week, year after year.

    1. A "closed week" = a (supplier, week) where every suggested line was rejected.
    2. Closed weeks of one supplier whose Mondays lie within WEEK_WINDOW_DAYS of each other in different years
       form a recurring cluster. A cluster that shows in MIN_YEARS years and has MIN_SUPPORT rows is a pattern.
    3. If a supplier's closed weeks fall in the same month in MIN_YEARS years but in different weeks of that month,
       and (nearly) all of its suggestions in that month were rejected, the pattern is the whole month.
    Rows against = the supplier's accepted or changed lines in the same window (week or month) in any year.
    Returns the findings and the ids of the rows they explain."""
    by_week = defaultdict(list)
    for r in rows:
        by_week[(r.supplier, r.date)].append(r)
    closed = defaultdict(list)                  # supplier -> [(monday, rows)]
    for (sid, monday), lines in sorted(by_week.items()):
        if all(r.action == "rejected" for r in lines):
            closed[sid].append((monday, lines))

    out, explained = [], set()
    for sid, weeks in sorted(closed.items()):
        supplier_rows = [r for r in rows if r.supplier == sid]
        used = set()
        # -- whole months first (they explain several weeks at once)
        for month in range(1, 13):
            in_month = [(m, ls) for m, ls in weeks if m.month == month]
            if len({m.year for m, _ in in_month}) < MIN_YEARS:
                continue
            distinct_days = {m.day for m, _ in in_month}
            spread = max(distinct_days) - min(distinct_days) > 2 * WEEK_WINDOW_DAYS
            month_rows = [r for r in supplier_rows if r.date.month == month]
            rejected = [r for r in month_rows if r.action == "rejected"]
            against = [r for r in month_rows if r.action != "rejected"]
            if not spread or len(rejected) < MIN_SUPPORT or len(against) > MAX_AGAINST_SHARE * len(month_rows):
                continue
            plan_weeks = ctx.plan_weeks_of_month(month)
            note = (f"Every {ctx.supplier(sid)} suggestion in {MONTHS[month - 1]} was rejected "
                    f"({len(rejected)} lines in {', '.join(map(str, years_of(rejected)))}), in different weeks of the "
                    f"month; {len(against)} {MONTHS[month - 1]} lines were ordered.")
            title = f"{ctx.supplier(sid)}: no orders in {MONTHS[month - 1]}"
            out.append(_closure_finding(ctx, sid, title, rejected, against, note, plan_weeks,
                                        f"{MONTHS[month - 1]}"))
            used.update(m for m, _ in in_month)
            explained.update(r.id for r in rejected)
        # -- recurring single weeks
        left = [(m, ls) for m, ls in weeks if m not in used]
        clusters = []
        for monday, lines in left:
            for c in clusters:
                if day_distance(c[0][0], monday) <= WEEK_WINDOW_DAYS:
                    c.append((monday, lines))
                    break
            else:
                clusters.append([(monday, lines)])
        for c in clusters:
            mondays = [m for m, _ in c]
            rejected = [r for _, ls in c for r in ls]
            if len({m.year for m in mondays}) < MIN_YEARS or len(rejected) < MIN_SUPPORT:
                continue
            against = [r for r in supplier_rows if r.action != "rejected"
                       and any(day_distance(r.date, m) <= WEEK_WINDOW_DAYS for m in mondays)]
            if len(against) > MAX_AGAINST_SHARE * (len(rejected) + len(against)):
                continue
            # Same calendar days in the plan year: the week that holds most of the days the log's weeks covered.
            days = sorted({(m + dt.timedelta(days=i)).strftime("%m-%d") for m in mondays for i in range(7)})
            votes = Counter(ctx.plan_week_of_day(int(d[:2]), int(d[3:])) for d in days)
            votes.pop(None, None)
            plan_weeks = [votes.most_common(1)[0][0]] if votes else []
            before, after = _neighbours(supplier_rows, mondays)
            dates = ", ".join(m.isoformat() for m in mondays)
            note = (f"All {len(rejected)} {ctx.supplier(sid)} suggestions in the weeks of {dates} were rejected; "
                    f"{len(against)} lines in the same calendar week were ordered. "
                    f"The log cannot tell whether the break is longer than one week: the nearest ordered "
                    f"{ctx.supplier(sid)} lines are {before} and {after}.")
            window = f"the week of {mondays[0].strftime('%d %B').lstrip('0')}"
            title = f"{ctx.supplier(sid)}: no orders in {window} (every year)"
            out.append(_closure_finding(ctx, sid, title, rejected, against, note, plan_weeks, window))
            explained.update(r.id for r in rejected)
    return out, explained


def _neighbours(rows: list[Row], mondays: list[dt.date]) -> tuple[str, str]:
    """The nearest ordered line before the first and after the last closed week (any year)."""
    ordered = sorted({r.date for r in rows if r.action != "rejected"})
    last = max(mondays)
    first = min(mondays)
    before = max((d for d in ordered if d < last and d not in mondays and (last - d).days < 120), default=None)
    after = min((d for d in ordered if d > last), default=None)
    if before is None:
        before = max((d for d in ordered if d < first), default=None)
    return (before.isoformat() if before else "none"), (after.isoformat() if after else "none")


def _closure_finding(ctx, sid, title, rejected, against, note, plan_weeks, window):
    if not plan_weeks:
        return finding("outside_horizon", title, rejected, against,
                       note + f" {window[0].upper() + window[1:]} is outside weeks 1-{ctx.plan_weeks} "
                              f"({ctx.week_monday(1):%B}-{ctx.week_monday(ctx.plan_weeks):%B} {ctx.plan_start.year}), "
                              f"so no rule is needed for this plan.",
                       detector="closure")
    weeks_txt = ", ".join(map(str, plan_weeks))
    rule = with_source({
        "type": "line_max",
        "label": f"{ctx.supplier(sid)} closed week{'s' if len(plan_weeks) > 1 else ''} {weeks_txt}",
        "description": f"No orders from {ctx.supplier(sid)} in week{'s' if len(plan_weeks) > 1 else ''} {weeks_txt} "
                       f"({window}, when the planners rejected all of its suggestions in earlier years).",
        "scope": {"suppliers": [sid], "products": None, "warehouses": None, "weeks": plan_weeks},
        "params": {"max_units": 0, "unless_days_below": None, "week_basis": "order"},
    }, rejected, against, note, top_comment(rejected))
    first = ctx.week_monday(plan_weeks[0])
    return finding("rule", title, rejected, against, note, rule,
                   effect=f"No {ctx.supplier(sid)} order is placed in week {weeks_txt} "
                          f"(starting {first:%d %B %Y}).", detector="closure")


# ---------------------------------------------------------------- detector 3: seasonal uplift

def detect_season_uplifts(rows: list[Row], ctx: Context, explained: set[int]) -> tuple[list[dict], set[int]]:
    """The planner raises (or cuts) one product category by the same share in the same months, year after year.

    Per (category, month), over lines not explained by another detector: if at least UPLIFT_MIN_SHARE of them
    were changed by about the same percentage (within UPLIFT_BAND of the median), in MIN_YEARS years, the month
    carries the uplift. Neighbouring months with the same uplift merge into one season. Rows against = lines of
    that category in those months that were ordered without the uplift. The category must NOT carry the uplift in
    the other months (else it is a standing correction, not a season)."""
    lines = [r for r in rows if r.final is not None and r.id not in explained]
    by_cat_month = defaultdict(list)
    for r in lines:
        by_cat_month[(ctx.category(r.product), r.date.month)].append(r)
    season = defaultdict(dict)  # category -> month -> (median, fit rows, against rows)
    for (cat, month), group in by_cat_month.items():
        changed = [r for r in group if r.action == "changed" and r.ratio != 1]
        if not changed:
            continue
        median = statistics.median(r.ratio for r in changed)
        if abs(median - 1) < UPLIFT_BAND:
            continue  # small corrections are not an uplift
        fit = [r for r in group if abs(r.ratio - median) <= UPLIFT_BAND]
        if len(fit) >= UPLIFT_MIN_SHARE * len(group) and len(years_of(fit)) >= MIN_YEARS:
            season[cat][month] = (median, fit, [r for r in group if r not in fit])

    out, used = [], set()
    for cat, months in sorted(season.items()):
        for run in _consecutive(sorted(months)):
            fit = [r for m in run for r in months[m][1]]
            against = [r for m in run for r in months[m][2]]
            if len(fit) < MIN_SUPPORT:
                continue
            pct = round((statistics.median(r.ratio for r in fit) - 1) * 100)
            others = [r for r in lines if ctx.category(r.product) == cat and r.date.month not in run]
            others_up = sum(abs(r.ratio - 1 - pct / 100) <= UPLIFT_BAND for r in others)
            if others and others_up > MAX_AGAINST_SHARE * len(others):
                continue  # the same change all year: not seasonal
            span = MONTHS[run[0] - 1] + ("" if len(run) == 1 else f" to {MONTHS[run[-1] - 1]}")
            products = sorted({r.product for r in fit})
            plan_weeks = sorted(w for m in run for w in ctx.plan_weeks_of_month(m))
            note = (f"{len(fit)} of {len(fit) + len(against)} {cat.lower()} lines suggested in {span} were "
                    f"{'raised' if pct > 0 else 'cut'} by about {abs(pct)}% ({', '.join(map(str, years_of(fit)))}); "
                    f"in the other months only {others_up} of {len(others)} {cat.lower()} lines were. "
                    f"Products: {', '.join(ctx.product(p) for p in products)}.")
            title = f"{cat}: order about {pct:+d}% in {span}"
            rule = None
            kind = "outside_horizon"
            effect = None
            if plan_weeks:
                kind = "rule"
                rule = with_source({
                    "type": "data_change",
                    "label": f"{cat} {pct:+d}% in {span}",
                    "description": f"The {cat.lower()} forecast is {pct:+d}% in weeks "
                                   f"{plan_weeks[0]}-{plan_weeks[-1]} ({span}).",
                    "scope": {"suppliers": None, "products": None, "warehouses": None, "weeks": None},
                    "params": {"changes": {"demand_pct": [{"product": p, "weeks": plan_weeks, "pct": pct}
                                                          for p in products]}},
                }, fit, against, note, top_comment(fit))
                effect = f"Demand for {cat.lower()} is {pct:+d}% in weeks {plan_weeks[0]}-{plan_weeks[-1]}."
            else:
                note += (f" {span} is outside weeks 1-{ctx.plan_weeks} ({ctx.week_monday(1):%B}-"
                         f"{ctx.week_monday(ctx.plan_weeks):%B} {ctx.plan_start.year}), so no rule is needed for "
                         f"this plan; it matters for the plan that covers {span}.")
            out.append(finding(kind, title, fit, against, note, rule, effect, detector="season_uplift"))
            used.update(r.id for r in fit)
    return out, used


def _consecutive(months: list[int]) -> list[list[int]]:
    runs = []
    for m in months:
        if runs and m == runs[-1][-1] + 1:
            runs[-1].append(m)
        else:
            runs.append([m])
    return runs


# ---------------------------------------------------------------- the rest: one-time decisions

def classify_one_offs(rows: list[Row], ctx: Context, explained: set[int]) -> list[dict]:
    """Every change or rejection no detector explains, grouped by comment, with why it is not a rule."""
    rest = [r for r in rows if r.action != "accepted" and r.id not in explained]
    groups = defaultdict(list)
    for r in rest:
        groups[r.comment or "(no comment)"].append(r)
    out = []
    for comment, group in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        ups = sum(r.final is not None and r.final > r.suggested for r in group)
        downs = sum(r.final is not None and r.final < r.suggested for r in group)
        rejects = sum(r.final is None for r in group)
        suppliers = sorted({r.supplier for r in group})
        products = sorted({r.product for r in group})
        reasons = []
        if len(group) < MIN_SUPPORT:
            reasons.append(f"only {len(group)} row{'s' if len(group) > 1 else ''}")
        if len(years_of(group)) < MIN_YEARS:
            reasons.append("only in one year")
        if sum(x > 0 for x in (ups, downs, rejects)) > 1:
            reasons.append(f"quantities went different ways ({ups} up, {downs} down, {rejects} rejected)")
        if len(suppliers) > 1 and len(products) > 2:
            reasons.append(f"no common scope ({len(products)} products from {len(suppliers)} suppliers)")
        if not reasons:
            reasons.append("no recurring calendar, supplier or category pattern")
        out.append({
            "comment": comment,
            "rows": sorted(r.id for r in group),
            "count": len(group),
            "years": years_of(group),
            "moves": {"up": ups, "down": downs, "rejected": rejects},
            "suppliers": [ctx.supplier(s) for s in suppliers],
            "products": len(products),
            "why_not_a_rule": "; ".join(reasons),
        })
    return out


# ---------------------------------------------------------------- all together

def mine(log_path: Path | str = LOG_PATH, db_path: Path | str = DB_PATH) -> dict:
    rows = load_log(log_path)
    ctx = load_context(db_path)
    packs, explained = detect_pack_sizes(rows, ctx)
    closures, closed = detect_closures(rows, ctx)
    explained |= closed
    seasons, seasonal = detect_season_uplifts(rows, ctx, explained)
    explained |= seasonal
    findings = packs + closures + seasons
    findings.sort(key=lambda f: (f["kind"] != "rule", -len(f["rows_for"])))
    for i, f in enumerate(findings, 1):
        f["id"] = f"D{i}"
    one_offs = classify_one_offs(rows, ctx, explained)
    cited = {i for f in findings for i in f["rows_for"] + f["rows_against"]} | {i for o in one_offs for i in o["rows"]}
    changes = [r for r in rows if r.action != "accepted"]
    return {
        "log": {"file": LOG_FILE_NAME, "rows": len(rows), "from": min(r.date for r in rows).isoformat(),
                "to": max(r.date for r in rows).isoformat(), "actions": dict(Counter(r.action for r in rows))},
        "thresholds": {"min_years": MIN_YEARS, "min_support": MIN_SUPPORT, "max_against_share": MAX_AGAINST_SHARE},
        "findings": findings,
        "one_offs": one_offs,
        "explained_changes": sum(1 for r in changes if r.id in explained),
        "total_changes": len(changes),
        "row_details": {str(r.id): {"date": r.date.isoformat(), "supplier": ctx.supplier(r.supplier),
                               "product": ctx.product(r.product), "warehouse": ctx.warehouses.get(r.warehouse),
                               "suggested": r.suggested, "action": r.action, "final": r.final,
                               "comment": r.comment} for r in rows if r.id in cited},
    }


def report(result: dict) -> str:
    lines = [f"Suggestion log: {result['log']['rows']} rows, {result['log']['from']} to {result['log']['to']}, "
             f"{result['log']['actions']}",
             f"Explained {result['explained_changes']} of {result['total_changes']} changes and rejections.", ""]
    for f in result["findings"]:
        tag = "PROPOSE" if f["kind"] == "rule" else "OUTSIDE WEEKS 1-13"
        lines += [f"{f['id']} [{tag}] {f['title']}  ({f['support']}, years {f['years']})",
                  f"    {f['note']}", f"    comments: {f['comments']}"]
        if f["rule"]:
            lines.append("    rule: " + json.dumps({k: v for k, v in f["rule"].items() if k != "source"}))
        lines.append("")
    lines.append("One-time decisions (not proposed):")
    for o in result["one_offs"]:
        lines.append(f"  {o['comment']!r}: {o['count']} rows {o['moves']} -> {o['why_not_a_rule']}")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--log", default=str(LOG_PATH))
    ap.add_argument("--db", default=str(DB_PATH))
    ap.add_argument("--json", help="write the full result to this file")
    args = ap.parse_args(argv)
    result = mine(args.log, args.db)
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=1, ensure_ascii=False))
    print(report(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
