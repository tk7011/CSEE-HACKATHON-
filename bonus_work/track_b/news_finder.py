"""The news finder: search real news for what matters to *this* company, then run the usual risk check on it.

    python bonus_work/track_b/news_finder.py --queries          # the search terms built from the data, no network
    python bonus_work/track_b/news_finder.py --fetch            # search now (about a minute) and save data/found_news.json
    python bonus_work/track_b/news_finder.py --refilter         # apply data/noise_rules.json to the saved snapshot
    python bonus_work/track_b/news_finder.py --source gdelt     # GDELT instead of Google News' RSS feed (strict rate limit)

1. Search terms come from the company's own data, never from code: each supplier's country x what the products bought
   there are made of (data/exposure_map.json), weighted by what the plan spends there, plus "<input> prices" for the
   inputs with the most spend and the transport routes of those countries. A company with only Tunisian suppliers
   gets searches about Tunisia; an international one gets one per country and ingredient. A supplier without a
   country in the data gets no country search (and the warning says so: it is a data gap).
2. Headlines come from a free, keyless news service: Google News' public RSS search feed (default) or GDELT's DOC API
   (GDELT allows one call per 5 s per address and answers 429 when it is busy, so it is the second choice).
   No scraping. Every call has a short timeout; a failed query is skipped and reported, never fatal.
3. Code drops duplicates (same normalised title), items older than `max_age_days`, and noise (data/noise_rules.json:
   directory and price-chart pages, off-topic stories, nuts we don't buy, freight routes that don't reach Europe).
   Dropped items stay in the snapshot under "dropped" with their reason.
4. Each item goes through the same assessment as the kit's news (news.assess, plus the OpenAI judge when a key is
   set), so found news gets the same warnings, scenarios and inquiries.
5. The result is saved to data/found_news.json, so the demo works offline with a snapshot. The kit's six news items
   stay the default, and none of this runs in the graded calls.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import exposure  # noqa: E402
import news  # noqa: E402
from world import Document, World, load_world  # noqa: E402

SNAPSHOT = Path(__file__).resolve().parent / "data" / "found_news.json"
NOISE_FILE = Path(__file__).resolve().parent / "data" / "noise_rules.json"
GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"
RSS = "https://news.google.com/rss/search"
TIMEOUT_S = 10
USER_AGENT = "supply-plan-news-finder/1.0"


# ---------------------------------------------------------------- 1. search terms from the data

def queries(world: World, orders: list[dict] | None = None, limit: int = 12, emap: dict | None = None) -> list[dict]:
    """[{q, why, weight}] most important first. weight = EUR the plan spends on what the query is about."""
    emap = emap or exposure.load_map()
    orders = orders if orders is not None else world.basic_orders
    spend: dict[tuple, float] = {}  # (country, input) -> EUR
    input_spend: dict[str, float] = {}
    for o in orders:
        lane = world.lanes.get((o["SupplierId"], o["ProductId"]))
        country = world.suppliers[o["SupplierId"]]["country"]
        prod = emap["products"].get(str(o["ProductId"]), {})
        if not lane:
            continue
        eur = o["Quantity"] * lane["price"]
        for k, inp in enumerate(prod.get("inputs", [])):
            # The first input is the main one (coconut in Coconut Water); the others (oil, sugar) count less.
            share = 1.0 if k == 0 else 0.25
            input_spend[inp] = input_spend.get(inp, 0) + eur * share
            if country and k == 0:  # "<main input> <country>": where the harvest or the factory is
                spend[(country, inp)] = spend.get((country, inp), 0) + eur
    out = []
    for (country, inp), eur in spend.items():
        if inp in ("plastic packaging", "pulp and paper", "fragrance", "surfactants"):
            continue  # industrial inputs: searched below by price, not by country (too broad per country)
        word = emap["inputs"][inp][0]
        out.append({"q": f"{word} {country}", "why": f"we buy products made of {inp} from {country}", "weight": eur})
    for inp, eur in sorted(input_spend.items(), key=lambda kv: -kv[1])[:4]:
        out.append({"q": f"{emap['inputs'][inp][0]} prices", "why": f"{inp} is in products worth {eur:,.0f} EUR of the plan",
                    "weight": eur * 0.5})
    for country, inputs in emap.get("routes", {}).items():
        eur = sum(v for (c, _), v in spend.items() if c == country)
        if eur:
            for inp in inputs:
                out.append({"q": emap["inputs"][inp][0] + " Europe", "why": f"goods from {country} come by {inp}",
                            "weight": eur * 0.3})
    seen, ranked = set(), []
    for item in sorted(out, key=lambda x: -x["weight"]):
        if item["q"].lower() not in seen:
            seen.add(item["q"].lower())
            ranked.append(dict(item, weight=round(item["weight"], 2)))
    return ranked[:limit]


# ---------------------------------------------------------------- 2. fetch

def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        return resp.read()


GDELT_GAP_S = 5.5  # GDELT asks for at most one request every 5 seconds; faster calls get a text error, not JSON
_last_gdelt = [0.0]


def fetch_gdelt(q: str, days: int, max_items: int = 8) -> list[dict]:
    url = GDELT + "?" + urllib.parse.urlencode({"query": f"{q} sourcelang:english", "mode": "artlist",
                                                "format": "json", "maxrecords": max_items, "timespan": f"{days}d",
                                                "sort": "hybridrel"})
    for attempt in range(2):
        wait = GDELT_GAP_S - (time.monotonic() - _last_gdelt[0])
        if wait > 0:
            time.sleep(wait)
        raw = _get(url)
        _last_gdelt[0] = time.monotonic()
        try:
            return parse_gdelt(raw)
        except ValueError:  # "Please limit requests..." or another text answer: wait and try once more
            if attempt:
                raise ValueError(f"GDELT answered: {raw[:120].decode('utf-8', 'replace').strip()}")
            time.sleep(GDELT_GAP_S)
    return []


def parse_gdelt(raw: bytes) -> list[dict]:
    data = json.loads(raw.decode("utf-8", "replace") or "{}")
    out = []
    for a in data.get("articles", []):
        when = a.get("seendate", "")  # 20261210T081500Z
        try:
            date = datetime.strptime(when, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        except ValueError:
            date = None
        out.append({"title": (a.get("title") or "").strip(), "url": a.get("url", ""), "source": a.get("domain", ""),
                    "date": date.isoformat() if date else "", "text": ""})
    return out


def fetch_rss(q: str, days: int, max_items: int = 8) -> list[dict]:
    url = RSS + "?" + urllib.parse.urlencode({"q": f"{q} when:{days}d", "hl": "en-US", "gl": "US", "ceid": "US:en"})
    return parse_rss(_get(url))[:max_items]


def parse_rss(raw: bytes) -> list[dict]:
    out = []
    for item in ET.fromstring(raw).iter("item"):
        title = (item.findtext("title") or "").strip()
        source = (item.findtext("source") or "").strip()
        if source and title.endswith(" - " + source):
            title = title[: -len(source) - 3]
        try:
            date = datetime.strptime(item.findtext("pubDate") or "", "%a, %d %b %Y %H:%M:%S %Z").replace(tzinfo=timezone.utc)
        except ValueError:
            date = None
        desc = re.sub(r"<[^>]+>", " ", item.findtext("description") or "")
        out.append({"title": title, "url": item.findtext("link") or "", "source": source,
                    "date": date.isoformat() if date else "", "text": " ".join(desc.split())})
    return out


# ---------------------------------------------------------------- 3. clean, 4. assess

def _norm(title: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", title.lower()).strip()


def clean(items: list[dict], max_age_days: int, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    seen, out = set(), []
    for it in items:
        key = _norm(it["title"])
        if not key or key in seen:
            continue
        if it.get("date"):
            try:
                if now - datetime.fromisoformat(it["date"]) > timedelta(days=max_age_days):
                    continue
            except ValueError:
                pass
        seen.add(key)
        out.append(it)
    return out


def _has(text: str, word: str) -> bool:
    return re.search(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", text) is not None


def noise_reason(item: dict, emap: dict, rules: dict) -> str | None:
    """Why this headline is not supply news, or None to keep it. Title only: snippets often list other stories."""
    title = item["title"].lower()
    pt = rules.get("page_types", {})
    if any(re.search(p, title) for p in pt.get("patterns", [])):
        return pt.get("why", "not a news event")
    ot = rules.get("off_topic", {})
    if any(_has(title, w) for w in ot.get("words", [])):
        return ot.get("why", "off topic")
    for inp, rule in rules.get("inputs", {}).items():
        if any(_has(title, w) for w in rule.get("keep_if", [])):
            continue  # names the kind we buy (cashew), even if it also names another (almond)
        if any(_has(title, w) for w in rule.get("drop_if", [])):
            return rule["why"]  # names only a look-alike we don't buy (walnut, areca nut)
        about = any(_has(title, w) for w in emap["inputs"].get(inp, []))
        if about and rule.get("require") and not any(_has(title, w) for w in rule["require"]):
            return rule["why"]
    return None


def drop_noise(items: list[dict], emap: dict | None = None, rules: dict | None = None) -> tuple[list[dict], list[dict]]:
    """(kept, dropped); each dropped item carries `why`."""
    emap = emap or exposure.load_map()
    rules = rules if rules is not None else json.loads(NOISE_FILE.read_text(encoding="utf-8"))
    kept, dropped = [], []
    for it in items:
        why = noise_reason(it, emap, rules)
        if why:
            dropped.append({"title": it["title"], "url": it.get("url", ""), "query": it.get("query", ""), "why": why})
        else:
            kept.append(it)
    return kept, dropped


def assess(items: list[dict], world: World, use_llm: bool = False) -> list[dict]:
    """news.assess on each found item (title + snippet), best first; the OpenAI judge only adds when a key is set."""
    import track_b_llm as llm
    order = {"high": 0, "watch": 1, "none": 2}
    out = []
    for i, it in enumerate(items):
        doc = Document(f"found-{i + 1:02d}", it["title"], it["source"], it["date"][:10],
                       f"# {it['title']}\n\n{it['title']}. {it.get('text', '')}")
        a = news.assess(doc, world)
        if use_llm and llm.available():
            try:
                a.update(llm.assess_news(doc, world), by="openai")
            except Exception as error:  # keep the rule-based reading
                a["notes"] = f"OpenAI failed ({error}); rule-based reading kept"
        a.update(url=it["url"], query=it.get("query", ""), found=True)
        out.append(a)
    return sorted(out, key=lambda a: (order.get(a["level"], 3), a["file"]))


def find(world: World | None = None, source: str = "rss", days: int = 14, limit: int = 12,
         use_llm: bool = False, fetcher=None) -> dict:
    """Search, clean, assess, save. `fetcher(q, days)` can be passed in (tests use recorded answers)."""
    world = world or load_world()
    qs = queries(world, limit=limit)
    fetcher = fetcher or {"gdelt": fetch_gdelt, "rss": fetch_rss}[source]
    items, errors = [], []
    for q in qs:
        try:
            got = fetcher(q["q"], days)
        except Exception as error:  # one failed query never stops the search
            errors.append(f"{q['q']}: {error}")
            continue
        items += [dict(it, query=q["q"]) for it in got]
        if fetcher is fetch_rss:
            time.sleep(1)  # be polite (GDELT paces itself in fetch_gdelt)
    cleaned, dropped = drop_noise(clean(items, max_age_days=days))
    result = {"searched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "source": source,
              "days": days, "queries": qs, "fetched": len(items), "kept": len(cleaned), "errors": errors,
              "news": assess(cleaned, world, use_llm), "dropped": dropped}
    return result


def save(result: dict, path: Path = SNAPSHOT) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")


def load_snapshot(path: Path = SNAPSHOT) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--queries", action="store_true", help="only print the search terms")
    ap.add_argument("--fetch", action="store_true", help="search now and save the snapshot")
    ap.add_argument("--source", choices=["rss", "gdelt"], default="rss")
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--refilter", action="store_true", help="apply data/noise_rules.json to the saved snapshot, no search")
    ap.add_argument("--llm", action="store_true", help="let the OpenAI judge re-read each item (needs the key)")
    args = ap.parse_args()
    if args.refilter:
        snap = load_snapshot()
        if not snap:
            print(f"No snapshot at {SNAPSHOT}; run --fetch first.")
            return
        kept, dropped = drop_noise(snap["news"])
        snap.update(news=kept, kept=len(kept), dropped=snap.get("dropped", []) + dropped)
        save(snap)
        print(f"{len(dropped)} more dropped as noise, {len(kept)} kept -> {SNAPSHOT}")
        for d in dropped:
            print(f"  noise {d['title']}  ({d['why']})")
        return
    world = load_world()
    if args.queries or not args.fetch:
        for q in queries(world):
            print(f"{q['weight']:>10,.0f} EUR  {q['q']:<32} {q['why']}")
        if not args.fetch:
            return
    result = find(world, args.source, args.days, use_llm=args.llm)
    if not result["kept"] and result["errors"]:
        print(f"Every search failed (first: {result['errors'][0]}); the saved snapshot was kept.")
        return
    save(result)
    print(f"{result['fetched']} fetched, {result['kept']} kept, {len(result['dropped'])} dropped as noise, "
          f"{len(result['errors'])} failed queries -> {SNAPSHOT}")
    for e in result["errors"][:3]:
        print("  failed:", e)
    for a in result["news"]:
        if a["level"] != "none":
            print(f"  {a['level']:5s} {a['title']}  [{a['query']}]")
    for d in result["dropped"]:
        print(f"  noise {d['title']}  ({d['why']})")


if __name__ == "__main__":
    main()
