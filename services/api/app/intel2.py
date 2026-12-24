"""Additional explainable detectors (traceability, transport, revenue, environment, imagery, workforce). All emit risk signals for human review."""
import statistics
from . import geom, state
from .intel import _emit
from .revenue import price_per_kg
from .state import kg
from .trace import BATCH_RE, days_until

D = lambda sql, p=(): state.DB.run(sql, p)


def duplicate_shipment(out):
    cons = D("SELECT * FROM consignments")
    seals = {}
    for c in cons:
        if c["seal"]:
            seals.setdefault(c["seal"], []).append(c)
    for seal, cs in seals.items():
        if len(cs) > 1:
            _emit(out, "duplicate_shipment", "consignments", cs[-1]["ref"], "high", 0.85, f"Seal {seal} appears on {len(cs)} consignments ({', '.join(c['ref'] for c in cs)}).", {"seal": seal})
    use = {}
    for c in cons:
        for b in BATCH_RE.findall(c["batch_ids"] or ""):
            use.setdefault(b, []).append(c)
    for b, cs in use.items():
        bt = D("SELECT quantity, unit FROM extraction_batches WHERE ref = ?", (b,))
        tot = sum(kg(c["quantity"], c["unit"]) for c in cs)
        if len(cs) > 1 and bt and tot > kg(bt[0]["quantity"], bt[0]["unit"]) * 1.0001:
            _emit(out, "duplicate_shipment", "extraction-batches", b, "high", 0.8, f"Batch {b} is consigned {len(cs)} times for {tot:.0f} kg, more than its declared {kg(bt[0]['quantity'], bt[0]['unit']):.0f} kg.", {"consignments": [c["ref"] for c in cs]})


def unregistered_mineral(out):
    for c in D("SELECT * FROM consignments"):
        refs = BATCH_RE.findall(c["batch_ids"] or "")
        if not refs or not all(D("SELECT 1 FROM extraction_batches WHERE ref = ?", (r,)) for r in refs):
            _emit(out, "unregistered_mineral", "consignments", c["ref"], "high", 0.75, "Consignment lineage does not resolve to registered extraction batches - the mineral cannot be traced to a licensed source.", {"batch_ids": c["batch_ids"]})
    known = {r["ref"] for t in ("extraction_batches", "consignments", "processing_batches") for r in D(f"SELECT ref FROM {t}")}
    for s in D("SELECT * FROM sales"):
        if s["source_ref"] and s["source_ref"] not in known:
            _emit(out, "unregistered_mineral", "sales", s["ref"], "medium", 0.6, f"Sale cites source {s['source_ref']} which is not a registered batch, consignment or processing record.", {"source_ref": s["source_ref"]})


def stock_and_flows(out):
    from .trace import reconciliation
    for r in reconciliation({"u": "system", "r": "platform_admin"}):
        if r["flag"] != "OK":
            _emit(out, "stock_reconciliation", "operators", r["operator_ref"], "high" if r["flag"] == "NEGATIVE_EXPECTED_STOCK" else "medium", 0.7,
                  f"{r['operator']}: produced {r['produced_kg']:.0f} kg, exported {r['exported_kg']:.0f} kg, sold {r['sold_kg']:.0f} kg; recorded stock {r['recorded_stock_kg']:.0f} kg ({r['flag']}). "
                  "Outflows above declared production may indicate under-declared production.", r)


def export_pricing(out):
    from .revenue import export_valuation
    for v in export_valuation({"u": "system", "r": "platform_admin"}):
        if v.get("result") == "UNDER_INVOICED":
            _emit(out, "export_under_invoicing", "export-declarations", v["export"], "high", 0.7, f"Declared {v['declared_per_kg']}/kg is {v['ratio']:.0%} of the market reference {v['market_per_kg']}/kg ({v['price_source']}). Indicator only.", v)


