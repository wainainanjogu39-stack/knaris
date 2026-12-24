"""Explainable analytics. Every output is a RISK SIGNAL for human review - never a legal finding or an automatic sanction."""
import json, statistics
from . import state
from .state import now, uid, kg, insert, next_ref, audit

MODEL = "rules+stats-1.0"


def _emit(out, kind, entity, entity_ref, severity, confidence, explanation, evidence):
    if state.DB.run("SELECT 1 FROM risk_signals WHERE kind = ? AND entity_ref = ?", (kind, entity_ref)):
        return
    row = dict(id=uid(), ref=next_ref("risk_signals", "KN-SIG"), kind=kind, entity=entity, entity_ref=entity_ref, severity=severity,
               confidence=round(confidence, 2), explanation=explanation, evidence=json.dumps(evidence, default=str), model_version=MODEL, status="OPEN", created_at=now())
    insert("risk_signals", row)
    out.append(row)


def point_in_polygon(lon, lat, ring):
    inside = False
    for i in range(len(ring) - 1):
        (x1, y1), (x2, y2) = ring[i][:2], ring[i + 1][:2]
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def production_anomaly(out):
    """Robust z-score (median/MAD) of each batch against the same site's history, normalised to kg."""
    by_site = {}
    for b in state.DB.run("SELECT * FROM extraction_batches WHERE site_id IS NOT NULL ORDER BY created_at"):
        by_site.setdefault(b["site_id"], []).append(b)
    for site, bs in by_site.items():
        if len(bs) < 4:
            continue
        vals = [kg(b["quantity"], b["unit"]) for b in bs]
        for i in range(3, len(vals)):
            hist = vals[:i]
            med = statistics.median(hist)
            mad = statistics.median([abs(v - med) for v in hist]) or max(med * 0.05, 1e-9)
            z = 0.6745 * (vals[i] - med) / mad
            if abs(z) > 3.5:
                _emit(out, "production_anomaly", "extraction-batches", bs[i]["ref"], "medium", min(0.95, 0.5 + abs(z) / 20),
                      f"Declared {vals[i]:.0f} kg is {abs(z):.1f} robust deviations {'above' if z > 0 else 'below'} the site's previous median of {med:.0f} kg over {i} batches.",
                      {"history_kg": hist, "declared_kg": vals[i], "robust_z": round(z, 2)})


def declared_vs_weighed(out):
    for b in state.DB.run("SELECT * FROM extraction_batches"):
        tix = state.DB.run("SELECT net, unit FROM weight_tickets WHERE batch_id = ?", (b["id"],))
        if not tix:
            continue
        w, d = sum(kg(t["net"], t["unit"]) for t in tix), kg(b["quantity"], b["unit"])
        if d > 0 and abs(w - d) / d > 0.05:
            _emit(out, "declared_vs_weighed", "extraction-batches", b["ref"], "high" if abs(w - d) / d > 0.15 else "medium", 0.8,
                  f"Declared {d:.0f} kg but certified weighbridge tickets total {w:.0f} kg ({(w - d) / d:+.1%}).", {"declared_kg": d, "weighed_kg": w, "tickets": len(tix)})


def material_balance(out):
    for p in state.DB.run("SELECT * FROM processing_batches WHERE status = 'EXCEPTION'"):
        _emit(out, "material_balance", "processing-batches", p["ref"], "high" if p["variance_pct"] > 0.1 else "medium", 0.85,
              f"Unexplained variance of {p['variance_qty']:.1f} {p['unit']} ({p['variance_pct']:.1%}) exceeds the configured process tolerance.", {"variance_qty": p["variance_qty"], "variance_pct": p["variance_pct"]})


def valuation_outlier(out):
    for a in state.DB.run("SELECT * FROM royalty_assessments"):
        ref = state.DB.run("SELECT * FROM reference_prices WHERE mineral = ? ORDER BY as_of DESC", (a["mineral"],))
        if ref and ref[0]["price"] > 0:
            dev = (a["unit_value"] - ref[0]["price"]) / ref[0]["price"]
            if abs(dev) > 0.30:
                _emit(out, "valuation_outlier", "royalty-assessments", a["ref"], "medium", 0.7,
                      f"Declared unit value {a['unit_value']:.2f} deviates {dev:+.0%} from reference price {ref[0]['price']:.2f} ({ref[0]['source']}). Outlier indicator only - not a valuation determination.",
                      {"unit_value": a["unit_value"], "reference": ref[0]["price"], "as_of": ref[0]["as_of"]})


