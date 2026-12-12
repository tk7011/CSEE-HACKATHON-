"""Experimental demand-aware hints and local search. No evaluation inputs."""

from shared import rules


def prepare(model, previous_data, prior, mode):
    data = model.data
    changes = {
        key: value - previous_data["demand"].get(key, 0)
        for key, value in data["demand"].items()
        if value > previous_data["demand"].get(key, 0)
    }
    if not changes:
        return prior, None
    pairs = {key[:2] for key in changes}
    local = {k for k in model.quantity if k[1:3] in pairs}
    regions = []
    if mode in ("targeted", "demand") and 0 < len(local) < len(model.quantity):
        regions.append(("affected", local, 0.25))
        warehouses = {w for _, w in pairs}
        expanded = {k for k in model.quantity if k[2] in warehouses}
        if len(local) < len(expanded) < len(model.quantity):
            regions.append(("warehouse", expanded, 0.45))
    if mode == "targeted":
        return prior, regions
    # Cover only additional shortages caused by the new forecast. Inventory
    # depleted today can cause a shortage several weeks after a demand spike.
    old = rules.checker.simulate(previous_data, prior)["lost_sales"]
    hints = prior.copy()
    for p, w in sorted(pairs):
        lanes = sorted(k for k in local if k[1:3] == (p, w))
        extra = 0
        for t in data["weeks"]:
            extra += changes.get((p, w, t), 0)
            if not extra:
                continue
            lost = rules.checker.simulate(data, hints)["lost_sales"][p, w, t]
            need = min(extra, lost - old[p, w, t])
            if need <= 0:
                continue
            options = []
            for key in lanes:
                s, _, _, week = key
                lane = data["lanes"][s, p]
                arrival = week + lane["lead_time_weeks"]
                if arrival > t:
                    continue
                qty = max(hints.get(key, 0) + need, lane["min_order_quantity"])
                if qty > max(model.quantity[key].proto.domain):
                    continue
                # Prefer expanding an existing line, then a late delivery.
                options.append((key not in hints, -arrival, model.price(key), key, qty))
            if options:
                *_, key, qty = min(options)
                extra = max(0, extra - (qty - hints.get(key, 0)))
                hints[key] = qty
    return hints, regions
