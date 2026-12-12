"""Step 1: which news items are a risk for this company's purchase plan, and why.

Deterministic assessment (works offline). For each item we look for four kinds of evidence and combine
them into a level; the reasons are kept so the planner sees *why*:

1. exposure: does the item name one of our products (or its raw material) or one of our retailers?
2. origin: does it name a country one of our suppliers of those products is in?
3. impact: does it talk about less supply (harvest down, ration, quantity limits) or higher prices?
4. timing: does the effect fall inside the plan (weeks 1-13 = 4 Jan to 4 Apr 2027) or after it?

Levels: high (act now: ask suppliers), watch (affects us, but outside the plan or with no number to plan
with), none (not about our products, suppliers or customers).
"""
from __future__ import annotations

import re
from datetime import date

import exposure as indirect_links
from world import COUNTRY_WORDS, World, rules

PLAN_END = rules.PLANNING_START.replace(month=4, day=4)  # Sunday of week 13

SUPPLY_WORDS = ["harvest", "drought", "ration", "quantity limit", "shortage", "tight", "below", "cuts",
                "nobody gets the full quantity", "low stocks", "weak harvest", "delay", "delays", "delayed",
                "takes longer", "weeks longer", "strike", "closed", "fails", "failed", "disruption"]
PRICE_WORDS = ["higher prices", "raise", "price", "prices", "record", "cost", "costs", "rates", "doubled",
               "more expensive", "surcharge"]
REASSURING = ["not at risk", "are covered", "sufficient", "normal harvest"]
MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july",
                                       "august", "september", "october", "november", "december"], 1)}


def _found(words: list[str], low: str) -> list[str]:
    return [w for w in words if re.search(r"\b" + re.escape(w) + r"\b", low)]


def _timing(low: str) -> dict:
    """When does the effect start? Years after 2027 and month names after March are outside the plan."""
    years = [int(y) for y in re.findall(r"\b(20\d\d)\b", low) if int(y) > 2027]
    # "from February" (a start), not "from August to November" (a past period). The items are from January
    # 2027, so a start in August-December would be next winter: we only read starts that are not ranges.
    starts = [m for m in re.findall(r"\bfrom (january|february|march|april|may|june|july|august|september|"
                                    r"october|november|december)\b(?! to)", low)]
    if not starts and ("first quarter" in low or "q1" in low):
        starts.append("january")  # "in the first quarter" with no later start: the whole plan
    if years:
        return {"inside": False, "note": f"the effect starts in {min(years)}, years after this plan (weeks 1-13 of 2027)"}
    if starts:
        first = min(starts, key=lambda m: MONTHS[m])
        month = MONTHS[first]
        # README: a week belongs to the month of its Monday; March = weeks 9-13, so April has no plan week.
        if month >= 4:
            return {"inside": False, "note": f"the effect starts in {first.title()}, after the last plan week "
                                              f"(week 13 belongs to March)"}
        weeks = rules.MONTH_WEEKS.get(month, [])
        return {"inside": True, "note": f"from {first.title()} = week {weeks[0]} on" if weeks else ""}
    return {"inside": True, "note": "no date given: treated as now"}


