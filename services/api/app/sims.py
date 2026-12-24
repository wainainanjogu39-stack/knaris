"""Simulators and strategic models. Every result lists its ASSUMPTIONS and is labelled SCENARIO/ESTIMATE - these are planning aids, not predictions."""
import hashlib, hmac, json
from . import analytics, resources, revenue, state
from .state import ApiError, now, kg

D = lambda sql, p=(): state.DB.run(sql, p)
num = lambda b, k, d=None: float(b[k]) if b.get(k) not in (None, "") else d


def _need(b, *keys):
    miss = [k for k in keys if b.get(k) in (None, "")]
    if miss:
        raise ApiError(400, f"missing parameters: {', '.join(miss)}")


def supply_demand(b):
    _need(b, "mineral")
    yrs = int(num(b, "years", 5))
    row = D("SELECT * FROM global_supply_demand WHERE mineral = ? ORDER BY year DESC", (b["mineral"],))
    if not row:
        raise ApiError(404, "no global supply/demand baseline registered for this mineral")
    s, d = row[0]["supply_t"] or 0, row[0]["demand_t"] or 0
    sg, dg, el = num(b, "supply_growth", 0.02), num(b, "demand_growth", 0.04), num(b, "price_elasticity", 1.5)
    shock = num(b, "supply_shock_pct", 0) / 100
    path = []
    for i in range(1, yrs + 1):
        s, d = s * (1 + sg) * (1 - shock if i == 1 else 1), d * (1 + dg)
        gap = d - s
        path.append({"year": row[0]["year"] + i, "supply_t": round(s), "demand_t": round(d), "balance_t": round(-gap), "price_pressure_index": round(1 + el * gap / max(s, 1), 3)})
    return {"mineral": b["mineral"], "baseline_year": row[0]["year"], "path": path, "label": "SCENARIO",
            "assumptions": {"supply_growth": sg, "demand_growth": dg, "price_elasticity": el, "supply_shock_pct": shock * 100, "price_pressure_index": "1 + elasticity x (demand - supply) / supply; >1 signals upward pressure; heuristic"}}


def revenue_scenarios(b):
    _need(b, "mineral")
    kgs = num(b, "production_kg") or sum(kg(x["quantity"], x["unit"]) for x in D("SELECT quantity, unit FROM extraction_batches WHERE mineral = ?", (b["mineral"],)))
    price, _, src = revenue.price_per_kg(b["mineral"])
    rate, legal = revenue.rate_for(b["mineral"])
    price = num(b, "price_per_kg", price)
    rate = num(b, "rate", rate)
    if not price or rate is None:
        raise ApiError(404, "no price or royalty rate available for this mineral")
    base = kgs * price * rate
    scen = [{"name": "baseline", "price_change": 0, "volume_change": 0, "rate_change": 0}] + [{"name": s.get("name", f"scenario {i + 1}"), "price_change": float(s.get("price_change", 0)), "volume_change": float(s.get("volume_change", 0)), "rate_change": float(s.get("rate_change", 0))} for i, s in enumerate(b.get("scenarios") or [])]
    out = []
    for s in scen:
        rev = kgs * (1 + s["volume_change"]) * price * (1 + s["price_change"]) * (rate + s["rate_change"])
        out.append({**s, "royalty_revenue": round(rev, 2), "vs_baseline": round(rev - base, 2), "vs_baseline_pct": round((rev / base - 1) * 100, 2) if base else None})
    return {"mineral": b["mineral"], "production_kg": round(kgs, 1), "price_per_kg": price, "rate": rate, "rate_legal_status": legal, "scenarios": out, "label": "SCENARIO",
            "assumptions": {"formula": "production x (1+volume) x price x (1+price change) x (rate + rate change)", "price_source": src}}


