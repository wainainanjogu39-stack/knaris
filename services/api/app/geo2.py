"""Exploration & geospatial intelligence: prospectivity, probability, reserve estimates, depletion, heatmap, imagery series, 3D drill data."""
import json, math
from . import geom, resources, state
from .intel import point_in_polygon
from .state import ApiError, kg

D = lambda sql, p=(): state.DB.run(sql, p)
DISCLAIMER = "Heuristic evidence-weighted indicator for exploration planning - not a validated geological prediction."


def _evidence(lat, lon, mineral=None):
    """Weighted evidence for one location. Returns (score 0..1+, contributions[])."""
    c = []
    dep = [d for d in D("SELECT * FROM deposits WHERE lat IS NOT NULL") if not mineral or d["mineral"] == mineral]
    if dep:
        dm = min(geom.haversine(lat, lon, d["lat"], d["lon"]) for d in dep)
        c.append(("known deposit proximity", 0.35 * math.exp(-(dm / 15.0) ** 2), f"nearest known deposit {dm:.1f} km"))
    gc = D("SELECT * FROM geochemical_samples WHERE lat IS NOT NULL")
    near = [g for g in gc if geom.haversine(lat, lon, g["lat"], g["lon"]) <= 10]
    if near:
        c.append(("geochemical anomalies", min(0.25, 0.08 * len(near)), f"{len(near)} geochemical samples within 10 km"))
    gp = [g for g in D("SELECT * FROM geophysical_surveys WHERE lat IS NOT NULL AND anomaly_score IS NOT NULL") if geom.haversine(lat, lon, g["lat"], g["lon"]) <= 15]
    if gp:
        c.append(("geophysical anomaly", 0.25 * min(1.0, max(g["anomaly_score"] for g in gp)), f"{len(gp)} geophysical surveys within 15 km, max anomaly {max(g['anomaly_score'] for g in gp):.2f}"))
    dh = [h for h in D("SELECT h.*, (SELECT MAX(grade) FROM drill_intervals i WHERE i.hole_id = h.id) AS g FROM drill_holes h WHERE h.lat IS NOT NULL") if geom.haversine(lat, lon, h["lat"], h["lon"]) <= 10 and (h["g"] or 0) > 0]
    if dh:
        c.append(("drill intersections", 0.15, f"{len(dh)} drill holes with mineralised intervals within 10 km"))
    return sum(x[1] for x in c), [{"factor": a, "weight": round(b, 3), "detail": d} for a, b, d in c]


def probability(lat, lon, mineral=None):
    score, contrib = _evidence(lat, lon, mineral)
    p = 1 / (1 + math.exp(-(score * 8 - 3)))
    licensed = any(point_in_polygon(lon, lat, json.loads(b["geojson"])["coordinates"][0]) for b in D("SELECT geojson FROM licence_boundaries"))
    return {"lat": lat, "lon": lon, "mineral": mineral, "evidence_score": round(score, 3), "probability": round(p, 3), "already_licensed": licensed, "contributions": contrib, "disclaimer": DISCLAIMER}


def prospectivity(mineral=None, step=0.1, top=15):
    pts = [(d["lat"], d["lon"]) for d in D("SELECT lat, lon FROM deposits WHERE lat IS NOT NULL")] + [(g["lat"], g["lon"]) for g in D("SELECT lat, lon FROM geophysical_surveys WHERE lat IS NOT NULL")]
    if not pts:
        return {"cells": [], "disclaimer": DISCLAIMER, "note": "no deposits or geophysical surveys registered yet"}
    la0, la1 = min(p[0] for p in pts) - 0.3, max(p[0] for p in pts) + 0.3
    lo0, lo1 = min(p[1] for p in pts) - 0.3, max(p[1] for p in pts) + 0.3
    cells, la = [], la0
    while la <= la1:
        lo = lo0
        while lo <= lo1:
            s, c = _evidence(la, lo, mineral)
            if s > 0.05:
                cells.append({"lat": round(la, 3), "lon": round(lo, 3), "score": round(s, 3), "probability": round(1 / (1 + math.exp(-(s * 8 - 3))), 3), "top_factor": max(c, key=lambda x: x["weight"])["factor"]})
            lo += step
        la += step
    cells.sort(key=lambda x: -x["score"])
    return {"mineral": mineral, "cells": cells[:top], "grid_step_deg": step, "cells_scored": len(cells), "disclaimer": DISCLAIMER}