def assess(doc, world: World) -> dict:
    low = doc.body.lower()
    products = world.product_ids_in(doc.body)
    # "coconut water, coconut milk and coconut snacks" / "coconut harvest": a raw material word that is the
    # first word of product names counts as exposure of all those products.
    for word in {p["core"].split()[0].lower() for p in world.products.values()}:
        if len(word) > 3 and re.search(r"\b" + re.escape(word) + r"\b", low):
            products += [pid for pid, p in world.products.items() if p["core"].lower().startswith(word + " ")]
    products = sorted(set(products))
    retailers = [rid for rid, r in world.retailers.items() if r["name"].lower() in low]
    countries = [c for c, words in COUNTRY_WORDS.items() if _found(words, low)]
    supply, price, calm = _found(SUPPLY_WORDS, low), _found(PRICE_WORDS, low), _found(REASSURING, low)
    timing = _timing(low)

    exposed_lanes = []  # (supplier, product) lanes whose supplier sits in a country the item names
    for pid in products:
        for sid in world.sellers(pid):
            if world.suppliers[sid]["country"] in countries:
                exposed_lanes.append((sid, pid))

    unknown = sorted({world.suppliers[s]["name"] for pid in products for s in world.sellers(pid)
                      if not world.suppliers[s]["country"]})
    reasons = []
    if products:
        reasons.append("names our products " + ", ".join(world.products[p]["name"] for p in products))
    if retailers:
        reasons.append("names our retailer " + ", ".join(world.retailers[r]["name"] for r in retailers))
    if exposed_lanes:
        names = sorted({world.suppliers[s]["name"] + f" ({world.suppliers[s]['country']})" for s, _ in exposed_lanes})
        reasons.append("hits the country of our supplier(s) " + ", ".join(names))
    if unknown:
        reasons.append("data gap: the country of " + ", ".join(unknown) + " is missing, so we cannot tell if it is hit")
    if supply:
        reasons.append("less supply: " + ", ".join(supply[:4]))
    if price:
        reasons.append("price pressure")
    if calm:
        reasons.append("but: " + ", ".join(calm))
    reasons.append("timing: " + timing["note"])

    # One hop further (exposure.py): inputs of our products that the item names, e.g. "more nuts" -> Cashew Mix.
    indirect = indirect_links.links(doc.body, world, products)
    for link in indirect:
        reasons.append("indirect: " + indirect_links.chain_text(doc.title, link, world))

    if exposed_lanes and supply and timing["inside"]:
        level = "high"
    elif (products or retailers) and (supply or price or retailers):
        level = "watch"
    else:
        level = "none"
    if level == "high" and calm and not _found(["ration", "quantity limit"], low):
        level = "watch"
    if level == "none" and indirect and (supply or price) and timing["inside"]:
        level = "watch"  # indirect + less supply or higher prices inside the plan: watch, never high (no number yet)

    exposure = _exposure(products, exposed_lanes, world) if level != "none" else {}
    return {"file": doc.name, "title": doc.title, "source": doc.source, "date": doc.date, "level": level,
            "products": products, "retailers": retailers, "countries": countries,
            "exposed_lanes": [list(l) for l in exposed_lanes], "reasons": reasons,
            "summary": _summary(level, doc, world, products, retailers, exposed_lanes, timing, indirect),
            "indirect": indirect,
            "exposure": exposure, "by": "rules"}


def _exposure(products, lanes, world: World) -> dict:
    """How much of the basic plan depends on the exposed lanes (numbers the planner can weigh)."""
    out = {}
    for pid in products:
        demand = world.forecast.get(pid, 0)
        planned = [o for o in world.basic_orders if o["ProductId"] == pid]
        total = sum(o["Quantity"] for o in planned)
        at_risk = sum(o["Quantity"] for o in planned if [o["SupplierId"], pid] in [list(l) for l in lanes])
        out[pid] = {"demand_13w": demand, "basic_plan_units": total, "units_from_exposed_suppliers": at_risk,
                    "sellers": [world.suppliers[s]["name"] for s in world.sellers(pid)]}
    return out


def _summary(level, doc, world, products, retailers, lanes, timing, indirect=()) -> str:
    names = ", ".join(world.products[p]["name"] for p in products)
    if indirect and not products and not retailers:
        what = "; ".join(f"{l['input']} -> " + ", ".join(world.products[p]["name"] for p in l["products"][:4])
                         + (" ..." if len(l["products"]) > 4 else "") for l in indirect)
        if level == "watch":
            return (f"Watch (indirect): {doc.title}. It names none of our products, but it touches an input of them "
                    f"({what}). Prices may move; no number to plan with yet, so no rule. Ask the suppliers.")
        return (f"Not relevant for this plan: {doc.title}. It touches an input of our products ({what}), but "
                f"{timing['note'] if not timing['inside'] else 'it reports no less supply and no price change'}.")
    if level == "high":
        sup = sorted({world.suppliers[s]["name"] for s, _ in lanes})
        return (f"Risk: {doc.title}. We buy {names} and {', '.join(sup)} supplies them from the affected region. "
                f"Expect quantity limits and higher prices inside this plan. Ask the suppliers now.")
    if level == "watch":
        if retailers and not products:
            return (f"Watch: {doc.title}. It concerns our retailer {', '.join(world.retailers[r]['name'] for r in retailers)}, "
                    f"but gives no number we could plan with. No rule.")
        return f"Watch: {doc.title}. It concerns {names}, but {timing['note']}. No rule for this plan; keep an eye on it."
    return f"Not relevant: {doc.title}. It names none of our products, suppliers or retailers."


def assess_all(docs, world: World) -> list[dict]:
    order = {"high": 0, "watch": 1, "none": 2}
    return sorted((assess(d, world) for d in docs), key=lambda a: (order[a["level"]], a["file"]))