def policy_impact(b):
    _need(b, "mineral", "policy")
    kinds = {"royalty_rate_change", "raw_export_ban", "value_addition_incentive"}
    if b["policy"] not in kinds:
        raise ApiError(400, f"policy must be one of {sorted(kinds)}")
    kgs = sum(kg(x["quantity"], x["unit"]) for x in D("SELECT quantity, unit FROM extraction_batches WHERE mineral = ?", (b["mineral"],)))
    exp = sum(kg(x["quantity"], x["unit"]) for x in D("SELECT quantity, unit FROM export_declarations WHERE product = ?", (b["mineral"],)))
    price, _, _ = revenue.price_per_kg(b["mineral"])
    rate, _ = revenue.rate_for(b["mineral"])
    A = {"volume_elasticity_to_rate": num(b, "volume_elasticity", -0.4), "domestic_processing_share_after_ban": num(b, "processing_share", 0.5), "value_uplift_from_processing": num(b, "value_uplift", 2.0), "incentive_uptake": num(b, "uptake", 0.3)}
    if not price or rate is None:
        raise ApiError(404, "no price or rate for this mineral")
    base = kgs * price * rate
    if b["policy"] == "royalty_rate_change":
        dr = num(b, "rate_change", 0.02)
        vol = 1 + A["volume_elasticity_to_rate"] * (dr / rate if rate else 0)
        new = kgs * vol * price * (rate + dr)
        res = {"royalty_revenue_before": round(base, 2), "royalty_revenue_after": round(new, 2), "production_change_pct": round((vol - 1) * 100, 2)}
    elif b["policy"] == "raw_export_ban":
        proc = exp * A["domestic_processing_share_after_ban"]
        res = {"raw_export_kg_before": round(exp, 1), "raw_export_kg_after": 0, "volume_processed_domestically_kg": round(proc, 1), "export_value_change_pct": round(((proc * A["value_uplift_from_processing"]) / max(exp, 1) - 1) * 100, 1),
               "risk": "production may fall if processing capacity is insufficient; see processing-plants register capacity"}
    else:
        add = kgs * A["incentive_uptake"] * (A["value_uplift_from_processing"] - 1) * price
        res = {"additional_value_added_kes": round(add, 2), "uptake_assumed": A["incentive_uptake"]}
    return {"mineral": b["mineral"], "policy": b["policy"], "result": res, "assumptions": A, "label": "SCENARIO - elasticities are placeholders supplied by the analyst; replace with evidence-based values"}


def processing_efficiency(b):
    runs = D("SELECT input_qty, output_qty, unit FROM refinery_runs")
    base = sum(r["output_qty"] for r in runs) / sum(r["input_qty"] for r in runs) if runs else None
    base = num(b, "baseline_recovery", base)
    if base is None:
        raise ApiError(400, "no refinery runs registered; supply baseline_recovery (0-1)")
    gain, tpy, price = num(b, "recovery_gain_pts", 2) / 100, num(b, "annual_input_kg", sum(kg(r["input_qty"], r["unit"]) for r in runs)), num(b, "value_per_kg", 0)
    extra = tpy * gain
    return {"baseline_recovery": round(base, 4), "new_recovery": round(min(1, base + gain), 4), "annual_input_kg": round(tpy, 1), "extra_output_kg": round(extra, 1), "extra_value": round(extra * price, 2), "label": "SCENARIO",
            "assumptions": {"baseline": "measured from refinery runs unless supplied", "value_per_kg": price}}


def infrastructure_plan(b):
    corr = b.get("corridors") or []
    if not corr:
        raise ApiError(400, "corridors is required: [{name, capacity_t_per_year, flow_t_per_year}]")
    g = num(b, "flow_growth", 0.05)
    out = []
    for c in corr:
        cap, flow = float(c["capacity_t_per_year"]), float(c["flow_t_per_year"])
        year = next((y for y in range(0, 41) if flow * (1 + g) ** y > cap), None)
        out.append({"corridor": c["name"], "utilisation_now": round(flow / cap, 3), "years_until_bottleneck": year, "flow_in_10y_t": round(flow * (1 + g) ** 10), "action": "invest now" if year is not None and year <= 3 else "monitor"})
    return {"corridors": sorted(out, key=lambda x: (x["years_until_bottleneck"] is None, x["years_until_bottleneck"] or 99)), "assumptions": {"flow_growth": g}, "label": "SCENARIO"}


def strategic_reserve_plan(b):
    _need(b, "mineral")
    r = D("SELECT * FROM strategic_reserves WHERE mineral = ? ORDER BY created_at DESC", (b["mineral"],))
    if not r:
        raise ApiError(404, "no strategic reserve registered for this mineral")
    r = r[0]
    cons = sum(x["quantity"] * (1 if x["unit"] == "t" else state.UNIT_KG.get(x["unit"], 1) / 1000) for x in D("SELECT quantity, unit FROM industrial_consumption WHERE mineral = ? ORDER BY year DESC LIMIT 1", (b["mineral"],)))
    monthly = num(b, "monthly_consumption_t", cons / 12 if cons else None)
    months = int(num(b, "months", 24))
    gap = max(0, r["target_t"] - r["current_t"])
    return {"mineral": b["mineral"], "current_t": r["current_t"], "target_t": r["target_t"], "gap_t": gap, "months_of_cover_now": round(r["current_t"] / monthly, 1) if monthly else None,
            "months_of_cover_at_target": round(r["target_t"] / monthly, 1) if monthly else None, "purchase_per_month_t": round(gap / months, 2), "schedule_months": months, "label": "SCENARIO",
            "assumptions": {"monthly_consumption_t": monthly, "source": "industrial-consumption register unless supplied"}}


