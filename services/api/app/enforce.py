"""Enforcement support: tamper-evident evidence, two-person approvals, anonymous whistleblowing, referrals, dashboards."""
import base64, hashlib, hmac, json, secrets
from . import resources, security, state
from .state import ApiError, now, uid, audit, insert, next_ref

D = lambda sql, p=(): state.DB.run(sql, p)
MAX_EVIDENCE = 700_000


def add_evidence(user, b):
    case = str(b.get("case_ref", "")).strip()
    if not case:
        raise ApiError(400, "case_ref (audit case or violation reference) is required")
    if not (D("SELECT 1 FROM audit_cases WHERE ref = ?", (case,)) or D("SELECT 1 FROM violations WHERE ref = ?", (case,))):
        raise ApiError(400, "case_ref does not match an audit case or violation")
    content, sha, size, claimed = None, None, 0, 0
    if b.get("content_b64"):
        try:
            raw = base64.b64decode(b["content_b64"], validate=True)
        except Exception:
            raise ApiError(400, "content_b64 is not valid base64")
        if len(raw) > MAX_EVIDENCE:
            raise ApiError(413, f"evidence file too large for in-system storage (max {MAX_EVIDENCE} bytes); store externally and register uri + sha256")
        content, sha, size = b["content_b64"], hashlib.sha256(raw).hexdigest(), len(raw)
    elif b.get("uri") and b.get("sha256"):
        sha, claimed = str(b["sha256"]).lower(), 1
    else:
        raise ApiError(400, "provide content_b64, or uri together with its sha256")
    row = dict(id=uid(), ref=next_ref("evidence", "KN-EVD"), case_ref=case, kind=str(b.get("kind", "document"))[:40], description=str(b.get("description", ""))[:500], content_b64=content,
               uri=str(b.get("uri", ""))[:300], sha256=sha, size=size, captured_at=str(b.get("captured_at", now())), captured_by=user["u"], created_at=now(),
               custody=json.dumps([{"ts": now(), "by": user["u"], "action": "COLLECTED", "note": "hash claimed by uploader" if claimed else "hash computed by server"}]))
    insert("evidence", row)
    audit(user["u"], "EVIDENCE_REGISTERED", "evidence", row["ref"], {"case": case, "sha256": sha, "size": size})  # hash is anchored in the audit chain = trusted timestamp
    return {k: v for k, v in row.items() if k != "content_b64"}


def verify_evidence(ref):
    e = D("SELECT * FROM evidence WHERE ref = ?", (ref,))
    if not e:
        raise ApiError(404, "evidence not found")
    e = e[0]
    anchored = any(json.loads(a["detail"]).get("sha256") == e["sha256"] for a in D("SELECT detail FROM audit_events WHERE entity = 'evidence' AND entity_id = ? AND action = 'EVIDENCE_REGISTERED'", (ref,)))
    if e["content_b64"]:
        now_hash = hashlib.sha256(base64.b64decode(e["content_b64"])).hexdigest()
        intact = now_hash == e["sha256"]
    else:
        now_hash, intact = None, None
    chain = state.verify_chain()
    return {"ref": ref, "stored_sha256": e["sha256"], "recomputed_sha256": now_hash, "content_intact": intact, "hash_anchored_in_audit_chain": anchored, "audit_chain_ok": chain["ok"],
            "registered_at": e["created_at"], "verdict": "INTACT" if (intact in (True, None) and anchored and chain["ok"]) else "COMPROMISED"}


def custody(user, ref, b):
    e = D("SELECT * FROM evidence WHERE ref = ?", (ref,))
    if not e:
        raise ApiError(404, "evidence not found")
    action = str(b.get("action", "")).upper()
    if action not in ("TRANSFERRED", "ACCESSED", "SEALED", "RETURNED", "DISPOSED"):
        raise ApiError(400, "action must be TRANSFERRED, ACCESSED, SEALED, RETURNED or DISPOSED")
    log = json.loads(e[0]["custody"]) + [{"ts": now(), "by": user["u"], "action": action, "note": str(b.get("note", ""))[:200], "to": str(b.get("to", ""))[:60]}]
    D("UPDATE evidence SET custody = ? WHERE ref = ?", (json.dumps(log), ref))
    audit(user["u"], "EVIDENCE_" + action, "evidence", ref, {"to": b.get("to")})
    return {"ref": ref, "custody": log}


