"""Helpers that turn a short label into a contract rule (CONTRACT.md section 2), for the corpus in replies.py."""
from __future__ import annotations

ALL_WEEKS = list(range(1, 14))


def _rule(rtype, scope, params):
    return {"type": rtype, "scope": {"suppliers": None, "products": None, "warehouses": None, "weeks": None, **scope},
            "params": params}


def cap(supplier, products, value, per=None, weeks=None):
    """At most `value` units of `products` from `supplier`, per week / month, or in total over `weeks`."""
    return _rule("sum_limit", {"suppliers": [supplier], "products": products, "weeks": weeks},
                 {"measure": "quantity", "op": "<=", "value": value, "per": [per] if per else None})


def price(supplier, product, value, from_week=1):
    return _rule("data_change", {}, {"changes": {"price": [
        {"supplier": supplier, "product": product, "price": value, "weeks": list(range(from_week, 14))}]}})


def pct(supplier, products, value, from_week=1):
    return _rule("data_change", {}, {"changes": {"price_pct": [
        {"supplier": supplier, "product": p, "pct": value, "weeks": list(range(from_week, 14))} for p in products]}})


def mult(supplier, product, multiple, weeks=None):
    return _rule("multiple_of", {"suppliers": [supplier], "products": [product], "weeks": weeks}, {"multiple": multiple})


def closed(supplier, weeks):
    """No orders from `supplier` in `weeks` (a closure blocks every order week it touches)."""
    return _rule("line_max", {"suppliers": [supplier], "weeks": weeks}, {"max_units": 0, "week_basis": "order"})


def new_lane(supplier, product, price_eur, lead_weeks, moq):
    return _rule("data_change", {}, {"changes": {"lane": [
        {"supplier": supplier, "product": product, "price": price_eur, "lead_time_weeks": lead_weeks,
         "min_order_quantity": moq}]}})


def not_before(supplier, product, first_week):
    return _rule("line_max", {"suppliers": [supplier], "products": [product], "weeks": list(range(1, first_week))},
                 {"max_units": 0})
