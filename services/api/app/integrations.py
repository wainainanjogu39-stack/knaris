"""External-system adapters (sandbox + signed webhooks), geospatial layers and the offline field-device sync."""
import base64, hashlib, hmac, json, secrets, urllib.request
from . import state, resources, security
from .intel import point_in_polygon
from .state import ApiError, now, uid, insert, next_ref, audit, cfg

SYSTEMS = {"cadastre": "Mining cadastre / licence register", "customs": "KRA / customs", "collection": "Government revenue collection",
           "laboratory": "Accredited laboratories", "satellite": "Satellite / geospatial provider", "treasury": "National Treasury reporting",
           "nema": "NEMA - environmental authority", "kpa": "Ports authority (cargo)", "knbs": "National statistics (KNBS)", "kebs": "Standards body (KEBS)", "land": "Lands / land-commission registry",
           "county": "County governments (revenue sharing)", "kenha": "Roads authority (corridors)", "eac": "Regional intelligence exchange (EAC)", "identity": "National identity verification", "docs": "Document verification registry", "marketdata": "Mineral market price feed", "ministry": "Ministry responsible for mining (policy & licensing exchange)"}
KENYA = (33.5, -5.0, 42.0, 5.6)
STAFF_MAP = {"platform_admin", "mining_officer", "revenue_officer", "auditor", "geologist", "environment_officer", "investigator", "executive", "asm_officer", "security_officer"}  # lon_min, lat_min, lon_max, lat_max


def mode():
    return cfg("INTEGRATION_MODE", "sandbox")


def listing():
    out = []
    for k, label in SYSTEMS.items():
        r = state.DB.run("SELECT * FROM external_systems WHERE name = ?", (k,))
        out.append({"name": k, "label": label, "mode": mode(), "webhook_secret_configured": bool(cfg(k.upper() + "_WEBHOOK_SECRET")),
                    "live_endpoint_configured": bool(cfg(k.upper() + "_BASE_URL")), "last_sync": r[0]["last_sync"] if r else None, "last_result": r[0]["last_result"] if r else None})
    return out


def _mark(name, result):
    state.DB.run("DELETE FROM external_systems WHERE name = ?", (name,))
    state.DB.run("INSERT INTO external_systems VALUES (?,?,?,?,?)", (name, SYSTEMS[name], mode(), now(), json.dumps(result)[:500]))


