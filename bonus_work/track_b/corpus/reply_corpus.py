"""Our own labelled supplier replies for bonus track B (slice 4). Written by us, NOT taken from the kit, in many wordings.

Why: the kit gives six replies. A reader tuned on six emails tells us nothing about the seventh. These ~30 replies cover
the kinds of constraint a supplier can send (caps per week / month / in total, prices absolute and in %, pack sizes,
minimum order sizes, closures by date, new products with price / minimum / lead time / first week), plus replies that
must give a question (vague dates, an offer without a price) and replies that contain nothing useful.

`split`: "dev" may be looked at while improving a reader; "holdout" is only scored, never used to tune wording
(the same discipline as the final test, which rewords everything). The labels are contract rules (CONTRACT.md),
built by the helpers in labels.py; eval_replies.py scores a reader by comparing the *checker checks* the rules
produce, so two different JSON spellings of the same rule count as the same.

Dates: week 1 starts Monday 4 January 2027; a week belongs to the month of its Monday (Jan = 1-4, Feb = 5-8, Mar = 9-13).
Suppliers: 1 Lotavana, 2 Brenkhof, 3 Mekoralis, 4 Siamelle, 5 Wiszelka, 6 Castorella.
"""
from labels import cap, closed, mult, new_lane, not_before, pct, price

