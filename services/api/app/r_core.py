"""Core endpoints: health, auth + MFA, registers, summary, audit, royalties, payments, integrations, intelligence, cases, corrections, geo, field sync, security."""
import hmac
from . import auth, integrations, intel, resources, security, state
from .roles import ALL, ANALYST, OFFICERS
from .routes import route, Raw
from .state import ApiError, now, audit, cfg

CORE = ["platform_admin", "mining_officer", "revenue_officer", "auditor"]
OVERSIGHT = CORE + ["security_officer"]
SECOPS = ["security_officer", "platform_admin", "auditor"]
CO = ["company_admin", "exporter"]


def count(table, user, extra="", params=()):
    frag, p = resources.scope(table, user)
    where = " AND".join(x for x in [frag, extra] if x)
    return state.DB.run(f"SELECT COUNT(*) AS c FROM {table}" + (f" WHERE{where}" if where else ""), tuple(p) + tuple(params))[0]["c"]


def summary(user):
    staff = user["r"] not in ("company_admin", "exporter", "county_officer", "inspector", "laboratory_officer")
    out = {"registry": {t: count(t, user) for t in ("operators", "licences", "sites")}}
    if user["r"] == "county_officer":
        out["registry"]["batches"] = count("extraction_batches", user)
        return out
    out["production"] = {"batches": count("extraction_batches", user), "exceptions": count("extraction_batches", user, " status = 'EXCEPTION'"),
                         "by_mineral": [{"mineral": r["mineral"], "qty": r["qty"], "unit": r["unit"]} for r in
                                        (state.DB.run("SELECT mineral, SUM(quantity) AS qty, unit FROM extraction_batches" + (" WHERE operator_id = ?" if user.get("o") else "") + " GROUP BY mineral, unit", (user["o"],) if user.get("o") else ()))]}
    out["processing"] = {"batches": count("processing_batches", user), "balance_exceptions": count("processing_batches", user, " status = 'EXCEPTION'")}
    out["logistics"] = {"consignments": count("consignments", user), "exports": count("export_declarations", user),
                        "exports_pending_clearance": count("export_declarations", user, " clearance_status = 'PENDING'"), "export_exceptions": count("export_declarations", user, " status = 'EXCEPTION'")}
    if user["r"] in ("inspector", "laboratory_officer"):
        return out
    a = resources.list_rows("royalty_assessments", user)
    paid = sum(p["amount"] for p in resources.list_rows("payments", user) if p["status"] == "CONFIRMED")
    out["revenue"] = {"assessed": round(sum(x["gross"] for x in a), 2), "confirmed_payments": round(paid, 2), "assessments": len(a),
                      "arrears": round(sum(x["gross"] for x in a) - paid, 2), "legal_status": "ILLUSTRATIVE rates - not legally approved"}
    if staff:
        out["compliance"] = {"open_signals": state.DB.run("SELECT COUNT(*) AS c FROM risk_signals WHERE status = 'OPEN'")[0]["c"],
                             "open_cases": state.DB.run("SELECT COUNT(*) AS c FROM audit_cases WHERE status <> 'CLOSED'")[0]["c"],
                             "pending_corrections": state.DB.run("SELECT COUNT(*) AS c FROM corrections WHERE status = 'PENDING'")[0]["c"]}
    if user["r"] in ("security_officer", "platform_admin", "auditor"):
        out["security"] = {"open_alerts": state.DB.run("SELECT COUNT(*) AS c FROM security_alerts WHERE status = 'OPEN'")[0]["c"]}
    return out


def public_stats():
    """Aggregated, non-sensitive publication with small-group suppression (no single operator can be inferred)."""
    k = int(cfg("PUBLIC_MIN_OPERATORS", "3"))
    c = lambda t: state.DB.run(f"SELECT COUNT(*) AS c FROM {t}")[0]["c"]
    prod = []
    for r in state.DB.run("SELECT mineral, COUNT(DISTINCT operator_id) AS ops, SUM(quantity) AS qty FROM extraction_batches GROUP BY mineral"):
        prod.append({"mineral": r["mineral"], "declared_production_kg_approx": round(r["qty"]) if r["ops"] >= k else None,
                     "note": None if r["ops"] >= k else f"suppressed: fewer than {k} operators"})
    return {"licensed_operators": c("operators"), "active_licences": c("licences"), "sites": c("sites"), "production": prod, "note": "synthetic demo data; aggregated publication policy applied"}


