"""Routes: traceability, transport, revenue protection, exploration/geo, environment, enforcement, field operations."""
import base64
from . import analytics2, enforce, envmod, geo2, integrations, resources, revenue, state, trace
from .roles import ALL, OFFICERS
from .routes import route, Raw
from .state import ApiError
from . import integrations as _i

CORE = ["platform_admin", "mining_officer", "revenue_officer", "auditor"]
FIN = CORE + ["executive"]
GEOX = ["platform_admin", "mining_officer", "geologist", "executive"]
ENVX = ["platform_admin", "mining_officer", "environment_officer", "executive", "auditor"]
INVR = ["investigator", "mining_officer", "auditor"]
INVW = ["investigator", "mining_officer", "inspector"]
FIELD = ["inspector", "mining_officer", "company_admin", "asm_officer"]
resources.HAS_OP.update({"certificates"})


def D(sql, p=()):
    return state.DB.run(sql, p)


# ---- traceability & transport
@route("GET", "/trace/batch/*")
def t_batch(c): return trace.lifecycle(c.user, c.args[0])


@route("GET", "/trace/batch/*/qr")
def t_qr(c):
    code, svg = trace.qr_svg(c.user, c.args[0], c.arg("base", ""))
    return Raw(svg, "image/svg+xml", {"X-Batch-Code": code})


@route("GET", "/trace/reconciliation", CORE + ["executive"])
def t_rec(c): return trace.reconciliation(c.user)


@route("GET", "/trace/transport", ["platform_admin", "mining_officer", "transport_officer", "auditor", "executive", "company_admin"])
def t_transport(c): return trace.transport_analytics(c.user)


@route("POST", "/certificates", ["mining_officer", "exporter", "company_admin"])
def cert_new(c): return trace.issue_certificate(c.user, c.body)


@route("GET", "/certificates")
def cert_list(c): return resources.list_rows("certificates", c.user, order="issued_at DESC")


@route("GET", "/public/verify/*", public=True)
def pub_verify(c): return _rl_public(c, lambda: trace.public_verify(c.args[0]))


@route("GET", "/public/certificates/*", public=True)
def pub_cert(c): return _rl_public(c, lambda: trace.public_certificate(c.args[0]))


def _rl_public(c, fn):
    from . import security
    if security.rate_limited("pub:" + c.ip, int(state.cfg("PUBLIC_RATE", "120"))):
        raise ApiError(429, "rate limit exceeded")
    return fn()


# ---- revenue
@route("GET", "/revenue/annual", FIN)
def rv_annual(c):
    rep = revenue.annual_report(c.user, c.arg("year", state.now()[:4]))
    return Raw(revenue.to_csv(rep["rows"]), "text/csv", {"Content-Disposition": f"attachment; filename=annual-{rep['year']}.csv"}) if c.arg("format") == "csv" else rep


@route("GET", "/revenue/county", FIN)
def rv_county(c): return revenue.county_revenue(c.user)


@route("GET", "/revenue/compliance", FIN)
def rv_comp(c): return revenue.compliance_monitor(c.user)


@route("GET", "/revenue/export-valuation", FIN)
def rv_exp(c): return revenue.export_valuation(c.user)


@route("GET", "/revenue/leakage", FIN)
def rv_leak(c): return revenue.leakage(c.user)


@route("POST", "/royalty-rules", ["revenue_officer"])
def rule_new(c): return revenue.propose_rule(c.user, c.body)


@route("POST", "/royalty-rules/*/approve", OFFICERS)
def rule_ok(c):
    from . import legal
    legal.require_cleared("royalty_rule", c.args[0], "approving this royalty rule")
    return revenue.approve_rule(c.user, c.args[0], c.body)


# ---- exploration & geo
@route("GET", "/exploration/prospectivity", GEOX)
def ex_prosp(c): return geo2.prospectivity(c.arg("mineral"), float(c.arg("step", "0.1")), int(c.arg("top", "15")))