# ---------- inbound messages (same code path for signed webhooks and live pulls) ----------
def process_inbound(system, p):
    if system == "collection":
        if p.get("fee_ref"):
            f = state.DB.run("SELECT * FROM licence_fees WHERE ref = ?", (p["fee_ref"],))
            if not f:
                raise ApiError(404, "licence fee not found")
            paid = (f[0]["paid_kes"] or 0) + float(p["amount"])
            state.DB.run("UPDATE licence_fees SET paid_kes = ?, status = ? WHERE ref = ?", (paid, "PAID" if paid >= f[0]["amount_kes"] - 0.01 else "PARTIAL", p["fee_ref"]))
            audit("system:collection", "FEE_PAYMENT_CONFIRMED", "licence-fees", p["fee_ref"], {"amount": p["amount"], "source_ref": p.get("source_ref")})
            return {"fee": p["fee_ref"], "paid_kes": paid}
        r = resources.confirm_payment("collection", str(p["source_ref"]), str(p.get("assessment_ref", "")), p["amount"], str(p.get("currency", "KES")))
        return {"payment": r["ref"], "status": r["status"]}
    if system == "customs":
        st = p.get("clearance_status")
        if st not in ("CLEARED", "HELD", "REJECTED"):
            raise ApiError(400, "clearance_status must be CLEARED, HELD or REJECTED")
        n = state.DB.run("SELECT COUNT(*) AS c FROM export_declarations WHERE ref = ?", (p.get("export_ref"),))[0]["c"]
        if not n:
            raise ApiError(404, "export declaration not found")
        state.DB.run("UPDATE export_declarations SET clearance_status = ?, customs_ref = ? WHERE ref = ?", (st, str(p.get("customs_ref", ""))[:60], p["export_ref"]))
        audit("system:customs", "CLEARANCE_" + st, "export-declarations", p["export_ref"], {"customs_ref": p.get("customs_ref")})
        return {"export": p["export_ref"], "clearance_status": st}
    if system == "laboratory":
        s = state.DB.run("SELECT id FROM samples WHERE ref = ?", (p.get("sample_ref"),))
        if not s:
            raise ApiError(404, "sample not found")
        state.DB.run("UPDATE samples SET grade = ?, uncertainty = ?, method = ?, status = 'VERIFIED' WHERE ref = ?", (float(p["grade"]), float(p.get("uncertainty", 0)), str(p.get("method", ""))[:60], p["sample_ref"]))
        audit("system:laboratory", "ASSAY_RECEIVED", "samples", p["sample_ref"], {"grade": p["grade"], "certificate": p.get("certificate")})
        return {"sample": p["sample_ref"], "status": "VERIFIED"}
    if system == "cadastre":
        lic = state.DB.run("SELECT * FROM licences WHERE ref = ?", (p.get("licence_ref"),))
        if not lic:
            raise ApiError(404, "licence not found in KNARIS registry")
        if p.get("status"):
            state.DB.run("UPDATE licences SET status = ? WHERE ref = ?", (str(p["status"])[:30], p["licence_ref"]))
        if p.get("boundary"):
            _store_boundary(lic[0]["id"], p["boundary"], "CADASTRE")
        audit("system:cadastre", "LICENCE_SYNC", "licences", p["licence_ref"], {"status": p.get("status")})
        return {"licence": p["licence_ref"]}
    if system == "nema":
        op = resources.find("operators", str(p.get("operator_ref", "")))
        if not op:
            raise ApiError(404, "operator not found")
        ex = state.DB.run("SELECT ref FROM eia_registry WHERE eia_no = ?", (p.get("eia_no"),))
        if ex:
            state.DB.run("UPDATE eia_registry SET eia_status = ?, conditions = ? WHERE eia_no = ?", (p["eia_status"], str(p.get("conditions", ""))[:2000], p["eia_no"]))
            return {"eia": ex[0]["ref"], "updated": True}
        return {"eia": _sysmk("eia-registry", "nema", {"operator_id": op["ref"], "project_name": p.get("project_name", "NEMA record"), "eia_no": p["eia_no"], "eia_status": p["eia_status"], "conditions": p.get("conditions"), "nema_ref": p.get("nema_ref")})}
    if system == "kpa":
        return {"port_cargo": _sysmk("port-cargo", "kpa", {"export_id": p["export_ref"], "port": p.get("port", "Mombasa"), "cargo_weight": p["cargo_weight"], "unit": p.get("unit", "kg"), "loaded_on": p.get("loaded_on"), "vessel": p.get("vessel"), "kpa_ref": p.get("kpa_ref")})}
    if system == "knbs":
        return {"stat": _sysmk("economic-stats", "knbs", {"year": p["year"], "gdp_kes": p.get("gdp_kes"), "mining_gdp_kes": p.get("mining_gdp_kes"), "source": "KNBS"})}
    if system == "land":
        return {"overlaps": land_overlap(p.get("parcels") or [])}
    if system == "marketdata":
        return {"price": _sysmk("market-prices", "marketdata", {"mineral": p["mineral"], "as_of": p["as_of"], "price": p["price"], "price_unit": p.get("price_unit", "kg"), "currency": p.get("currency", "KES"), "source": p.get("source", "price feed"), "kind": p.get("kind", "international")})}
    if system in ("kebs", "kenha", "eac", "county", "identity", "docs", "ministry"):
        state.DB.run("INSERT INTO agency_records VALUES (?,?,?,?,?,?)", (uid(), system, str(p.get("kind", "record"))[:40], str(p.get("key", ""))[:80], json.dumps(p)[:4000], now()))
        return {"stored": True}
    raise ApiError(404, "unknown system")


def _sysmk(res, system, fields):
    spec = resources.RES[res]
    role = "mining_officer" if "mining_officer" in spec["w"] else sorted(spec["w"])[0]
    return resources.create(res, {"u": "system:" + system, "r": role}, {k: v for k, v in fields.items() if v is not None})["ref"]


