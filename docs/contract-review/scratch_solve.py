"""Scratch solver check (NOT team code): planner.py + generic check->constraint translation of rules.rule_to_checks."""
import sys, json, time, math
REPO = __import__("os").path.abspath(__import__("os").path.join(__import__("os").path.dirname(__file__), "..", ".."))
sys.path[:0] = [REPO + "/planner", REPO + "/shared", REPO + "/tests"]
import planner, rules as R, checker
from ortools.sat.python import cp_model
S = planner.MONEY_SCALE
DB = REPO + "/data/db.sqlite"

def arrivals_keys(m, data, p, w, wk):
    return [k for k in m.quantity if k[1] == p and k[2] == w and k[3] + data.lanes[k[0], p]["lead_time_weeks"] == wk]

def add_check(m, data, c, tag):
    cm = m.cp_model; t = c["type"]
    if t in ("end_stock_min", "start_stock_min"):
        src = m.end_stock if t == "end_stock_min" else m.start_stock
        for p, w, wk, u in c["items"]: cm.add(src[p, w, wk] >= u)
    elif t == "start_stock_max_on_arrival":
        for p, w, wk, u in c["items"]:
            for k in arrivals_keys(m, data, p, w, wk):
                cm.add(m.start_stock[p, w, wk] <= u).only_enforce_if(m.line_ordered[k])
    elif t == "line_max":
        for s, p, w, wk, mx, below in c["items"]:
            k = (s, p, w, wk)
            if k not in m.quantity: continue
            if below is None: cm.add(m.quantity[k] <= mx); continue
            low = cm.new_bool_var("")
            cm.add(m.start_stock[p, w, wk] <= below - 1).only_enforce_if(low)
            cm.add(m.start_stock[p, w, wk] >= below).only_enforce_if(low.Not())
            cm.add(m.quantity[k] <= mx).only_enforce_if(low.Not())
    elif t in ("sum", "order_size_min", "multiple"):
        f = [c.get("suppliers"), c.get("products"), c.get("warehouses"), c.get("weeks")]
        sel = [k for k in m.quantity if all(a is None or k[i] in a for i, a in enumerate(f))]
        if t == "multiple":
            for k in sel:
                n = cm.new_int_var(0, 10**7, ""); cm.add(m.quantity[k] == c["multiple"] * n)
            return
        orders = {}
        for k in sel: orders.setdefault((k[0], k[2], k[3]), []).append(k)
        ys = {}
        for o, ks in orders.items():
            y = cm.new_bool_var("")
            for k in ks: cm.add(m.line_ordered[k] <= y)
            cm.add(y <= sum(m.line_ordered[k] for k in ks)); ys[o] = y
        if t == "order_size_min":
            for o, ks in orders.items(): cm.add(sum(m.quantity[k] for k in ks) >= c["value"] * ys[o])
            return
        meas = c["measure"]
        if meas == "quantity": tot, scale = sum(m.quantity[k] for k in sel), 1
        elif meas == "spend": tot, scale = sum(round(data.lanes[k[0], k[1]]["price"] * S) * m.quantity[k] for k in sel), S
        else: tot, scale = sum(ys.values()), 1
        val = round(c["value"] * scale)
        if c.get("penalty") is not None:
            over = cm.new_int_var(0, 10**12, ""); cm.add(over >= tot - val)
            m.cost_terms.append(round(c["penalty"] * S / scale) * over)
        elif c["op"] == "<=": cm.add(tot <= val)
        else: cm.add(tot >= val)
    elif t == "lost_sales_max":
        f = [c.get("products"), c.get("warehouses"), c.get("weeks")]
        cm.add(sum(v for k, v in m.lost_sales.items() if all(a is None or k[i] in a for i, a in enumerate(f))) <= c["value"])
    elif t == "stock_value_max":
        for w, wk, mx in c["items"]:
            cm.add(sum(round(u * S) * m.end_stock[int(p), w, wk] for p, u in c["unit_values"].items()) <= round(mx * S))
    elif t == "cost_max":  # the planner's objective terms are the plan cost (penalty terms added above count too)
        cm.add(sum(m.cost_terms) <= round(c["value"] * S))
    else:
        raise ValueError(t)

def run(rule_list, det=20.0):
    data = planner.load_data(DB); m = planner.build_model(data)
    rd = R.load_data(DB)
    rules_with_ids = [dict(r, id=f"R{i+1}") for i, r in enumerate(rule_list)]
    for r in rules_with_ids:
        for c in R.rule_to_checks(r, rd): add_check(m, data, c, r["id"])
    t0 = time.time(); plan = planner.solve(m, det)
    if plan is None: return {"status": "infeasible", "secs": round(time.time() - t0, 1)}
    res = R.check_plan(DB, plan["orders"], rules_with_ids)
    return {"status": plan["status"], "solver_cost": round(plan["cost"]), "checker_cost": round(res["cost"]),
            "valid": res["valid"], "rules": {k: (v["obeyed"], v["violations"][:2]) for k, v in res["rules"].items()},
            "secs": plan["seconds"], "lines": len(plan["orders"]), "penalties": round(res["cost_parts"]["penalties"])}

if __name__ == "__main__":
    cases = json.load(open(sys.argv[1]))
    only = sys.argv[2:] or list(cases)
    for name in only:
        print(name, json.dumps(run(cases[name])), flush=True)
