"""Run from repo root: python -m solver.demo_stock. No parser or API needed."""
import json
import runpy
from pathlib import Path
from ortools.sat.python import cp_model
from .solve import planner
from .constraints import safety_stock


def main():
    root = Path(__file__).resolve().parents[1]
    db = str(root / "data/db.sqlite")
    data = planner.load_data(db)
    drinks = [p for p, row in data.products.items() if row["category"] == "Drinks"]
    model = planner.build_model(data)
    safety_stock(model, data, drinks, data.warehouses, 30)
    model.cp_model.minimize(sum(model.cost_terms))
    engine = cp_model.CpSolver()
    engine.parameters.num_workers = 4
    engine.parameters.max_time_in_seconds = 20
    status = engine.solve(model.cp_model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise SystemExit(engine.status_name(status))
    orders = [dict(SupplierId=s, ProductId=p, WarehouseId=w, OrderWeek=t,
                   Quantity=engine.value(q)) for (s,p,w,t), q in model.quantity.items()
              if engine.value(q)]
    # Only now read the expected results, for independent validation.
    checker = runpy.run_path(str(root / "tests/checker.py"))
    case = json.loads((root / "examples/cases/ex-01.json").read_text(encoding="utf-8"))
    expected = case["turns"][0]["after_approval"]
    report = checker["check_plan"](checker["load_data"](db), orders, expected["rules"])
    print("Drinks:", drinks, "Seconds:", round(engine.wall_time, 2))
    print("Cost:", report["cost"], "Reference:", expected["reference_cost"])
    print("Base valid:", report["valid"], "Rules:", report["rules"])
    if not (report["valid"] and report["all_rules_obeyed"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
