"""Environmental intelligence: compliance scoring, rehabilitation cost, climate risk, emissions and water."""
from . import resources, state
from .state import ApiError, now
from .trace import days_until

D = lambda sql, p=(): state.DB.run(sql, p)
REHAB_PER_HA = {"low": 300_000, "medium": 800_000, "high": 1_800_000}  # ILLUSTRATIVE KES/ha - replace with approved schedule
DIESEL_KG_CO2_PER_L = 2.68  # IPCC default emission factor for diesel combustion


def compliance_scores(user):
    out = []
    for op in resources.list_rows("operators", user):
        o, parts = op["id"], []
        lic = D("SELECT valid_to FROM environmental_licences WHERE operator_id = ? ORDER BY valid_to DESC", (o,))
        ok = bool(lic) and (days_until(lic[0]["valid_to"]) or -1) >= 0
        parts.append(("environmental licence valid", 25 if ok else 0, 25))
        eia = D("SELECT eia_status FROM eia_registry WHERE operator_id = ?", (o,))
        parts.append(("EIA approved", 15 if any(e["eia_status"] in ("approved", "conditional") for e in eia) else 0, 15))
        sites = [s["id"] for s in D("SELECT id FROM sites WHERE operator_id = ?", (o,))]
        exc = sum(len(D("SELECT 1 FROM env_monitoring WHERE site_id = ? AND status = 'EXCEPTION'", (s,))) for s in sites)
        parts.append((f"{exc} monitoring exceedances", max(0, 30 - 10 * exc), 30))
        tf = sum(len(D("SELECT 1 FROM tailings_readings tr JOIN tailings_dams td ON td.id = tr.dam_id WHERE td.site_id = ? AND tr.status = 'EXCEPTION'", (s,))) for s in sites)
        parts.append((f"{tf} tailings freeboard alerts", max(0, 15 - 8 * tf), 15))
        rh = [r for s in sites for r in D("SELECT * FROM rehabilitation WHERE site_id = ?", (s,))]
        rs = 15 if not rh else round(15 * min(1, sum((r["progress_pct"] or 0) for r in rh) / (100 * len(rh)) + 0.0), 1)
        parts.append(("rehabilitation progress", rs, 15))
        vio = len(D("SELECT 1 FROM violations WHERE operator_id = ? AND category LIKE '%environment%'", (o,)))
        score = max(0, round(sum(p[1] for p in parts) - 5 * vio, 1))
        out.append({"operator": op["name"], "ref": op["ref"], "score": score, "band": "GOOD" if score >= 75 else "WATCH" if score >= 50 else "POOR", "breakdown": [{"factor": a, "points": b, "max": c} for a, b, c in parts], "violation_penalty": 5 * vio})
    return sorted(out, key=lambda x: x["score"])


def rehab_cost(b):
    try:
        area = float(b["area_ha"])
    except (KeyError, TypeError, ValueError):
        raise ApiError(400, "area_ha is required")
    lvl = b.get("disturbance", "medium")
    if lvl not in REHAB_PER_HA:
        raise ApiError(400, "disturbance must be low, medium or high")
    est = area * REHAB_PER_HA[lvl]
    out = {"area_ha": area, "disturbance": lvl, "rate_kes_per_ha": REHAB_PER_HA[lvl], "estimated_cost_kes": round(est), "label": "ESTIMATE", "note": "illustrative unit rates; replace with the approved rehabilitation cost schedule"}
    if b.get("site_id"):
        s = resources.find("sites", str(b["site_id"]))
        if s:
            bond = sum(r["bond_kes"] or 0 for r in D("SELECT bond_kes FROM rehabilitation WHERE site_id = ?", (s["id"],)))
            out.update(site=s["ref"], bond_held_kes=bond, bond_shortfall_kes=max(0, round(est - bond)))
    return out


def climate_risk(user):
    out = []
    for s in resources.list_rows("sites", user):
        h = D("SELECT * FROM county_hazards WHERE county = ? ORDER BY created_at DESC", (s["county"],))
        if not h:
            continue
        h = h[0]
        haz = {k: (h[k] or 0) for k in ("flood", "drought", "heat", "landslide")}
        base = 0.35 * haz["flood"] + 0.25 * haz["drought"] + 0.15 * haz["heat"] + 0.25 * haz["landslide"]
        dams = len(D("SELECT 1 FROM tailings_dams WHERE site_id = ?", (s["id"],)))
        score = min(1.0, base * (1.3 if dams else 1.0))
        out.append({"site": s["ref"], "name": s["name"], "county": s["county"], "score": round(score, 3), "band": "HIGH" if score >= 0.6 else "MEDIUM" if score >= 0.35 else "LOW",
                    "hazards": haz, "tailings_dam_multiplier": bool(dams), "method": "weighted county hazard indices x exposure; screening-level, not an engineering assessment"})
    return sorted(out, key=lambda x: -x["score"])


def carbon_and_water(user):
    out = {}
    for e in D("SELECT e.site_id, SUM(h.fuel_l) AS fuel FROM equipment_hours h JOIN equipment e ON e.id = h.equipment_id GROUP BY e.site_id"):
        s = D("SELECT ref, name FROM sites WHERE id = ?", (e["site_id"],))
        k = s[0]["ref"] if s else "unassigned"
        out.setdefault(k, {"site": k, "fuel_l": 0, "co2_kg_from_fuel": 0, "reported_emissions": [], "water_use": []})
        out[k]["fuel_l"] += e["fuel"] or 0
        out[k]["co2_kg_from_fuel"] = round(out[k]["fuel_l"] * DIESEL_KG_CO2_PER_L, 1)
    for m in D("SELECT m.*, s.ref AS sref FROM env_monitoring m JOIN sites s ON s.id = m.site_id WHERE m.kind IN ('emissions','water_use')"):
        d = out.setdefault(m["sref"], {"site": m["sref"], "fuel_l": 0, "co2_kg_from_fuel": 0, "reported_emissions": [], "water_use": []})
        d["reported_emissions" if m["kind"] == "emissions" else "water_use"].append({"parameter": m["parameter"], "value": m["value"], "unit": m["unit"], "date": m["measured_on"]})
    return {"emission_factor": f"{DIESEL_KG_CO2_PER_L} kg CO2 per litre diesel (IPCC default)", "sites": list(out.values())}
