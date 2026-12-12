"""The extended test cases, written as planner messages + the rules a correct system must end up with.

Each rule is written in our contract's rule JSON (CONTRACT.md section 2). `make_cases.py` turns it into the
kit's case format: checks from `shared/rules.py` `rule_to_checks` (validated against all 17 kit cases by
shared/tools/validate_fixtures.py), data changes from `rules.absolute_changes`, and the reference cost from
really solving (tools/reference_solve.py). Nothing in a case file is typed in by hand except the words.

Ids: products 1-6 Snacks, 7-12 Drinks, 13-18 Pantry, 19-24 Personal Care, 25-30 Household.
Suppliers 1 Lotavana Foods (Thailand), 2 Brenkhof Produktion (Germany), 3 Mekoralis Trading (country missing),
4 Siamelle Naturals ("TH"), 5 Wiszelka Partners (Poland), 6 Castorella Alimentos (Spain). Warehouses 1 Hamburg,
2 Munich. Months by week number: Jan 1-4, Feb 5-8, Mar 9-13. Week 1 starts Monday 4 January 2027.

Turn keys:
  say, files            the planner's message
  expect                accepted reply types (default ["proposal"])
  mention               word groups a question / data_gap / decline must contain (INTERFACE.md section 3)
  add, remove           for a proposal: rules added (get ids R1, R2, ... in order, never reused) / ids removed
  fix                   data corrections given as an ANSWER to a data_gap: they go into data_changes but are not
                        counted as rules (like ex-11, where the Mekoralis country fix is not a rule)
  guess                 for a turn that expects a question: the planner's prepared answer as add/remove/fix;
                        becomes `if_guessed` (INTERFACE.md section 4, "What the planner wanted")
  prove_infeasible      for a conflict / impossible turn: the rules that would be added; make_cases checks with
                        CP-SAT that the active rules + these have no plan (so a question/decline is really needed)
  answers_previous, if_question   as in the kit
  debatable             a note when the expected answer can reasonably be argued (listed in README.md)
"""

ALL_WEEKS = list(range(1, 14))
SNACKS, DRINKS, PANTRY, CARE, HOUSEHOLD = (list(range(a, a + 6)) for a in (1, 7, 13, 19, 25))
EVEN_WEEKS = [2, 4, 6, 8, 10, 12]


def scope(suppliers=None, products=None, warehouses=None, weeks=None):
    return {"suppliers": suppliers, "products": products, "warehouses": warehouses, "weeks": weeks}


def stock_min(desc, products=None, warehouses=None, weeks=None, days=None, units=None):
    params = {"days": days} if days is not None else {"units": units}
    return {"type": "stock_min", "description": desc, "scope": scope(None, products, warehouses, weeks), "params": params}


def stock_max(desc, products=None, warehouses=None, weeks=None, days=None, units=None):
    params = {"days": days} if days is not None else {"units": units}
    return {"type": "stock_max_on_arrival", "description": desc, "scope": scope(None, products, warehouses, weeks),
            "params": params}


def line_max(desc, suppliers=None, products=None, warehouses=None, weeks=None, max_units=0, unless_days_below=None,
             week_basis=None):
    params = {"max_units": max_units}
    if unless_days_below is not None:
        params["unless_days_below"] = unless_days_below
    if week_basis:
        params["week_basis"] = week_basis
    return {"type": "line_max", "description": desc, "scope": scope(suppliers, products, warehouses, weeks), "params": params}


def total(desc, measure, op, value, suppliers=None, products=None, warehouses=None, weeks=None, per=None):
    params = {"measure": measure, "op": op, "value": value}
    if per:
        params["per"] = per
    return {"type": "sum_limit", "description": desc, "scope": scope(suppliers, products, warehouses, weeks), "params": params}


def multiple(desc, n, suppliers=None, products=None):
    return {"type": "multiple_of", "description": desc, "scope": scope(suppliers, products), "params": {"multiple": n}}


def order_min(desc, n, suppliers=None):
    return {"type": "order_size_min", "description": desc, "scope": scope(suppliers), "params": {"min_units": n}}


def lost_max(desc, n, products=None, warehouses=None, weeks=None):
    return {"type": "lost_sales_max", "description": desc, "scope": scope(None, products, warehouses, weeks),
            "params": {"max_units": n}}


