"""Mineral traceability: batch codes, QR, lifecycle history, certificates of origin, stock reconciliation, transport analytics."""
import hashlib, hmac, json, re, secrets
from . import geom, qr, resources, state
from .state import ApiError, now, uid, kg, audit, insert, next_ref

from datetime import date


def days_until(d):
    try:
        return (date.fromisoformat(str(d)[:10]) - date.fromisoformat(state.now()[:10])).days
    except ValueError:
        return None


BATCH_RE = re.compile(r"KN-EXT-\d{6}")


def mac(text, n=4):
    return hmac.new(state.secret().encode(), text.encode(), hashlib.sha256).hexdigest()[:n].upper()


def batch_code(ref):
    return f"KNB-{ref.split('-')[-1]}-{mac(ref)}"


def ref_from_code(code):
    m = re.fullmatch(r"KNB-(\d{6})-([0-9A-F]{4})", str(code).upper())
    if not m:
        return None
    ref = f"KN-EXT-{m.group(1)}"
    return ref if hmac.compare_digest(mac(ref), m.group(2)) else None


def qr_svg(user, ref, base=""):
    b = resources.get_one("extraction-batches", ref, user)
    code = batch_code(b["ref"])
    return code, qr.svg(f"{base.rstrip('/')}/#/verify/{code}" if base else code)


def lifecycle(user, ref):
    b = resources.get_one("extraction-batches", ref, user)
    ev, refs = [], {b["ref"]}
    add = lambda ts, kind, r, detail: (ev.append({"ts": ts or "", "kind": kind, "ref": r, "detail": detail}), refs.add(r))
    D = state.DB.run
    add(b["created_at"], "EXTRACTED", b["ref"], f"{b['quantity']} {b['unit']} {b['mineral']} declared")
    for t in D("SELECT * FROM weight_tickets WHERE batch_id = ?", (b["id"],)): add(t["created_at"], "WEIGHED", t["ref"], f"net {t['net']} {t['unit']} on scale {t['scale_id']}")
    for s in D("SELECT * FROM samples WHERE batch_id = ?", (b["id"],)): add(s["created_at"], "SAMPLED", s["ref"], f"lab {s['lab']} grade {s['grade']}")
    for c in D("SELECT * FROM custody_events WHERE batch_id = ?", (b["id"],)): add(c["created_at"], "CUSTODY_" + str(c["stage"]).upper(), c["ref"], f"{c['from_party']} -> {c['to_party']} at {c['location']}")
    for t in D("SELECT * FROM ownership_transfers WHERE batch_id = ?", (b["id"],)): add(t["created_at"], "OWNERSHIP_TRANSFER", t["ref"], f"{t['from_party']} -> {t['to_party']}")
    for con in D("SELECT * FROM consignments WHERE batch_ids LIKE ?", (f"%{b['ref']}%",)):
        add(con["created_at"], "CONSIGNED", con["ref"], f"{con['quantity']} {con['unit']} to {con['destination']} seal {con['seal']}")
        for p in D("SELECT * FROM transit_permits WHERE consignment_id = ?", (con["id"],)):
            add(p["created_at"], "TRANSIT_PERMIT", p["ref"], f"{p['permit_code']} {p['origin']} -> {p['destination']}")
            for k in D("SELECT * FROM checkpoints WHERE permit_id = ?", (p["id"],)): add(k["created_at"], "CHECKPOINT", k["ref"], f"{k['checkpoint']}: {k['result']}")
            for d in D("SELECT * FROM delivery_confirmations WHERE permit_id = ?", (p["id"],)): add(d["created_at"], "DELIVERED", d["ref"], f"received by {d['received_by']}")
        for pr in D("SELECT * FROM processing_batches WHERE input_consignment_ids LIKE ?", (f"%{con['ref']}%",)): add(pr["created_at"], "PROCESSED", pr["ref"], f"in {pr['input_qty']} out {pr['output_qty']} {pr['unit']}")
        for e in D("SELECT * FROM export_declarations WHERE consignment_id = ?", (con["id"],)):
            add(e["created_at"], "EXPORT_DECLARED", e["ref"], f"{e['quantity']} {e['unit']} to {e['destination']} customs {e['clearance_status']}")
            for pc in D("SELECT * FROM port_cargo WHERE export_id = ?", (e["id"],)): add(pc["created_at"], "PORT_LOADED", pc["ref"], f"{pc['cargo_weight']} {pc['unit']} on {pc['vessel']}")
            for ce in D("SELECT * FROM certificates WHERE export_id = ?", (e["id"],)): add(ce["issued_at"], "CERTIFICATE_OF_ORIGIN", ce["ref"], ce["code"])
    for a in D("SELECT ts, action, entity_id FROM audit_events WHERE entity_id IN (%s)" % ",".join("?" * len(refs)), tuple(refs)): ev.append({"ts": a["ts"], "kind": "AUDIT_" + a["action"], "ref": a["entity_id"], "detail": ""})
    ev.sort(key=lambda e: e["ts"])
    return {"batch": b["ref"], "code": batch_code(b["ref"]), "mineral": b["mineral"], "stages": len([e for e in ev if not e["kind"].startswith("AUDIT_")]), "timeline": ev}


def public_verify(code):
    ref = ref_from_code(code)
    if not ref:
        return {"valid": False, "reason": "code not recognised"}
    b = state.DB.run("SELECT * FROM extraction_batches WHERE ref = ?", (ref,))
    if not b:
        return {"valid": False, "reason": "batch not found"}
    b = b[0]
    stages = state.DB.run("SELECT stage FROM custody_events WHERE batch_id = ? ORDER BY created_at DESC", (b["id"],))
    lic = state.DB.run("SELECT status FROM licences WHERE id = ?", (b["licence_id"],))
    return {"valid": True, "code": code, "mineral": b["mineral"], "origin_county": b["county"], "registered": True, "licence_status": lic[0]["status"] if lic else None,
            "custody_events": len(stages), "latest_stage": stages[0]["stage"] if stages else "mine", "record_status": b["status"]}