@route("GET", "/health", public=True)
def health(c):
    return {"status": "ok", "time": now(), "db": "postgres" if state.DB.pg else "sqlite", "gateway_enforced": bool(cfg("GATEWAY_KEY"))}


@route("GET", "/public/stats", public=True)
def pstats(c):
    return public_stats()


@route("POST", "/auth/login", public=True)
def login(c):
    ip = c.ip
    if security.rate_limited("login:" + ip, int(cfg("LOGIN_RATE", "10"))):
        security.log_event("RATE_LIMITED", ip=ip, severity="medium", detail={"path": "login"})
        raise ApiError(429, "too many login attempts; wait a minute")
    b = c.body
    rows = state.DB.run("SELECT * FROM users WHERE username = ?", (str(b.get("username", "")),))
    if not rows or rows[0].get("disabled") or not auth.check_pw(str(b.get("password", "")), rows[0]["pw_hash"]):
        security.log_event("LOGIN_FAILED", str(b.get("username", ""))[:60], ip, "medium")
        raise ApiError(401, "wrong username or password")
    u = rows[0]
    if u["mfa_enabled"]:
        if not b.get("code"):
            raise ApiError(401, "authenticator code required", {"mfa_required": True})
        if not auth.verify_totp(u["mfa_secret"], b["code"]):
            security.log_event("MFA_FAILED", u["username"], ip, "high")
            raise ApiError(401, "invalid authenticator code", {"mfa_required": True})
    audit(u["username"], "LOGIN", "users", u["username"], {"mfa": bool(u["mfa_enabled"])})
    return {"token": auth.make_token(u, bool(u["mfa_enabled"])), "username": u["username"], "role": u["role"], "mfa_enabled": bool(u["mfa_enabled"]),
            "mfa_setup_required": auth.mfa_required(u["role"]) and not u["mfa_enabled"], "operator_id": u["operator_id"]}


@route("POST", "/integrations/*/webhook", public=True)
def webhook(c):
    return integrations.webhook(c.args[0], c.raw, c.header("X-Signature"), c.ip)


@route("GET", "/me")
def me(c):
    u = c.user
    return {"username": u["u"], "role": u["r"], "mfa": bool(u.get("m")), "mfa_required": auth.mfa_required(u["r"]), "operator_id": u.get("o"), "county": u.get("c")}


@route("GET", "/summary")
def summ(c):
    return summary(c.user)


@route("GET", "/schema")
def schema(c):
    return {k: {"fields": v["f"], "write": sorted(v["w"]), "read": v["r"], "units": state.UNITS, "title": v["title"], "group": v["group"], "note": v.get("note", "")} for k, v in resources.RES.items()}


@route("POST", "/auth/mfa/setup")
def mfa_setup(c):
    u = state.DB.run("SELECT * FROM users WHERE username = ?", (c.user["u"],))[0]
    if u["mfa_enabled"]:
        raise ApiError(409, "MFA is already enabled")
    s = auth.new_secret()
    state.DB.run("UPDATE users SET mfa_secret = ? WHERE username = ?", (s, c.user["u"]))
    return {"secret": s, "otpauth_uri": f"otpauth://totp/KNARIS:{c.user['u']}?secret={s}&issuer=KNARIS"}


@route("POST", "/auth/mfa/enable")
def mfa_enable(c):
    u = state.DB.run("SELECT * FROM users WHERE username = ?", (c.user["u"],))[0]
    if not u["mfa_secret"] or not auth.verify_totp(u["mfa_secret"], c.body.get("code", "")):
        security.log_event("MFA_FAILED", c.user["u"], c.ip, "high")
        raise ApiError(400, "invalid authenticator code")
    state.DB.run("UPDATE users SET mfa_enabled = 1 WHERE username = ?", (c.user["u"],))
    audit(c.user["u"], "MFA_ENABLED", "users", c.user["u"])
    return {"token": auth.make_token(u, True), "mfa_enabled": True}


@route("GET", "/audit", OVERSIGHT)
def audit_list(c):
    return state.DB.run("SELECT * FROM audit_events ORDER BY seq DESC LIMIT 100")


@route("GET", "/audit/verify", SECOPS)
def audit_verify(c):
    r = state.verify_chain()
    if not r["ok"]:
        security.log_event("AUDIT_TAMPER", c.user["u"], c.ip, "critical", r)
    return r