def reserve_estimate(b):
    try:
        area, th, dens = float(b["area_ha"]), float(b["thickness_m"]), float(b["density_t_m3"])
        grade, rec, spacing = float(b.get("grade_pct", 0)), float(b.get("recovery_pct", 100)), float(b.get("drill_spacing_m", 200))
    except (KeyError, TypeError, ValueError):
        raise ApiError(400, "area_ha, thickness_m, density_t_m3 are required numbers (optional: grade_pct, recovery_pct, drill_spacing_m)")
    tonnage = area * 10000 * th * dens
    contained = tonnage * grade / 100
    cat = "measured" if spacing <= 50 else "indicated" if spacing <= 100 else "inferred"
    return {"tonnage_t": round(tonnage), "contained_metal_t": round(contained, 1), "recoverable_metal_t": round(contained * rec / 100, 1), "suggested_category": cat,
            "category_rule": "drill spacing <=50 m measured, <=100 m indicated, otherwise inferred (illustrative thresholds; a competent person must classify)",
            "assumptions": {"formula": "area x 10,000 x thickness x density", "grade_pct": grade, "recovery_pct": rec, "drill_spacing_m": spacing}}


def depletion(deposit_ref, growth=0.0):
    d = resources.find("deposits", deposit_ref)
    if not d:
        raise ApiError(404, "deposit not found")
    est = D("SELECT * FROM resource_estimates WHERE deposit_id = ?", (d["id"],))
    rem = sum(e["tonnage_t"] for e in est if e["category"] in ("proven", "probable", "measured", "indicated"))
    hist = D("SELECT year, SUM(quantity) AS q FROM historical_production WHERE mineral = ? AND (county = ? OR county IS NULL) GROUP BY year ORDER BY year", (d["mineral"], d["county"]))
    rate = (sum(h["q"] for h in hist[-3:]) / max(len(hist[-3:]), 1)) if hist else 0
    rate_t = rate / 1000 if hist and hist[-1] else 0   # historical production assumed in kg when unit = kg
    unit_note = "historical production assumed to be in kg; reserves in tonnes"
    years, left, r, life = [], rem, rate_t, None
    for i in range(1, 2001):
        left -= r
        r *= (1 + growth)
        if i <= 30:
            years.append({"year_offset": i, "remaining_t": round(max(left, 0))})
        if left <= 0:
            life = i
            break
        if r <= 0:
            break
    return {"deposit": d["ref"], "name": d["name"], "mineral": d["mineral"], "reserves_t": rem, "annual_extraction_t": round(rate_t, 1), "growth_rate": growth, "years_remaining": life if rem and rate_t else None, "capped_at_2000_years": bool(rem and rate_t and life is None),
            "note": unit_note + "; ESTIMATE", "trajectory": years}


def investment_ranking():
    out = []
    licensed = [json.loads(b["geojson"])["coordinates"][0] for b in D("SELECT geojson FROM licence_boundaries")]
    for d in D("SELECT * FROM deposits"):
        t = sum(e["tonnage_t"] for e in D("SELECT tonnage_t FROM resource_estimates WHERE deposit_id = ?", (d["id"],)))
        prices = D("SELECT price FROM market_prices WHERE mineral = ? ORDER BY as_of", (d["mineral"],))
        trend = (prices[-1]["price"] / prices[0]["price"] - 1) if len(prices) > 1 and prices[0]["price"] else 0
        free = d["lat"] is not None and not any(point_in_polygon(d["lon"], d["lat"], r) for r in licensed)
        p = probability(d["lat"], d["lon"], d["mineral"])["probability"] if d["lat"] is not None else 0
        score = round(min(1, t / 5e7) * 0.4 + max(min(trend, 0.5), -0.5) * 0.4 + 0.5 * 0.0 + (0.2 if free else 0) + p * 0.2, 3)
        out.append({"deposit": d["ref"], "name": d["name"], "mineral": d["mineral"], "resource_t": t, "price_trend": round(trend, 3), "unlicensed_area": free, "probability": p, "score": score,
                    "basis": "resource size, price trend, licence availability and evidence probability; indicative only"})
    return sorted(out, key=lambda x: -x["score"])


def _local(lat0, lon0, lat, lon):
    return [(lon - lon0) * 111320 * math.cos(math.radians(lat0)), (lat - lat0) * 110574]


