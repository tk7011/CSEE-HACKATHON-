"""The small fixed world of bonus track B: the company's data (db.sqlite), the news items and the
prepared supplier replies (bonus/b_external_signal/ of the organisers' kit).

Paths can be moved with environment variables, because the kit folder leaves the repository before we
publish (AGENTS.md): TRACK_B_DIR (folder with news/ and supplier_replies/) and DB_PATH.
"""
from __future__ import annotations

import glob
import json
import os
import re
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "shared"))
import rules  # noqa: E402  (shared/rules.py: calendar helpers, validate_rule, describe)

SIGNAL_DIR = Path(os.environ.get("TRACK_B_DIR", REPO / "bonus" / "b_external_signal"))
DB_PATH = Path(os.environ.get("DB_PATH", REPO / "data" / "db.sqlite"))

# Country spellings, adjectives and regions that point at the same country. "TH" is how db.sqlite spells
# Siamelle's country (a known data quirk), so we normalise it instead of trusting the raw value.
COUNTRY_WORDS = {
    "Thailand": ["thailand", "thai", "th", "bangkok"],
    "Spain": ["spain", "spanish", "andalusia", "seville", "valencia"],
    "Germany": ["germany", "german", "wiesbaden", "munich", "hamburg"],
    "Poland": ["poland", "polish"],
    "Vietnam": ["vietnam", "vietnamese"],
    "Philippines": ["philippines", "philippine"],
    "West Africa": ["west africa", "ivory coast", "ghana"],
}


def normal_country(raw: str | None) -> str | None:
    if not raw:
        return None
    low = raw.strip().lower()
    for country, words in COUNTRY_WORDS.items():
        if low in words:
            return country
    return raw.strip()


@dataclass
class World:
    products: dict = field(default_factory=dict)    # id -> {name, core, category}
    suppliers: dict = field(default_factory=dict)   # id -> {name, country, country_raw}
    lanes: dict = field(default_factory=dict)       # (supplier, product) -> {price, lead, moq}
    retailers: dict = field(default_factory=dict)   # id -> {name, warehouse}
    warehouses: dict = field(default_factory=dict)  # id -> name
    forecast: dict = field(default_factory=dict)    # product -> 13-week total
    basic_orders: list = field(default_factory=list)  # the basic plan (service cache), if there

    def product_ids_in(self, text: str) -> list[int]:
        """Products named in a text. A product is named by its name without the size ("Coconut Milk") or
        by the last word of that name when it is distinctive ("passata")."""
        low = text.lower()
        found = []
        for pid, p in self.products.items():
            core = p["core"].lower()
            if re.search(r"\b" + re.escape(core) + r"\b", low):
                found.append((low.find(core), pid))
        return [pid for _, pid in sorted(found)]

    def supplier_of_reply(self, sender: str) -> int | None:
        low = sender.lower()
        for sid, s in self.suppliers.items():
            first = s["name"].split()[0].lower()
            if first in low:
                return sid
        return None

    def sellers(self, pid: int) -> list[int]:
        return sorted(s for (s, p) in self.lanes if p == pid)


def core_name(name: str) -> str:
    """'Coconut Milk 400 ml' -> 'Coconut Milk' (drop the size and pack words)."""
    return re.sub(r"\s+\d[\d.,]*\s*(g|kg|ml|l|-pack|pack)\b.*$", "", name, flags=re.I).strip()


def load_world(db_path: Path | str = DB_PATH) -> World:
    con = sqlite3.connect(str(db_path))
    w = World()
    for pid, name, cat in con.execute("SELECT Id, Name, Category FROM Product"):
        w.products[pid] = {"name": name, "core": core_name(name), "category": cat}
    for sid, name, country in con.execute("SELECT Id, Name, Country FROM Supplier"):
        w.suppliers[sid] = {"name": name, "country": normal_country(country), "country_raw": country}
    for s, p, price, lead, moq in con.execute(
            "SELECT SupplierId, ProductId, Price, LeadTimeWeeks, MinOrderQuantity FROM Supplier_Product"):
        w.lanes[(s, p)] = {"price": price, "lead": lead, "moq": moq}
    for rid, name, wh in con.execute("SELECT Id, Name, WarehouseId FROM Retailer"):
        w.retailers[rid] = {"name": name, "warehouse": wh}
    for wid, name in con.execute("SELECT Id, Name FROM Warehouse"):
        w.warehouses[wid] = name
    for pid, total in con.execute("SELECT ProductId, SUM(Quantity) FROM Forecast GROUP BY ProductId"):
        w.forecast[pid] = total
    con.close()
    cache = sorted(glob.glob(str(REPO / "service" / "cache" / "basic_plan_*.json")))
    if cache:
        try:
            w.basic_orders = json.load(open(cache[-1])).get("orders", [])
        except Exception:
            w.basic_orders = []
    return w


@dataclass
class Document:
    name: str      # file name
    title: str
    source: str    # newspaper or sender
    date: str      # as written
    body: str      # the full text


def load_news(folder: Path | None = None) -> list[Document]:
    folder = Path(folder or SIGNAL_DIR / "news")
    docs = []
    for path in sorted(folder.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        title = next((l[2:].strip() for l in text.splitlines() if l.startswith("# ")), path.stem)
        byline = re.search(r"^\*(.+?),\s*(.+?)\*$", text, flags=re.M)
        docs.append(Document(path.name, title, byline.group(1) if byline else "",
                             byline.group(2) if byline else "", text))
    return docs


def load_replies(folder: Path | None = None) -> list[Document]:
    folder = Path(folder or SIGNAL_DIR / "supplier_replies")
    docs = []
    for path in sorted(folder.glob("*.txt")):
        text = path.read_text(encoding="utf-8")
        sender = re.search(r"^From:\s*(.+)$", text, flags=re.M)
        subject = re.search(r"^Subject:\s*(.+)$", text, flags=re.M)
        body = text.split("\n\n", 1)[1] if "\n\n" in text else text
        docs.append(Document(path.name, subject.group(1).strip() if subject else path.stem,
                             sender.group(1).strip() if sender else "", "", body))
    return docs