def land_overlap(parcels):
    """Flag licence boundaries that overlap registered land parcels (private/community land)."""
    found = []
    for b in state.DB.run("SELECT lb.licence_id, lb.geojson, l.ref FROM licence_boundaries lb JOIN licences l ON l.id = lb.licence_id"):
        ring = json.loads(b["geojson"])["coordinates"][0]
        for pc in parcels:
            pr = (pc.get("polygon") or {}).get("coordinates", [[]])[0]
            if pr and (any(point_in_polygon(x, y, pr) for x, y in (q[:2] for q in ring)) or any(point_in_polygon(x, y, ring) for x, y in (q[:2] for q in pr))):
                found.append({"licence": b["ref"], "parcel": pc.get("parcel_id")})
                from .intel import _emit
                _emit([], "land_overlap", "licences", b["ref"], "medium", 0.6, f"Licence {b['ref']} boundary overlaps registered land parcel {pc.get('parcel_id')} ({pc.get('owner', 'owner not stated')}). Check land-use consent before field operations.", {"parcel": pc.get("parcel_id")})
    return found


def webhook(system, raw, signature, ip):
    secret = cfg(system.upper() + "_WEBHOOK_SECRET")
    if system not in SYSTEMS or not secret:
        raise ApiError(503, "webhook not configured for this system")
    good = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    ok = hmac.compare_digest(good, (signature or "").strip().lower())
    state.DB.run("INSERT INTO message_inbox VALUES (?,?,?,?,?,?)", (uid(), system, now(), raw.decode("utf-8", "replace")[:4000], 1 if ok else 0, 0))
    if not ok:
        security.log_event("WEBHOOK_BAD_SIGNATURE", ip=ip, severity="high", detail={"system": system})
        raise ApiError(401, "invalid signature")
    try:
        res = process_inbound(system, json.loads(raw))
    except (KeyError, ValueError, TypeError) as e:
        raise ApiError(400, f"malformed payload: {e}")
    state.DB.run("UPDATE message_inbox SET processed = 1 WHERE id = (SELECT id FROM message_inbox WHERE system = ? AND processed = 0 ORDER BY ts DESC LIMIT 1)", (system,))
    return res


# ---------- sync: sandbox fixtures, or live pull when configured ----------
def sync(user, name):
    if name not in SYSTEMS:
        raise ApiError(404, "unknown system")
    if mode() == "live":
        res = _live_pull(name)
    else:
        res = _sandbox(name, user)
    _mark(name, res)
    audit(user["u"], "INTEGRATION_SYNC", "integrations", name, {"mode": mode(), **res})
    return {"system": name, "mode": mode(), **res}


def _live_pull(name):
    """Live mode: a saved connector contract drives the pull (see connectors.py). Without one, the legacy <SYSTEM>_BASE_URL + /knaris/sync convention is used,
    through the guarded outbound client (SSRF protection, allowlist, mTLS). Neither has been exercised against a real agency."""
    from . import connectors, netsafe
    res = connectors.live_pull_for(name)
    if res is not None:
        return res
    base, key = cfg(name.upper() + "_BASE_URL"), cfg(name.upper() + "_API_KEY")
    if not base or not key:
        raise ApiError(503, f"live mode needs {name.upper()}_BASE_URL and {name.upper()}_API_KEY")
    _, items = netsafe.get_json(base.rstrip("/") + "/knaris/sync", headers={"Authorization": "Bearer " + key}, timeout=30)
    if not isinstance(items, list):
        raise ApiError(502, "agency did not return a JSON list")
    done = 0
    for it in items:
        try:
            process_inbound(name, it)
            done += 1
        except ApiError:
            pass
    return {"received": len(items), "applied": done}


