"""Security event log + simple SIEM-style alert rules (cybersecurity operations module)."""
import json, time
from datetime import datetime, timezone
from . import state
from .state import now, uid, audit

# rule: (event kind, threshold, window seconds, group-by field, alert severity)
RULES = [("LOGIN_FAILED", 5, 600, "ip", "high"), ("LOGIN_FAILED", 5, 600, "actor", "high"), ("MFA_FAILED", 3, 600, "actor", "high"),
         ("AUTHZ_DENIED", 3, 300, "actor", "medium"), ("WEBHOOK_BAD_SIGNATURE", 1, 3600, "ip", "high"), ("GATEWAY_BYPASS", 1, 3600, "ip", "critical"),
         ("RATE_LIMITED", 5, 300, "ip", "medium"), ("AUDIT_TAMPER", 1, 86400, "ip", "critical"), ("IDS_BLOCKED", 3, 300, "ip", "high"), ("SIGNATURE_INVALID", 3, 600, "actor", "high"), ("API_KEY_INVALID", 5, 300, "ip", "medium"), ("REVOKED_DEVICE", 1, 3600, "actor", "high")]


def log_event(kind, actor="", ip="", severity="info", detail=None):
    state.DB.run("INSERT INTO security_events VALUES (?,?,?,?,?,?,?)", (uid(), now(), kind, actor or "", ip or "", severity, json.dumps(detail or {}, default=str)[:1000]))
    for k, n, win, field, sev in RULES:
        if k != kind:
            continue
        val = {"ip": ip, "actor": actor}[field] or ""
        since = datetime.fromtimestamp(time.time() - win, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        cnt = state.DB.run(f"SELECT COUNT(*) AS c FROM security_events WHERE kind = ? AND {field} = ? AND ts >= ?", (kind, val, since))[0]["c"]
        if cnt >= n:
            rule = f"{kind}>={n}/{win}s by {field}"
            open_ = state.DB.run("SELECT 1 FROM security_alerts WHERE rule = ? AND detail = ? AND status = 'OPEN'", (rule, val))
            if not open_:
                state.DB.run("INSERT INTO security_alerts VALUES (?,?,?,?,?,?)", (uid(), now(), rule, sev, val, "OPEN"))


def health():
    chain = state.verify_chain()
    if not chain["ok"]:
        log_event("AUDIT_TAMPER", severity="critical", detail=chain)
    c = lambda q: state.DB.run(q)[0]["c"]
    return {"audit_chain": chain, "open_alerts": c("SELECT COUNT(*) AS c FROM security_alerts WHERE status = 'OPEN'"),
            "failed_logins_24h": c("SELECT COUNT(*) AS c FROM security_events WHERE kind = 'LOGIN_FAILED'"),
            "authz_denials": c("SELECT COUNT(*) AS c FROM security_events WHERE kind = 'AUTHZ_DENIED'"),
            "gateway_enforced": bool(state.cfg("GATEWAY_KEY")), "mfa_required": state.cfg("REQUIRE_MFA", "1") == "1",
            "db": "postgres" if state.DB.pg else "sqlite", "time": now()}


def ack(user, alert_id):
    r = state.DB.run("SELECT * FROM security_alerts WHERE id = ?", (alert_id,))
    if not r:
        from .state import ApiError
        raise ApiError(404, "alert not found")
    state.DB.run("UPDATE security_alerts SET status = 'ACKNOWLEDGED' WHERE id = ?", (alert_id,))
    audit(user["u"], "ALERT_ACK", "security_alerts", alert_id, {"rule": r[0]["rule"]})
    return {"id": alert_id, "status": "ACKNOWLEDGED"}


def rate_limited(key, max_hits, window=60):
    """Distributed rate limit: counters live in the shared database, so every API instance sees the same totals."""
    t = int(time.time())
    if t % 7 == 0:
        state.DB.run("DELETE FROM rate_hits WHERE t < ?", (t - 3600,))
    state.DB.run("INSERT INTO rate_hits (k, t) VALUES (?, ?)", (key, t))
    return state.DB.run("SELECT COUNT(*) AS c FROM rate_hits WHERE k = ? AND t >= ?", (key, t - window))[0]["c"] > max_hits
