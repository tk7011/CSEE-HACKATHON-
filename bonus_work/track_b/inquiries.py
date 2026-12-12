"""Step 2: draft inquiries to the suppliers who could help with a high-risk news item.

Drafts only: nothing is sent anywhere. The addresses are placeholders (the data has no e-mail addresses).

Who gets one, for each product the item exposes:
- the exposed supplier (in the affected country): how much can you deliver this quarter, at what price?
- our other current suppliers of that product: can you deliver more?
- every other supplier: can you offer the product at all (price, minimum, lead time)? Suppliers in the
  affected country are asked too, but marked as unlikely to help.
"""
from __future__ import annotations

from world import World


def draft_inquiries(risks: list[dict], world: World) -> list[dict]:
    asks: dict[int, dict] = {}  # supplier -> {"current": set, "new": set, "items": set}
    for risk in risks:
        if risk["level"] != "high":
            continue
        exposed = {tuple(l) for l in risk["exposed_lanes"]}
        for pid in risk["products"]:
            for sid in world.suppliers:
                a = asks.setdefault(sid, {"exposed": set(), "current": set(), "new": set(), "items": set()})
                a["items"].add(risk["title"])
                if (sid, pid) in exposed:
                    a["exposed"].add(pid)
                elif (sid, pid) in world.lanes:
                    a["current"].add(pid)
                else:
                    a["new"].add(pid)
    drafts = []
    for sid, a in sorted(asks.items()):
        s = world.suppliers[sid]
        affected = s["country"] in {c for r in risks if r["level"] == "high" for c in r["countries"]}
        drafts.append(_draft(sid, s, a, world, affected))
    return drafts


def _names(world: World, pids) -> str:
    names = [world.products[p]["name"] for p in sorted(pids)]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _draft(sid, s, a, world: World, affected: bool) -> dict:
    lines = ["Hello,", ""]
    item = sorted(a["items"])[0]
    if a["exposed"]:
        lines.append(f'we read the news "{item}". You supply us with {_names(world, a["exposed"])}.')
        lines.append("Can you tell us, for the weeks until the end of March:")
        lines.append("- how many units you can deliver to us, per week or in total,")
        lines.append("- whether prices change, and from which order date,")
        lines.append("- anything else we should plan with (pack sizes, closures).")
    if a["current"]:
        lines.append(f'Because of "{item}", we may need more {_names(world, a["current"])} from you this quarter. '
                     "How much more could you deliver per week or month, and do price or minimum quantity change?")
    if a["new"]:
        lead = "Could you also offer" if (a["exposed"] or a["current"]) else (
            f'Because of "{item}", we are looking for more sources. Could you offer us')
        lines.append(f"{lead} {_names(world, a['new'])}? If yes, please tell us the price per unit, "
                     "the minimum order quantity, the lead time and the first week you could take an order.")
    lines += ["", "Please also tell us about any closures in the first quarter.", "", "Best regards", "Planning team"]
    purpose = ("ask about quantities and prices" if a["exposed"] else
               "ask whether they can deliver more" if a["current"] else "ask whether they can offer it")
    return {"supplier": sid, "supplier_name": s["name"], "country": s["country"] or "unknown (missing in data)",
            "to": f"<purchasing contact at {s['name']}>", "subject": _subject(a, world),
            "body": "\n".join(lines), "purpose": purpose,
            "likely_to_help": not affected or bool(a["exposed"]),
            "note": ("same country as the news item: unlikely to have spare supply" if affected and not a["exposed"]
                     else ""),
            "status": "draft (not sent)"}


def _subject(a, world: World) -> str:
    pids = a["exposed"] | a["current"] | a["new"]
    words = {world.products[p]["core"].split()[0] for p in pids}
    return f"{' / '.join(sorted(words))} products: quantities, prices and closures for Q1 2027"