def _sandbox(name, user):
    if name == "cadastre":
        n = 0
        for l in state.DB.run("SELECT * FROM licences"):
            if state.DB.run("SELECT 1 FROM licence_boundaries WHERE licence_id = ?", (l["id"],)):
                continue
            s = state.DB.run("SELECT lat, lon FROM sites WHERE licence_id = ? AND lat IS NOT NULL", (l["id"],))
            if s:
                la, lo, d = s[0]["lat"], s[0]["lon"], 0.02
                _store_boundary(l["id"], {"type": "Polygon", "coordinates": [[[lo - d, la - d], [lo + d, la - d], [lo + d, la + d], [lo - d, la + d], [lo - d, la - d]]]}, "CADASTRE-SANDBOX")
                n += 1
        return {"boundaries_imported": n}
    if name == "customs":
        n = 0
        for e in state.DB.run("SELECT * FROM export_declarations WHERE clearance_status = 'PENDING'"):
            process_inbound("customs", {"export_ref": e["ref"], "clearance_status": "HELD" if e["status"] == "EXCEPTION" else "CLEARED", "customs_ref": "KRA-SBX-" + e["ref"][-6:]})
            n += 1
        return {"clearance_events": n}
    if name == "laboratory":
        n = 0
        for s in state.DB.run("SELECT * FROM samples WHERE grade IS NULL"):
            process_inbound("laboratory", {"sample_ref": s["ref"], "grade": 87.5, "uncertainty": 0.4, "method": "SANDBOX-XRF", "certificate": "CERT-SBX-" + s["ref"][-6:]})
            n += 1
        return {"assays_received": n}
    if name == "satellite":
        if state.DB.run("SELECT 1 FROM satellite_observations LIMIT 1"):
            return {"observations_added": 0}
        n = 0
        for i, b in enumerate(state.DB.run("SELECT lb.licence_id, lb.geojson FROM licence_boundaries lb")):
            ring = json.loads(b["geojson"])["coordinates"][0]
            lo, la = (ring[0][0] + ring[2][0]) / 2, (ring[0][1] + ring[2][1]) / 2
            for dlo in ((0, 0.06) if i == 0 else (0,)):  # first licence also gets one observation outside its boundary
                insert("satellite_observations", dict(id=uid(), ref=next_ref("satellite_observations", "KN-OBS"), licence_id=b["licence_id"], lat=la, lon=lo + dlo, kind="excavation", observed_at=now(), source="SANDBOX-SAT"))
                n += 1
        return {"observations_added": n}
    if name == "treasury":
        return {"reconciliation": resources.reconcile(user)}
    if name == "marketdata":
        n = 0
        for m in [r["mineral"] for r in state.DB.run("SELECT DISTINCT mineral FROM market_prices")]:
            last = state.DB.run("SELECT price, price_unit FROM market_prices WHERE mineral = ? ORDER BY as_of DESC, created_at DESC", (m,))[0]
            if not state.DB.run("SELECT 1 FROM market_prices WHERE mineral = ? AND as_of = ?", (m, now()[:10])):
                process_inbound("marketdata", {"mineral": m, "as_of": now()[:10], "price": round(last["price"] * 1.01, 4), "price_unit": last["price_unit"], "source": "SANDBOX price feed"}); n += 1
        return {"price_points_received": n}
    if name == "ministry":
        process_inbound("ministry", {"kind": "policy_notice", "key": "SBX-1", "text": "sandbox policy circular"}); return {"notices_received": 1}
    if name == "nema":
        n = state.DB.run("SELECT COUNT(*) AS c FROM eia_registry WHERE eia_status = 'submitted'")[0]["c"]
        state.DB.run("UPDATE eia_registry SET eia_status = 'approved' WHERE eia_status = 'submitted'")
        return {"eia_approvals_received": n}
    if name == "kpa":
        n = 0
        for e in state.DB.run("SELECT * FROM export_declarations WHERE clearance_status = 'CLEARED'"):
            if not state.DB.run("SELECT 1 FROM port_cargo WHERE export_id = ?", (e["id"],)):
                process_inbound("kpa", {"export_ref": e["ref"], "cargo_weight": e["quantity"], "unit": e["unit"], "vessel": "SANDBOX VESSEL", "kpa_ref": "KPA-SBX-" + e["ref"][-6:], "loaded_on": now()[:10]}); n += 1
        return {"cargo_manifests_received": n}
    if name == "knbs":
        y = int(now()[:4])
        if state.DB.run("SELECT 1 FROM economic_stats WHERE year = ?", (y,)):
            return {"stats_received": 0}
        process_inbound("knbs", {"year": y, "gdp_kes": 16.5e12, "mining_gdp_kes": 5.8e11})
        return {"stats_received": 1}
    if name == "kebs":
        n = 0
        for f in state.DB.run("SELECT * FROM finished_products"):
            process_inbound("kebs", {"kind": "product_certificate", "key": f["ref"], "certificate": "KEBS-SBX-" + f["ref"][-6:], "standard": f["standard_ref"]}); n += 1
        return {"certificates_received": n}
    if name == "kenha":
        process_inbound("kenha", {"kind": "corridor_condition", "key": "Mombasa corridor", "condition": "fair", "axle_load_limit_t": 48}); return {"corridor_records": 1}
    if name == "land":
        b = state.DB.run("SELECT geojson FROM licence_boundaries ORDER BY updated_at LIMIT 1")
        if not b:
            return {"overlaps": [], "note": "no licence boundaries yet - run the cadastre sync first"}
        ring = json.loads(b[0]["geojson"])["coordinates"][0]
        parcel = {"parcel_id": "SBX-PARCEL-1", "owner": "SANDBOX community land", "polygon": {"type": "Polygon", "coordinates": [[[x + 0.02, y + 0.02] for x, y in (q[:2] for q in ring)]]}}
        return {"overlaps": land_overlap([parcel])}
    if name == "county":
        from .revenue import county_revenue
        shares = county_revenue(user)
        state.DB.run("INSERT INTO message_outbox VALUES (?,?,?,?,?)", (uid(), "county", now(), json.dumps({"revenue_share_basis": shares, "share_rule": "PLACEHOLDER - apply the statutory sharing formula"}), "QUEUED"))
        return {"counties_notified": len(shares)}
    if name == "eac":
        from .sims import eac_dataset
        state.DB.run("INSERT INTO message_outbox VALUES (?,?,?,?,?)", (uid(), "eac", now(), json.dumps(eac_dataset()), "QUEUED")); return {"dataset_queued": True}
    if name in ("identity", "docs"):
        return {"note": "on-demand service: use /identity/verify or /documents/verify"}
    return {"note": "collection payments arrive via the signed webhook or the sandbox simulator"}