def model3d(deposit_ref=None):
    if not deposit_ref:
        pts = [{"ref": d["ref"], "name": d["name"], "mineral": d["mineral"], "lat": d["lat"], "lon": d["lon"], "tonnage_t": sum(e["tonnage_t"] for e in D("SELECT tonnage_t FROM resource_estimates WHERE deposit_id = ?", (d["id"],)))}
               for d in D("SELECT * FROM deposits WHERE lat IS NOT NULL")]
        return {"mode": "national", "deposits": pts}
    d = resources.find("deposits", deposit_ref)
    if not d:
        raise ApiError(404, "deposit not found")
    holes = []
    for h in D("SELECT * FROM drill_holes WHERE deposit_id = ? AND lat IS NOT NULL", (d["id"],)):
        x0, y0 = _local(d["lat"], d["lon"], h["lat"], h["lon"])
        z0, az, dip = h["collar_elev"] or 0, math.radians(h["azimuth"] or 0), math.radians(h["dip"] if h["dip"] is not None else 90)
        pos = lambda m: [round(x0 + m * math.cos(dip) * math.sin(az), 1), round(y0 + m * math.cos(dip) * math.cos(az), 1), round(z0 - m * math.sin(dip), 1)]
        holes.append({"hole_id": h["hole_id"], "collar": pos(0), "end": pos(h["depth_m"]), "intervals": [
            {"from": i["from_m"], "to": i["to_m"], "grade": i["grade"], "lithology": i["lithology"], "p0": pos(i["from_m"]), "p1": pos(i["to_m"])} for i in D("SELECT * FROM drill_intervals WHERE hole_id = ? ORDER BY from_m", (h["id"],))]})
    return {"mode": "deposit", "deposit": d["ref"], "name": d["name"], "mineral": d["mineral"], "holes": holes, "units": "metres, local east/north/elevation"}


def heatmap(user, cell=0.25):
    cells = {}
    def add(lat, lon, w, why):
        if lat is None or lon is None:
            return
        k = (round(lat / cell) * cell, round(lon / cell) * cell)
        c = cells.setdefault(k, {"lat": round(k[0], 3), "lon": round(k[1], 3), "score": 0.0, "drivers": {}})
        c["score"] += w; c["drivers"][why] = c["drivers"].get(why, 0) + 1
    sev = {"low": 1, "medium": 2, "high": 3, "critical": 4}
    for i in D("SELECT * FROM illegal_mining_locations"): add(i["lat"], i["lon"], sev.get(i["severity"], 2), "illegal mining location")
    for e in D("SELECT * FROM emergencies"): add(e["lat"], e["lon"], sev.get(e["severity"], 2) + 1, "emergency")
    for o in D("SELECT * FROM satellite_observations"):
        b = D("SELECT geojson FROM licence_boundaries WHERE licence_id = ?", (o["licence_id"],))
        if b and not point_in_polygon(o["lon"], o["lat"], json.loads(b[0]["geojson"])["coordinates"][0]):
            add(o["lat"], o["lon"], 3, "activity outside licence")
    for t, w, why in (("env_monitoring", 2, "environmental exceedance"), ("accidents", 2, "accident"), ("violations", 2, "violation"), ("safety_reports", 1, "safety report")):
        for r in D(f"SELECT site_id FROM {t} WHERE site_id IS NOT NULL" + (" AND status = 'EXCEPTION'" if t == "env_monitoring" else "")):
            s = D("SELECT lat, lon FROM sites WHERE id = ?", (r["site_id"],))
            if s: add(s[0]["lat"], s[0]["lon"], w, why)
    top = max((c["score"] for c in cells.values()), default=1)
    return {"cell_deg": cell, "cells": sorted(({**c, "score": round(c["score"] / top, 3)} for c in cells.values()), key=lambda x: -x["score"]), "basis": "weighted count of recorded risk events per grid cell"}


def imagery_series(site=None, licence=None):
    q, p = "SELECT * FROM imagery_observations", ()
    if site:
        s = resources.find("sites", site)
        q, p = q + " WHERE site_id = ?", (s["id"] if s else "",)
    elif licence:
        l = resources.find("licences", licence)
        q, p = q + " WHERE licence_id = ?", (l["id"] if l else "",)
    series = {}
    for r in D(q + " ORDER BY obs_date", p):
        series.setdefault(r["metric"], []).append({"date": r["obs_date"], "value": r["value"], "source": r["source"]})
    return {m: {"points": s, "change": round(s[-1]["value"] - s[0]["value"], 3) if len(s) > 1 else None,
                "change_pct": round((s[-1]["value"] - s[0]["value"]) / s[0]["value"], 3) if len(s) > 1 and s[0]["value"] else None} for m, s in series.items()}
