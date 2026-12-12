"""Experimental, independent SCIP formulation of the v0.5 purchase problem."""

from collections import defaultdict
from time import monotonic

from ortools.linear_solver import pywraplp

from shared import rules as contract

from .engine import matches

DIMS = ("suppliers", "products", "warehouses", "weeks")


class Milp:
    def __init__(self, data):
        self.data = data
        m = self.m = pywraplp.Solver.CreateSolver("SCIP")
        if m is None:
            raise RuntimeError("SCIP unavailable in this OR-Tools build")
        # SCIP concurrent solving isn't guaranteed in all distributions.
        m.SetNumThreads(4)
        self.qty, self.used, self.costs, self.caps = {}, {}, [], []
        self.arrivals = defaultdict(list)
        self.start, self.end, self.lost = {}, {}, {}
        self.add_lines()
        self.add_stock()

    def cap(self, w, t):
        wh = self.data["warehouses"][w]
        return wh["capacity_by_week"].get(t, wh["capacity"])

    def price(self, k):
        lane = self.data["lanes"][k[:2]]
        return lane["price_by_week"].get(k[3], lane["price"])

    def add_lines(self):
        m, d = self.m, self.data
        for (s, p), lane in d["lanes"].items():
            lead = lane["lead_time_weeks"]
            if lead is None:
                continue
            for w in d["warehouses"]:
                for t in d["weeks"]:
                    if t + lead > d["weeks"][-1]:
                        continue
                    a = p, w, t + lead
                    k = s, p, w, t
                    # A delivery cannot exceed sales plus room for remaining stock.
                    upper = self.cap(w, t + lead) + d["demand"][a]
                    lower = max(1, lane["min_order_quantity"])
                    if upper < lower:
                        continue
                    q = self.qty[k] = m.IntVar(0, upper, "")
                    used = self.used[k] = m.BoolVar("")
                    m.Add(q >= lower * used)
                    m.Add(q <= upper * used)
                    self.arrivals[a].append(k)
                    self.costs.append(self.price(k) * q)
        for (s, _, _), (_, flag) in self.group(self.qty):
            self.costs.append(d["suppliers"][s]["order_cost"] * flag)

    def group(self, keys):
        groups = defaultdict(list)
        for k in keys:
            groups[k[0], k[2], k[3]].append(k)
        for group, lines in groups.items():
            flag = self.m.BoolVar("")
            for k in lines:
                self.m.Add(flag >= self.used[k])
            self.m.Add(flag <= self.m.Sum(self.used[k] for k in lines))
            yield group, (self.m.Sum(self.qty[k] for k in lines), flag)

    def add_stock(self):
        m, d = self.m, self.data
        for p, product in d["products"].items():
            prices = [
                self.price((s, p, None, d["weeks"][-1]))
                for s, i in d["lanes"]
                if i == p
            ]
            for w in d["warehouses"]:
                prev = d["stock"].get((p, w), 0)
                for t in d["weeks"]:
                    k = p, w, t
                    demand = d["demand"][k]
                    cap = self.cap(w, t)
                    # Integer orders and mutually exclusive shortage/end stock imply integral balances.
                    end = self.end[k] = m.NumVar(0, cap, "")
                    lost = self.lost[k] = m.NumVar(0, demand, "")
                    empty = m.BoolVar("")
                    m.Add(end <= cap * (1 - empty))
                    m.Add(lost <= demand * empty)
                    start = self.start[k] = (
                        prev
                        + d["open_arrivals"].get(k, 0)
                        + m.Sum(self.qty[j] for j in self.arrivals[k])
                    )
                    m.Add(end - lost == start - demand)
                    self.costs.extend(
                        [product["storage_cost"] * end, product["shortage_cost"] * lost]
                    )
                    prev = end
                if prices:
                    self.costs.append(-0.8 * min(prices) * prev)
        for w in d["warehouses"]:
            for t in d["weeks"]:
                m.Add(m.Sum(self.end[p, w, t] for p in d["products"]) <= self.cap(w, t))

    def stock_bound(self, p, w, t):
        return self.cap(w, t) + self.data["demand"][p, w, t]

    def enforce(self, c):
        m = self.m
        kind = c["type"]
        if kind in ("start_stock_min", "end_stock_min"):
            inventory = self.start if kind == "start_stock_min" else self.end
            for p, w, t, value in c["items"]:
                m.Add(inventory[p, w, t] >= value)
        elif kind == "start_stock_max_on_arrival":
            for p, w, t, value in c["items"]:
                slack = max(0, self.stock_bound(p, w, t) - value)
                for k in self.arrivals[p, w, t]:
                    m.Add(self.start[p, w, t] <= value + slack * (1 - self.used[k]))
        elif kind == "line_max":
            for s, p, w, t, value, below in c["items"]:
                k = s, p, w, t
                if k not in self.qty:
                    continue
                q = self.qty[k]
                if below is None:
                    m.Add(q <= value)
                else:
                    exempt = m.BoolVar("")
                    upper = self.stock_bound(p, w, t)
                    m.Add(
                        self.start[p, w, t]
                        <= below - 1 + max(0, upper - below + 1) * (1 - exempt)
                    )
                    m.Add(q <= value + max(0, q.ub() - value) * exempt)
        elif kind == "cost_max":
            self.caps.append(c["value"])
        elif kind == "stock_value_max":
            for w, t, value in c["items"]:
                m.Add(
                    m.Sum(
                        rate * self.end[int(p), w, t]
                        for p, rate in c["unit_values"].items()
                    )
                    <= value
                )
        elif kind == "lost_sales_max":
            keys = matches(self.lost, c, DIMS[1:])
            m.Add(m.Sum(self.lost[k] for k in keys) <= c["value"])
        elif kind == "multiple":
            size = c["multiple"]
            for k in matches(self.qty, c, DIMS):
                q = self.qty[k]
                m.Add(q == size * m.IntVar(0, int(q.ub()) // size, ""))
        elif kind == "order_size_min":
            for _, (units, flag) in self.group(matches(self.qty, c, DIMS)):
                m.Add(units >= c["value"] * flag)
        elif kind == "sum":
            keys = matches(self.qty, c, DIMS)
            if c["measure"] == "orders":
                total = m.Sum(flag for _, (_, flag) in self.group(keys))
            else:
                total = m.Sum(
                    self.qty[k] * (self.price(k) if c["measure"] == "spend" else 1)
                    for k in keys
                )
            gap = total - c["value"] if c["op"] == "<=" else c["value"] - total
            if c.get("penalty") is None:
                m.Add(gap <= 0)
            else:
                if c["penalty"] < 0:
                    raise ValueError("Negative penalty unsupported")
                excess = m.NumVar(0, m.infinity(), "")
                m.Add(excess >= gap)
                self.costs.append(c["penalty"] * excess)
        else:
            raise ValueError(kind)


def solve_milp(rules, db_path, time_limit_s=120):
    deadline = monotonic() + time_limit_s

    def failure(status):
        return {
            "status": status,
            "orders": [],
            "cost": None,
            "reason": status,
            "rule_effects": {},
        }

    if time_limit_s <= 0:
        return failure("timeout")
    active = [contract.normalize_rule(r) for r in rules]
    for r in active:
        issues = contract.validate_rule(r)
        if issues:
            raise ValueError(issues)
    data = contract.apply_rule_changes(contract.load_data(db_path), active)
    model = Milp(data)
    for r in active:
        for c in contract.rule_to_checks(r, data):
            model.enforce(c)
    m = model.m
    cost = m.Sum(model.costs)
    if model.caps:
        m.Add(cost <= min(model.caps))
    m.Minimize(cost)
    remaining = int(1000 * (deadline - monotonic() - 0.1))
    if remaining <= 0:
        return failure("timeout")
    m.SetTimeLimit(remaining)
    status = m.Solve()
    if status == m.INFEASIBLE:
        return failure("infeasible")
    if status not in (m.FEASIBLE, m.OPTIMAL):
        return failure("timeout" if status == m.NOT_SOLVED else "error")
    orders = [
        {
            "SupplierId": s,
            "ProductId": p,
            "WarehouseId": w,
            "OrderWeek": t,
            "Quantity": q,
        }
        for (s, p, w, t), v in sorted(model.qty.items())
        if (q := round(v.solution_value()))
    ]
    checked = contract.check_plan(db_path, orders, active)
    if not checked["valid"] or not checked["all_rules_obeyed"]:
        return failure("invalid")
    return {
        "status": "ok",
        "orders": orders,
        "cost": checked["cost"],
        "reason": None,
        "rule_effects": {
            r.get("id", str(i)): r.get("description") or contract.describe(r)
            for i, r in enumerate(active, 1)
        },
    }