def simulate_payment(user, body):
    if mode() == "live":
        raise ApiError(403, "payment simulation is disabled in live mode")
    a = state.DB.run("SELECT * FROM royalty_assessments WHERE ref = ?", (str(body.get("assessment_ref", "")),))
    if not a:
        raise ApiError(400, "assessment_ref not found")
    amount = float(body.get("amount", a[0]["gross"]))
    return resources.confirm_payment("collection-sandbox", "SBX-" + secrets.token_hex(6), a[0]["ref"], amount, a[0]["currency"])


# ---------- geospatial ----------
def _valid_polygon(g):
    try:
        ring = g["coordinates"][0]
        assert g["type"] == "Polygon" and len(ring) >= 4 and ring[0] == ring[-1]
        assert all(KENYA[0] <= x <= KENYA[2] and KENYA[1] <= y <= KENYA[3] for x, y in (p[:2] for p in ring))
        return True
    except Exception:
        return False


def _store_boundary(licence_id, g, source):
    if not _valid_polygon(g):
        raise ApiError(400, "boundary must be a closed GeoJSON Polygon with [lon, lat] points inside Kenya")
    state.DB.run("DELETE FROM licence_boundaries WHERE licence_id = ?", (licence_id,))
    state.DB.run("INSERT INTO licence_boundaries (id, licence_id, geojson, source, updated_at) VALUES (?,?,?,?,?)", (uid(), licence_id, json.dumps(g), source, now()))
    if state.DB.pg:  # best-effort PostGIS geometry column (migration 003); GeoJSON remains the portable copy
        try:
            state.DB.run("UPDATE licence_boundaries SET geom = ST_SetSRID(ST_GeomFromGeoJSON(?), 4326) WHERE licence_id = ?", (json.dumps(g), licence_id))
        except Exception:
            pass


def set_boundary(user, ref, body):
    lic = resources.find("licences", ref)
    if not lic:
        raise ApiError(404, "licence not found")
    _store_boundary(lic["id"], body.get("geojson") or body, "MANUAL")
    audit(user["u"], "BOUNDARY_SET", "licences", lic["ref"], {})
    return {"licence": lic["ref"], "status": "stored"}


