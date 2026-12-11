"""Source of shared/reword_fixtures.json (CONTRACT.md v0.4): three rewordings of every turn of the 17 example
cases. Same meaning, different words, because the final test words every rule differently.

    python shared/tools/make_reword_fixtures.py                          # writes shared/reword_fixtures.json
    python shared/tools/make_reword_fixtures.py --cases eval/reworded    # also writes runnable case files

Each variant k of a case swaps every turn's `say` for its k-th rewording and keeps everything else, so the
case's checks and reference cost stay valid (README: "the checks and the reference cost stay valid as long
as the meaning is the same"). The expected parser output of a reworded turn is the original turn's fixture in
shared/rules_fixtures.json: a parser that is robust to wording returns the same ops.

Style mix on purpose: synonyms (beverages, toiletries), other names (München, HH, Lotavana), months and dates
instead of week numbers, weeks of stock instead of days, casual and formal tone, order of clauses swapped.
Writing case files into eval/ is the Service role's call (eval/ is theirs): run with --cases only there.
"""
import copy
import glob
import json
import os
import sys

import jsonfmt  # noqa: E402 (shared/tools/jsonfmt.py, next to this script)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
OUT = os.path.join(HERE, "..", "reword_fixtures.json")

REWORDS = {
    "ex-01": [[
        "Drinks should always have a safety stock of 30 days.",
        "Please hold 30 days of cover for every beverage.",
        "For the whole drinks category we want at least 30 days of stock as a buffer.",
    ]],
    "ex-02": [[
        "Wiszelka is moving production to a new plant, so no orders to them in weeks 4 to 6.",
        "Block Wiszelka Partners from week 4 through week 6, they're relocating their factory.",
        "Because Wiszelka Partners changes factories, we place nothing with them between 25 January and 14 February.",
    ]],
    "ex-03": [[
        "Olive Oil 500 ml must never drop below 500 units at the end of a week, in both warehouses.",
        "Make sure Hamburg and Munich each end every week with at least 500 units of the 500 ml olive oil.",
        "Minimum stock for Olive Oil 500ml: 500 units per warehouse at week end.",
    ]],
    "ex-04": [[
        "Brenkhof gets orders only in odd weeks (1, 3, 5, ...), unless a product is down to less than 10 days of stock.",
        "Only order from Brenkhof Produktion every other week, beginning with week 1. Exception: products below 10 days of stock can be ordered anytime.",
        "We want a two-week rhythm with Brenkhof starting week 1; a product with under 10 days of stock may break the rhythm.",
    ]],
    "ex-05": [[
        "In Hamburg, snacks need a safety stock of 25 days; Munich can do with 15 days.",
        "Safety stock for snacks: 25 days at HH, 15 days at München.",
        "Keep 25 days of stock for the snack range in the Hamburg warehouse and 15 days in the Munich warehouse.",
    ], [
        "Also: starting in week 8, both warehouses need 35 days of snacks. Before week 8 nothing changes.",
        "In addition, from week 8 snacks need 35 days in Hamburg and in Munich; keep the current values for the earlier weeks.",
        "Add this on top: 5 weeks of snack stock in both warehouses from week 8 onwards. Leave weeks 1 to 7 as they are.",
    ]],
    "ex-06": [[
        "Our purchasing budget for weeks 1 to 4 is 90,000 euros in total, not counting drinks.",
        "Cap spending at 90,000 EUR across January. Beverages are excluded from this cap.",
        "Excluding drinks, purchases placed in weeks 1-4 may not exceed 90k euros altogether.",
    ]],
    "ex-07": [[
        "Castorella Alimentos is closed in weeks 2, 3 and 4, so don't order from them then.",
        "No purchase orders to Castorella from week 2 to week 4.",
        "Please skip Castorella for weeks 2-4.",
    ], [
        "Update: Castorella is closed in weeks 6 to 8 instead of 2 to 4. Please replace the previous rule.",
        "Correction on Castorella: the closure moves to weeks 6-8. The old rule for weeks 2-4 should be replaced.",
        "Castorella's shutdown is actually weeks 6 to 8, not 2 to 4; swap the old closure rule for this one.",
    ], [
        "Castorella solved their problem, so please delete the closure rule entirely.",
        "The Castorella closure is off. Remove that rule.",
        "No more Castorella closure: drop the rule completely.",
    ]],
    "ex-08": [[
        "Have a look at the attached Brenkhof email thread and make the plan respect what they say.",
        "Brenkhof sent us this thread. Please apply whatever it means for our ordering.",
        "Read the attached emails from Brenkhof and adjust the plan to them.",
    ]],
    "ex-09": [[
        "Here is the new purchasing policy. Please apply its stock rules.",
        "Our 2027 purchasing policy is attached; put the stock-related rules into the plan.",
        "Please implement the stock rules from the attached policy document.",
    ]],
    "ex-10": [[
        "Attached are the minutes of Monday's ops meeting. Add what was decided about Siamelle to the plan.",
        "Please read these meeting notes and apply the Siamelle decision.",
        "From Monday's operations meeting notes, only the Siamelle decision is for the plan. Please put it in.",
    ]],
    "ex-11": [[
        "Products from Thailand need 45 days of safety stock; everything else needs 20 days.",
        "Safety stock: 45 days for anything sourced from Thailand, 20 days for the rest.",
        "Hold 45 days of stock for Thai products and 20 days for all other products.",
    ], [
        "Mekoralis is located in Vietnam. A product with at least one Thai supplier gets 45 days.",
        "For your information, Mekoralis Trading is a Vietnamese company. Use 45 days whenever at least one supplier of a product is in Thailand.",
        "Mekoralis is in Vietnam. Apply the 45 days to every product that has one or more suppliers in Thailand.",
    ]],
    "ex-12": [[
        "All snacks need 45 days of safety stock.",
        "Hold a 45-day safety stock for the snack category.",
        "Snacks: keep at least 45 days of stock.",
    ], [
        "No product should ever have more than 30 days of stock.",
        "Cap stock at 30 days for every product.",
        "Maximum stock is 30 days for all products.",
    ], [
        "Leave the snack rule as it is. The 30-day maximum applies only to the other categories.",
        "Keep the 45 days for snacks; use the 30-day cap for every category except snacks.",
        "The snack rule stays. Apply the maximum of 30 days to all categories other than snacks.",
    ]],
    "ex-13": [[
        "Every product needs 90 days of safety stock.",
        "Hold 90 days of stock for all products.",
        "Set the safety stock to 90 days across the whole range.",
    ], [
        "OK, then 25 days of safety stock for every product.",
        "In that case, use 25 days of safety stock for all products.",
        "Fine, make it 25 days for every product.",
    ]],
    "ex-14": [[
        "Because the coconut harvest was bad, Lotavana can only supply 3,000 units of coconut products in total this quarter. Source the rest from other suppliers, even if it costs more.",
        "Lotavana Foods is capped at 3,000 units of coconut-based products until the end of March due to the harvest. Buy whatever else we need elsewhere, even at higher prices.",
        "Coconut harvest failure: we can get at most 3,000 units of coconut items from Lotavana in Q1. Cover the remaining demand from other suppliers regardless of price.",
    ]],
    "ex-15": [[
        "The Hamburg warehouse is being renovated in weeks 7-10, so only 40% of its capacity can be used then.",
        "During the renovation of Hamburg (weeks 7 to 10) we can use just 40 percent of the space.",
        "From 15 February to 14 March, Hamburg runs at 40% of its normal capacity because of building work.",
    ]],
    "ex-16": [[
        "Jasmine Rice 1 kg and Red Curry Paste 200 g need 20 days of safety stock.",
        "Hold 20 days of stock for the jasmine rice and the red curry paste.",
        "Set a 20-day safety stock on Jasmine Rice and Red Curry Paste.",
    ], [
        "Siamelle is doing a stock count, so no orders to them in weeks 3 to 5.",
        "No purchase orders to Siamelle Naturals in weeks 3, 4 and 5 because of their inventory count.",
        "Siamelle Naturals is closed for stocktaking in weeks 3-5; don't order from them then.",
    ], [
        "Wiszelka order lines have to be in multiples of 100 units.",
        "Every line we order from Wiszelka Partners must be a multiple of 100.",
        "Order Wiszelka in steps of 100 units per line.",
    ], [
        "Purchases in weeks 1 to 6 may cost at most 110,000 euros, not counting Personal Care.",
        "Budget for weeks 1-6: 110,000 EUR at most. Personal Care is excluded.",
        "Excluding toiletries, cap spending at 110k euros in weeks 1 to 6.",
    ], [
        "Swap the Jasmine Rice and Red Curry Paste rule: 30 days in Hamburg, and no safety stock rule for them in Munich anymore.",
        "Replace the rice and curry paste rule with 30 days in Hamburg only; Munich no longer needs a safety stock for these two.",
        "New rule for Jasmine Rice and Red Curry Paste instead of the old one: 30 days in Hamburg. Drop the safety stock for them in Munich.",
    ], [
        "Castorella gets orders only in weeks 1, 3, 5, 7, 9 and 11, unless a product has less than 5 days of stock.",
        "Only order from Castorella Alimentos in the odd weeks 1 to 11; products with under 5 days of stock are an exception.",
        "Restrict Castorella to weeks 1, 3, 5, 7, 9 and 11, but allow orders for any product that is below 5 days of stock.",
    ], [
        "When a new delivery of a household product arrives, its stock may not be above 28 days.",
        "Household products: at most 28 days of stock in any week in which a new order of them arrives.",
        "Maximum stock for the Household category is 4 weeks, counted in weeks with a new delivery.",
    ], [
        "Lotavana can supply at most 5,000 units of pantry items this quarter.",
        "Lotavana Foods is limited to 5,000 units of Pantry products in total until the end of March.",
        "Cap Pantry purchases from Lotavana at 5,000 units for weeks 1 to 13.",
    ], [
        "Siamelle's stock count is done early. Remove the closure rule.",
        "The Siamelle closure is no longer needed, please delete that rule.",
        "Siamelle finished counting ahead of time; drop their closure.",
    ], [
        "Munich must have at least 300 units of Ginger Shot 60 ml at the end of every week.",
        "Minimum of 300 Ginger Shots in München at each week end.",
        "Keep 300 units or more of Ginger Shot 60 ml in the Munich warehouse at the end of each week.",
    ]],
    "ex-17": [[
        "Here is the warehouse team's minimum stock list. Apply only the approved minimums.",
        "Please apply the approved entries of the attached minimum stock list.",
        "The attached list has minimum stock levels from the warehouses; use the ones with status approved.",
    ]],
}


