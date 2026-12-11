"""Solver-only CP-SAT operations. Call between build_model and solve."""
from decimal import Decimal
from math import lcm


def safety_stock(model, data, products, warehouses, days):
    """KIT_README: 'It applies from the first week in which a new order of the product can arrive.'"""
    if not isinstance(days, int) or days < 0:
        raise ValueError("Expected nonnegative whole days")
    warehouses = tuple(warehouses)
    for p in products:
        lead = min(lane["lead_time_weeks"] for (_, product), lane in data.lanes.items()
                   if product == p)
        for w in warehouses:
            demand = sum(data.demand[p, w, t] for t in data.weeks)
            horizon = 7 * len(data.weeks)
            minimum = (demand * days + horizon - 1) // horizon
            for t in data.weeks:
                if t >= data.weeks[0] + lead:
                    model.cp_model.add(model.end_stock[p, w, t] >= minimum)


def arrival_limit(model, data, product, warehouse, week, maximum):
    """Existing stock and open orders alone do not trigger this limit."""
    key = product, warehouse, week
    for (s, p), lane in data.lanes.items():
        if p == product:
            line = s, p, warehouse, week - lane["lead_time_weeks"]
            if line in model.line_ordered:
                model.cp_model.add(model.start_stock[key] <= maximum).only_enforce_if(
                    model.line_ordered[line])


def line_limit(model, supplier, product, warehouse, week, maximum, unless_below=None):
    key = supplier, product, warehouse, week
    if key not in model.quantity:  # no possible order arriving within horizon
        return
    cp = model.cp_model
    limit = cp.add(model.quantity[key] <= maximum)
    if unless_below is not None:
        exception = cp.new_bool_var(f"low_stock_{key}")
        cp.add(model.start_stock[key[1:]] < unless_below).only_enforce_if(exception)
        limit.only_enforce_if(exception.Not())


def pack_size(model, keys, size):
    if not isinstance(size, int) or size <= 0:
        raise ValueError("Expected positive pack size")
    for key in keys:
        model.cp_model.add_modulo_equality(0, model.quantity[key], size)


def total_limit(model, keys, op, value, price=None):
    """Sum quantity or spend. Pass price(key) for effective order-week prices."""
    keys = tuple(keys)
    weights = [Decimal(str(price(k) if price else 1)) for k in keys]
    bound = Decimal(str(value))
    scale = lcm(*(x.as_integer_ratio()[1] for x in [bound, *weights]))
    total = sum(int(weight * scale) * model.quantity[k] for k, weight in zip(keys, weights))
    if op not in ("<=", ">="):
        raise ValueError(op)
    rhs = int(bound * scale)
    model.cp_model.add(total <= rhs if op == "<=" else total >= rhs)


def capacity_limit(model, data, warehouse, week, units):
    """Tighten the existing end-stock capacity for a single week."""
    if not 0 <= units <= data.warehouses[warehouse]["capacity"]:
        raise ValueError("Capacity increases require rebuilding base bounds")
    model.cp_model.add(sum(model.end_stock[p, warehouse, week] for p in data.products) <= units)