def geo_layers(user):
    lic = resources.list_rows("licences", user)
    ids = {l["id"]: l for l in lic}
    b = {r["licence_id"]: json.loads(r["geojson"]) for r in state.DB.run("SELECT * FROM licence_boundaries")}
    sites = resources.list_rows("sites", user)
    obs = []
    if user["r"] not in ("company_admin", "exporter", "county_officer"):
        obs = state.DB.run("SELECT ref, licence_id, lat, lon, kind, observed_at, source FROM satellite_observations")
    for o in obs:
        g = b.get(o["licence_id"])
        o["inside_boundary"] = bool(g and point_in_polygon(o["lon"], o["lat"], g["coordinates"][0]))
    return {"licences": [{"ref": l["ref"], "mineral": l["mineral"], "county": l["county"], "boundary": b.get(l["id"])} for l in lic],
            "sites": [{"ref": s["ref"], "name": s["name"], "lat": s["lat"], "lon": s["lon"], "county": s["county"]} for s in sites if s["lat"] is not None],
            "observations": obs,
            "inspections": [{"ref": i["ref"], "lat": i["lat"], "lon": i["lon"], "findings": i["findings"]} for i in resources.list_rows("inspections", user) if i["lat"] is not None],
            "deposits": [{"ref": d["ref"], "name": d["name"], "mineral": d["mineral"], "lat": d["lat"], "lon": d["lon"], "stage": d["stage"]} for d in state.DB.run("SELECT * FROM deposits WHERE lat IS NOT NULL")] if user["r"] in STAFF_MAP else [],
            "asm_sites": [{"ref": a["ref"], "name": a["name"], "lat": a["lat"], "lon": a["lon"]} for a in state.DB.run("SELECT * FROM asm_sites WHERE lat IS NOT NULL")] if user["r"] in STAFF_MAP else []}


# ---------- offline field devices: signed records, idempotent sync, conflict flags ----------
def register_device(user):
    d = dict(id=uid(), username=user["u"], device_key=secrets.token_hex(32), created_at=now())
    insert("devices", d)
    audit(user["u"], "DEVICE_REGISTERED", "devices", d["id"])
    return {"device_id": d["id"], "device_key": d["device_key"]}


