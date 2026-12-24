"""Operational, processing, market-structure, economic-planning and artisanal-mining analytics."""
import csv, io
from . import resources, revenue, state
from .state import ApiError, kg
from .trace import days_until

D = lambda sql, p=(): state.DB.run(sql, p)
SYSU = {"u": "system", "r": "platform_admin"}
t_of = lambda q, u: kg(q, u) / 1000.0


def ops_performance(user):
    out = []
    for s in resources.list_rows("sites", user):
        prod = sum(kg(b["quantity"], b["unit"]) for b in D("SELECT quantity, unit FROM extraction_batches WHERE site_id = ?", (s["id"],)))
        eq = D("SELECT h.hours, h.fuel_l FROM equipment_hours h JOIN equipment e ON e.id = h.equipment_id WHERE e.site_id = ?", (s["id"],))
        hours, fuel = sum(x["hours"] or 0 for x in eq), sum(x["fuel_l"] or 0 for x in eq)
        acc = D("SELECT COUNT(*) AS c FROM accidents WHERE site_id = ?", (s["id"],))[0]["c"]
        out.append({"site": s["ref"], "name": s["name"], "production_kg": round(prod, 1), "equipment_hours": hours, "kg_per_equipment_hour": round(prod / hours, 1) if hours else None,
                    "fuel_l_per_tonne": round(fuel / (prod / 1000), 1) if prod and fuel else None, "accidents": acc, "accidents_per_10k_hours": round(acc / hours * 10000, 1) if hours else None})
    return out


def processing_analytics(user):
    out = []
    for p in resources.list_rows("processing_plants", user):
        ins = D("SELECT quantity, unit, received_on FROM ore_intake WHERE plant_id = ?", (p["id"],))
        intake_t = sum(t_of(i["quantity"], i["unit"]) for i in ins)
        conc_t = sum(t_of(c["quantity"], c["unit"]) for c in D("SELECT quantity, unit FROM concentrate_production WHERE plant_id = ?", (p["id"],)))
        runs = D("SELECT * FROM refinery_runs WHERE plant_id = ?", (p["id"],))
        rin, rout = sum(t_of(r["input_qty"], r["unit"]) for r in runs), sum(t_of(r["output_qty"], r["unit"]) for r in runs)
        purities = [r["purity_pct"] for r in runs if r["purity_pct"] is not None]
        days = sorted({i["received_on"] for i in ins if i["received_on"]})
        span = max(1, (days_until(days[0]) or 0) * -1 - (days_until(days[-1]) or 0) * -1 + 1) if days else 1
        out.append({"plant": p["ref"], "name": p["name"], "type": p["plant_type"], "intake_t": round(intake_t, 3), "concentrate_t": round(conc_t, 3), "refined_input_t": round(rin, 3), "refined_output_t": round(rout, 3),
                    "recovery_rate": round(rout / rin, 4) if rin else None, "processing_loss_t": round(rin - rout, 3) if rin else None, "average_purity_pct": round(sum(purities) / len(purities), 2) if purities else None,
                    "capacity_t_per_day": p["capacity_t_per_day"], "utilisation": round((intake_t / span) / p["capacity_t_per_day"], 4) if p["capacity_t_per_day"] and intake_t else None,
                    "licence_valid": bool(p["licence_valid_to"]) and p["licence_valid_to"] >= state.now()[:10]})
    return out


def market_structure():
    out = {"consumption": [], "import_substitution": [], "value_addition": []}
    for c in D("SELECT mineral, sector, year, SUM(quantity) AS q, unit FROM industrial_consumption GROUP BY mineral, sector, year, unit ORDER BY year DESC"):
        prod = sum(t_of(b["quantity"], b["unit"]) for b in D("SELECT quantity, unit FROM extraction_batches WHERE mineral = ?", (c["mineral"],)))
        out["consumption"].append({"mineral": c["mineral"], "sector": c["sector"], "year": c["year"], "consumption_t": round(t_of(c["q"], c["unit"]) if c["unit"] != "t" else c["q"], 2), "domestic_declared_production_t": round(prod, 2)})
    for i in D("SELECT * FROM import_substitution"):
        gap = (i["annual_import_usd"] or 0)
        out["import_substitution"].append({"product": i["product"], "annual_import_usd": gap, "domestic_capacity_t": i["domestic_capacity_t"], "opportunity": i["opportunity"], "priority_index": round(gap / max(i["domestic_capacity_t"] or 1, 1), 1)})
    out["import_substitution"].sort(key=lambda x: -x["priority_index"])
    for v in D("SELECT * FROM value_addition_records ORDER BY mineral, year"):
        tot = (v["raw_export_t"] or 0) + (v["processed_t"] or 0)
        out["value_addition"].append({"mineral": v["mineral"], "year": v["year"], "processed_share": round(v["processed_t"] / tot, 3) if tot else None, "value_added_kes": v["value_added_kes"]})
    return out


