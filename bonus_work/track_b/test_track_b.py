"""Checks for bonus track B (offline; no key needed):  python bonus_work/track_b/test_track_b.py

What it proves: every proposal passes the contract's validate_rule against db.sqlite; the news ranking
and the reply readings are the ones a planner would expect; nothing is sent; the OpenAI path is never
used without a key and falls back cleanly when the model's answer is broken.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.pop("OPENAI_API_KEY", None)

import track_b_llm as llm  # noqa: E402
import pipeline  # noqa: E402
from world import DB_PATH, rules  # noqa: E402

FAILED = []


def check(name, ok):
    print(("  ok   " if ok else "  FAIL ") + name)
    if not ok:
        FAILED.append(name)


def rule_of(result, supplier, rtype):
    return [op["rule"] for p in result["proposals"] if p["supplier"] == supplier
            for op in p["ops"] if op["rule"]["type"] == rtype]


def load_world_once():
    from world import load_world
    return load_world()


def main():
    r = pipeline.run(use_llm=None)
    check("offline mode without a key", r["mode"] == "offline" and not llm.available())

    levels = {n["file"].split("_", 1)[1].rsplit(".", 1)[0]: n["level"] for n in r["news"]}
    check("coconut drought is the one high risk", [k for k, v in levels.items() if v == "high"] == ["thai_coconut_harvest"])
    check("olive oil = watch (price rise from April, after week 13)", levels["spanish_olive_oil"] == "watch")
    check("packaging 2030, retail sales = not relevant",
          all(levels[k] == "none" for k in ("packaging_regulation", "retail_sales")))
    # Indirect news (exposure.py + data/exposure_map.json): one hop from an input to our products.
    by_file = {n["file"].split("_", 1)[1].rsplit(".", 1)[0]: n for n in r["news"]}
    check("cocoa = watch, indirect via nuts -> Cashew Mix + Peanut Butter, with the 'more nuts' sentence",
          levels["cocoa_record"] == "watch" and [(l["input"], l["products"]) for l in by_file["cocoa_record"]["indirect"]]
          == [("nuts", [4, 16])] and "nuts" in by_file["cocoa_record"]["indirect"][0]["sentence"])
    check("packaging 2030 links plastic packaging but stays not relevant (after the plan)",
          any(l["input"] == "plastic packaging" for l in by_file["packaging_regulation"]["indirect"])
          and "2030" in by_file["packaging_regulation"]["summary"])
    import news as news_mod
    from world import Document as Doc
    w0 = load_world_once()
    made_up = [("Peanut harvest in Argentina fails", "BUENOS AIRES. The peanut harvest is 40 percent below last year. "
                "Exporters raise prices from February.", "watch", "nuts"),
               ("Red Sea attacks push container rates up", "Shipping lines avoid the Red Sea. Container rates from "
                "Asia to Europe doubled this week and transit takes two weeks longer.", "watch", "sea freight from Asia"),
               ("Football club wins the cup", "MUNICH. The club won the cup final on Saturday.", "none", None)]
    for title, body, want, inp in made_up:
        a = news_mod.assess(Doc("x.md", title, "Wire", "2027-01-06", f"# {title}\n\n{body}"), w0)
        got_inputs = [l["input"] for l in a["indirect"]]
        check(f"made-up news '{title}': {want}" + (f", via {inp}" if inp else ""),
              a["level"] == want and ((inp in got_inputs) if inp else not got_inputs))
    cocoa_w = next((x for x in r["plan_risk"] if x["file"] == by_file["cocoa_record"]["file"]), None)
    check("cocoa warning: plan's Cashew Mix + Peanut Butter orders, suppliers to ask, no rule",
          cocoa_w is not None and cocoa_w.get("indirect") and cocoa_w["units_exposed"] > 0
          and {a["name"] for a in cocoa_w["ask"]} == {"Mekoralis Trading", "Wiszelka Partners"})

    check("6 inquiry drafts, none sent", len(r["inquiries"]) == 6 and all(d["status"].startswith("draft") for d in r["inquiries"]))
    check("every inquiry has a placeholder address", all(d["to"].startswith("<") for d in r["inquiries"]))

    data = rules.load_data(str(DB_PATH))
    check("every proposal passes validate_rule", all(not rules.validate_rule(op["rule"], data)
                                                     for p in r["proposals"] for op in p["ops"]))
    check("every proposal quotes its reply", all(p["quote"] and op["rule"]["source"]["kind"] == "supplier_reply"
                                                for p in r["proposals"] for op in p["ops"]))

    useless = [x["supplier_name"] for x in r["replies"] if x["nothing_useful"]]
    check("Siamelle's reply is flagged as nothing useful", useless == ["Siamelle Naturals"])

    lot = rule_of(r, 1, "sum_limit")
    check("Lotavana: 3,000 in total for products 1, 7, 14",
          len(lot) == 1 and lot[0]["params"]["value"] == 3000 and lot[0]["scope"]["products"] == [1, 7, 14])
    pct = rule_of(r, 1, "data_change")
    check("Lotavana: +6% from week 5 (1 February)", pct and all(i["pct"] == 6 and i["weeks"][0] == 5
                                                               for i in pct[0]["params"]["changes"]["price_pct"]))
    bren = {x["type"]: x for x in rule_of(r, 2, "data_change") + rule_of(r, 2, "multiple_of") + rule_of(r, 2, "line_max")}
    check("Brenkhof: 1.52 from week 5, multiples of 400, closed weeks 4-5",
          bren["data_change"]["params"]["changes"]["price"][0]["price"] == 1.52
          and bren["multiple_of"]["params"]["multiple"] == 400 and bren["line_max"]["scope"]["weeks"] == [4, 5])
    cas = rule_of(r, 6, "sum_limit")
    check("Castorella: 1,500 per week of Coconut Water", cas and cas[0]["params"]["per"] == ["week"]
          and cas[0]["params"]["value"] == 1500 and cas[0]["scope"]["products"] == [7])
    mek = rule_of(r, 3, "sum_limit")
    check("Mekoralis: 2,500 per month of Coconut Chips", mek and mek[0]["params"]["per"] == ["month"])
    lanes = [c for x in rule_of(r, 3, "data_change") + rule_of(r, 5, "data_change")
             for c in x["params"]["changes"].get("lane", [])]
    check("new lanes: Mekoralis water 1.58/1000/5, Wiszelka milk 1.49/2000/4",
          {(c["supplier"], c["product"], c["price"], c["min_order_quantity"], c["lead_time_weeks"]) for c in lanes}
          == {(3, 7, 1.58, 1000, 5), (5, 14, 1.49, 2000, 4)})
    tet = [p for p in r["proposals"] if p["supplier"] == 3 and p["ask"]]
    check("Mekoralis 'first half of February' is asked, not assumed silently", len(tet) == 1)
    wis = sorted(x["scope"]["weeks"] for x in rule_of(r, 5, "line_max"))
    check("Wiszelka: first order week 3 (weeks 1-2 blocked), winter break weeks 7-8", wis == [[1, 2], [7, 8]])

    # A reply written differently (not from the kit): the reader must not depend on the kit's wording.
    # Plan-aware warnings (plan_risk.py): numbers come from the plan's orders, not from the news text.
    warn = {w["file"].split("_", 1)[1].rsplit(".", 1)[0]: w for w in r["plan_risk"]}
    coco = warn.get("thai_coconut_harvest")
    world = load_world_once()
    lot = sum(o["Quantity"] for o in world.basic_orders if o["SupplierId"] == 1 and o["ProductId"] in (1, 7, 14))
    check("coconut warning: units at risk = Lotavana's coconut orders in the basic plan",
          coco is not None and coco["units_at_risk"] == lot > 0 and "Lotavana" in coco["text"])
    check("coconut warning names the Mekoralis country gap", coco is not None and coco["data_gaps"] == ["Mekoralis Trading"])
    check("coconut warning quotes the rationing sentence", coco is not None and "ration" in coco["quote"])
    alts = {p["name"]: [a["name"] for a in p["alternatives"]] for p in coco["products"]} if coco else {}
    check("alternatives from the data: Castorella (water), Brenkhof (milk), Mekoralis (chips)",
          alts.get("Coconut Water 500 ml") == ["Castorella Alimentos"] and alts.get("Coconut Milk 400 ml") ==
          ["Brenkhof Produktion"] and alts.get("Coconut Chips 100 g") == ["Mekoralis Trading"])
    olive = warn.get("spanish_olive_oil")
    check("olive oil warning says 'not at risk inside this plan'", olive is not None and "Not at risk" in olive["text"])
    order = [d["supplier_name"] for d in r["inquiries"]]
    check("inquiries ranked: Lotavana first, Siamelle (same country, no coconut) last",
          order[0] == "Lotavana Foods" and order[-1] == "Siamelle Naturals" and all(d.get("why") for d in r["inquiries"]))
    moved = [dict(o, SupplierId=6) if o["SupplierId"] == 1 and o["ProductId"] == 7 else o for o in world.basic_orders]
    again = {w["file"]: w for w in pipeline.plan_risk_now(r, moved, "a changed plan")}
    check("warnings follow the plan: moving Coconut Water to Castorella lowers the units at risk",
          coco is not None and again[coco["file"]]["units_at_risk"] < coco["units_at_risk"])

    # Scenario (scenario.py), offline: the cap rule is a valid contract rule, and compare() reads a moved plan right.
    import scenario
    caps = scenario.scenario_rules(coco, 0.5, world, world.basic_orders)
    check("scenario: one valid cap on Lotavana at half the planned units",
          len(caps) == 1 and caps[0]["params"]["value"] == lot // 2 and caps[0]["scope"]["suppliers"] == [1]
          and not rules.validate_rule({k: v for k, v in caps[0].items() if k != "id"}, rules.load_data(str(DB_PATH))))
    cmp = scenario.compare(str(DB_PATH), world, coco, world.basic_orders, moved, [], caps)
    water = next(x for x in cmp["products"] if x["product"] == 7)
    check("scenario compare: Coconut Water moves from Lotavana to Castorella, text says nothing changed",
          any(b["name"] == "Castorella Alimentos" and b["after"] > b["before"] for b in water["by_supplier"])
          and "nothing was changed" in cmp["text"])

    # News finder (news_finder.py), offline with recorded answers in the GDELT and RSS formats (no network here).
    import json as _json
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    import news_finder as nf
    qs = nf.queries(world)
    check("finder: search terms come from the data (coconut Thailand, olive Spain), each with a reason",
          any(q["q"] == "coconut Thailand" for q in qs) and any(q["q"] == "olive Spain" for q in qs)
          and all(q["why"] for q in qs))
    check("finder: no country search for a supplier without a country (Mekoralis)",
          not any("None" in q["q"] for q in qs))
    now = _dt.now(_tz.utc)
    stamp = lambda days: (now - _td(days=days)).strftime("%Y%m%dT%H%M%SZ")  # noqa: E731
    recorded = _json.dumps({"articles": [
        {"title": "Drought slashes Thailand coconut output, exporters ration supply", "url": "https://x.example/1",
         "domain": "x.example", "seendate": stamp(2)},
        {"title": "Drought slashes Thailand coconut output, exporters ration supply!", "url": "https://y.example/1",
         "domain": "y.example", "seendate": stamp(2)},
        {"title": "Local team wins the derby", "url": "https://z.example/2", "domain": "z.example", "seendate": stamp(1)},
        {"title": "Cashew prices hit a record as harvest fails", "url": "https://x.example/3", "domain": "x.example",
         "seendate": stamp(40)}]}).encode()
    res = nf.find(world, fetcher=lambda q, days: nf.parse_gdelt(recorded), limit=3)
    titles = [a["title"] for a in res["news"]]
    check("finder: duplicates and items older than the window are dropped", res["kept"] == 2 and
          not any("Cashew" in t for t in titles))
    check("finder: the coconut drought headline is high, the derby is not relevant",
          [a["level"] for a in res["news"]] == ["high", "none"])
    rss = (b'<rss><channel><item><title>Olive oil prices to rise in spring - Agri News</title><link>https://a.example</link>'
           b'<pubDate>Mon, 07 Dec 2026 10:00:00 GMT</pubDate><source>Agri News</source>'
           b'<description>&lt;b&gt;Spanish&lt;/b&gt; bottlers warn</description></item></channel></rss>')
    item = nf.parse_rss(rss)[0]
    check("finder: RSS parsed (source removed from the title, HTML removed from the snippet)",
          item["title"] == "Olive oil prices to rise in spring" and item["text"] == "Spanish bottlers warn")
    def broken(q, days):
        raise TimeoutError("no answer")
    res2 = nf.find(world, fetcher=broken, limit=2)
    check("finder: failed searches are reported, never fatal", len(res2["errors"]) == 2 and res2["news"] == [])
    noisy = [{"title": t} for t in [
        "Walnut prices slump as growers face glut",                         # a nut we don't buy
        "Peanut and almond harvests both shrink in drought",                # names a nut we buy: kept
        "Sugar Suppliers, Trade & Prices | Market Overview 2027",           # directory page
        "Coconut sugar recipes for the holidays",                           # off topic
        "Transpacific container rates slide on weak demand",                # freight route not to Europe
        "Red Sea detours push container rates to Europe higher",            # kept
        "Rice exports from Thailand fall after floods"]]                    # kept
    from world import Document as _Doc
    import plan_risk
    _t = "Asia-Europe container rates surge after Red Sea detours"
    _a = news_mod.assess(_Doc("found-x", _t, "web", "2026-12-11", f"# {_t}\n\n{_t}."), world)
    _w = plan_risk.warnings([_a], world, world.basic_orders, "the basic plan")
    check("indirect via a route: only suppliers in the route's countries (no Castorella or Brenkhof), Mekoralis as data gap",
          _w and not any(q["name"].startswith(("Castorella", "Brenkhof")) for q in _w[0]["ask"])
          and any("Mekoralis" in g for g in _w[0]["data_gaps"]))
    kept, dropped = nf.drop_noise(noisy)
    check("finder noise: directory pages, off-topic stories, nuts we don't buy and non-European routes are dropped",
          [k["title"][:6] for k in kept] == ["Peanut", "Red Se", "Rice e"] and all(d["why"] for d in dropped))

    from replies import read_reply
    from world import Document
    body = ("Hi team,\n\nCoconut Water 500 ml is limited this quarter: we can ship no more than 900 units per week "
            "to you.\nFrom 15 February the price goes up to 1.61 euros per unit.\nMango Chips 80 g prices rise by 4 "
            "percent from 1 March.\nOur plant is closed from 8 to 12 March for an audit.\n\nRegards\nLotavana")
    got = read_reply(Document("x.txt", "t", "A <a@lotavana.example>", "", body), load_world_once())
    kinds = [(op["type"], op["scope"]["weeks"]) for f in got["findings"] for op in f["ops"]]
    check("reworded reply: weekly cap, price from week 7, +4% from week 9, closure week 10",
          kinds == [("sum_limit", None), ("data_change", None), ("data_change", None), ("line_max", [10])])

    # The model path: a broken answer must raise so the pipeline keeps the offline reading.
    from world import load_replies, load_world
    w, doc = load_world(), load_replies()[0]
    llm._call = lambda *a, **k: {"findings": [{"kind": "rule", "quote": "x", "text": "x", "ask": None,
                                               "rules": [{"type": "line_max", "scope": {"suppliers": [99]}, "params": {}}]}]}
    try:
        llm.read_reply(doc, w, 2)
        check("an invalid model rule is rejected", False)
    except ValueError:
        check("an invalid model rule is rejected", True)

    print(f"\n{'ALL PASSED' if not FAILED else f'{len(FAILED)} FAILED'}")
    sys.exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