def approve_penalty(user, ref):
    p = D("SELECT * FROM penalties WHERE ref = ?", (ref,))
    if not p or p[0]["status"] != "PROPOSED":
        raise ApiError(404, "no proposed penalty with that reference")
    if p[0]["created_by"] == user["u"]:
        raise ApiError(403, "two-person rule: a different officer must approve a penalty")
    D("UPDATE penalties SET status = 'APPROVED', approved_by = ?, approved_at = ? WHERE ref = ?", (user["u"], now(), ref))
    audit(user["u"], "PENALTY_APPROVED", "penalties", ref, {"amount_kes": p[0]["amount_kes"], "legal_basis": p[0]["legal_basis"]})
    return D("SELECT * FROM penalties WHERE ref = ?", (ref,))[0]


def approve_licence_action(user, ref):
    a = D("SELECT * FROM licence_actions WHERE ref = ?", (ref,))
    if not a or a[0]["status"] != "REQUESTED":
        raise ApiError(404, "no pending licence action with that reference")
    if a[0]["created_by"] == user["u"]:
        raise ApiError(403, "two-person rule: a different officer must approve a licence action")
    new = {"suspend": "SUSPENDED", "cancel": "CANCELLED", "reinstate": "ACTIVE"}[a[0]["action"]]
    D("UPDATE licences SET status = ? WHERE id = ?", (new, a[0]["licence_id"]))
    D("UPDATE licence_actions SET status = 'APPROVED', approved_by = ?, approved_at = ? WHERE ref = ?", (user["u"], now(), ref))
    audit(user["u"], "LICENCE_" + new, "licences", a[0]["licence_id"], {"action_ref": ref, "legal_basis": a[0]["legal_basis"]})
    return D("SELECT * FROM licence_actions WHERE ref = ?", (ref,))[0]


def send_referral(user, ref):
    r = D("SELECT * FROM referrals WHERE ref = ?", (ref,))
    if not r or r[0]["status"] != "DRAFT":
        raise ApiError(404, "no draft referral with that reference")
    env = {"referral": ref, "to_agency": r[0]["agency"], "case_ref": r[0]["case_ref"], "reason": r[0]["reason"], "sent_by": user["u"], "sent_at": now()}
    body = json.dumps(env, sort_keys=True)
    sig = hmac.new(state.secret().encode(), body.encode(), hashlib.sha256).hexdigest()
    D("INSERT INTO message_outbox VALUES (?,?,?,?,?)", (uid(), "inter_agency", now(), json.dumps({"envelope": env, "signature": sig}), "QUEUED"))
    D("UPDATE referrals SET status = 'SENT' WHERE ref = ?", (ref,))
    audit(user["u"], "REFERRAL_SENT", "referrals", ref, {"agency": r[0]["agency"]})
    return {"ref": ref, "status": "SENT", "envelope_signature": sig}


# ---- anonymous channels (no IP or identity stored; rate-limit keys are salted hashes that expire) ----
def _hashkey(ip):
    return hashlib.sha256((ip + state.secret()).encode()).hexdigest()[:16]


def whistle_submit(b, ip):
    if security.rate_limited("wb:" + _hashkey(ip), 5, 3600):
        raise ApiError(429, "too many submissions; try again later")
    body = str(b.get("body", "")).strip()
    if len(body) < 20:
        raise ApiError(400, "please describe the matter in at least 20 characters")
    raw = secrets.token_hex(8).upper()
    code = f"WB-{raw[:4]}-{raw[4:8]}-{raw[8:12]}-{raw[12:]}"
    D("INSERT INTO whistleblower_reports (id, code_hash, category, county, body, status, created_at) VALUES (?,?,?,?,?,?,?)",
      (uid(), hashlib.sha256(code.encode()).hexdigest(), str(b.get("category", "other"))[:40], str(b.get("county", ""))[:40], body[:4000], "RECEIVED", now()))
    return {"tracking_code": code, "message": "Keep this code. It is the only way to check progress; we cannot recover it and we do not store who you are."}


