"""Step 1b: what a risky news item means for the plan we have *now*, and whom to ask.

news.py says which items are a risk and which (supplier, product) lanes they hit. This module puts numbers on it
with the orders of the current plan (the last approved plan in the service, or the basic plan):

    "Your plan buys 8,219 units of Coconut Chips, Coconut Water and Coconut Milk from Lotavana Foods (Thailand)
     in weeks 1-9, about 12,300 EUR. The news: 'nobody gets the full quantity'."

and ranks the suppliers worth an inquiry, with the reason for each:
    1. the exposed supplier itself: how much will really arrive?
    2. other current sellers of the product outside the affected country: can you deliver more?
    3. suppliers without the product, outside the affected country, that sell the same category: can you offer it?
    4. suppliers in the affected country without the product: unlikely to help (asked last, marked so).
A supplier whose country is missing in the data is never assumed safe: the warning says it is a data gap.

Everything here is computed from the data and the plan; nothing is guessed, and nothing becomes a rule. Rules only
come from the suppliers' replies, and only after the planner approves them.
"""
from __future__ import annotations

import re

from world import World

AT_RISK_LEVELS = ("high", "watch")


def _weeks(weeks: list[int]) -> str:
    """[1, 3, 5] -> 'weeks 1, 3 and 5'; [2, 3, 4, 5] -> 'weeks 2-5'."""
    w = sorted(set(weeks))
    if not w:
        return "no week"
    if len(w) == 1:
        return f"week {w[0]}"
    if w == list(range(w[0], w[-1] + 1)):
        return f"weeks {w[0]}-{w[-1]}"
    return "weeks " + ", ".join(map(str, w[:-1])) + f" and {w[-1]}"