def valuation(b):
    _need(b, "tonnage_t", "grade_pct", "price_per_kg")
    t, g, rec = float(b["tonnage_t"]), float(b["grade_pct"]) / 100, num(b, "recovery_pct", 85) / 100
    price, capacity, opex, capex, disc = float(b["price_per_kg"]), num(b, "annual_ore_t", t / 20), num(b, "opex_per_t", 0), num(b, "capex", 0), num(b, "discount_rate", 0.10)
    life = max(1, int(t / capacity)) if capacity else 1
    metal_kg_year = capacity * g * rec * 1000
    cash = metal_kg_year * price - capacity * opex
    npv = -capex + sum(cash / (1 + disc) ** y for y in range(1, life + 1))
    return {"in_situ_value": round(t * g * 1000 * price, 2), "recoverable_value": round(t * g * rec * 1000 * price, 2), "annual_cash_flow": round(cash, 2), "mine_life_years": life, "npv": round(npv, 2), "label": "ESTIMATE",
            "assumptions": {"recovery": rec, "discount_rate": disc, "annual_ore_t": capacity, "opex_per_t": opex, "capex": capex, "price_per_kg": price, "note": "constant price/cost, no tax or royalty; screening valuation only, not a JORC/NI43-101 valuation"}}


def security_risk():
    out = []
    for c in D("SELECT * FROM mineral_classification WHERE class IN ('strategic','critical')"):
        m = c["mineral"]
        res = D("SELECT * FROM strategic_reserves WHERE mineral = ?", (m,))
        cover = (res[0]["current_t"] / res[0]["target_t"]) if res and res[0]["target_t"] else None
        ex = D("SELECT partner_country, SUM(value_usd) AS v FROM trade_flows WHERE mineral = ? AND flow = 'export' GROUP BY partner_country", (m,))
        tot = sum(e["v"] or 0 for e in ex)
        hhi = round(sum(((e["v"] or 0) / tot) ** 2 for e in ex), 3) if tot else None
        sd = D("SELECT supply_t, demand_t FROM global_supply_demand WHERE mineral = ? ORDER BY year DESC", (m,))
        gap = (sd[0]["demand_t"] - sd[0]["supply_t"]) / sd[0]["demand_t"] if sd and sd[0]["demand_t"] else None
        proc = D("SELECT raw_export_t, processed_t FROM value_addition_records WHERE mineral = ? ORDER BY year DESC", (m,))
        ps = proc[0]["processed_t"] / (proc[0]["processed_t"] + proc[0]["raw_export_t"]) if proc and (proc[0]["processed_t"] or 0) + (proc[0]["raw_export_t"] or 0) else None
        score = 0.0
        comp = []
        if cover is not None: score += (1 - min(cover, 1)) * 0.3; comp.append(f"reserve cover {cover:.0%}")
        if hhi is not None: score += hhi * 0.25; comp.append(f"export concentration HHI {hhi}")
        if gap is not None: score += max(0, min(gap * 5, 1)) * 0.25; comp.append(f"global shortfall {gap:.1%}")
        if ps is not None: score += (1 - ps) * 0.2; comp.append(f"domestic processing share {ps:.0%}")
        out.append({"mineral": m, "class": c["class"], "risk_score": round(score, 3), "band": "HIGH" if score >= 0.5 else "MEDIUM" if score >= 0.3 else "LOW", "components": comp})
    return {"assessments": sorted(out, key=lambda x: -x["risk_score"]), "method": "weighted screening of reserve cover, export concentration, global supply gap and processing share", "label": "ASSESSMENT AID"}


def trade_intelligence(mineral=None):
    q = "SELECT * FROM trade_flows" + (" WHERE mineral = ?" if mineral else "")
    rows = D(q, (mineral,) if mineral else ())
    by = {}
    for r in rows:
        d = by.setdefault((r["mineral"], r["partner_country"], r["flow"]), {"mineral": r["mineral"], "partner": r["partner_country"], "flow": r["flow"], "value_usd": 0.0, "qty_t": 0.0})
        d["value_usd"] += r["value_usd"] or 0; d["qty_t"] += r["qty_t"] or 0
    out = []
    for d in by.values():
        d["unit_value_usd_per_t"] = round(d["value_usd"] / d["qty_t"], 2) if d["qty_t"] else None
        out.append(d)
    for m in {d["mineral"] for d in out}:
        ex = [d for d in out if d["mineral"] == m and d["flow"] == "export" and d["unit_value_usd_per_t"]]
        tot = sum(d["value_usd"] for d in ex)
        avg = tot / sum(d["qty_t"] for d in ex) if ex else 0
        for d in ex:
            d["share"] = round(d["value_usd"] / tot, 3) if tot else None
            d["price_vs_average"] = round(d["unit_value_usd_per_t"] / avg - 1, 3) if avg else None
            d["flag"] = "LOW_UNIT_VALUE" if avg and d["unit_value_usd_per_t"] < 0.7 * avg else None
    return {"flows": sorted(out, key=lambda x: -x["value_usd"]), "note": "own-country records only; mirror-statistics comparison needs partner data via the regional exchange"}