def whistle_status(code):
    r = D("SELECT status, created_at FROM whistleblower_reports WHERE code_hash = ?", (hashlib.sha256(str(code).upper().encode()).hexdigest(),))
    if not r:
        raise ApiError(404, "tracking code not found")
    return {"status": r[0]["status"], "received": r[0]["created_at"][:10]}


def whistle_update(user, rid, b):
    r = D("SELECT id FROM whistleblower_reports WHERE id = ?", (rid,))
    if not r:
        raise ApiError(404, "report not found")
    st = b.get("status")
    if st not in ("RECEIVED", "TRIAGED", "UNDER_INVESTIGATION", "REFERRED", "CLOSED"):
        raise ApiError(400, "invalid status")
    D("UPDATE whistleblower_reports SET status = ?, assigned_to = ?, notes = ? WHERE id = ?", (st, str(b.get("assigned_to", user["u"]))[:60], str(b.get("notes", ""))[:1000], rid))
    audit(user["u"], "TIP_UPDATED", "whistleblower", rid[:8], {"status": st})
    return {"id": rid, "status": st}


def complaint_submit(b, ip):
    if security.rate_limited("cmp:" + _hashkey(ip), 10, 3600):
        raise ApiError(429, "too many submissions; try again later")
    if not b.get("county") or not b.get("category") or len(str(b.get("description", ""))) < 10:
        raise ApiError(400, "county, category and a description (10+ characters) are required")
    row = resources.create("complaints", {"u": "public", "r": "platform_admin"}, {k: b.get(k) for k in ("county", "category", "description", "contact")})
    return {"tracking_ref": row["ref"], "status": row["status"]}


def repeat_offenders(n=2):
    out = []
    for r in D("SELECT operator_id, COUNT(*) AS n FROM violations GROUP BY operator_id HAVING COUNT(*) >= ?", (n,)):
        op = D("SELECT ref, name FROM operators WHERE id = ?", (r["operator_id"],))[0]
        out.append({"operator": op["name"], "ref": op["ref"], "violations": r["n"], "penalties_approved": D("SELECT COUNT(*) AS c FROM penalties p JOIN violations v ON v.id = p.violation_id WHERE v.operator_id = ? AND p.status = 'APPROVED'", (r["operator_id"],))[0]["c"]})
    return sorted(out, key=lambda x: -x["violations"])


def dashboard():
    cases = D("SELECT status, COUNT(*) AS c FROM audit_cases GROUP BY status")
    return {"cases_by_stage": {c["status"]: c["c"] for c in cases}, "open_cases": sum(c["c"] for c in cases if c["status"] != "CLOSED"),
            "violations_by_severity": {r["severity"] or "unspecified": r["c"] for r in D("SELECT severity, COUNT(*) AS c FROM violations GROUP BY severity")},
            "penalties": {r["status"]: {"count": r["c"], "amount_kes": r["s"]} for r in D("SELECT status, COUNT(*) AS c, COALESCE(SUM(amount_kes),0) AS s FROM penalties GROUP BY status")},
            "evidence_items": D("SELECT COUNT(*) AS c FROM evidence")[0]["c"], "tips_open": D("SELECT COUNT(*) AS c FROM whistleblower_reports WHERE status <> 'CLOSED'")[0]["c"],
            "complaints_open": D("SELECT COUNT(*) AS c FROM complaints WHERE status = 'RECEIVED'")[0]["c"], "referrals_sent": D("SELECT COUNT(*) AS c FROM referrals WHERE status = 'SENT'")[0]["c"],
            "repeat_offenders": len(repeat_offenders())}