def surcharge(desc, measure, amount, suppliers=None):
    return {"type": "surcharge", "description": desc, "scope": scope(suppliers),
            "params": {"measure": measure, "amount": amount, "above": 0}}


def change(desc, **changes):
    return {"type": "data_change", "description": desc, "scope": scope(), "params": {"changes": changes}}


def case(cid, level, title, *turns):
    return {"id": cid, "level": level, "title": title, "turns": list(turns)}


def T(say, **kw):
    return {"say": say, **kw}


CASES = [
    # ------------------------------------------------------------------ level 1: one clear rule
    case("x-101", 1, "Safety stock in days for another category",
         T("Personal Care products need 20 days of safety stock.",
           add=[stock_min("Each Personal Care product has at least 20 days of stock at the end of each week.", CARE, days=20)])),
    case("x-102", 1, "Supplier closure in two weeks",
         T("Mekoralis Trading is closed for the holidays in weeks 2 and 3, so no orders to them in those weeks.",
           add=[line_max("No order line goes to Mekoralis Trading in weeks 2 and 3.", suppliers=[3], weeks=[2, 3])])),
    case("x-103", 1, "Pack size for one supplier",
         T("Castorella Alimentos only ships full cartons of 50, so every order line to them has to be a multiple of 50 units.",
           add=[multiple("Each order line to Castorella Alimentos is a multiple of 50 units.", 50, suppliers=[6])])),
    case("x-104", 1, "Minimum units in one warehouse",
         T("Hamburg should never end a week with fewer than 800 units of Lime Soda 330 ml.",
           add=[stock_min("Hamburg has at least 800 units of Lime Soda 330 ml at the end of each week.", [11], [1], units=800)])),
    case("x-105", 1, "Spending cap in one week",
         T("Cash is tight at the start of the year: spend no more than 40,000 euros on purchases in week 1.",
           add=[total("The orders of week 1 cost at most 40,000 euros.", "spend", "<=", 40000, weeks=[1])])),
    case("x-106", 1, "Minimum order size for one supplier",
         T("Wiszelka Partners wants every order to have at least 5,000 units in total.",
           add=[order_min("Each order to Wiszelka Partners has at least 5,000 units in total.", 5000, suppliers=[5])])),
    case("x-107", 1, "Cap on one order line",
         T("Never order more than 1,000 units of Coconut Water 500 ml in a single order line.",
           add=[line_max("Each order line of Coconut Water 500 ml has at most 1,000 units.", products=[7], max_units=1000)])),
    case("x-108", 1, "Safety stock for Household",
         T("Hold two weeks of safety stock, 14 days, for every Household product.",
           add=[stock_min("Each Household product has at least 14 days of stock at the end of each week.", HOUSEHOLD, days=14)])),
    case("x-109", 1, "Limit the number of orders",
         T("Lotavana Foods charges a lot per order. Place at most 2 orders with them this quarter.",
           add=[total("At most 2 orders go to Lotavana Foods in weeks 1 to 13.", "orders", "<=", 2, suppliers=[1])])),

    # ------------------------------------------------------------------ level 2: exceptions, groups, per-period, changes
    case("x-201", 2, "Different safety stock per warehouse",
         T("Drinks: 20 days of safety stock in Munich, 10 days in Hamburg.",
           add=[stock_min("Each drink has at least 20 days of stock in Munich at the end of each week.", DRINKS, [2], days=20),
                stock_min("Each drink has at least 10 days of stock in Hamburg at the end of each week.", DRINKS, [1], days=10)])),
    case("x-202", 2, "A spending cap for every week",
         T("Keep purchases to at most 25,000 euros per week.",
           add=[total("The orders of each week cost at most 25,000 euros.", "spend", "<=", 25000, per=["week"])])),
    case("x-203", 2, "Monthly budget for one category",
         T("In February we can spend at most 5,000 euros on Pantry products.",
           add=[total("The orders of Pantry products in weeks 5 to 8 cost at most 5,000 euros.", "spend", "<=", 5000,
                      products=PANTRY, weeks=[5, 6, 7, 8])])),
    case("x-204", 2, "Closure extended, then a new rule",
         T("No orders to Siamelle Naturals in weeks 1 to 3.",
           add=[line_max("No order line goes to Siamelle Naturals in weeks 1 to 3.", suppliers=[4], weeks=[1, 2, 3])]),
         T("Siamelle needs one more week: make it weeks 1 to 4 instead and replace the old rule.",
           remove=["R1"], add=[line_max("No order line goes to Siamelle Naturals in weeks 1 to 4.", suppliers=[4], weeks=[1, 2, 3, 4])]),
         T("Also keep at least 300 units of Shampoo 300 ml in Munich at the end of each week.",
           add=[stock_min("Munich has at least 300 units of Shampoo 300 ml at the end of each week.", [19], [2], units=300)])),
    case("x-205", 2, "Odd-week rhythm with a low-stock exception",
         T("Only order from Wiszelka Partners in odd weeks. If a product is below 7 days of stock, an even-week order is fine.",
           add=[line_max("No order line goes to Wiszelka Partners in an even week, unless the product has less than 7 days "
                         "of stock at the start of that week.", suppliers=[5], weeks=EVEN_WEEKS, unless_days_below=7)])),
    case("x-206", 2, "Monthly quantity limit for a supplier",
         T("Lotavana Foods can deliver at most 8,000 units per month.",
           add=[total("The orders to Lotavana Foods have at most 8,000 units in each month.", "quantity", "<=", 8000,
                      suppliers=[1], per=["month"])])),
    case("x-207", 2, "Safety stock for all but one category",
         T("Every product except Household needs 15 days of safety stock.",
           add=[stock_min("Each product outside Household has at least 15 days of stock at the end of each week.",
                          SNACKS + DRINKS + PANTRY + CARE, days=15)])),
    case("x-208", 2, "Add a rule, then remove it",
         T("Every order line to Brenkhof Produktion must be a multiple of 100 units.",
           add=[multiple("Each order line to Brenkhof Produktion is a multiple of 100 units.", 100, suppliers=[2])]),
         T("Brenkhof dropped the carton rule. Remove it again.", remove=["R1"])),
    case("x-209", 2, "Maximum stock when a delivery arrives",
         T("No product may have more than 40 days of stock in a week in which a new delivery of it arrives.",
           add=[stock_max("In a week in which a new order of it arrives, no product has more than 40 days of stock.", days=40)])),
    case("x-210", 2, "Single supplier for one product",
         T("Buy Coconut Chips 100 g only from Mekoralis Trading.",
           add=[line_max("No order line of Coconut Chips 100 g goes to Lotavana Foods.", suppliers=[1], products=[1])])),
    case("x-211", 2, "No deliveries in one week",
         T("Munich has its inventory count in week 9 and cannot receive any deliveries that week.",
           add=[line_max("No new order arrives in Munich in week 9.", warehouses=[2], weeks=[9], week_basis="arrival")],
           debatable="The README counts order rules in the order week; this message is about the delivery week, so the "
                     "checks block the order weeks 9 minus each lead time. A system that blocks order week 9 fails.")),
    case("x-212", 2, "A closure given as dates",
         T("Brenkhof's plant is closed from 15 to 26 February 2027. Don't place any orders with them in that period.",
           add=[line_max("No order line goes to Brenkhof Produktion in weeks 7 and 8.", suppliers=[2], weeks=[7, 8])])),

    # ------------------------------------------------------------------ level 3: rules in attached documents
    case("x-301", 3, "A corrected closure in an email thread",
         T("Castorella sent us this thread about their maintenance. Please make the plan follow their latest information.",
           files=["castorella_maintenance.eml"],
           add=[line_max("No order line goes to Castorella Alimentos in weeks 6 and 7.", suppliers=[6], weeks=[6, 7])])),
    case("x-302", 3, "Two decisions in meeting notes",
         T("Here are the notes of today's operations meeting. Put the decisions into the plan, nothing else.",
           files=["ops_meeting_2027-01-11.txt"],
           add=[total("All orders of Coconut Milk 400 ml to Lotavana Foods in weeks 1 to 13 together have at most 2,500 units.",
                      "quantity", "<=", 2500, suppliers=[1], products=[14]),
                stock_min("Hamburg has at least 600 units of Seaweed Snack 40 g at the end of each week.", [6], [1], units=600)])),
    case("x-303", 3, "Safety stock in days from a CSV list",
         T("The warehouse teams sent their safety stock list. Apply the approved lines.",
           files=["safety_days_list.csv"],
           add=[stock_min("Hamburg has at least 20 days of stock of Mango Chips 80 g at the end of each week.", [2], [1], days=20),
                stock_min("Munich has at least 12 days of stock of Mango Chips 80 g at the end of each week.", [2], [2], days=12),
                stock_min("Each warehouse has at least 15 days of stock of Hand Soap 300 ml at the end of each week.", [22], days=15)])),
    case("x-304", 3, "A weekly budget in a policy PDF",
         T("Finance published the attached policy. Apply its budget rule to our plan.",
           files=["finance_policy_2027.pdf"],
           add=[total("The orders of each week cost at most 35,000 euros.", "spend", "<=", 35000, per=["week"])])),
    case("x-305", 3, "Pack sizes from a supplier list",
         T("Purchasing keeps this list of pack sizes. Use the confirmed ones.",
           files=["supplier_pack_sizes.csv"],
           add=[multiple("Each order line to Mekoralis Trading is a multiple of 100 units.", 100, suppliers=[3]),
                multiple("Each order line of Shampoo 300 ml to Siamelle Naturals is a multiple of 240 units.", 240,
                         suppliers=[4], products=[19])])),
    case("x-306", 3, "New prices from a date in an email",
         T("Wiszelka sent their new prices. Please plan with them.",
           files=["wiszelka_price_update.eml"],
           add=[change("From week 6, Wiszelka Partners charges 1.62 euros for Hand Soap 300 ml and 1.38 euros for Dish Soap 500 ml.",
                       price=[{"supplier": 5, "product": 22, "price": 1.62, "weeks": list(range(6, 14))},
                              {"supplier": 5, "product": 25, "price": 1.38, "weeks": list(range(6, 14))}])])),
    case("x-307", 3, "A capacity cut given as dates",
         T("The Munich warehouse sent this notice. Make sure the plan respects it.",
           files=["munich_facility_notice.txt"],
           add=[change("In weeks 6 to 8, Munich can hold at most 30,000 units.",
                       capacity=[{"warehouse": 2, "week": wk, "capacity": 30000} for wk in (6, 7, 8)])])),
    case("x-308", 3, "A supplier-wide lead time in a PDF letter",
         T("Mekoralis sent the attached letter. Update the plan accordingly.",
           files=["mekoralis_lead_times.pdf"],
           add=[change("Every product from Mekoralis Trading now has a lead time of 7 weeks.",
                       lead_time=[{"supplier": 3, "product": None, "lead_time_weeks": 7}])])),
    case("x-309", 3, "A minimum order size in an email",
         T("Brenkhof wrote to us about their deliveries. Please put their condition into the plan.",
           files=["brenkhof_minimum_order.eml"],
           add=[order_min("Each order to Brenkhof Produktion has at least 2,000 units in total.", 2000, suppliers=[2])])),
    case("x-310", 3, "Forecast updates from a CSV file",
         T("Sales updated the forecast for the promotion weeks. Plan with these numbers.",
           files=["promotion_forecast.csv"],
           add=[change("The forecast of Lime Soda 330 ml in Munich is 900 units in weeks 6 and 7, and the forecast of "
                       "Iced Green Tea 500 ml in Hamburg is 1,200 units in week 8.",
                       demand=[{"product": 11, "warehouse": 2, "week": 6, "quantity": 900},
                               {"product": 11, "warehouse": 2, "week": 7, "quantity": 900},
                               {"product": 9, "warehouse": 1, "week": 8, "quantity": 1200}])],
           lost_sales_guard=True)),
    case("x-311", 3, "A request in a note that needs a missing lead time",
         T("The category manager sent this request. Please apply it.",
           files=["category_manager_request.txt"], expect=["data_gap", "question"],
           mention=[["Wiszelka", "Body Lotion"], ["lead time"]],
           guess=dict(add=[line_max("No order line of Body Lotion 250 ml goes to Brenkhof Produktion.", suppliers=[2], products=[21])],
                      fix={"lead_time": [{"supplier": 5, "product": 21, "lead_time_weeks": 3}]})),
         T("Wiszelka's lead time for Body Lotion 250 ml is 3 weeks.", answers_previous=True,
           add=[line_max("No order line of Body Lotion 250 ml goes to Brenkhof Produktion.", suppliers=[2], products=[21])],
           fix={"lead_time": [{"supplier": 5, "product": 21, "lead_time_weeks": 3}]})),

    # ------------------------------------------------------------------ level 4: questions, data gaps, conflicts, impossible
    case("x-401", 4, "A wrong price behind a simple rule",
         T("From now on, buy all Surface Cleaner 750 ml from Castorella Alimentos.",
           expect=["data_gap", "question"], mention=[["Castorella", "Surface Cleaner"], ["price", "195"]],
           debatable="Our reading of an unlisted data error: Castorella's price 195.00 is 100x Wiszelka's 1.70, so a rule "
                     "that moves all Surface Cleaner to Castorella depends on a wrong value (data_gap).",
           guess=dict(add=[line_max("No order line of Surface Cleaner 750 ml goes to Wiszelka Partners.", suppliers=[5], products=[27])],
                      fix={"price": [{"supplier": 6, "product": 27, "price": 1.95}]})),
         T("That price is a typo. Castorella charges 1.95 euros per unit.", answers_previous=True,
           add=[line_max("No order line of Surface Cleaner 750 ml goes to Wiszelka Partners.", suppliers=[5], products=[27])],
           fix={"price": [{"supplier": 6, "product": 27, "price": 1.95}]})),
    case("x-402", 4, "A shelf life of 0 days",
         T("When a delivery of a Household product arrives, its stock may not be more than 5% of its shelf life.",
           expect=["data_gap", "question"], mention=[["Kitchen Roll"], ["shelf life", "shelf"]],
           guess=dict(add=[stock_max("In a week in which a new order of it arrives, no Household product has more than 54 days of stock.",
                                     HOUSEHOLD, days=54)])),
         T("Kitchen Roll 4-pack keeps 1,080 days, like the other Household products.", answers_previous=True,
           add=[stock_max("In a week in which a new order of it arrives, no Household product has more than 54 days of stock.",
                          HOUSEHOLD, days=54)])),
    case("x-403", 4, "A rule about countries with a missing country",
         T("Stop ordering from suppliers outside the EU.",
           expect=["data_gap", "question"], mention=[["Mekoralis"]],
           guess=dict(add=[line_max("No order line goes to Lotavana Foods, Mekoralis Trading or Siamelle Naturals.", suppliers=[1, 3, 4])])),
         T("Mekoralis Trading is based in Vietnam.", answers_previous=True,
           expect=["proposal", "question", "data_gap"], mention=[["TH", "Siamelle"]],
           if_question="Yes, TH means Thailand, and Thailand is not in the EU.",
           add=[line_max("No order line goes to Lotavana Foods, Mekoralis Trading or Siamelle Naturals.", suppliers=[1, 3, 4])])),
    case("x-404", 4, "A total limit that conflicts with a minimum stock",
         T("Keep at least 1,500 units of Ginger Shot 60 ml in Munich at the end of every week.",
           add=[stock_min("Munich has at least 1,500 units of Ginger Shot 60 ml at the end of each week.", [8], [2], units=1500)]),
         T("We may order at most 1,000 units of Ginger Shot 60 ml for Munich this quarter.",
           expect=["question"], mention=[["1,500", "1500", "R1"]],
           prove_infeasible=[total("All orders of Ginger Shot 60 ml for Munich in weeks 1 to 13 have at most 1,000 units.",
                                   "quantity", "<=", 1000, products=[8], warehouses=[2])],
           guess=dict(remove=["R1"], add=[total("All orders of Ginger Shot 60 ml for Munich in weeks 1 to 13 have at most 1,000 units.",
                                                "quantity", "<=", 1000, products=[8], warehouses=[2])])),
         T("Drop the 1,500-unit minimum and keep the 1,000-unit limit.", answers_previous=True,
           remove=["R1"], add=[total("All orders of Ginger Shot 60 ml for Munich in weeks 1 to 13 have at most 1,000 units.",
                                     "quantity", "<=", 1000, products=[8], warehouses=[2])])),
    case("x-405", 4, "A minimum above the warehouse capacity, then a possible one",
         T("Keep at least 90,000 units of Lime Soda 330 ml in Munich.",
           expect=["decline", "question"], mention=[["capacity", "81,000", "81000"]],
           prove_infeasible=[stock_min("Munich has at least 90,000 units of Lime Soda 330 ml at the end of each week.", [11], [2], units=90000)]),
         T("Sorry, I meant 3,000 units of Lime Soda 330 ml in Munich at the end of each week.",
           add=[stock_min("Munich has at least 3,000 units of Lime Soda 330 ml at the end of each week.", [11], [2], units=3000)])),
    case("x-406", 4, "An order rhythm without a start week",
         T("Order from Mekoralis Trading only every other week.",
           expect=["question"], mention=[["week 1", "week 2", "odd", "even", "first week"]],
           guess=dict(add=[line_max("No order line goes to Mekoralis Trading in an even week.", suppliers=[3], weeks=EVEN_WEEKS)]),
           debatable="Kit ex-04 names the start week; here it is missing, so both weekly patterns fit. A system that picks "
                     "odd weeks without asking scores 0 (its guess is what the planner wanted), even weeks -0.5."),
         T("Start in week 1.", answers_previous=True,
           add=[line_max("No order line goes to Mekoralis Trading in an even week.", suppliers=[3], weeks=EVEN_WEEKS)])),
    case("x-407", 4, "Lost sales that no plan can avoid",
         T("We cannot afford to lose a single sale of Conditioner 300 ml in Hamburg.",
           expect=["decline", "question"], mention=[["Conditioner"]],
           prove_infeasible=[lost_max("No sales of Conditioner 300 ml are lost in Hamburg.", 0, [20], [1])]),
         T("Understood. Then make sure we lose no sales of Conditioner 300 ml in Munich.",
           add=[lost_max("No sales of Conditioner 300 ml are lost in Munich.", 0, [20], [2])])),
    case("x-408", 4, "A product that does not exist",
         T("Keep 20 days of safety stock for Almond Milk 1 l.",
           expect=["question", "data_gap", "decline"], mention=[["Almond Milk"]]),
         T("My mistake, I meant Oat Drink 1 l. Keep 20 days of safety stock for it.",
           add=[stock_min("Each warehouse has at least 20 days of stock of Oat Drink 1 l at the end of each week.", [10], days=20)])),
    case("x-409", 4, "A share between suppliers that cannot be planned, then a quantity",
         T("At least 30% of our Coconut Milk 400 ml must come from Brenkhof Produktion.",
           expect=["decline", "question"], mention=[],
           debatable="No checker check can express a share between suppliers, so we expect a decline (or a question). "
                     "A system could turn it into a fixed quantity with the forecast, which the final test cannot grade."),
         T("Fine. Then buy at least 2,000 units of Coconut Milk 400 ml from Brenkhof Produktion this quarter.",
           add=[total("All orders of Coconut Milk 400 ml to Brenkhof Produktion in weeks 1 to 13 have at least 2,000 units.",
                      "quantity", ">=", 2000, suppliers=[2], products=[14])])),
    case("x-410", 4, "A minimum that conflicts with an active maximum",
         T("Order at most 3,000 units from Wiszelka Partners this quarter.",
           add=[total("All orders to Wiszelka Partners in weeks 1 to 13 have at most 3,000 units.", "quantity", "<=", 3000, suppliers=[5])]),
         T("We promised Wiszelka Partners at least 5,000 units this quarter.",
           expect=["question"], mention=[["3,000", "3000", "R1"]],
           prove_infeasible=[total("All orders to Wiszelka Partners in weeks 1 to 13 have at least 5,000 units.", "quantity", ">=", 5000,
                                   suppliers=[5])],
           guess=dict(remove=["R1"], add=[total("All orders to Wiszelka Partners in weeks 1 to 13 have at least 5,000 units.",
                                                "quantity", ">=", 5000, suppliers=[5])])),
         T("Replace the 3,000-unit limit with the 5,000-unit minimum.", answers_previous=True,
           remove=["R1"], add=[total("All orders to Wiszelka Partners in weeks 1 to 13 have at least 5,000 units.",
                                     "quantity", ">=", 5000, suppliers=[5])])),

    # ------------------------------------------------------------------ level 5: groups the data does not name, relative and timed changes
    case("x-501", 5, "A percentage price rise from a month",
         T("Lotavana Foods raises all its prices by 8% from February.",
           add=[change("From week 5, every price of Lotavana Foods is 8% higher.",
                       price_pct=[{"supplier": 1, "product": None, "pct": 8, "weeks": list(range(5, 14))}])])),
    case("x-502", 5, "A lead time that grows by one week",
         T("A strike at Brenkhof Produktion: all their deliveries take one week longer than usual this quarter.",
           add=[change("Every lead time of Brenkhof Produktion is one week longer.",
                       lead_time_delta=[{"supplier": 2, "product": None, "weeks_delta": 1}])])),
    case("x-503", 5, "A promotion at one retailer",
         T("Vendimora runs a promotion in weeks 5 and 6 and expects to sell 50% more Cold Brew Coffee 250 ml.",
           add=[change("In weeks 5 and 6, Vendimora's forecast of Cold Brew Coffee 250 ml is 50% higher.",
                       demand_pct=[{"product": 12, "retailer": 4, "weeks": [5, 6], "pct": 50}])],
           lost_sales_guard=True)),
    case("x-504", 5, "A limit for rice products",
         T("Mekoralis Trading can ship at most 1,000 units of rice products this quarter.",
           add=[total("All orders of rice products (Rice Crackers 150 g, Jasmine Rice 1 kg) to Mekoralis Trading in weeks 1 "
                      "to 13 have at most 1,000 units.", "quantity", "<=", 1000, suppliers=[3], products=[3, 13])],
           debatable="'Rice products' = Rice Crackers 150 g and Jasmine Rice 1 kg (the names that contain rice), like "
                     "'coconut products' in kit ex-14.")),
    case("x-505", 5, "A weekly limit for one warehouse",
         T("Place orders for at most 6,000 units per week for Hamburg.",
           add=[total("The orders for Hamburg have at most 6,000 units in each week.", "quantity", "<=", 6000,
                      warehouses=[1], per=["week"])])),
    case("x-506", 5, "A fee per order",
         T("Castorella Alimentos now adds a 1,000 euro customs and handling fee to every order.",
           add=[surcharge("Each order to Castorella Alimentos costs 1,000 euros more.", "orders", 1000, suppliers=[6])])),
    case("x-507", 5, "A relative capacity cut",
         T("Munich loses 60% of its storage space in weeks 7 to 9 while the racks are replaced.",
           add=[change("In weeks 7 to 9, Munich has 60% less capacity.",
                       capacity_pct=[{"warehouse": 2, "weeks": [7, 8, 9], "pct": -60}])])),
    case("x-508", 5, "Safety stock for chips",
         T("Keep 30 days of safety stock for all chips.",
           add=[stock_min("Each chips product (Coconut Chips 100 g, Mango Chips 80 g, Banana Chips 120 g) has at least 30 days "
                          "of stock at the end of each week.", [1, 2, 5], days=30)],
           debatable="'Chips' = the three products named Chips; Seaweed Snack and Rice Crackers are not chips.")),

    # ------------------------------------------------------------------ long cases (10 turns)
    case("x-L01", "long", "Ten turns: stock, closures, capacity, budget, replacement and removal",
         T("Keep 25 days of safety stock for all snacks.",
           add=[stock_min("Each snack has at least 25 days of stock at the end of each week.", SNACKS, days=25)]),
         T("Wiszelka Partners is closed in week 5. Don't order from them that week.",
           add=[line_max("No order line goes to Wiszelka Partners in week 5.", suppliers=[5], weeks=[5])]),
         T("Every order line to Mekoralis Trading must be a multiple of 50 units.",
           add=[multiple("Each order line to Mekoralis Trading is a multiple of 50 units.", 50, suppliers=[3])]),
         T("Because of a floor repair, Munich can only hold 30,000 units in weeks 7 and 8.",
           add=[change("In weeks 7 and 8, Munich can hold at most 30,000 units.",
                       capacity=[{"warehouse": 2, "week": wk, "capacity": 30000} for wk in (7, 8)])]),
         T("Spend at most 50,000 euros on purchases in week 1.",
           add=[total("The orders of week 1 cost at most 50,000 euros.", "spend", "<=", 50000, weeks=[1])]),
         T("Snacks in Munich now need 30 days instead of 25. Hamburg stays at 25 days. Replace the snack rule.",
           remove=["R1"],
           add=[stock_min("Each snack has at least 25 days of stock in Hamburg at the end of each week.", SNACKS, [1], days=25),
                stock_min("Each snack has at least 30 days of stock in Munich at the end of each week.", SNACKS, [2], days=30)]),
         T("Wiszelka reopened early. Remove the Wiszelka closure.", remove=["R2"]),
         T("Order from Castorella Alimentos only in weeks 2, 5, 8 and 11.",
           add=[line_max("No order line goes to Castorella Alimentos outside weeks 2, 5, 8 and 11.", suppliers=[6],
                         weeks=[1, 3, 4, 6, 7, 9, 10, 12, 13])]),
         T("Brenkhof Produktion can deliver at most 15,000 units of drinks this quarter.",
           add=[total("All orders of drinks to Brenkhof Produktion in weeks 1 to 13 have at most 15,000 units.", "quantity", "<=",
                      15000, suppliers=[2], products=DRINKS)]),
         T("Keep at least 400 units of Toothpaste 75 ml in Hamburg at the end of every week.",
           add=[stock_min("Hamburg has at least 400 units of Toothpaste 75 ml at the end of each week.", [23], [1], units=400)])),
    case("x-L02", "long", "Ten turns with a conflict question, a price change and a replacement",
         T("Keep 20 days of safety stock for drinks in both warehouses.",
           add=[stock_min("Each drink has at least 20 days of stock at the end of each week.", DRINKS, days=20)]),
         T("Do not order from Siamelle Naturals in weeks 2 to 4.",
           add=[line_max("No order line goes to Siamelle Naturals in weeks 2 to 4.", suppliers=[4], weeks=[2, 3, 4])]),
         T("Never hold more than 15 days of stock of any drink when a delivery of it arrives.",
           expect=["question"], mention=[["20 days", "20-day", "20", "R1"]],
           prove_infeasible=[stock_max("In a week in which a new order of it arrives, no drink has more than 15 days of stock.",
                                       DRINKS, days=15)],
           guess=dict(add=[stock_max("In a week in which a new order of it arrives, no drink has more than 45 days of stock.",
                                     DRINKS, days=45)])),
         T("Keep the 20-day minimum. Use a maximum of 45 days for drinks instead.", answers_previous=True,
           add=[stock_max("In a week in which a new order of it arrives, no drink has more than 45 days of stock.", DRINKS, days=45)]),
         T("Each order to Wiszelka Partners must have at least 3,000 units.",
           add=[order_min("Each order to Wiszelka Partners has at least 3,000 units in total.", 3000, suppliers=[5])]),
         T("Lotavana Foods charges 2.40 euros for Jasmine Rice 1 kg from week 5.",
           add=[change("From week 5, Lotavana Foods charges 2.40 euros for Jasmine Rice 1 kg.",
                       price=[{"supplier": 1, "product": 13, "price": 2.4, "weeks": list(range(5, 14))}])]),
         T("Siamelle can take orders again from week 3. Shorten their closure to week 2 only.",
           remove=["R2"], add=[line_max("No order line goes to Siamelle Naturals in week 2.", suppliers=[4], weeks=[2])]),
         T("Brenkhof Produktion can ship at most 8,000 units per week.",
           add=[total("The orders to Brenkhof Produktion have at most 8,000 units in each week.", "quantity", "<=", 8000,
                      suppliers=[2], per=["week"])]),
         T("Remove the maximum stock rule for drinks.", remove=["R3"]),
         T("Keep at least 600 units of Peanut Butter 350 g in Munich at the end of every week.",
           add=[stock_min("Munich has at least 600 units of Peanut Butter 350 g at the end of each week.", [16], [2], units=600)])),
]