def eac_dataset():
    """Aggregated, small-group-suppressed dataset for regional exchange, HMAC-signed so a partner can verify integrity."""
    k = int(state.cfg("PUBLIC_MIN_OPERATORS", "3"))
    prod = [{"mineral": r["mineral"], "year": state.now()[:4], "declared_kg": round(r["q"]) if r["ops"] >= k else None} for r in D("SELECT mineral, COUNT(DISTINCT operator_id) AS ops, SUM(quantity) AS q FROM extraction_batches GROUP BY mineral")]
    body = {"issuer": "KNARIS (prototype - synthetic data)", "generated_at": now(), "production": prod, "trade": [{"mineral": f["mineral"], "partner": f["partner"], "value_usd": f["value_usd"]} for f in trade_intelligence()["flows"] if f["flow"] == "export"]}
    raw = json.dumps(body, sort_keys=True)
    return {"dataset": body, "signature": hmac.new(state.secret().encode(), raw.encode(), hashlib.sha256).hexdigest(), "algorithm": "HMAC-SHA256 over canonical JSON; share the verification secret with the partner out of band"}


def digital_twin(user):
    prod = sum(kg(b["quantity"], b["unit"]) for b in D("SELECT quantity, unit FROM extraction_batches"))
    cons = sum(kg(c["quantity"], c["unit"]) for c in D("SELECT quantity, unit FROM consignments"))
    proc = sum(kg(p["input_qty"], p["unit"]) for p in D("SELECT input_qty, unit FROM processing_batches"))
    exp = sum(kg(e["quantity"], e["unit"]) for e in D("SELECT quantity, unit FROM export_declarations"))
    stock = sum(kg(s["quantity"], s["unit"]) for s in D("SELECT quantity, unit FROM stockpiles"))
    return {"generated_at": now(), "nodes": [{"id": "mines", "label": "Mines & sites", "count": D("SELECT COUNT(*) AS c FROM sites")[0]["c"], "kg": round(prod)}, {"id": "transport", "label": "Consignments in transit/consigned", "kg": round(cons)},
            {"id": "processing", "label": "Processing plants", "count": D("SELECT COUNT(*) AS c FROM processing_plants")[0]["c"], "kg": round(proc)}, {"id": "stock", "label": "Stockpiles", "kg": round(stock)}, {"id": "export", "label": "Exports declared", "kg": round(exp)}],
            "flows": [{"from": "mines", "to": "transport", "kg": round(cons)}, {"from": "transport", "to": "processing", "kg": round(proc)}, {"from": "transport", "to": "export", "kg": round(exp)}, {"from": "mines", "to": "stock", "kg": round(stock)}],
            "state_health": {"open_signals": D("SELECT COUNT(*) AS c FROM risk_signals WHERE status = 'OPEN'")[0]["c"], "emergencies_open": D("SELECT COUNT(*) AS c FROM emergencies WHERE status = 'OPEN'")[0]["c"]}}


def twin_step(b):
    months = int(num(b, "months", 6))
    _need(b, "mineral")
    hist = [p for p in analytics.production_forecast(analytics.SYSU, b["mineral"])]
    annual = hist[0]["forecast"][0]["estimate"] if hist else sum(kg(x["quantity"], x["unit"]) for x in D("SELECT quantity, unit FROM extraction_batches WHERE mineral = ?", (b["mineral"],)))
    price, _, _ = revenue.price_per_kg(b["mineral"])
    pc, vc = num(b, "price_change", 0), num(b, "volume_change", 0)
    rate, _ = revenue.rate_for(b["mineral"])
    mo = [{"month": i, "production_kg": round(annual / 12 * (1 + vc), 1), "royalty": round(annual / 12 * (1 + vc) * (price or 0) * (1 + pc) * (rate or 0), 2)} for i in range(1, months + 1)]
    return {"mineral": b["mineral"], "months": mo, "total_royalty": round(sum(m["royalty"] for m in mo), 2), "label": "SCENARIO", "assumptions": {"annual_production_kg": round(annual, 1), "price_change": pc, "volume_change": vc, "source": "production forecast or recorded production"}}