def revenue_alerts(out):
    paid = {r["aid"]: r["s"] for r in D("SELECT assessment_id AS aid, SUM(amount) AS s FROM payments WHERE status = 'CONFIRMED' GROUP BY assessment_id")}
    for a in D("SELECT * FROM royalty_assessments"):
        d = days_until(a["created_at"])
        if d is not None and d < -30 and paid.get(a["id"], 0) < a["gross"] - 0.01:
            _emit(out, "unpaid_royalty", "royalty-assessments", a["ref"], "medium", 0.9, f"Assessment {a['ref']} of {a['gross']:.2f} has been outstanding for {-d} days (paid {paid.get(a['id'], 0):.2f}).", {"gross": a["gross"]})
    for l in D("SELECT * FROM licences"):
        d = days_until(l["valid_to"]) if l["valid_to"] else None
        if d is not None and d < 0 and l["status"] == "ACTIVE":
            _emit(out, "licence_expired_active", "licences", l["ref"], "high", 0.95, f"Licence {l['ref']} expired {-d} days ago but is still ACTIVE.", {"valid_to": l["valid_to"]})
        elif d is not None and 0 <= d <= 60:
            _emit(out, "licence_expiring", "licences", l["ref"], "low", 0.95, f"Licence {l['ref']} expires in {d} days.", {"valid_to": l["valid_to"]})
    for f in D("SELECT * FROM licence_fees WHERE status <> 'PAID'"):
        d = days_until(f["due_on"]) if f["due_on"] else None
        if d is not None and d < 0:
            _emit(out, "licence_fee_overdue", "licence-fees", f["ref"], "medium", 0.9, f"Licence fee {f['ref']} ({f['fee_type']}) is {-d} days overdue.", {"amount_kes": f["amount_kes"]})


def transport(out):
    for p in D("SELECT * FROM transit_permits"):
        con = D("SELECT * FROM consignments WHERE id = ?", (p["consignment_id"],))[0]
        pts = geom.parse_route(p["route"])
        dev = max((geom.dist_to_route((g["lat"], g["lon"]), pts) for g in D("SELECT lat, lon FROM gps_pings WHERE permit_id = ?", (p["id"],))), default=0) if pts else 0
        if dev > float(state.cfg("ROUTE_TOLERANCE_KM", "5")):
            _emit(out, "route_deviation", "transit-permits", p["ref"], "high", 0.8, f"Shipment {p['permit_code']} was tracked {dev:.1f} km from its permitted route.", {"max_deviation_km": round(dev, 2)})
        planned = kg(con["quantity"], con["unit"])
        for k in D("SELECT * FROM checkpoints WHERE permit_id = ? AND verified_weight IS NOT NULL", (p["id"],)):
            w = kg(k["verified_weight"], k["unit"])
            if planned and abs(w - planned) / planned > 0.02:
                _emit(out, "weight_discrepancy", "checkpoints", k["ref"], "high", 0.85, f"Checkpoint '{k['checkpoint']}' weighed {w:.0f} kg against {planned:.0f} kg consigned ({(w - planned) / planned:+.1%}).", {"permit": p["ref"]})
        for dl in D("SELECT * FROM delivery_confirmations WHERE permit_id = ? AND received_weight IS NOT NULL", (p["id"],)):
            w = kg(dl["received_weight"], dl["unit"])
            if planned and abs(w - planned) / planned > 0.02:
                _emit(out, "delivery_shortfall", "delivery-confirmations", dl["ref"], "high", 0.85, f"Delivered {w:.0f} kg against {planned:.0f} kg consigned ({(w - planned) / planned:+.1%}).", {"permit": p["ref"]})
        d = days_until(p["valid_to"])
        if d is not None and d <= 3 and not D("SELECT 1 FROM delivery_confirmations WHERE permit_id = ?", (p["id"],)):
            _emit(out, "permit_expiry", "transit-permits", p["ref"], "medium", 0.9, f"Transit permit {p['permit_code']} expires in {d} days with no delivery confirmation.", {"valid_to": p["valid_to"]})
    for x in D("SELECT * FROM cross_border_movements"):
        con = D("SELECT quantity, unit FROM consignments WHERE id = ?", (x["consignment_id"],))
        if con and x["quantity"] is not None:
            w, d = kg(x["quantity"], x["unit"]), kg(con[0]["quantity"], con[0]["unit"])
            if d and abs(w - d) / d > 0.02:
                _emit(out, "border_discrepancy", "cross-border-movements", x["ref"], "medium", 0.75, f"Quantity recorded at {x['border_post']} is {w:.0f} kg against {d:.0f} kg consigned ({(w - d) / d:+.1%}) - needs an explanation (partial load, loss or diversion).", {"direction": x["direction"]})
    for e in D("SELECT * FROM port_cargo"):
        ex = D("SELECT * FROM export_declarations WHERE id = ?", (e["export_id"],))
        if ex and e["cargo_weight"] is not None:
            w, d = kg(e["cargo_weight"], e["unit"]), kg(ex[0]["quantity"], ex[0]["unit"])
            if d and abs(w - d) / d > 0.02:
                _emit(out, "port_discrepancy", "port-cargo", e["ref"], "high", 0.85, f"Port loaded {w:.0f} kg but the export declares {d:.0f} kg ({(w - d) / d:+.1%}).", {"export": ex[0]["ref"]})