def main():
    cases = {os.path.basename(f)[:-5]: json.load(open(f)) for f in sorted(glob.glob(os.path.join(ROOT, "examples", "cases", "*.json")))}
    for cid, case in cases.items():
        assert len(REWORDS[cid]) == len(case["turns"]), cid
        for turn, variants in zip(case["turns"], REWORDS[cid]):
            assert len(variants) == 3 and turn["say"] not in variants, (cid, turn["say"])
    doc = {"_about": "Three rewordings per turn of the 17 example cases (CONTRACT.md v0.4). Expected parser output: "
                     "the original turn in rules_fixtures.json. Source: shared/tools/make_reword_fixtures.py",
           "cases": {cid: [{"say": t["say"], "rewordings": v} for t, v in zip(cases[cid]["turns"], REWORDS[cid])]
                     for cid in cases}}
    with open(OUT, "w") as f:
        jsonfmt.dump(doc, f)  # short lists on one line (shared/tools/jsonfmt.py)
        f.write("\n")
    n = sum(len(v) for c in REWORDS.values() for v in c)
    print(f"wrote shared/reword_fixtures.json: {n} rewordings for {sum(len(c) for c in REWORDS.values())} turns")
    if "--cases" in sys.argv:
        out = sys.argv[sys.argv.index("--cases") + 1]
        os.makedirs(out, exist_ok=True)
        for cid, case in cases.items():
            for k in range(3):
                c = copy.deepcopy(case)
                c["id"] = f"{case.get('id', cid)}-rw{k + 1}"
                for turn, variants in zip(c["turns"], REWORDS[cid]):
                    turn["say"] = variants[k]
                with open(os.path.join(out, f"{cid}-rw{k + 1}.json"), "w") as f:
                    json.dump(c, f, indent=1, ensure_ascii=False)
        print(f"wrote {len(cases) * 3} reworded case files to {out}")


if __name__ == "__main__":
    main()