REPLIES = [
    # ---------------------------------------------------------------- caps
    {"id": "r01", "split": "dev", "sender": "Ana Ruiz <ana.ruiz@castorella.example>", "subject": "RE: Lime Soda",
     "body": "Hi,\n\nwe are short of cans. Until further notice we can ship no more than 1,200 units of Lime Soda 330 ml "
             "per week to you.\n\nKind regards\nAna",
     "expect": [cap(6, [11], 1200, per="week")]},
    {"id": "r02", "split": "dev", "sender": "Jonas Weber <j.weber@brenkhof.example>", "subject": "Oat Drink allocation",
     "body": "Hello team,\n\nOat Drink 1 l is on allocation this quarter. Your share is a maximum of 6,000 units in total "
             "until the end of March.\n\nRegards,\nJonas Weber\nBrenkhof Produktion",
     "expect": [cap(2, [10], 6000, weeks=list(range(1, 14)))]},
    {"id": "r03", "split": "holdout", "sender": "Thao Lien <thao.lien@mekoralis.example>", "subject": "Cashew Mix",
     "body": "Dear planning team,\n\nOur roasting line is busy with other customers. For Cashew Mix 200 g we can accept "
             "up to 3,000 units per month from you.\n\nKind regards\nThao",
     "expect": [cap(3, [4], 3000, per="month")]},
    {"id": "r04", "split": "holdout", "sender": "Niran Chaiyasit <niran@lotavana.example>", "subject": "Rice and curry paste",
     "body": "Dear customer,\n\nJasmine Rice 1 kg and Red Curry Paste 200 g share one packing line. Together we can give you "
             "at most 4,000 units of these two products per month in January, February and March.\n\nBest regards\nNiran",
     "expect": [cap(1, [13, 15], 4000, per="month")]},
    {"id": "r05", "split": "dev", "sender": "Tomasz Borek <t.borek@wiszelka.example>", "subject": "RE: Hand Soap",
     "body": "Hello,\n\nHand Soap 300 ml: no more than 2,500 units a week, please. Our filler is old.\n\nBest regards\nTomasz",
     "expect": [cap(5, [22], 2500, per="week")]},
    {"id": "r06", "split": "holdout", "sender": "Pim Sakda <pim@siamelle.example>", "subject": "Seaweed Snack capacity",
     "body": "Dear customer,\n\nthe seaweed harvest was small. We can deliver 5,000 units of Seaweed Snack 40 g at the "
             "most for the whole first quarter.\n\nKind regards\nPim Sakda",
     "expect": [cap(4, [6], 5000, weeks=list(range(1, 14)))]},

    # ---------------------------------------------------------------- prices
    {"id": "r07", "split": "dev", "sender": "Lucía Ferrán <lucia.ferran@castorella.example>", "subject": "Olive oil price",
     "body": "Dear team,\n\nfrom 1 March the price of Olive Oil 500 ml goes up to 5.10 euros per unit. Orders placed "
             "before that keep the old price.\n\nBest wishes\nLucía",
     "expect": [price(6, 17, 5.10, from_week=9)]},
    {"id": "r08", "split": "dev", "sender": "Henrik Voss <h.voss@brenkhof.example>", "subject": "Price list 2027",
     "body": "Hello,\n\nwith the new year our energy costs went up. All prices of Shampoo 300 ml and Body Lotion 250 ml "
             "rise by 5 percent for orders from 1 February.\n\nBest regards\nHenrik Voss",
     "expect": [pct(2, [19, 21], 5, from_week=5)]},
    {"id": "r09", "split": "holdout", "sender": "Thao Lien <thao.lien@mekoralis.example>", "subject": "Good news",
     "body": "Hello,\n\nfreight from our port got cheaper. From 18 January, Waste Bags 30-pack cost 1.45 euros per unit "
             "instead of 1.60.\n\nKind regards\nThao Lien",
     "expect": [price(3, 30, 1.45, from_week=3)]},
    {"id": "r10", "split": "holdout", "sender": "Tomasz Borek <t.borek@wiszelka.example>", "subject": "Prices Q1",
     "body": "Hello,\n\nwe must pass on higher paper prices: Kitchen Roll 4-pack becomes 8% more expensive for every order "
             "you place from 8 February.\n\nBest regards\nTomasz Borek",
     "expect": [pct(5, [29], 8, from_week=6)]},
    {"id": "r11", "split": "dev", "sender": "Niran Chaiyasit <niran@lotavana.example>", "subject": "Mango Chips",
     "body": "Dear planning team,\n\nthe mango season was very good. Mango Chips 80 g prices fall by 10 percent from "
             "week 5.\n\nBest regards\nNiran",
     "expect": [pct(1, [2], -10, from_week=5)]},

    # ---------------------------------------------------------------- pack sizes, minimum order size
    {"id": "r12", "split": "dev", "sender": "Ana Ruiz <ana.ruiz@castorella.example>", "subject": "New pallets",
     "body": "Hi,\n\nwe changed to new pallets. Tomato Passata 700 g can only be ordered in multiples of 600 units from "
             "now on.\n\nThanks\nAna",
     "expect": [mult(6, 18, 600)]},
    {"id": "r13", "split": "holdout", "sender": "Jonas Weber <j.weber@brenkhof.example>", "subject": "Cartons",
     "body": "Hello,\n\nplease note: Laundry Detergent 1 l ships in cartons of 24, so order quantities have to be multiples "
             "of 24.\n\nRegards\nJonas",
     "expect": [mult(2, 26, 24)]},
    {"id": "r14", "split": "holdout", "sender": "Thao Lien <thao.lien@mekoralis.example>", "subject": "Rice Crackers",
     "body": "Hello,\n\nRice Crackers 150 g now come in boxes of 250. Please order full boxes only (250, 500, 750 and so "
             "on).\n\nKind regards\nThao",
     "expect": [mult(3, 3, 250)]},

    # ---------------------------------------------------------------- closures
    {"id": "r15", "split": "dev", "sender": "Henrik Voss <h.voss@brenkhof.example>", "subject": "Inventory",
     "body": "Hello,\n\nour warehouse is closed for the yearly inventory from 8 to 14 March. We cannot take orders in that "
             "week.\n\nBest regards\nHenrik",
     "expect": [closed(2, [10])]},
    {"id": "r16", "split": "dev", "sender": "Lucía Ferrán <lucia.ferran@castorella.example>", "subject": "Line repair",
     "body": "Dear team,\n\nwe will be closed from 18 January to 31 January to repair the bottling line. No orders in "
             "these two weeks, please.\n\nBest wishes\nLucía",
     "expect": [closed(6, [3, 4])]},
    {"id": "r17", "split": "holdout", "sender": "Pim Sakda <pim@siamelle.example>", "subject": "Holiday",
     "body": "Dear customer,\n\nour company holiday is 22 February - 7 March. We accept no orders during this "
             "time.\n\nKind regards\nPim",
     "expect": [closed(4, [8, 9])]},
    {"id": "r18", "split": "holdout", "sender": "Tomasz Borek <t.borek@wiszelka.example>", "subject": "Easter",
     "body": "Hello,\n\nplease remember our plant shutdown from 29 March to 4 April.\n\nBest regards\nTomasz",
     "expect": [closed(5, [13])]},

    # ---------------------------------------------------------------- new products (lanes)
    {"id": "r19", "split": "dev", "sender": "Ana Ruiz <ana.ruiz@castorella.example>", "subject": "Passata partner",
     "body": "Hi,\n\nwe can now also offer Coconut Milk 400 ml from a partner in Portugal:\n- 1.50 euros per unit\n"
             "- minimum 800 units per order\n- lead time 3 weeks\n\nThanks\nAna",
     "expect": [new_lane(6, 14, 1.50, 3, 800)]},
    {"id": "r20", "split": "holdout", "sender": "Jonas Weber <j.weber@brenkhof.example>", "subject": "RE: Peanut Butter?",
     "body": "Hello,\n\nyes, we can make Peanut Butter 350 g for you. The price is 2.20 euros per unit, the minimum order "
             "is 500 units and the lead time is 2 weeks. The first possible order is week 4, because we need your "
             "label first.\n\nRegards\nJonas Weber",
     "expect": [new_lane(2, 16, 2.20, 2, 500), not_before(2, 16, 4)]},
    {"id": "r21", "split": "dev", "sender": "Thao Lien <thao.lien@mekoralis.example>", "subject": "Mango Chips offer",
     "body": "Hello,\n\nwe can offer Mango Chips 80 g: 1.70 euros per unit, minimum 400 units, lead time 5 weeks like our "
             "other products.\n\nKind regards\nThao",
     "expect": [new_lane(3, 2, 1.70, 5, 400)]},

    # ---------------------------------------------------------------- several constraints in one reply
    {"id": "r22", "split": "dev", "sender": "Niran Chaiyasit <niran@lotavana.example>", "subject": "Banana Chips update",
     "body": "Dear planning team,\n\ntwo changes for Banana Chips 120 g:\n1. We can deliver at most 2,000 units per week.\n"
             "2. From 1 March the price is 1.25 euros per unit.\nPlease also note that we are closed from 15 to 21 "
             "February for the national holiday.\n\nBest regards\nNiran",
     "expect": [cap(1, [5], 2000, per="week"), price(1, 5, 1.25, from_week=9), closed(1, [7])]},
    {"id": "r23", "split": "holdout", "sender": "Henrik Voss <h.voss@brenkhof.example>", "subject": "Ginger Shot",
     "body": "Hello,\n\nGinger Shot 60 ml is popular. We can only accept up to 1,500 units per week, and from 15 February "
             "orders must be in multiples of 150.\n\nBest regards\nHenrik",
     "expect": [cap(2, [8], 1500, per="week"), mult(2, 8, 150, weeks=list(range(7, 14)))]},
    {"id": "r24", "split": "holdout", "sender": "Tomasz Borek <t.borek@wiszelka.example>", "subject": "Dish Soap",
     "body": "Hello,\n\nDish Soap 500 ml gets 4 percent more expensive for orders from 1 March, and we can deliver at "
             "most 9,000 units of it in total until the end of March.\n\nBest regards\nTomasz",
     "expect": [pct(5, [25], 4, from_week=9), cap(5, [25], 9000, weeks=list(range(1, 14)))]},

    # ---------------------------------------------------------------- must ask (question), no silent guess
    {"id": "r25", "split": "dev", "sender": "Lucía Ferrán <lucia.ferran@castorella.example>", "subject": "Spring",
     "body": "Dear team,\n\nwe will close for a few days at the end of February for maintenance. I will send the exact "
             "dates soon.\n\nBest wishes\nLucía",
     "expect": [], "questions": 1},
    {"id": "r26", "split": "holdout", "sender": "Thao Lien <thao.lien@mekoralis.example>", "subject": "Coconut Milk",
     "body": "Hello,\n\nwe could start to supply Coconut Milk 400 ml soon. The lead time would be 5 weeks. I will send "
             "the price list next week.\n\nKind regards\nThao",
     "expect": [], "questions": 1},

    # ---------------------------------------------------------------- nothing useful
    {"id": "r27", "split": "dev", "sender": "Pim Sakda <pim@siamelle.example>", "subject": "Happy new year",
     "body": "Dear customer,\n\nhappy new year from all of us! Thank you for the good cooperation. Our catalogue for the "
             "summer will follow in May.\n\nKind regards\nPim",
     "expect": [], "nothing": True},
    {"id": "r28", "split": "holdout", "sender": "Jonas Weber <j.weber@brenkhof.example>", "subject": "RE: capacity",
     "body": "Hello,\n\nthanks for asking. Everything stays as agreed: prices, minimum quantities and lead times do not "
             "change in the first quarter.\n\nRegards\nJonas",
     "expect": [], "nothing": True},
    {"id": "r29", "split": "holdout", "sender": "Niran Chaiyasit <niran@lotavana.example>", "subject": "Autumn",
     "body": "Dear planning team,\n\nfor the second half of the year we plan a new coconut water in a 1 l bottle. I will "
             "tell you more in summer.\n\nBest regards\nNiran",
     "expect": [], "nothing": True},
    {"id": "r30", "split": "dev", "sender": "Ana Ruiz <ana.ruiz@castorella.example>", "subject": "RE: Coconut chips?",
     "body": "Hi,\n\nsorry, we do not produce coconut chips or any snacks.\n\nThanks\nAna",
     "expect": [], "nothing": True},
]
