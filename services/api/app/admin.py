"""Identity administration, API keys, secrets health and audit checkpoints."""
import hashlib, hmac, json, re, secrets
from . import auth, resources, security, state
from .state import ApiError, now, uid, audit, insert

D = lambda sql, p=(): state.DB.run(sql, p)
VALID_ROLES = {"platform_admin", "mining_officer", "revenue_officer", "auditor", "security_officer", "inspector", "laboratory_officer", "county_officer", "company_admin", "exporter",
               "geologist", "environment_officer", "investigator", "executive", "asm_officer", "transport_officer", "legal_officer"}


def list_users():
    return D("SELECT id, username, role, operator_id, county, mfa_enabled, disabled, created_at FROM users ORDER BY created_at")


def create_user(admin, b):
    name, role = str(b.get("username", "")).strip().lower(), b.get("role")
    if not re.fullmatch(r"[a-z0-9_.\-]{3,40}", name):
        raise ApiError(400, "username must be 3-40 characters: letters, digits, . _ -")
    if role not in VALID_ROLES:
        raise ApiError(400, f"role must be one of {sorted(VALID_ROLES)}")
    if D("SELECT 1 FROM users WHERE username = ?", (name,)):
        raise ApiError(409, "username already exists")
    op = None
    if b.get("operator_ref"):
        o = resources.find("operators", str(b["operator_ref"]))
        if not o:
            raise ApiError(400, "operator_ref not found")
        op = o["id"]
    if role in auth.OPERATOR_BOUND and not op:
        raise ApiError(400, "company users must be bound to an operator (operator_ref)")
    pw = secrets.token_urlsafe(12)
    D("INSERT INTO users (id, username, pw_hash, role, created_at, operator_id, county, mfa_enabled) VALUES (?,?,?,?,?,?,?,0)", (uid(), name, auth.hash_pw(pw), role, now(), op, b.get("county")))
    audit(admin["u"], "USER_CREATED", "users", name, {"role": role})
    return {"username": name, "role": role, "temporary_password": pw, "note": "shown once; the user should change it at first sign-in"}


def update_user(admin, name, b):
    u = D("SELECT * FROM users WHERE username = ?", (name,))
    if not u:
        raise ApiError(404, "user not found")
    if name == admin["u"]:
        raise ApiError(403, "you cannot change your own role or status")
    sets, vals = [], []
    if "role" in b:
        if b["role"] not in VALID_ROLES:
            raise ApiError(400, "invalid role")
        sets.append("role = ?"); vals.append(b["role"])
    if "disabled" in b:
        sets.append("disabled = ?"); vals.append(1 if b["disabled"] else 0)
    if not sets:
        raise ApiError(400, "nothing to update (role, disabled)")
    sets.append("token_epoch = COALESCE(token_epoch, 0) + 1")  # any change ends existing sessions
    D(f"UPDATE users SET {', '.join(sets)} WHERE username = ?", tuple(vals) + (name,))
    audit(admin["u"], "USER_UPDATED", "users", name, {k: b[k] for k in ("role", "disabled") if k in b})
    return {"username": name, "updated": True}


def reset_mfa(admin, name):
    if not D("SELECT 1 FROM users WHERE username = ?", (name,)):
        raise ApiError(404, "user not found")
    D("UPDATE users SET mfa_enabled = 0, mfa_secret = NULL, token_epoch = COALESCE(token_epoch, 0) + 1 WHERE username = ?", (name,))
    audit(admin["u"], "MFA_RESET", "users", name)
    return {"username": name, "mfa_reset": True}


def revoke_sessions(admin, name):
    if not D("SELECT 1 FROM users WHERE username = ?", (name,)):
        raise ApiError(404, "user not found")
    D("UPDATE users SET token_epoch = COALESCE(token_epoch, 0) + 1 WHERE username = ?", (name,))
    audit(admin["u"], "SESSIONS_REVOKED", "users", name)
    return {"username": name, "sessions_revoked": True}


def change_password(user, b):
    u = D("SELECT * FROM users WHERE username = ?", (user["u"],))[0]
    new = str(b.get("new", ""))
    if not auth.check_pw(str(b.get("old", "")), u["pw_hash"]):
        security.log_event("LOGIN_FAILED", user["u"], "", "medium", {"via": "change-password"})
        raise ApiError(401, "current password is wrong")
    if len(new) < 10 or new.lower() == str(b.get("old", "")).lower():
        raise ApiError(400, "new password must be at least 10 characters and different from the old one")
    D("UPDATE users SET pw_hash = ?, token_epoch = COALESCE(token_epoch, 0) + 1 WHERE username = ?", (auth.hash_pw(new), user["u"]))
    audit(user["u"], "PASSWORD_CHANGED", "users", user["u"])
    u = D("SELECT * FROM users WHERE username = ?", (user["u"],))[0]
    return {"token": auth.make_token(u, bool(user.get("m"))), "changed": True}


# ---- API keys (for external consumers of open data)
def create_key(user, b):
    name = str(b.get("name", "")).strip()
    if not name:
        raise ApiError(400, "name is required")
    scopes = [s for s in str(b.get("scopes", "production,licences,prices,exports,projects,community")).split(",") if s]
    key = "knk_" + secrets.token_urlsafe(24)
    D("INSERT INTO api_keys (id, name, key_hash, scopes, quota_per_min, owner, created_at, revoked, uses) VALUES (?,?,?,?,?,?,?,0,0)",
      (uid(), name[:80], hashlib.sha256(key.encode()).hexdigest(), ",".join(scopes), int(b.get("quota_per_min", 60)), user["u"], now()))
    audit(user["u"], "API_KEY_CREATED", "api-keys", name, {"scopes": scopes})
    return {"name": name, "api_key": key, "scopes": scopes, "quota_per_min": int(b.get("quota_per_min", 60)), "note": "shown once; only a hash is stored"}