def environment(out):
    for m in D("SELECT * FROM env_monitoring WHERE status = 'EXCEPTION'"):
        _emit(out, "env_exceedance", "env-monitoring", m["ref"], "high", 0.9, f"{m['kind']} {m['parameter']} = {m['value']} {m['unit']} exceeds the configured limit.", {"site": m["site_id"]})
    for t in D("SELECT * FROM tailings_readings WHERE status = 'EXCEPTION'"):
        _emit(out, "tailings_risk", "tailings-readings", t["ref"], "critical", 0.8, f"Tailings dam freeboard {t['freeboard_m']} m is below the 1.0 m safety margin.", {"dam": t["dam_id"]})
    for r in D("SELECT * FROM imagery_observations ORDER BY obs_date"):
        pass
    by = {}
    for r in D("SELECT * FROM imagery_observations ORDER BY obs_date"):
        by.setdefault((r["site_id"] or r["licence_id"], r["metric"]), []).append(r)
    for (key, metric), s in by.items():
        if len(s) < 2:
            continue
        first, last = s[0], s[-1]
        if metric == "ndvi" and first["value"] - last["value"] > 0.15:
            _emit(out, "vegetation_loss", "imagery-observations", last["ref"], "medium", 0.65, f"Vegetation index fell from {first['value']:.2f} ({first['obs_date']}) to {last['value']:.2f} ({last['obs_date']}).", {"series": [x["value"] for x in s]})
        if metric == "excavated_area_ha" and first["value"] > 0 and (last["value"] - first["value"]) / first["value"] > 0.20:
            _emit(out, "mine_expansion", "imagery-observations", last["ref"], "medium", 0.65, f"Excavated area grew {(last['value'] - first['value']) / first['value']:.0%} ({first['value']} -> {last['value']} ha). Check against the licensed area.", {"series": [x["value"] for x in s]})
        if metric == "turbidity" and last["value"] > float(state.cfg("TURBIDITY_LIMIT", "50")):
            _emit(out, "water_contamination", "imagery-observations", last["ref"], "high", 0.55, f"Water turbidity indicator {last['value']} exceeds {state.cfg('TURBIDITY_LIMIT', '50')}. Satellite indicator - confirm with sampling.", {"series": [x["value"] for x in s]})
    by = {}
    for g in D("SELECT * FROM geochemical_samples"):
        by.setdefault(g["element"], []).append(g)
    for el, ss in by.items():
        vals = [x["value"] for x in ss]
        if len(vals) >= 5:
            med = statistics.median(vals); mad = statistics.median([abs(v - med) for v in vals]) or max(abs(med) * 0.05, 1e-9)
            for x in ss:
                z = 0.6745 * (x["value"] - med) / mad
                if z > 3.5:
                    _emit(out, "geochemical_anomaly", "geochemical-samples", x["ref"], "low", min(0.9, 0.5 + z / 30), f"{el} = {x['value']} {x['unit']} is {z:.1f} robust deviations above the survey median {med:.1f} - possible mineralisation target.", {"element": el, "z": round(z, 2)})


def workforce_and_enforcement(out):
    for w in D("SELECT * FROM workers"):
        for f, label in (("medical_cert_expiry", "medical"), ("safety_cert_expiry", "safety")):
            d = days_until(w[f]) if w[f] else None
            if d is not None and d < 0:
                _emit(out, "worker_cert_expired", "workers", w["ref"], "medium", 0.9, f"{w['name']}'s {label} certificate expired {-d} days ago.", {})
    for p in D("SELECT * FROM ore_intake WHERE status = 'EXCEPTION'"):
        _emit(out, "unlicensed_processing", "ore-intake", p["ref"], "high", 0.85, "Ore was received at a plant without a valid processing licence.", {"plant": p["plant_id"]})
    for r in D("SELECT operator_id, COUNT(*) AS n FROM violations GROUP BY operator_id"):
        if r["n"] >= 3:
            op = D("SELECT ref, name FROM operators WHERE id = ?", (r["operator_id"],))
            if op:
                _emit(out, "repeat_offender", "operators", op[0]["ref"], "high", 0.9, f"{op[0]['name']} has {r['n']} recorded violations.", {"violations": r["n"]})


def run(out):
    for fn in (duplicate_shipment, unregistered_mineral, stock_and_flows, export_pricing, revenue_alerts, transport, environment, workforce_and_enforcement):
        fn(out)