def export_reconciliation(out):
    for c in state.DB.run("SELECT * FROM consignments"):
        ex = state.DB.run("SELECT * FROM export_declarations WHERE consignment_id = ?", (c["id"],))
        tot = sum(kg(e["quantity"], e["unit"]) for e in ex)
        if ex and tot > kg(c["quantity"], c["unit"]) * 1.0001:
            _emit(out, "export_exceeds_lineage", "consignments", c["ref"], "high", 0.9, f"Export declarations total {tot:.0f} kg but the source consignment is {kg(c['quantity'], c['unit']):.0f} kg.", {"exports": [e["ref"] for e in ex]})
    seen = {}
    for e in state.DB.run("SELECT * FROM export_declarations"):
        if e["invoice_no"] in seen:
            _emit(out, "duplicate_invoice", "export-declarations", e["ref"], "high", 0.9, f"Invoice {e['invoice_no']} also appears on {seen[e['invoice_no']]}.", {"invoice": e["invoice_no"]})
        seen[e["invoice_no"]] = e["ref"]


def geospatial(out):
    for o in state.DB.run("SELECT * FROM satellite_observations"):
        b = state.DB.run("SELECT geojson FROM licence_boundaries WHERE licence_id = ?", (o["licence_id"],))
        if b and not point_in_polygon(o["lon"], o["lat"], json.loads(b[0]["geojson"])["coordinates"][0]):
            _emit(out, "activity_outside_boundary", "satellite-observations", o["ref"], "high", 0.6,
                  f"Possible {o['kind']} observed at ({o['lat']:.4f}, {o['lon']:.4f}) outside the licensed boundary. Satellite indicator - verify by field inspection.", {"source": o["source"], "observed_at": o["observed_at"]})


def network(out):
    for s in state.DB.run("SELECT * FROM sales"):
        if s["seller"].strip().lower() == s["buyer"].strip().lower():
            _emit(out, "related_party", "sales", s["ref"], "medium", 0.5, "Seller and buyer names are identical - possible related-party transaction requiring lawful review.", {"seller": s["seller"], "buyer": s["buyer"]})


def run_all():
    out = []
    for fn in (production_anomaly, declared_vs_weighed, material_balance, valuation_outlier, export_reconciliation, geospatial, network):
        fn(out)
    from . import intel2
    intel2.run(out)
    return out


def review(user, ref, body):
    disp = body.get("disposition")
    if disp not in ("CONFIRMED", "FALSE_POSITIVE", "NEEDS_INFORMATION"):
        from .state import ApiError
        raise ApiError(400, "disposition must be CONFIRMED, FALSE_POSITIVE or NEEDS_INFORMATION")
    r = state.DB.run("SELECT * FROM risk_signals WHERE ref = ?", (ref,))
    if not r:
        from .state import ApiError
        raise ApiError(404, "signal not found")
    state.DB.run("UPDATE risk_signals SET status = 'REVIEWED', reviewer = ?, disposition = ?, review_note = ? WHERE ref = ?", (user["u"], disp, str(body.get("note", ""))[:500], ref))
    audit(user["u"], "SIGNAL_REVIEWED", "risk-signals", ref, {"disposition": disp, "model": r[0]["model_version"]})
    return state.DB.run("SELECT * FROM risk_signals WHERE ref = ?", (ref,))[0]


def forecast():
    """Linear trend of assessed royalty by month. An ESTIMATE with a residual-based range, labelled as such."""
    by = {}
    for a in state.DB.run("SELECT gross, created_at FROM royalty_assessments"):
        by[a["created_at"][:7]] = by.get(a["created_at"][:7], 0) + a["gross"]
    months = sorted(by)
    ys = [by[m] for m in months]
    if len(ys) < 3:
        return {"label": "ESTIMATE", "status": "insufficient history (need at least 3 months of assessments)", "history": by}
    n, xs = len(ys), list(range(len(ys)))
    mx, my = sum(xs) / n, sum(ys) / n
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sum((x - mx) ** 2 for x in xs) or 1)
    icpt = my - slope * mx
    sd = (sum((y - (icpt + slope * x)) ** 2 for x, y in zip(xs, ys)) / max(n - 2, 1)) ** 0.5
    nxt = icpt + slope * n
    return {"label": "ESTIMATE", "method": "ordinary least squares on monthly assessed royalty", "next_month": round(nxt, 2),
            "range_low": round(nxt - 1.96 * sd, 2), "range_high": round(nxt + 1.96 * sd, 2), "history": by, "assumptions": "trend continues; verified production only"}