def _names(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _quote(body: str) -> str:
    """The sentence of the news item that says why supply is at risk (shown as evidence)."""
    sentences = re.split(r"(?<=[.!?])\s+", " ".join(body.split()))
    keys = ("ration", "quantity limit", "nobody gets", "below", "shortage", "tight", "higher prices", "raise")
    for key in keys:
        for s in sentences:
            if key in s.lower():
                return s.strip()
    return ""


def warnings(risks: list[dict], world: World, orders: list[dict], plan_name: str, bodies: dict | None = None) -> list[dict]:
    """One warning per risky news item that touches orders of the current plan."""
    out = []
    for risk in risks:
        if risk["level"] not in AT_RISK_LEVELS:
            continue
        if not risk["products"]:
            w = _indirect_warning(risk, world, orders, plan_name) if risk.get("indirect") else None
        else:
            w = _warning(risk, world, orders, plan_name, (bodies or {}).get(risk["file"], ""))
        if w:
            out.append(w)
    return out


def _warning(risk: dict, world: World, orders: list[dict], plan_name: str, body: str) -> dict | None:
    exposed = {tuple(l) for l in risk["exposed_lanes"]}
    countries = set(risk["countries"])
    products = risk["products"]
    lines = [o for o in orders if o["ProductId"] in products]
    hit = [o for o in lines if (o["SupplierId"], o["ProductId"]) in exposed]
    unknown = [o for o in lines if not world.suppliers[o["SupplierId"]]["country"]]
    per_product = []
    for pid in products:
        mine = [o for o in lines if o["ProductId"] == pid]
        risky = [o for o in hit if o["ProductId"] == pid]
        per_product.append({
            "product": pid, "name": world.products[pid]["name"],
            "demand_13w": world.forecast.get(pid, 0),
            "plan_units": sum(o["Quantity"] for o in mine),
            "units_at_risk": sum(o["Quantity"] for o in risky),
            "weeks_at_risk": sorted({o["OrderWeek"] for o in risky}),
            "alternatives": _alternatives(pid, world, countries, exposed, orders),
        })
    units = sum(o["Quantity"] for o in hit)
    value = sum(o["Quantity"] * world.lanes[(o["SupplierId"], o["ProductId"])]["price"] for o in hit)
    total = sum(o["Quantity"] for o in lines)
    suppliers = sorted({world.suppliers[o["SupplierId"]]["name"] + f" ({world.suppliers[o['SupplierId']]['country']})"
                        for o in hit})
    quote = _quote(body)
    if hit and risk["level"] == "watch":
        names = _names([p["name"] for p in per_product if p["units_at_risk"]])
        m = re.search(r", but (.*?)\. No rule", risk["summary"])
        why = (m.group(1) if m else "the news gives no limit inside weeks 1-13") + "; no rule needed now."
        text = (f"{risk['title']}: {plan_name} buys {units:,} units of {names} from {_names(suppliers)} in "
                f"{_weeks([o['OrderWeek'] for o in hit])}, about {value:,.0f} EUR. Not at risk inside this plan: "
                f"{why}")
    elif hit:
        names = _names([p["name"] for p in per_product if p["units_at_risk"]])
        text = (f"{risk['title']}: {plan_name} buys {units:,} units of {names} from {_names(suppliers)} in "
                f"{_weeks([o['OrderWeek'] for o in hit])}, about {value:,.0f} EUR. That is {units / total:.0%} of "
                f"what the plan buys of these products, and the news says supply from there is at risk.")
    elif risk["level"] == "high":
        text = (f"{risk['title']}: {plan_name} buys none of the exposed products from the affected region right now, "
                f"so nothing in it is at risk today. Watch it if a rule moves orders there.")
    else:
        return None
    if unknown:
        gap = sorted({world.suppliers[o["SupplierId"]]["name"] for o in unknown})
        text += (f" Data gap: the country of {_names(gap)} is missing, so we cannot tell whether "
                 f"{sum(o['Quantity'] for o in unknown):,} more units are exposed.")
    if quote and risk["level"] == "high":
        text += f' The news: "{quote}"'
    return {"file": risk["file"], "title": risk["title"], "level": risk["level"], "plan": plan_name,
            "units_at_risk": units, "value_at_risk_eur": round(value, 2), "share_of_plan": round(units / total, 3) if total else 0,
            "weeks_at_risk": sorted({o["OrderWeek"] for o in hit}), "products": per_product, "quote": quote,
            "exposed_lanes": sorted({(o["SupplierId"], o["ProductId"]) for o in hit}),
            "data_gaps": sorted({world.suppliers[o["SupplierId"]]["name"] for o in unknown}),
            "text": text, "ask": whom_to_ask(risk, world)}


def _alternatives(pid: int, world: World, countries: set, exposed: set, orders: list[dict]) -> list[dict]:
    """Other sellers of the product in the data, with what the planner needs to judge them."""
    out = []
    for sid in world.sellers(pid):
        if (sid, pid) in exposed:
            continue
        lane, s = world.lanes[(sid, pid)], world.suppliers[sid]
        out.append({"supplier": sid, "name": s["name"], "country": s["country"] or "country missing in data",
                    "affected": s["country"] in countries, "price": lane["price"], "moq": lane["moq"],
                    "lead_weeks": lane["lead"],
                    "first_arrival_week": (1 + lane["lead"]) if lane["lead"] else None,
                    "plan_units": sum(o["Quantity"] for o in orders if o["SupplierId"] == sid and o["ProductId"] == pid)})
    return out


def whom_to_ask(risk: dict, world: World) -> list[dict]:
    """Every supplier, ranked by how likely they can help with this item, each with the reason."""
    exposed = {tuple(l) for l in risk["exposed_lanes"]}
    countries = set(risk["countries"])
    cats = {world.products[p]["category"] for p in risk["products"]}
    ranked = []
    for sid, s in world.suppliers.items():
        own = [p for p in risk["products"] if (sid, p) in world.lanes]
        hit = [p for p in own if (sid, p) in exposed]
        sells_cat = any(world.products[p]["category"] in cats for (x, p) in world.lanes if x == sid)
        affected = s["country"] in countries
        unknown = not s["country"]
        if hit:
            rank, why = 1, f"supplies {_names([world.products[p]['name'] for p in hit])} from the affected region: how much will arrive?"
        elif own and not affected:
            rank, why = 2, f"already sells us {_names([world.products[p]['name'] for p in own])}: can they deliver more?"
        elif not affected and sells_cat:
            rank, why = 3, "sells us products of the same category: could they offer the exposed products?"
        elif not affected:
            rank, why = 3.5, "outside the affected region, but sells nothing similar: a long shot"
        else:
            rank, why = 4, "in the affected region itself: unlikely to have spare supply"
        if unknown:
            why += " (its country is missing in the data, so we cannot rule out that it is affected)"
        ranked.append({"supplier": sid, "name": s["name"], "rank": rank, "why": why})
    return sorted(ranked, key=lambda r: (r["rank"], r["name"]))


def _indirect_warning(risk: dict, world: World, orders: list[dict], plan_name: str) -> dict | None:
    """An item that touches an input of our products (exposure.py): which orders of the plan buy those products,
    from whom. No units are 'at risk' (the item gives no quantity): this is a price watch with a reason."""
    def touched(o: dict) -> bool:
        for link in risk["indirect"]:
            if o["ProductId"] not in link["products"]:
                continue
            # A transport route only touches what comes from its countries (Thai coconut water, not Spanish).
            # A supplier with no country in the data is kept, and named as a data gap below.
            country = world.suppliers[o["SupplierId"]]["country"]
            if "countries" not in link or country is None or country in link["countries"]:
                return True
        return False
    lines = [o for o in orders if touched(o)]
    if not lines:
        return None
    no_country = sorted({world.suppliers[o["SupplierId"]]["name"] for o in lines
                         if world.suppliers[o["SupplierId"]]["country"] is None
                         and any("countries" in link for link in risk["indirect"])})
    units = sum(o["Quantity"] for o in lines)
    value = sum(o["Quantity"] * world.lanes[(o["SupplierId"], o["ProductId"])]["price"] for o in lines)
    by = sorted({(world.products[o["ProductId"]]["name"], world.suppliers[o["SupplierId"]]["name"]) for o in lines})
    link = risk["indirect"][0]
    text = (f"{risk['title']} (indirect, via {link['input']}): {plan_name} buys {units:,} units of "
            f"{_names(sorted({n for n, _ in by}))} ({_names([f'{n} from {s}' for n, s in by])}) in "
            f"{_weeks([o['OrderWeek'] for o in lines])}, about {value:,.0f} EUR. The news gives no quantity or price "
            f'for these, so no rule: ask the suppliers whether their prices will move. Evidence: "{link["sentence"]}"')
    if no_country:
        text += (f" {_names(no_country)} has no country in our data, so it is included in case its goods use this "
                 "route (data gap).")
    ask = [{"supplier": sid, "name": world.suppliers[sid]["name"], "rank": 2,
            "why": f"sells us {_names(sorted({world.products[o['ProductId']]['name'] for o in lines if o['SupplierId'] == sid}))}: "
                   f"will {link['input']} prices change their price this quarter?"}
           for sid in sorted({o["SupplierId"] for o in lines})]
    return {"file": risk["file"], "title": risk["title"], "level": risk["level"], "plan": plan_name, "indirect": True,
            "units_at_risk": 0, "units_exposed": units, "value_exposed_eur": round(value, 2), "share_of_plan": 0,
            "weeks_at_risk": [], "products": [], "quote": link["sentence"], "exposed_lanes": [],
            "data_gaps": [f"{n}: country missing" for n in no_country], "text": text, "ask": ask}
