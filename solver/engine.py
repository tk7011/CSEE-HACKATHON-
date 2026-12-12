"""Fresh model per request. Only the data dictionary crosses the shared boundary."""

from collections import defaultdict
from decimal import Decimal
from math import lcm

from ortools.sat.python import cp_model

from . import constraints


def scaled(terms, bound=0):
    """Integerize a linear expression and its bound together, without rounding cents."""
    pairs = [(Decimal(str(rate)), var) for rate, var in terms]
    rhs = Decimal(str(bound))
    factor = lcm(
        rhs.as_integer_ratio()[1], *(r.as_integer_ratio()[1] for r, _ in pairs)
    )
    return (
        sum(int(rate * factor) * var for rate, var in pairs),
        int(rhs * factor),
        factor,
    )


def matches(keys, check, dimensions):
    filters = [
        (i, set(check[name]))
        for i, name in enumerate(dimensions)
        if check.get(name) is not None
    ]
    return [key for key in keys if all(key[i] in values for i, values in filters)]


class PurchaseModel:
    def __init__(self, data):
        self.data = data
        self.cp_model = cp_model.CpModel()
        self.quantity, self.line_ordered = {}, {}
        self.start_stock, self.end_stock, self.lost_sales = {}, {}, {}
        self.incoming = defaultdict(list)
        self.costs, self.caps = [], []
        self._purchases()
        self._inventory()

    def price(self, key):
        lane = self.data["lanes"][key[:2]]
        return lane["price_by_week"].get(key[3], lane["price"])

    def capacity(self, w, t):
        warehouse = self.data["warehouses"][w]
        return warehouse["capacity_by_week"].get(t, warehouse["capacity"])

    def _purchases(self):
        d, cp = self.data, self.cp_model
        for (s, p), lane in d["lanes"].items():
            lead = lane["lead_time_weeks"]
            if lead is None:
                continue
            for w in d["warehouses"]:
                for t in d["weeks"]:
                    if t + lead > d["weeks"][-1]:
                        continue
                    key = s, p, w, t
                    arrival = p, w, t + lead
                    # At most the arrival week's sales plus available end-stock capacity.
                    upper = self.capacity(w, t + lead) + d["demand"][arrival]
                    lower = max(1, lane["min_order_quantity"])
                    if lower > upper:
                        continue
                    q = self.quantity[key] = cp.new_int_var(0, upper, f"qty{key}")
                    used = self.line_ordered[key] = cp.new_bool_var(f"buy{key}")
                    cp.add(q >= lower * used)
                    cp.add(q <= upper * used)
                    self.incoming[arrival].append(key)
                    self.costs.append((self.price(key), q))
        for (s, _, _), (_, used) in self.orders(self.quantity).items():
            self.costs.append((d["suppliers"][s]["order_cost"], used))

    def orders(self, keys):
        # "An order line is one product in an order." Filter before grouping.
        groups = defaultdict(list)
        for key in keys:
            groups[key[0], key[2], key[3]].append(key)
        result = {}
        for group, lines in groups.items():
            used = self.cp_model.new_bool_var("selected_order")
            self.cp_model.add_max_equality(used, [self.line_ordered[k] for k in lines])
            result[group] = sum(self.quantity[k] for k in lines), used
        return result

    def _inventory(self):
        d, cp = self.data, self.cp_model
        for p, product in d["products"].items():
            prices = [
                self.price((s, p, None, d["weeks"][-1]))
                for s, i in d["lanes"]
                if i == p
            ]
            for w in d["warehouses"]:
                previous = d["stock"].get((p, w), 0)
                for t in d["weeks"]:
                    key = p, w, t
                    demand = d["demand"][key]
                    delivered = sum(self.quantity[k] for k in self.incoming[key])
                    start = previous + delivered + d["open_arrivals"].get(key, 0)
                    self.start_stock[key] = start
                    end = self.end_stock[key] = cp.new_int_var(
                        0, self.capacity(w, t), "stock"
                    )
                    lost = self.lost_sales[key] = cp.new_int_var(0, demand, "shortage")
                    empty = cp.new_bool_var("empty")
                    cp.add(end == start - demand + lost)
                    cp.add(end == 0).only_enforce_if(empty)
                    cp.add(lost == 0).only_enforce_if(empty.Not())
                    self.costs.extend(
                        [
                            (product["storage_cost"], end),
                            (product["shortage_cost"], lost),
                        ]
                    )
                    previous = end
                if prices:
                    self.costs.append(
                        (Decimal("-0.8") * Decimal(str(min(prices))), previous)
                    )
        for w in d["warehouses"]:
            for t in d["weeks"]:
                cp.add(
                    sum(self.end_stock[p, w, t] for p in d["products"])
                    <= self.capacity(w, t)
                )

    def aggregate(self, c, keys):
        cp = self.cp_model
        if c["type"] == "order_size_min":
            for units, used in self.orders(keys).values():
                cp.add(units >= c["value"] * used)
            return
        if c["measure"] == "orders":
            terms = [(1, used) for _, used in self.orders(keys).values()]
        else:
            terms = [
                (self.price(k) if c["measure"] == "spend" else 1, self.quantity[k])
                for k in keys
            ]
        total, bound, factor = scaled(terms, c["value"])
        gap = total - bound if c["op"] == "<=" else bound - total
        if c.get("penalty") is None:
            cp.add(gap <= 0)
        else:
            upper = abs(bound) + sum(
                abs(int(Decimal(str(r)) * factor)) * max(v.proto.domain)
                for r, v in terms
            )
            excess = cp.new_int_var(0, upper, "penalized_gap")
            cp.add_max_equality(excess, [0, gap])
            self.costs.append((Decimal(str(c["penalty"])) / factor, excess))

    def enforce(self, c):
        cp = self.cp_model
        kind = c["type"]
        if kind in ("start_stock_min", "end_stock_min"):
            inventory = (
                self.start_stock if kind == "start_stock_min" else self.end_stock
            )
            for p, w, t, minimum in c["items"]:
                cp.add(inventory[p, w, t] >= minimum)
        elif kind == "start_stock_max_on_arrival":
            for p, w, t, maximum in c["items"]:
                for key in self.incoming[p, w, t]:
                    cp.add(self.start_stock[p, w, t] <= maximum).only_enforce_if(
                        self.line_ordered[key]
                    )
        elif kind == "line_max":
            for item in c["items"]:
                constraints.line_limit(self, *item)
        elif kind == "lost_sales_max":
            keys = matches(self.lost_sales, c, ("products", "warehouses", "weeks"))
            cp.add(sum(self.lost_sales[k] for k in keys) <= c["value"])
        elif kind == "stock_value_max":
            for w, t, maximum in c["items"]:
                terms = [
                    (v, self.end_stock[int(p), w, t])
                    for p, v in c["unit_values"].items()
                ]
                value, limit, _ = scaled(terms, maximum)
                cp.add(value <= limit)
        elif kind == "cost_max":
            self.caps.append(c["value"])
        elif kind in ("multiple", "order_size_min", "sum"):
            keys = matches(
                self.quantity, c, ("suppliers", "products", "warehouses", "weeks")
            )
            if kind == "multiple":
                constraints.pack_size(self, keys, c["multiple"])
            else:
                self.aggregate(c, keys)
        else:
            raise ValueError(f"Unknown check {kind}")

    def finish(self):
        # Cost caps must include every penalty, regardless of rule order.
        cost, limit, _ = scaled(self.costs, min(self.caps, default=0))
        if self.caps:
            self.cp_model.add(cost <= limit)
        self.cp_model.minimize(cost)
