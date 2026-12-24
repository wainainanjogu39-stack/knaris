"""Routes: identity administration, API keys, checkpoints, public portals, open data, verification services, capabilities catalogue."""
import json
from . import admin, analytics, analytics2, integrations, publicapi, security, state
from .roles import ALL
from .routes import route
from .state import ApiError

ADM = ["platform_admin"]
SEC = ["platform_admin", "security_officer"]
SECOPS = ["security_officer", "platform_admin", "auditor"]


def _pub(c, fn, *a):
    if security.rate_limited("pub:" + c.ip, int(state.cfg("PUBLIC_RATE", "120"))):
        raise ApiError(429, "rate limit exceeded")
    return fn(*a)


@route("GET", "/admin/users", ADM)
def u_list(c): return admin.list_users()


@route("POST", "/admin/users", ADM)
def u_new(c): return admin.create_user(c.user, c.body)


@route("POST", "/admin/users/*/update", ADM)
def u_upd(c): return admin.update_user(c.user, c.args[0], c.body)


@route("POST", "/admin/users/*/reset-mfa", ADM)
def u_mfa(c): return admin.reset_mfa(c.user, c.args[0])


@route("POST", "/admin/users/*/revoke-sessions", ADM + ["security_officer"])
def u_rev(c): return admin.revoke_sessions(c.user, c.args[0])


@route("POST", "/auth/change-password")
def pw(c): return admin.change_password(c.user, c.body)


@route("GET", "/admin/api-keys", SEC)
def k_list(c): return admin.list_keys()


@route("POST", "/admin/api-keys", SEC)
def k_new(c): return admin.create_key(c.user, c.body)


@route("POST", "/admin/api-keys/*/revoke", SEC)
def k_rev(c): return admin.revoke_key(c.user, c.args[0])


@route("GET", "/admin/secrets-health", SEC)
def sh(c): return admin.secrets_health()


@route("POST", "/admin/audit-checkpoint", ["security_officer", "auditor"])
def cp_new(c): return admin.checkpoint(c.user)


@route("GET", "/admin/audit-checkpoints", SECOPS)
def cp_list(c): return state.DB.run("SELECT * FROM audit_checkpoints ORDER BY created_at DESC LIMIT 50")


@route("GET", "/admin/audit-checkpoint/*/verify", SECOPS)
def cp_ver(c): return admin.verify_checkpoint(c.args[0])


@route("POST", "/identity/verify", ["asm_officer", "mining_officer", "platform_admin"])
def idv(c): return integrations.identity_verify(c.user, c.body)


@route("POST", "/documents/verify", ["mining_officer", "investigator", "auditor", "transport_officer", "inspector", "executive"])
def dv(c): return integrations.doc_verify(c.user, c.body)


# ---- public transparency (no login) and open data (API key)
@route("GET", "/public/licences", public=True)
def p1(c): return _pub(c, publicapi.licences, c.arg("county"), c.arg("mineral"))


@route("GET", "/public/companies", public=True)
def p2(c): return _pub(c, publicapi.companies)


@route("GET", "/public/map", public=True)
def p3(c): return _pub(c, publicapi.public_map)


@route("GET", "/public/projects", public=True)
def p4(c): return _pub(c, publicapi.projects)


@route("GET", "/public/investment", public=True)
def p5(c): return _pub(c, publicapi.investment)


@route("GET", "/public/disclosures", public=True)
def p6(c): return _pub(c, publicapi.disclosures)


@route("GET", "/public/community", public=True)
def p7(c): return _pub(c, publicapi.community)


@route("GET", "/public/exports", public=True)
def p8(c): return _pub(c, publicapi.exports)


@route("GET", "/public/royalty", public=True)
def p9(c): return _pub(c, publicapi.royalty)


@route("GET", "/open/*", public=True)
def open_ds(c): return publicapi.open_data(c.header("X-API-Key"), c.args[0], c.ip)


# ---- capability catalogue
@route("GET", "/capabilities")
def caps(c):
    from . import capmap
    return capmap.catalogue()


@route("GET", "/public/compliance", public=True)
def p10(c): return _pub(c, analytics2.public_compliance)


@route("GET", "/security/export", SECOPS)
def sec_export(c):
    """NDJSON for ingestion by an external SIEM: security events, alerts and the audit trail since a timestamp."""
    import json as _j
    from .routes import Raw
    since = c.arg("since", "")
    lines = [_j.dumps({"type": "security_event", **r}) for r in state.DB.run("SELECT * FROM security_events WHERE ts > ? ORDER BY ts", (since,))]
    lines += [_j.dumps({"type": "security_alert", **r}) for r in state.DB.run("SELECT * FROM security_alerts WHERE ts > ? ORDER BY ts", (since,))]
    lines += [_j.dumps({"type": "audit", **r}) for r in state.DB.run("SELECT * FROM audit_events WHERE ts > ? ORDER BY seq", (since,))]
    return Raw("\n".join(lines) + ("\n" if lines else ""), "application/x-ndjson")