@route("POST", "/exploration/probability", GEOX)
def ex_prob(c):
    b = c.body
    try:
        return geo2.probability(float(b["lat"]), float(b["lon"]), b.get("mineral"))
    except (KeyError, ValueError):
        raise ApiError(400, "lat and lon are required numbers")


@route("POST", "/exploration/reserve-estimate", GEOX)
def ex_res(c): return geo2.reserve_estimate(c.body)


@route("GET", "/exploration/depletion", GEOX)
def ex_dep(c): return geo2.depletion(c.arg("deposit", ""), float(c.arg("growth", "0")))


@route("GET", "/exploration/investment-ranking", GEOX)
def ex_rank(c): return geo2.investment_ranking()


@route("GET", "/geo/3d", GEOX + ["auditor"])
def g3d(c): return geo2.model3d(c.arg("deposit"))


@route("GET", "/geo/heatmap", CORE + ["executive", "environment_officer", "investigator"])
def gheat(c): return geo2.heatmap(c.user)


@route("GET", "/geo/imagery", ENVX + ["geologist"])
def gimg(c): return geo2.imagery_series(c.arg("site"), c.arg("licence"))


# ---- environment
@route("GET", "/environment/scores", ENVX)
def e_scores(c): return envmod.compliance_scores(c.user)


@route("POST", "/environment/rehab-cost", ENVX + ["company_admin"])
def e_rehab(c): return envmod.rehab_cost(c.body)


@route("GET", "/environment/climate-risk", ENVX)
def e_clim(c): return envmod.climate_risk(c.user)


@route("GET", "/environment/carbon-water", ENVX)
def e_carbon(c): return envmod.carbon_and_water(c.user)


# ---- enforcement
@route("POST", "/evidence", INVW)
def ev_new(c): return enforce.add_evidence(c.user, c.body)


@route("GET", "/evidence", INVR)
def ev_list(c): return D("SELECT id, ref, case_ref, kind, description, uri, sha256, size, captured_at, captured_by, created_at FROM evidence ORDER BY created_at DESC LIMIT 200")


@route("GET", "/evidence/*/verify", INVR)
def ev_verify(c): return enforce.verify_evidence(c.args[0])


@route("GET", "/evidence/*/custody", INVR)
def ev_cust_get(c):
    import json
    e = D("SELECT custody FROM evidence WHERE ref = ?", (c.args[0],))
    if not e: raise ApiError(404, "evidence not found")
    return json.loads(e[0]["custody"])


@route("POST", "/evidence/*/custody", INVW)
def ev_cust(c): return enforce.custody(c.user, c.args[0], c.body)


@route("POST", "/penalties/*/approve", OFFICERS)
def pen_ok(c): return enforce.approve_penalty(c.user, c.args[0])


@route("POST", "/licence-actions/*/approve", ["mining_officer"])
def lic_ok(c): return enforce.approve_licence_action(c.user, c.args[0])


@route("POST", "/referrals/*/send", ["investigator", "mining_officer"])
def ref_send(c): return enforce.send_referral(c.user, c.args[0])


@route("GET", "/enforcement/repeat-offenders", INVR)
def enf_rep(c): return enforce.repeat_offenders()


@route("GET", "/enforcement/dashboard", INVR + ["executive"])
def enf_dash(c): return enforce.dashboard()


@route("GET", "/whistleblower", ["investigator"])
def wb_list(c): return D("SELECT id, category, county, body, status, assigned_to, notes, created_at FROM whistleblower_reports ORDER BY created_at DESC LIMIT 200")


@route("POST", "/whistleblower/*/update", ["investigator"])
def wb_upd(c): return enforce.whistle_update(c.user, c.args[0], c.body)


@route("POST", "/public/whistleblower", public=True)
def wb_pub(c): return enforce.whistle_submit(c.body, c.ip)