def canonical(p):
    return json.dumps(p, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


FIELD_TYPES = {"inspection", "production_report", "incident", "asm_production"}


def _create_from_field(user, rtype, p, dev):
    f = lambda k: p.get(k) or None
    if rtype == "inspection":
        site = resources.find("sites", str(p.get("site_ref", "")))
        if not site:
            raise ApiError(400, "site not found")
        try:
            lat, lon = (float(p["lat"]), float(p["lon"])) if p.get("lat") and p.get("lon") else (None, None)
        except ValueError:
            lat = lon = None
        text = str(p.get("findings", ""))[:450] + (" | checklist: " + str(p["checklist"])[:300] if p.get("checklist") else "")
        row = dict(id=uid(), ref=next_ref("inspections", "KN-INS"), operator_id=site["operator_id"], site_id=site["id"], county=site["county"], findings=text, lat=lat, lon=lon,
                   photo_hash=str(p.get("photo_hash", ""))[:64], device_id=dev["id"], client_id=p["client_id"], signature_ok=1, captured_at=str(p.get("captured_at", "")), status="SUBMITTED", created_at=now(), created_by=user["u"])
        insert("inspections", row)
        if p.get("photo_b64"):
            raw = base64.b64decode(p["photo_b64"], validate=True)
            if len(raw) > 250_000 or hashlib.sha256(raw).hexdigest() != p.get("photo_hash"):
                raise ApiError(400, "photo must be <=250 KB and match its fingerprint")
            state.DB.run("INSERT INTO inspection_photos VALUES (?,?,?,?)", (row["ref"], p["photo_hash"], p["photo_b64"], now()))
        return row["ref"]
    if rtype == "production_report":
        return resources.create("extraction-batches", user, {"site_id": p.get("site_ref"), "mineral": p.get("mineral"), "quantity": p.get("quantity"), "unit": p.get("unit", "kg"), "period": p.get("period"), "evidence": "offline field report " + p["client_id"][:8]})["ref"]
    if rtype == "asm_production":
        return resources.create("asm-daily-production", user, {"miner_id": f("miner_ref"), "site_id": f("site_ref"), "date": p.get("date"), "mineral": p.get("mineral"), "quantity": p.get("quantity"), "unit": p.get("unit", "kg")})["ref"]
    if rtype == "incident":
        r = resources.create("field-incidents", user, {"site_id": f("site_ref"), "category": p.get("category"), "description": p.get("description"), "lat": f("lat"), "lon": f("lon"), "severity": f("severity")})
        state.DB.run("UPDATE field_incidents SET client_id = ? WHERE ref = ?", (p["client_id"], r["ref"]))
        return r["ref"]
    raise ApiError(400, "unknown record type")


def sync_inspections(user, body, ip=""):
    dev = state.DB.run("SELECT * FROM devices WHERE id = ? AND username = ?", (str(body.get("device_id", "")), user["u"]))
    if not dev:
        raise ApiError(403, "unknown device for this user")
    if dev[0].get("revoked"):
        security.log_event("REVOKED_DEVICE", actor=user["u"], ip=ip, severity="high", detail={"device": dev[0]["id"]})
        raise ApiError(403, "this device has been revoked; contact your administrator")
    results = []
    for rec in body.get("records", [])[:200]:
        p, sig = rec.get("payload") or {}, str(rec.get("signature", ""))
        cid, rtype = str(p.get("client_id", "")), str(p.get("type", "inspection"))
        good = hmac.new(dev[0]["device_key"].encode(), canonical(p).encode(), hashlib.sha256).hexdigest()
        if not cid or not hmac.compare_digest(good, sig):
            security.log_event("SIGNATURE_INVALID", actor=user["u"], ip=ip, severity="high", detail={"client_id": cid})
            results.append({"client_id": cid, "result": "REJECTED", "reason": "invalid signature"})
            continue
        if rtype not in FIELD_TYPES:
            results.append({"client_id": cid, "result": "REJECTED", "reason": "unknown record type"})
            continue
        h = hashlib.sha256(canonical(p).encode()).hexdigest()
        ex = state.DB.run("SELECT * FROM field_sync_log WHERE client_id = ?", (cid,))
        if ex:
            results.append({"client_id": cid, "result": "DUPLICATE_OK" if ex[0]["payload_sha"] == h else "CONFLICT", "ref": ex[0]["ref"]})
            continue
        try:
            ref = _create_from_field(user, rtype, p, dev[0])
        except ApiError as e:
            results.append({"client_id": cid, "result": "REJECTED", "reason": e.msg})
            continue
        state.DB.run("INSERT INTO field_sync_log VALUES (?,?,?,?,?,?,?)", (cid, rtype, ref, h, dev[0]["id"], user["u"], now()))
        audit(user["u"], "FIELD_RECORD_SYNCED", rtype, ref, {"payload_sha256": h, "device": dev[0]["id"]})
        results.append({"client_id": cid, "result": "CREATED", "ref": ref, "type": rtype})
    return {"results": results}


def luhn(num):
    d = [int(c) for c in num][::-1]
    return (sum(d[0::2]) + sum(sum(divmod(2 * x, 10)) for x in d[1::2])) % 10 == 0


def identity_verify(user, b):
    no = str(b.get("id_no", "")).strip()
    if not no.isdigit() or not 7 <= len(no) <= 10:
        raise ApiError(400, "id_no must be 7-10 digits")
    if mode() == "live":
        base, key = cfg("IDENTITY_BASE_URL"), cfg("IDENTITY_API_KEY")
        if not base or not key:
            raise ApiError(503, "live mode needs IDENTITY_BASE_URL and IDENTITY_API_KEY")
        from . import netsafe
        _, out = netsafe.get_json(base.rstrip("/") + "/verify", method="POST", headers={"Authorization": "Bearer " + key}, body={"id_no": no, "name": b.get("name")}, timeout=20)  # not exercised against a real agency
    else:
        out = {"verified": luhn(no), "mode": "sandbox", "note": "sandbox rule: Luhn checksum only - no real identity lookup"}
    audit(user["u"], "IDENTITY_CHECK", "identity", no[:2] + "*" * (len(no) - 2), {"verified": out.get("verified")})
    return out


def doc_verify(user, b):
    t, no = str(b.get("doc_type", "")), str(b.get("doc_no", "")).strip()
    if t == "certificate":
        c = state.DB.run("SELECT status, mineral, issued_at, signature FROM certificates WHERE code = ?", (no.upper(),))
        return {"verified": bool(c) and c[0]["status"] == "VALID", "detail": {k: c[0][k] for k in ("mineral", "issued_at")} if c else None}
    if t == "licence":
        l = state.DB.run("SELECT status, mineral, valid_to FROM licences WHERE ref = ?", (no,))
        return {"verified": bool(l) and l[0]["status"] == "ACTIVE", "detail": l[0] if l else None}
    if t == "evidence":
        e = state.DB.run("SELECT sha256 FROM evidence WHERE ref = ?", (no,))
        return {"verified": bool(e) and (not b.get("sha256") or e[0]["sha256"] == str(b["sha256"]).lower()), "detail": {"hash_matches": bool(e) and e[0]["sha256"] == str(b.get("sha256", "")).lower()} if b.get("sha256") else None}
    raise ApiError(400, "doc_type must be certificate, licence or evidence")