def list_keys():
    return D("SELECT id, name, scopes, quota_per_min, owner, created_at, revoked, last_used, uses FROM api_keys ORDER BY created_at DESC")


def revoke_key(user, kid):
    if not D("SELECT 1 FROM api_keys WHERE id = ?", (kid,)):
        raise ApiError(404, "key not found")
    D("UPDATE api_keys SET revoked = 1 WHERE id = ?", (kid,))
    audit(user["u"], "API_KEY_REVOKED", "api-keys", kid)
    return {"id": kid, "revoked": True}


def check_key(key, scope, ip):
    row = D("SELECT * FROM api_keys WHERE key_hash = ?", (hashlib.sha256(str(key or "").encode()).hexdigest(),))
    if not row or row[0]["revoked"]:
        security.log_event("API_KEY_INVALID", ip=ip, severity="medium")
        raise ApiError(401, "valid X-API-Key required")
    k = row[0]
    if scope not in (k["scopes"] or "").split(","):
        raise ApiError(403, f"this key is not authorised for '{scope}'")
    if security.rate_limited("key:" + k["id"], k["quota_per_min"]):
        raise ApiError(429, "API quota exceeded")
    D("UPDATE api_keys SET uses = COALESCE(uses, 0) + 1, last_used = ? WHERE id = ?", (now(), k["id"]))
    return k


# ---- secrets health (never reveals values)
def secrets_health():
    c = state.cfg
    chk = lambda name, ok, why: {"check": name, "status": "OK" if ok else "ATTENTION", "detail": why}
    sk = c("SECRET_KEY")
    rows = [chk("SECRET_KEY set and strong", len(sk) >= 32, "set via environment; 32+ characters" if len(sk) >= 32 else "missing or short - tokens are signed with a random per-process key that changes on restart"),
            chk("GATEWAY_KEY set (backend refuses direct traffic)", bool(c("GATEWAY_KEY")), "gateway enforcement active" if c("GATEWAY_KEY") else "backend reachable without the gateway"),
            chk("MFA required for privileged roles", c("REQUIRE_MFA", "1") == "1", "REQUIRE_MFA=1"),
            chk("Production database (not SQLite)", state.DB.pg, "PostgreSQL" if state.DB.pg else "SQLite file - fine for demos only"),
            chk("Demo seed disabled", c("SEED_DEMO", "1") != "1", "SEED_DEMO=0 in production"),
            chk("Integration mode", c("INTEGRATION_MODE", "sandbox") == "live", c("INTEGRATION_MODE", "sandbox") + " (sandbox = simulated partners)")]
    for s in ("COLLECTION", "CUSTOMS", "LABORATORY", "CADASTRE"):
        v = c(s + "_WEBHOOK_SECRET")
        rows.append(chk(f"{s}_WEBHOOK_SECRET", len(v) >= 24, "configured" if len(v) >= 24 else "not configured: the webhook is refused"))
    rows.append(chk("Local LLM", True, "enabled (aggregated data only, human review)" if c("LLM_BASE_URL") else "disabled"))
    return {"checks": rows, "attention": sum(r["status"] != "OK" for r in rows), "note": "Values are never shown. Store secrets in the host's secret manager; rotate on staff change."}


# ---- audit checkpoints: signed anchors you can store outside the database (WORM storage, a second system, paper)
def _cp_key():
    return hmac.new(state.secret().encode(), b"audit-checkpoint", hashlib.sha256).digest()


def checkpoint(user):
    last = D("SELECT seq, hash FROM audit_events ORDER BY seq DESC LIMIT 1")
    if not last:
        raise ApiError(409, "audit log is empty")
    if not state.verify_chain()["ok"]:
        raise ApiError(409, "audit chain is already broken; investigate before anchoring")
    sig = hmac.new(_cp_key(), f"{last[0]['seq']}|{last[0]['hash']}".encode(), hashlib.sha256).hexdigest()
    row = dict(id=uid(), seq=last[0]["seq"], head_hash=last[0]["hash"], created_at=now(), signature=sig)
    insert("audit_checkpoints", row)
    audit(user["u"], "AUDIT_CHECKPOINT", "audit-checkpoints", str(row["seq"]), {"head": row["head_hash"][:16]})
    return {**row, "export": "store this JSON outside the system; verification detects any later rewrite of history up to this sequence number"}


def verify_checkpoint(cid):
    c = D("SELECT * FROM audit_checkpoints WHERE id = ?", (cid,))
    if not c:
        raise ApiError(404, "checkpoint not found")
    c = c[0]
    sig_ok = hmac.compare_digest(c["signature"], hmac.new(_cp_key(), f"{c['seq']}|{c['head_hash']}".encode(), hashlib.sha256).hexdigest())
    cur = D("SELECT hash FROM audit_events WHERE seq = ?", (c["seq"],))
    return {"checkpoint": cid, "seq": c["seq"], "signature_valid": sig_ok, "history_matches_checkpoint": bool(cur) and cur[0]["hash"] == c["head_hash"], "chain_ok": state.verify_chain()["ok"]}
