"""Step 1c: "what if the exposed supplier delivers only part of what we plan?" A scenario, never a rule.

For a risk warning (plan_risk.py) we build a temporary cap: the exposed lanes may deliver at most `share` of the units
the current plan buys there. The service re-solves the active rules plus this cap with the real solver and we compare
the two plans with the kit's checker (cost, lost sales) and by supplier. Nothing is stored: the planner sees what the
shortage would cost and where the volume would come from, then decides whether to ask suppliers (step 2) and, once a
reply gives a real number, approves that rule (step 4).
"""
from __future__ import annotations

import math

from world import World, rules
import checker  # tests/checker.py, on sys.path through shared/rules.py


def scenario_rules(warning: dict, share: float, world: World, orders: list[dict]) -> list[dict]:
    """One `sum_limit` per exposed supplier: its orders of the exposed products in weeks 1-13 at most
    `share` x what the current plan buys from it. Plain contract rules (they pass validate_rule)."""
    exposed = [tuple(l) for l in warning.get("exposed_lanes", [])]  # lanes of the plan the news hits
    out = []
    for sid in sorted({s for s, _ in exposed}):
        pids = sorted({p for s, p in exposed if s == sid})
        planned = sum(o["Quantity"] for o in orders if o["SupplierId"] == sid and o["ProductId"] in pids)
        cap = int(math.floor(planned * share))
        name = world.suppliers[sid]["name"]
        out.append({
            "id": f"S{len(out) + 1}", "type": "sum_limit",
            "scope": {"suppliers": [sid], "products": pids, "warehouses": None, "weeks": list(range(1, 14))},
            "params": {"measure": "quantity", "op": "<=", "value": cap},
            "label": f"Scenario: {name} delivers {share:.0%} ({cap:,} units)",
            "source": {"kind": "scenario", "file": warning["file"], "quote": warning.get("quote") or None,
                       "text": None, "evidence": None},
            "description": f"Scenario only: {name} delivers at most {cap:,} of the {planned:,} planned units.",
        })
    return out


def compare(db_path: str, world: World, warning: dict, before: list[dict], after: list[dict],
            active: list[dict], extra: list[dict]) -> dict:
    """The numbers a planner needs: cost and lost sales before/after, and per product who delivers how much."""
    data = rules.load_data(db_path)
    b = rules.check_plan(db_path, before, active)
    a = rules.check_plan(db_path, after, active + extra)
    lost_b, lost_a = _lost_by_product(data, before), _lost_by_product(data, after)
    pids = [p["product"] for p in warning["products"] if p["units_at_risk"]]
    rows = []
    for pid in pids:
        sellers = sorted({o["SupplierId"] for o in before + after if o["ProductId"] == pid})
        rows.append({
            "product": pid, "name": world.products[pid]["name"],
            "by_supplier": [{"supplier": s, "name": world.suppliers[s]["name"],
                             "before": _units(before, s, pid), "after": _units(after, s, pid)} for s in sellers],
            "lost_sales_before": lost_b.get(pid, 0), "lost_sales_after": lost_a.get(pid, 0),
            "short_weeks_after": sorted(_short_weeks(data, after, pid)),
        })
    return {"cost_before": round(b["cost"], 2), "cost_after": round(a["cost"], 2),
            "cost_delta": round(a["cost"] - b["cost"], 2),
            "lost_sales_before": b["lost_sales_units"], "lost_sales_after": a["lost_sales_units"],
            "follows_rules": bool(a["valid"] and a["all_rules_obeyed"]), "products": rows,
            "text": _text(world, b, a, rows, extra)}


def _units(orders, sid, pid) -> int:
    return sum(o["Quantity"] for o in orders if o["SupplierId"] == sid and o["ProductId"] == pid)


def _simulation(data, orders):
    lines, _ = checker.read_orders(data, orders)
    return checker.simulate(data, lines)


def _lost_by_product(data, orders) -> dict:
    out = {}
    for key, units in _simulation(data, orders)["lost_sales"].items():
        out[key[0]] = out.get(key[0], 0) + units
    return out


def _short_weeks(data, orders, pid) -> set:
    return {key[-1] for key, units in _simulation(data, orders)["lost_sales"].items() if key[0] == pid and units > 0}


def _text(world, b, a, rows, extra) -> str:
    moves = []
    for r in rows:
        gained = [f"{x['name']} +{x['after'] - x['before']:,}" for x in r["by_supplier"] if x["after"] > x["before"]]
        if gained:
            moves.append(f"{r['name']}: {', '.join(gained)}")
    caps = "; ".join(x["label"].removeprefix("Scenario: ") for x in extra)
    lost = a["lost_sales_units"] - b["lost_sales_units"]
    parts = [f"If {caps}: the plan costs {a['cost'] - b['cost']:+,.0f} EUR"]
    parts[0] += (f" and loses {lost:,} more units of sales" if lost > 0 else " with no extra lost sales") + "."
    if moves:
        parts.append("Volume moves to " + "; ".join(moves) + ".")
    short = [f"{r['name']} (weeks {', '.join(map(str, r['short_weeks_after']))})" for r in rows
             if r["lost_sales_after"] > r["lost_sales_before"]]
    if short:
        parts.append("Still short: " + "; ".join(short) + ", where no other supplier can deliver in time.")
    unsure = sorted({x["name"] for r in rows for x in r["by_supplier"] if x["after"] > x["before"]
                     and not world.suppliers[x["supplier"]]["country"]})
    if unsure:
        parts.append(f"Careful: the country of {', '.join(unsure)} is missing in the data, so this plan may lean on a "
                     "supplier that is hit too.")
    parts.append("This is a scenario: nothing was changed.")
    return " ".join(parts)