@route("GET", "/public/whistleblower/*", public=True)
def wb_status(c): return _rl_public(c, lambda: enforce.whistle_status(c.args[0]))


@route("POST", "/public/complaints", public=True)
def cmp_pub(c): return enforce.complaint_submit(c.body, c.ip)


# ---- field operations (mobile)
@route("POST", "/field/sync", FIELD)
def f_sync(c): return integrations.sync_inspections(c.user, c.body, c.ip)


@route("POST", "/devices/register", FIELD)
def f_reg(c): return integrations.register_device(c.user)


@route("GET", "/devices", ["platform_admin", "security_officer", "mining_officer"])
def f_devs(c): return D("SELECT id, username, created_at, revoked FROM devices ORDER BY created_at DESC")


@route("POST", "/devices/*/revoke", ["platform_admin", "security_officer", "mining_officer"])
def f_rev(c):
    if not D("SELECT 1 FROM devices WHERE id = ?", (c.args[0],)): raise ApiError(404, "device not found")
    D("UPDATE devices SET revoked = 1 WHERE id = ?", (c.args[0],))
    state.audit(c.user["u"], "DEVICE_REVOKED", "devices", c.args[0])
    return {"id": c.args[0], "revoked": True}


@route("GET", "/field/assignments", ["inspector", "mining_officer"])
def f_assign(c):
    rows = D("SELECT s.*, st.ref AS site_ref, st.name AS site_name, st.lat, st.lon FROM inspection_schedule s LEFT JOIN sites st ON st.id = s.site_id WHERE s.inspector = ? AND s.sched_state = 'scheduled' ORDER BY s.scheduled_for", (c.user["u"],))
    return [{k: r[k] for k in ("ref", "site_ref", "site_name", "lat", "lon", "scheduled_for", "purpose")} for r in rows]


@route("GET", "/field/checklists", ["inspector", "mining_officer"])
def f_chk(c): return D("SELECT ref, name, items, version FROM checklist_templates ORDER BY created_at DESC")


@route("GET", "/field/licence/*", ["inspector", "mining_officer"])
def f_lic(c):
    l = resources.find("licences", c.args[0])
    if not l: raise ApiError(404, "licence not found")
    op = D("SELECT ref, name FROM operators WHERE id = ?", (l["operator_id"],))[0]
    return {"licence": l["ref"], "status": l["status"], "mineral": l["mineral"], "valid_to": l["valid_to"], "operator": op["name"], "valid_today": bool(l["valid_to"]) and l["valid_to"] >= state.now()[:10] and l["status"] == "ACTIVE",
            "has_boundary": bool(D("SELECT 1 FROM licence_boundaries WHERE licence_id = ?", (l["id"],))), "open_violations": D("SELECT COUNT(*) AS c FROM violations WHERE operator_id = ?", (l["operator_id"],))[0]["c"]}


@route("GET", "/field/batch/*", ["inspector", "mining_officer"])
def f_batch(c):
    ref = trace.ref_from_code(c.args[0]) or c.args[0]
    b = D("SELECT * FROM extraction_batches WHERE ref = ?", (ref,))
    if not b: raise ApiError(404, "batch not found")
    return {**trace.public_verify(trace.batch_code(ref)), "batch": ref, "quantity": b[0]["quantity"], "unit": b[0]["unit"], "status": b[0]["status"]}


@route("POST", "/import/*")
def bulk(c): return analytics2.bulk_import(c.user, c.args[0], c.body.get("csv", ""))


@route("GET", "/inspections/*/photo", INVR + ["inspector"])
def insp_photo(c):
    r = D("SELECT p.* FROM inspection_photos p WHERE p.ref = ?", (c.args[0],))
    if not r: raise ApiError(404, "no photo for this inspection")
    return Raw(base64.b64decode(r[0]["content_b64"]), "image/jpeg", {"X-Content-SHA256": r[0]["sha256"]})