def economic(user):
    es = D("SELECT * FROM economic_stats ORDER BY year")
    emp = D("SELECT SUM(local_jobs) AS l, SUM(foreign_jobs) AS f FROM employment_records")[0]
    lc = D("SELECT SUM(local_procurement_kes) AS l, SUM(total_procurement_kes) AS t, AVG(local_hires_pct) AS h FROM local_content")[0]
    com = D("SELECT SUM(budget_kes) AS b, SUM(spent_kes) AS s, SUM(beneficiaries) AS n FROM community_projects")[0]
    pj = D("SELECT stage, COUNT(*) AS c, SUM(capex_usd) AS capex, AVG(progress_pct) AS prog FROM mining_projects GROUP BY stage")
    return {"gdp_contribution": [{"year": e["year"], "mining_share_pct": round(100 * e["mining_gdp_kes"] / e["gdp_kes"], 2) if e["gdp_kes"] and e["mining_gdp_kes"] else None} for e in es],
            "employment": {"local_jobs": emp["l"] or 0, "foreign_jobs": emp["f"] or 0, "local_share": round(emp["l"] / (emp["l"] + emp["f"]), 3) if (emp["l"] or 0) + (emp["f"] or 0) else None},
            "local_content": {"local_procurement_share": round(lc["l"] / lc["t"], 3) if lc["t"] else None, "avg_local_hires_pct": round(lc["h"], 1) if lc["h"] else None},
            "community": {"budget_kes": com["b"] or 0, "spent_kes": com["s"] or 0, "beneficiaries": int(com["n"] or 0), "execution_rate": round(com["s"] / com["b"], 3) if com["b"] else None},
            "projects_by_stage": [{"stage": p["stage"], "projects": p["c"], "capex_usd": p["capex"], "avg_progress_pct": round(p["prog"] or 0, 1)} for p in pj],
            "strategy_goals": [{"goal": g["goal"], "metric": g["metric"], "baseline": g["baseline"], "current": g["current"], "target": g["target"], "progress_pct": round(100 * ((g["current"] or 0) - (g["baseline"] or 0)) / ((g["target"] or 1) - (g["baseline"] or 0)), 1) if g["target"] != g["baseline"] else None} for g in D("SELECT * FROM strategy_goals")]}


def asm_dashboard():
    today = state.now()[:10]
    miners = D("SELECT id FROM miners")
    permit = {p["miner_id"] for p in D("SELECT miner_id FROM asm_permits WHERE valid_to >= ?", (today,)) if p["miner_id"]}
    trained = {t["miner_id"] for t in D("SELECT miner_id FROM training_records WHERE valid_to >= ?", (today,)) if t["miner_id"]}
    dealers = D("SELECT valid_to FROM dealers")
    prod = D("SELECT mineral, SUM(quantity) AS q, unit FROM asm_daily_production GROUP BY mineral, unit")
    inc = D("SELECT AVG(income_kes) AS i, AVG(expenses_kes) AS e FROM asm_income")[0]
    pur = D("SELECT COUNT(*) AS n, SUM(CASE WHEN miner_id IS NOT NULL THEN 1 ELSE 0 END) AS traced FROM asm_purchases")[0]
    pct = lambda a, b: round(100 * a / b, 1) if b else None
    return {"miners": len(miners), "cooperatives": D("SELECT COUNT(*) AS c FROM cooperatives")[0]["c"], "formalisation": {"miners_with_valid_permit_pct": pct(len(permit), len(miners)), "miners_with_valid_training_pct": pct(len(trained), len(miners)),
            "dealers_with_valid_licence_pct": pct(sum(1 for d in dealers if d["valid_to"] and d["valid_to"] >= today), len(dealers))},
            "production": [{"mineral": p["mineral"], "quantity": p["q"], "unit": p["unit"]} for p in prod], "income": {"avg_monthly_income_kes": round(inc["i"] or 0), "avg_monthly_expenses_kes": round(inc["e"] or 0), "avg_net_kes": round((inc["i"] or 0) - (inc["e"] or 0))},
            "purchase_traceability_pct": pct(pur["traced"] or 0, pur["n"] or 0), "buying_centres": D("SELECT COUNT(*) AS c FROM buying_centres")[0]["c"]}