@route("GET", "/royalty-rules", CORE)
def rules_list(c):
    return state.DB.run("SELECT * FROM royalty_rules ORDER BY mineral, effective_from DESC")


@route("GET", "/royalty-assessments", CORE + CO)
def assess_list(c):
    return resources.list_rows("royalty_assessments", c.user)


@route("POST", "/royalty-assessments", ["revenue_officer"])
def assess_new(c):
    return resources.assess_royalty(c.user, c.body)


@route("GET", "/royalty-assessments/*/payments", CORE + CO)
def assess_payments(c):
    u = c.user
    a = state.DB.run("SELECT * FROM royalty_assessments WHERE ref = ?" + (" AND operator_id = ?" if u.get("o") else ""), (c.args[0],) + ((u["o"],) if u.get("o") else ()))
    if not a:
        raise ApiError(404, "not found")
    return state.DB.run("SELECT * FROM payments WHERE assessment_id = ? ORDER BY created_at", (a[0]["id"],))


@route("GET", "/payments", CORE + CO)
def payments(c):
    return resources.list_rows("payments", c.user)


@route("POST", "/payment-reconciliation-jobs", ["revenue_officer"])
def recon(c):
    return resources.reconcile(c.user)


@route("GET", "/integrations", OVERSIGHT)
def integ(c):
    return integrations.listing()


@route("POST", "/integrations/collection/simulate-payment", ["revenue_officer"])
def simpay(c):
    return integrations.simulate_payment(c.user, c.body)


@route("POST", "/integrations/*/sync", ["platform_admin", "revenue_officer", "mining_officer"])
def isync(c):
    return integrations.sync(c.user, c.args[0])


@route("POST", "/intelligence/run", CORE)
def irun(c):
    new = intel.run_all()
    audit(c.user["u"], "INTELLIGENCE_RUN", "risk-signals", "run", {"new_signals": len(new)})
    return {"new_signals": len(new), "model": intel.MODEL, "signals": new}


@route("GET", "/intelligence/forecast", ANALYST)
def forecast(c):
    return intel.forecast()


@route("GET", "/risk-signals", ANALYST)
def signals(c):
    return state.DB.run("SELECT * FROM risk_signals ORDER BY created_at DESC LIMIT 300")


@route("POST", "/risk-signals/*/review", OFFICERS)
def sig_review(c):
    return intel.review(c.user, c.args[0], c.body)


@route("GET", "/audit-cases", ANALYST)
def cases(c):
    return state.DB.run("SELECT * FROM audit_cases ORDER BY created_at DESC LIMIT 200")


@route("POST", "/audit-cases", OFFICERS)
def case_new(c):
    return resources.open_case(c.user, c.body)


@route("POST", "/audit-cases/*/advance", OFFICERS)
def case_adv(c):
    return resources.advance_case(c.user, c.args[0], c.body)


@route("GET", "/corrections", ANALYST)
def corr(c):
    return state.DB.run("SELECT * FROM corrections ORDER BY created_at DESC LIMIT 200")


@route("POST", "/corrections", OFFICERS)
def corr_new(c):
    return resources.request_correction(c.user, c.body)


@route("POST", "/corrections/*/approve", OFFICERS)
def corr_ok(c):
    return resources.decide_correction(c.user, c.args[0], True)


@route("POST", "/corrections/*/reject", OFFICERS)
def corr_no(c):
    return resources.decide_correction(c.user, c.args[0], False)


@route("GET", "/geo/layers")
def geo(c):
    return integrations.geo_layers(c.user)


@route("POST", "/licences/*/boundary", ["platform_admin", "mining_officer"])
def boundary(c):
    return integrations.set_boundary(c.user, c.args[0], c.body)


@route("POST", "/inspections/sync", ["inspector", "mining_officer", "company_admin", "asm_officer"])
def insp_sync(c):
    return integrations.sync_inspections(c.user, c.body, c.ip)


@route("GET", "/security/events", SECOPS)
def sec_events(c):
    return state.DB.run("SELECT * FROM security_events ORDER BY ts DESC LIMIT 200")


@route("GET", "/security/alerts", SECOPS)
def sec_alerts(c):
    return state.DB.run("SELECT * FROM security_alerts ORDER BY ts DESC LIMIT 100")


@route("POST", "/security/alerts/*/ack", ["security_officer"])
def sec_ack(c):
    return security.ack(c.user, c.args[0])


@route("GET", "/security/health", SECOPS)
def sec_health(c):
    return security.health()
