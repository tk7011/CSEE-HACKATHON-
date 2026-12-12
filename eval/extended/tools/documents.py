"""The attachments of the extended cases (level 3 and a few others).

Written here as text so a reviewer can read them next to the case that uses them; `make_cases.py` writes them
to eval/extended/documents/ (the folder run_tests.py reads, <cases>/../documents). PDFs are made with fpdf2
(`pip install fpdf2`, only needed to regenerate; the generated files are committed).

Every document mixes the rule with material that must NOT become a rule (drafts, proposals, other topics,
superseded messages), the way the kit's documents do.
"""

TEXT_DOCUMENTS = {
    # x-301: the latest message corrects the first one; only orders placed in weeks 6 and 7 are blocked.
    "castorella_maintenance.eml": """From: Lucía Ferrán <lucia.ferran@castorella.example>
To: Purchasing <purchasing@ourcompany.example>
Subject: RE: RE: Line maintenance in Q1
Date: Thu, 7 Jan 2027 16:12:00 +0100

Hello again,

small correction to my message from Tuesday: the maintenance was moved by one week. We will not be able to
accept orders placed in weeks 6 and 7. Orders placed in week 5 are fine again, sorry for the confusion.

Our prices stay as agreed in the framework contract.

Best regards
Lucía Ferrán
Castorella Alimentos

-----Original message-----
From: Purchasing <purchasing@ourcompany.example>
Date: Wed, 6 Jan 2027 09:03:00 +0100
Subject: RE: Line maintenance in Q1

Hi Lucía, thanks for letting us know. Does this affect the olive oil from your second plant too?

Kind regards, Purchasing

-----Original message-----
From: Lucía Ferrán <lucia.ferran@castorella.example>
Date: Tue, 5 Jan 2027 11:47:00 +0100
Subject: Line maintenance in Q1

Dear partners,

our bottling line needs maintenance. We cannot accept orders placed in weeks 5 and 6. This applies to all
products, from both plants.

Best regards
Lucía Ferrán
""",
    # x-302: two decisions, one proposal that was not decided, one item for information only.
    "ops_meeting_2027-01-11.txt": """OPERATIONS MEETING - Monday, 11 January 2027
Present: J. Albers (purchasing), M. Kowalczyk (warehouse Hamburg), S. Demir (warehouse Munich), R. Nguyen (sales)

1. Coconut supply
   Lotavana Foods expects a weak harvest. DECISION: we buy at most 2,500 units of Coconut Milk 400 ml from
   Lotavana Foods this quarter. Brenkhof can cover the rest.

2. Hand Soap availability
   R. Nguyen proposed to keep 30 days of safety stock for Hand Soap 300 ml. Not decided; purchasing will check
   the cost first and come back next week.

3. Seaweed Snack in Hamburg
   Retail complaints about empty shelves. DECISION: Hamburg keeps at least 600 units of Seaweed Snack 40 g at
   the end of each week.

4. Information: the Munich team starts the yearly stock count preparation in March. No impact on purchasing.

Next meeting: 18 January 2027.
""",
    # x-303: one row per rule, only approved rows count ("Both" = one rule for both warehouses).
    "safety_days_list.csv": """Product,Warehouse,Safety stock (days),Status,Requested by
Mango Chips 80 g,Hamburg,20,approved,M. Kowalczyk
Mango Chips 80 g,Munich,12,approved,S. Demir
Hand Soap 300 ml,Both,15,approved,J. Albers
Deodorant 50 ml,Munich,25,pending,S. Demir
Lime Soda 330 ml,Hamburg,30,rejected,R. Nguyen
""",
    # x-305: confirmed rows only; "all products" = every product of that supplier.
    "supplier_pack_sizes.csv": """Supplier,Product,Pack size (units),Status
Mekoralis Trading,all products,100,confirmed
Siamelle Naturals,Shampoo 300 ml,240,confirmed
Wiszelka Partners,Dish Soap 500 ml,250,draft
""",
    # x-306: price change valid for orders placed from Monday 8 February 2027 = week 6.
    "wiszelka_price_update.eml": """From: Tomasz Wiszelka <t.wiszelka@wiszelka.example>
To: Purchasing <purchasing@ourcompany.example>
Subject: Price update 2027
Date: Mon, 11 Jan 2027 08:30:00 +0100

Dear customer,

because of higher raw material costs we have to adjust two prices. The new prices apply to all orders
placed from Monday, 8 February 2027:

  Hand Soap 300 ml      1.62 EUR per unit (until then 1.45 EUR)
  Dish Soap 500 ml      1.38 EUR per unit (until then 1.30 EUR)

All other prices, lead times and minimum order quantities stay unchanged.

Kind regards
Tomasz Wiszelka
Wiszelka Partners
""",
    # x-307: 8 to 28 February 2027 = weeks 6, 7 and 8 (Monday of week 6 to Sunday of week 8).
    "munich_facility_notice.txt": """FACILITY NOTICE - WAREHOUSE MUNICH

Subject: Sprinkler system upgrade

From Monday, 8 February 2027 until Sunday, 28 February 2027 the sprinkler system in halls B and C is replaced.
During this time the usable storage space in Munich is reduced to 30,000 units in total.

From 1 March 2027 the full space is available again.
The loading docks stay open; deliveries can be received as usual.

S. Demir, warehouse manager Munich
""",
    # x-310: absolute forecast values for one warehouse and week each.
    "promotion_forecast.csv": """Product,Warehouse,Week,Updated forecast (units),Reason
Lime Soda 330 ml,Munich,6,900,summer drinks promotion
Lime Soda 330 ml,Munich,7,900,summer drinks promotion
Iced Green Tea 500 ml,Hamburg,8,1200,listing at a new retailer
""",
    # x-311: the request depends on a lead time that the data does not have.
    "category_manager_request.txt": """Note from the category manager Personal Care, 12 January 2027

Brenkhof's price for Body Lotion 250 ml is too high for our margin. From now on, please buy all
Body Lotion 250 ml from Wiszelka Partners only. No more Body Lotion orders to Brenkhof.

Thanks, A. Richter
""",
    # x-309: an order = all products one supplier gets for one warehouse in one week (README).
    "brenkhof_minimum_order.eml": """From: Jana Brenk <j.brenk@brenkhof.example>
To: Purchasing <purchasing@ourcompany.example>
Subject: New minimum per delivery
Date: Fri, 8 Jan 2027 14:05:00 +0100

Hello,

our new truck schedule makes small deliveries too expensive. From now on, every order we deliver to one of your
warehouses must contain at least 2,000 units in total, all products together. Orders below that cannot be
accepted. Minimum quantities per product stay as they are.

We also plan a new product line for the summer; I will send details in April.

Best regards
Jana Brenk
Brenkhof Produktion
""",
}