def competitiveness():
    out = []
    for m in [r["mineral"] for r in D("SELECT DISTINCT mineral FROM trade_flows WHERE flow = 'export'")]:
        ex = D("SELECT partner_country, SUM(value_usd) AS v FROM trade_flows WHERE mineral = ? AND flow = 'export' GROUP BY partner_country", (m,))
        tot = sum(e["v"] or 0 for e in ex)
        hhi = sum(((e["v"] or 0) / tot) ** 2 for e in ex) if tot else 1
        va = D("SELECT raw_export_t, processed_t FROM value_addition_records WHERE mineral = ? ORDER BY year DESC", (m,))
        share = (va[0]["processed_t"] / ((va[0]["processed_t"] or 0) + (va[0]["raw_export_t"] or 0))) if va and ((va[0]["processed_t"] or 0) + (va[0]["raw_export_t"] or 0)) else 0
        hp = D("SELECT year, SUM(quantity) AS q FROM historical_production WHERE mineral = ? GROUP BY year ORDER BY year", (m,))
        growth = (hp[-1]["q"] / hp[0]["q"]) ** (1 / max(len(hp) - 1, 1)) - 1 if len(hp) > 1 and hp[0]["q"] else 0
        score = 100 * (0.35 * (1 - hhi) + 0.35 * share + 0.30 * max(0, min(1, growth * 5 + 0.5)))
        out.append({"mineral": m, "index": round(score, 1), "components": {"destination_diversification": round(1 - hhi, 3), "domestic_processing_share": round(share, 3), "production_growth_per_year": round(growth, 3)},
                    "method": "weights 0.35 diversification, 0.35 value addition, 0.30 production growth; a transparent composite, not an international benchmark"})
    return sorted(out, key=lambda x: -x["index"])


def public_compliance():
    k = int(state.cfg("PUBLIC_MIN_OPERATORS", "3"))
    from .analytics import operator_scores
    sc = operator_scores(SYSU)
    bands = {}
    for s in sc:
        bands[s["band"]] = bands.get(s["band"], 0) + 1
    ok = len(sc) >= k
    return {"operators_assessed": len(sc) if ok else None, "by_band": bands if ok else None, "note": None if ok else f"suppressed: fewer than {k} operators",
            "enforcement": {"violations_recorded": D("SELECT COUNT(*) AS c FROM violations")[0]["c"], "penalties_approved": D("SELECT COUNT(*) AS c FROM penalties WHERE status = 'APPROVED'")[0]["c"], "licence_suspensions": D("SELECT COUNT(*) AS c FROM licence_actions WHERE status = 'APPROVED' AND action = 'suspend'")[0]["c"]},
            "disclaimer": "aggregate statistics; no operator is named"}


def bulk_import(user, res, text):
    if res not in resources.RES or user["r"] not in resources.RES[res]["w"]:
        raise ApiError(403, "you cannot create records in this register")
    rows = list(csv.DictReader(io.StringIO(str(text or ""))))
    if not rows:
        raise ApiError(400, "csv is empty; first line must be column names")
    if len(rows) > 500:
        raise ApiError(413, "at most 500 rows per import")
    ok, failed = [], []
    for i, r in enumerate(rows, start=2):
        try:
            ok.append(resources.create(res, user, {k.strip(): v for k, v in r.items() if k and v not in (None, "")})["ref"])
        except ApiError as e:
            failed.append({"line": i, "error": e.msg})
    return {"register": res, "created": len(ok), "failed": failed, "refs": ok[:50]}
