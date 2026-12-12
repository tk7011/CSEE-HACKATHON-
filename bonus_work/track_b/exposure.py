"""Indirect news: a news item that names an *input* of our products, not the products themselves (slice 5).

Example from the kit: "Cocoa price reaches a new record ... Chocolate makers have started ... to use more nuts and
fillings." We sell no chocolate, but more demand for nuts can raise the price of Cashew Mix and Peanut Butter.

The links come from data/exposure_map.json: what each product is made of and packed in, and the words that name each
input. It is the company profile, stored as data and reviewed by a person, so a new link is an edit to that file,
never a code change. We go one hop only (news -> input -> our product): further hops would flag almost everything.
Every link keeps the sentence it was found in, so the planner sees why, and an indirect link never becomes a rule by
itself; at most it puts the item on "watch" and suggests whom to ask.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from world import World

MAP_FILE = Path(__file__).resolve().parent / "data" / "exposure_map.json"


@lru_cache(maxsize=1)
def load_map(path: str = str(MAP_FILE)) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _sentences(body: str) -> list[str]:
    text = " ".join(line.strip() for line in body.splitlines() if line.strip() and not line.startswith(("#", "*")))
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def links(body: str, world: World, direct: list[int], emap: dict | None = None) -> list[dict]:
    """[{input, products, sentence, via}] for each input the item names, leaving out products it names directly."""
    emap = emap or load_map()
    users: dict[str, list[int]] = {}
    for pid, p in emap["products"].items():
        for inp in p.get("inputs", []) + p.get("packaging", []):
            users.setdefault(inp, []).append(int(pid))
    for country, inputs in emap.get("routes", {}).items():  # a route hits what we buy from that country
        bought = sorted({p for (s, p) in world.lanes if world.suppliers[s]["country"] == country})
        for inp in inputs:
            users.setdefault(inp, [])
            users[inp] = sorted(set(users[inp]) | set(bought))
    out, seen = [], set()
    for sentence in _sentences(body):
        low = sentence.lower()
        for inp, words in emap["inputs"].items():
            if inp in seen or not any(re.search(r"\b" + re.escape(w) + r"\b", low) for w in words):
                continue
            products = [p for p in users.get(inp, []) if p not in direct and p in world.products]
            if products:
                seen.add(inp)
                routes = {i for v in emap.get("routes", {}).values() for i in v}
                via = ("transport route" if inp in routes else
                       "packaging" if all(inp in emap["products"][str(p)].get("packaging", []) for p in products)
                       else "ingredient")
                link = {"input": inp, "products": sorted(products), "sentence": sentence, "via": via}
                if via == "transport route":  # only goods bought from these countries travel this route
                    link["countries"] = sorted(c for c, v in emap["routes"].items() if inp in v)
                out.append(link)
    return out


def chain_text(title: str, link: dict, world: World) -> str:
    names = [world.products[p]["name"] for p in link["products"]]
    shown = ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")
    return f'{title} -> {link["input"]} ({link["via"]}) -> {shown}. Evidence: "{link["sentence"]}"'