PDF_DOCUMENTS = {
    # x-304: one budget rule; the stock section points elsewhere and gives no rule.
    "finance_policy_2027.pdf": [
        ("title", "Finance Policy 2027 - Purchasing"),
        ("p", "Valid from 4 January 2027. Owner: Finance department."),
        ("h", "1. Scope"),
        ("p", "This policy applies to all purchase orders of finished goods for the warehouses Hamburg and Munich."),
        ("h", "2. Weekly purchasing budget"),
        ("p", "The purchase value of all orders placed in one calendar week must not exceed EUR 35,000. The purchase "
              "value is quantity times unit price. Fixed order costs and fees do not count towards this limit."),
        ("h", "3. Stock levels"),
        ("p", "Safety stock targets are set by the warehouse teams and are not part of this policy."),
        ("h", "4. Approvals"),
        ("p", "Orders above EUR 20,000 need a second signature. This does not change the plan."),
    ],
    # x-308: a supplier-wide lead time change.
    "mekoralis_lead_times.pdf": [
        ("title", "Mekoralis Trading - Customer Information"),
        ("p", "Date: 6 January 2027"),
        ("h", "Longer lead times"),
        ("p", "Because of congestion in our port of departure, the lead time for all our products increases to "
              "7 weeks for every order placed from week 1 of 2027 (4 January) on. Minimum order quantities and prices "
              "do not change."),
        ("p", "We expect the situation to normalise in the second quarter and will inform you in time."),
        ("p", "Mekoralis Trading, customer service"),
    ],
}


def write_all(folder) -> list[str]:
    from pathlib import Path

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    names = []
    for name, text in TEXT_DOCUMENTS.items():
        (folder / name).write_text(text, encoding="utf-8")
        names.append(name)
    for name, blocks in PDF_DOCUMENTS.items():
        _write_pdf(folder / name, blocks)
        names.append(name)
    return names


def _write_pdf(path, blocks) -> None:
    from fpdf import FPDF

    pdf = FPDF(format="A4")
    pdf.set_creation_date(__import__("datetime").datetime(2027, 1, 4))  # reproducible bytes
    pdf.add_page()
    for kind, text in blocks:
        if kind == "title":
            pdf.set_font("Helvetica", "B", 16)
            pdf.multi_cell(0, 9, text, new_x="LMARGIN", new_y="NEXT")
            pdf.ln(2)
        elif kind == "h":
            pdf.set_font("Helvetica", "B", 12)
            pdf.ln(2)
            pdf.multi_cell(0, 7, text, new_x="LMARGIN", new_y="NEXT")
        else:
            pdf.set_font("Helvetica", "", 11)
            pdf.multi_cell(0, 6, text, new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1)
    pdf.output(str(path))
