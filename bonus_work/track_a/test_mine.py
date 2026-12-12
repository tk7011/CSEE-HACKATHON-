"""Checks for the suggestion-log miner (bonus A).  python bonus_work/track_a/test_mine.py

1. On the kit's log: the expected patterns, each with its evidence, and every proposed rule valid contract JSON.
2. On small made-up logs: a one-time decision is never proposed, a contradicted habit is not proposed,
   and a habit that only shows in one year is not proposed.
"""

import csv
import datetime as dt
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(HERE), str(REPO / "shared")]
import mine  # noqa: E402
import rules  # noqa: E402

FIELDS = ["SuggestionId", "SuggestedOrderDate", "SupplierId", "ProductId", "WarehouseId", "SuggestedQuantity",
          "PlannerAction", "FinalQuantity", "PurchaseOrderId", "Comment"]


def write_log(rows) -> str:
    f = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, newline="")
    w = csv.writer(f)
    w.writerow(FIELDS)
    for i, (date, s, p, wh, sug, action, final, comment) in enumerate(rows, 1):
        w.writerow([i, date, s, p, wh, sug, action, "" if final is None else final, "" if final is None else i, comment])
    f.close()
    return f.name


def test_kit_log():
    if not mine.LOG_PATH.exists():
        print("skip: the kit's log is not in the repo")
        return
    res = mine.mine()
    by_title = {f["title"]: f for f in res["findings"]}
    proposed = [f for f in res["findings"] if f["kind"] == "rule"]
    assert len(proposed) == 2, [f["title"] for f in proposed]
    pack = next(f for f in proposed if f["rule"]["type"] == "multiple_of")
    assert pack["rule"]["scope"]["suppliers"] == [3] and pack["rule"]["params"] == {"multiple": 500}
    assert (len(pack["rows_for"]), len(pack["rows_against"])) == (90, 0)
    closure = next(f for f in proposed if f["rule"]["type"] == "line_max")
    assert closure["rule"]["scope"] == {"suppliers": [5], "products": None, "warehouses": None, "weeks": [7]}
    assert (len(closure["rows_for"]), len(closure["rows_against"])) == (9, 0)
    outside = {f["detector"] for f in res["findings"] if f["kind"] == "outside_horizon"}
    assert outside == {"season_uplift", "closure"}, outside
    assert all(f["rule"] is None for f in res["findings"] if f["kind"] == "outside_horizon")
    for f in proposed:
        assert rules.validate_rule(f["rule"]) == [], (f["title"], rules.validate_rule(f["rule"]))
        ev = f["rule"]["source"]["evidence"]
        assert f["rule"]["source"]["kind"] == "suggestion_log"
        assert (ev["rows_for"], ev["rows_against"]) == (len(f["rows_for"]), len(f["rows_against"]))
    one_off_comments = {o["comment"] for o in res["one_offs"]}
    for c in ("truck was full", "retailer promotion", "asked by sales", "enough stock", "stock count was wrong"):
        assert c in one_off_comments, c
    assert not set(by_title) & one_off_comments
    print(f"ok: kit log -> {len(proposed)} proposals, {len(outside)} outside weeks 1-13, "
          f"{len(res['one_offs'])} one-off groups")


def test_one_offs_are_not_rules():
    rows = []
    # a supplier (1) that the planner rounds to 1,000 in two years: a pattern
    for year in (2025, 2026):
        for k in range(4):
            rows.append((f"{year}-0{k + 3}-03", 1, 1, 1, 2350 + 100 * k, "changed", 3000, "full pallets only"))
    # one supplier-wide rejection week, in one year only: a one-off
    for p in (2, 3, 4, 5, 6):
        rows.append(("2025-06-02", 2, p, 1, 1000, "rejected", None, "supplier strike"))
    # a promotion: big increases for different products, once
    for p in (7, 8, 9):
        rows.append(("2025-09-01", 3, p, 2, 1000, "changed", 1500, "retailer promotion"))
    # ordinary accepted lines
    for p in range(10, 20):
        rows.append(("2025-10-06", 4, p, 1, 1050, "accepted", 1050, ""))
    res = mine.mine(write_log(rows), mine.DB_PATH)
    titles = [f["title"] for f in res["findings"]]
    assert len(res["findings"]) == 1 and res["findings"][0]["rule"]["params"] == {"multiple": 1000}, titles
    comments = {o["comment"]: o for o in res["one_offs"]}
    assert "only in one year" in comments["supplier strike"]["why_not_a_rule"]
    assert "retailer promotion" in comments
    print("ok: one-time decisions are not proposed")


def test_contradicted_habit_is_not_proposed():
    rows = []
    for year in (2025, 2026):  # supplier 5 rejected in the same week twice ...
        for p in (16, 22, 27):
            rows.append((f"{year}-02-1{6 if year == 2026 else 7}", 5, p, 1, 2000, "rejected", None, "winter break"))
    for year in (2024, 2027):  # ... but ordered in that same calendar week in two other years
        for p in (16, 22, 24, 25, 27):
            rows.append((f"{year}-02-1{5 if year == 2027 else 9}", 5, p, 1, 2000, "accepted", 2000, ""))
    res = mine.mine(write_log(rows), mine.DB_PATH)
    assert not res["findings"], [f["title"] for f in res["findings"]]
    print("ok: a habit with many rows against it is not proposed")


if __name__ == "__main__":
    test_kit_log()
    test_one_offs_are_not_rules()
    test_contradicted_habit_is_not_proposed()
    print("all bonus A checks passed")