def issue_certificate(user, body):
    e = state.DB.run("SELECT * FROM export_declarations WHERE ref = ?", (str(body.get("export_ref", "")),))
    if not e:
        raise ApiError(400, "export_ref not found")
    e = e[0]
    if user.get("o") and e["operator_id"] != user["o"]:
        raise ApiError(400, "export_ref not found")
    if e["clearance_status"] != "CLEARED":
        raise ApiError(409, "a certificate of origin requires customs clearance (CLEARED) first")
    con = state.DB.run("SELECT * FROM consignments WHERE id = ?", (e["consignment_id"],))[0]
    refs = BATCH_RE.findall(con["batch_ids"] or "")
    batches = [x for r in refs for x in state.DB.run("SELECT * FROM extraction_batches WHERE ref = ?", (r,))]
    if not batches:
        raise ApiError(409, "no registered extraction batch in the consignment lineage; origin cannot be certified")
    code = "KNC-" + secrets.token_hex(4).upper()
    fields = f"{code}|{e['ref']}|{e['product']}|{e['quantity']}|{e['unit']}|{e['destination']}"
    row = dict(id=uid(), ref=next_ref("certificates", "KN-COO"), code=code + "-" + mac(code), consignment_id=con["id"], export_id=e["id"], operator_id=e["operator_id"], mineral=e["product"],
               quantity=e["quantity"], unit=e["unit"], origin_county=batches[0]["county"], destination=e["destination"], issued_by=user["u"], issued_at=now(),
               signature=hmac.new(state.secret().encode(), fields.encode(), hashlib.sha256).hexdigest(), status="VALID")
    insert("certificates", row)
    audit(user["u"], "CERTIFICATE_ISSUED", "certificates", row["ref"], {"export": e["ref"], "code": row["code"]})
    return row


def public_certificate(code):
    c = state.DB.run("SELECT * FROM certificates WHERE code = ?", (str(code).upper(),))
    if not c:
        return {"valid": False}
    c = c[0]
    return {"valid": c["status"] == "VALID", "code": c["code"], "mineral": c["mineral"], "quantity": c["quantity"], "unit": c["unit"], "origin_county": c["origin_county"],
            "destination": c["destination"], "issued_at": c["issued_at"], "status": c["status"]}


def reconciliation(user):
    """Per operator: produced - exported - sold vs recorded stockpiles (kg)."""
    out = []
    for op in resources.list_rows("operators", user):
        o = op["id"]
        s = lambda sql: sum(kg(r["q"], r["u"]) for r in state.DB.run(sql, (o,)))
        produced = s("SELECT quantity AS q, unit AS u FROM extraction_batches WHERE operator_id = ?")
        exported = s("SELECT quantity AS q, unit AS u FROM export_declarations WHERE operator_id = ? AND clearance_status <> 'REJECTED'")
        sold = s("SELECT quantity AS q, unit AS u FROM sales WHERE operator_id = ?")
        stock = s("SELECT quantity AS q, unit AS u FROM stockpiles WHERE operator_id = ?")
        expected = produced - exported - sold
        var = None if not stock else round((stock - expected) / max(produced, 1), 4)
        out.append({"operator": op["name"], "operator_ref": op["ref"], "produced_kg": round(produced, 1), "exported_kg": round(exported, 1), "sold_kg": round(sold, 1),
                    "expected_stock_kg": round(expected, 1), "recorded_stock_kg": round(stock, 1), "variance_pct_of_production": var,
                    "flag": "NEGATIVE_EXPECTED_STOCK" if expected < -0.01 * max(produced, 1) else ("STOCK_MISMATCH" if var is not None and abs(var) > 0.10 else "OK")})
    return out


def transport_analytics(user):
    out = []
    for p in resources.list_rows("transit_permits", user):
        con = state.DB.run("SELECT * FROM consignments WHERE id = ?", (p["consignment_id"],))[0]
        pts = geom.parse_route(p["route"])
        km = geom.route_length(pts) if len(pts) > 1 else 0
        planned = kg(con["quantity"], con["unit"])
        chk = [kg(k["verified_weight"], k["unit"]) for k in state.DB.run("SELECT verified_weight, unit FROM checkpoints WHERE permit_id = ?", (p["id"],)) if k["verified_weight"] is not None]
        dl = [kg(d["received_weight"], d["unit"]) for d in state.DB.run("SELECT received_weight, unit FROM delivery_confirmations WHERE permit_id = ?", (p["id"],)) if d["received_weight"] is not None]
        pings = state.DB.run("SELECT lat, lon FROM gps_pings WHERE permit_id = ?", (p["id"],))
        dev = max((geom.dist_to_route((g["lat"], g["lon"]), pts) for g in pings), default=0) if pts else 0
        out.append({"permit": p["ref"], "code": p["permit_code"], "route_km": round(km, 1), "planned_kg": planned, "checkpoint_kg": chk, "delivered_kg": dl,
                    "cost_per_tonne_km": round(p["cost_kes"] / ((planned / 1000) * km), 2) if p["cost_kes"] and km and planned else None,
                    "max_route_deviation_km": round(dev, 2), "expires": p["valid_to"], "days_to_expiry": days_until(p["valid_to"])})
    return out
