"""Legal review workflow: statutory basis, dual-control sign-off, expiry, readiness register and a printable readiness pack.

The software cannot give legal advice. It records WHO (two legal officers, neither the requester) approved WHAT (subject), on WHICH statutory
reference, with WHICH opinion document (sha256), valid UNTIL when - and, when LEGAL_GATE=1 (default in the government profile), refuses to
activate royalty rules, live integrations and public disclosures that lack a current approved review."""
import hashlib, html, json, re
from pathlib import Path
from datetime import date
from . import state
from .state import ApiError, audit, cfg, insert, next_ref, now, uid

D = lambda sql, p=(): state.DB.run(sql, p)
SUBJECTS = ("royalty_rule", "compliance_rule", "enforcement_workflow", "data_sharing_agreement", "public_disclosure", "integration_contract")
STATUSES = ("DRAFT", "IN_REVIEW", "APPROVED", "REJECTED", "EXPIRED")
LEGAL_ROLES = {"legal_officer", "platform_admin"}
EDIT_ROLES = ["legal_officer", "platform_admin", "mining_officer", "revenue_officer", "investigator"]
READ_ROLES = ["legal_officer", "platform_admin", "auditor", "mining_officer", "revenue_officer", "investigator", "executive"]
SHA = re.compile(r"^[0-9a-f]{64}$")
FIELDS = {"statutory_reference": 400, "summary": 1500, "conditions": 1500, "opinion_uri": 300}
LABEL = "Legal review records are a control, not legal advice. Nothing is 'cleared' until two legal officers have approved it on a statutory reference."


def gate_on():
    return cfg("LEGAL_GATE", "1" if cfg("DEPLOYMENT_PROFILE") == "government" else "0") == "1"


def _today():
    return now()[:10]


def _get(ref):
    r = D("SELECT * FROM legal_reviews WHERE ref = ?", (ref,))
    if not r:
        raise ApiError(404, "legal review not found")
    return r[0]


def _view(r, full=False):
    r = dict(r)
    if not full:
        r.pop("opinion_text", None)
    r["current"] = r["status"] == "APPROVED" and bool(r.get("valid_until")) and r["valid_until"] >= _today()
    return r


def _opinion(b, row=None):
    """Hash an attached opinion text, or accept a registered external document (uri + sha256)."""
    out = {}
    if b.get("opinion_text"):
        t = str(b["opinion_text"])
        if len(t) > 20000:
            raise ApiError(413, "opinion_text is limited to 20,000 characters; register larger documents as opinion_uri + opinion_sha256")
        out.update(opinion_text=t, opinion_hash=hashlib.sha256(t.encode()).hexdigest())
    elif b.get("opinion_sha256"):
        h = str(b["opinion_sha256"]).lower()
        if not SHA.match(h) or not str(b.get("opinion_uri", "")).strip():
            raise ApiError(400, "an external opinion needs opinion_uri and a 64-hex opinion_sha256")
        out.update(opinion_hash=h, opinion_text=None)
    return out


def _clean(b):
    out = {}
    for k, n in FIELDS.items():
        if k in b and b[k] is not None:
            out[k] = str(b[k]).strip()[:n]
    for k in ("valid_until", "review_by"):
        if b.get(k):
            v = str(b[k])[:10]
            try:
                date.fromisoformat(v)
            except ValueError:
                raise ApiError(400, f"{k} must be YYYY-MM-DD")
            out[k] = v
    return out


def list_reviews(status=None, subject_type=None, limit=300):
    q, p = "SELECT * FROM legal_reviews WHERE 1=1", []
    if status:
        q += " AND status = ?"; p.append(status)
    if subject_type:
        q += " AND subject_type = ?"; p.append(subject_type)
    return [_view(r) for r in D(q + " ORDER BY created_at DESC LIMIT ?", tuple(p) + (min(int(limit), 1000),))]


def get(ref):
    return _view(_get(ref), full=True)


def create(user, b):
    st, sref = str(b.get("subject_type", "")), str(b.get("subject_ref", "")).strip()[:120]
    if st not in SUBJECTS:
        raise ApiError(400, f"subject_type must be one of {list(SUBJECTS)}")
    if not sref:
        raise ApiError(400, "subject_ref is required (rule id, system name, workflow key, ...)")
    row = dict(id=uid(), ref=next_ref("legal_reviews", "KN-LGL"), subject_type=st, subject_ref=sref, status="DRAFT", requested_by=user["u"], seeded=0, created_at=now(), updated_at=now(),
               **_clean(b), **_opinion(b))
    insert("legal_reviews", row)
    audit(user["u"], "LEGAL_REVIEW_CREATED", "legal-reviews", row["ref"], {"subject": f"{st}:{sref}"})
    return _view(_get(row["ref"]))


def _sets(ref, fields):
    if fields:
        fields["updated_at"] = now()
        state.DB.run(f"UPDATE legal_reviews SET {', '.join(k + ' = ?' for k in fields)} WHERE ref = ?", tuple(fields.values()) + (ref,))


def update(user, ref, b):
    r = _get(ref)
    if r["status"] not in ("DRAFT", "REJECTED"):
        raise ApiError(409, "only DRAFT or REJECTED reviews can be edited; a review under approval is frozen")
    _sets(ref, {**_clean(b), **_opinion(b)})
    audit(user["u"], "LEGAL_REVIEW_UPDATED", "legal-reviews", ref, {})
    return get(ref)


def submit(user, ref, b):
    r = _get(ref)
    if r["status"] not in ("DRAFT", "REJECTED"):
        raise ApiError(409, "only DRAFT or REJECTED reviews can be submitted")
    _sets(ref, {**_clean(b), **_opinion(b)})
    r = _get(ref)
    miss = [k for k in ("statutory_reference", "summary") if not (r.get(k) or "").strip()]
    if miss:
        raise ApiError(400, f"cannot submit without: {', '.join(miss)}")
    _sets(ref, dict(status="IN_REVIEW", reviewer=None, second_reviewer=None, decision_note=None))
    audit(user["u"], "LEGAL_REVIEW_SUBMITTED", "legal-reviews", ref, {})
    return get(ref)


def approve(user, ref, b):
    r = _get(ref)
    if r["status"] != "IN_REVIEW":
        raise ApiError(409, "only reviews IN_REVIEW can be approved")
    if user["r"] not in LEGAL_ROLES:
        raise ApiError(403, "only legal officers may approve")
    if user["u"] == r["requested_by"]:
        raise ApiError(403, "dual control: the requester cannot approve their own review")
    if user["u"] == r["reviewer"]:
        raise ApiError(403, "dual control: a second, different legal officer must give the second approval")
    if not r.get("opinion_hash"):
        raise ApiError(400, "attach the legal opinion (opinion_text, or opinion_uri + opinion_sha256) before approval")
    if not r["reviewer"]:
        _sets(ref, dict(reviewer=user["u"], conditions=str(b.get("conditions", r.get("conditions") or ""))[:1500]))
        audit(user["u"], "LEGAL_REVIEW_FIRST_APPROVAL", "legal-reviews", ref, {})
        return get(ref)
    vu = str(b.get("valid_until", r.get("valid_until") or ""))[:10]
    try:
        if date.fromisoformat(vu) < date.fromisoformat(_today()):
            raise ValueError
    except ValueError:
        raise ApiError(400, "valid_until (a future YYYY-MM-DD date) is required for final approval: every legal clearance must expire and be re-reviewed")
    _sets(ref, dict(second_reviewer=user["u"], status="APPROVED", valid_until=vu, decided_at=now(), decision_note=str(b.get("note", ""))[:500]))
    audit(user["u"], "LEGAL_REVIEW_APPROVED", "legal-reviews", ref, {"subject": f"{r['subject_type']}:{r['subject_ref']}", "opinion_hash": r["opinion_hash"], "valid_until": vu, "reviewers": [r["reviewer"], user["u"]]})
    return get(ref)


def reject(user, ref, b):
    r = _get(ref)
    if r["status"] != "IN_REVIEW":
        raise ApiError(409, "only reviews IN_REVIEW can be rejected")
    if user["r"] not in LEGAL_ROLES:
        raise ApiError(403, "only legal officers may reject")
    note = str(b.get("note", "")).strip()
    if not note:
        raise ApiError(400, "a rejection needs a note saying what must change")
    _sets(ref, dict(status="REJECTED", decided_at=now(), decision_note=note[:500], reviewer=None, second_reviewer=None))
    audit(user["u"], "LEGAL_REVIEW_REJECTED", "legal-reviews", ref, {"note": note[:200]})
    return get(ref)


def sweep_expiry(user):
    exp = D("SELECT ref FROM legal_reviews WHERE status = 'APPROVED' AND valid_until < ?", (_today(),))
    for e in exp:
        _sets(e["ref"], dict(status="EXPIRED"))
        audit(user["u"], "LEGAL_REVIEW_EXPIRED", "legal-reviews", e["ref"], {})
    soon = D("SELECT ref, subject_type, subject_ref, valid_until FROM legal_reviews WHERE status = 'APPROVED' AND valid_until BETWEEN ? AND ?", (_today(), _plus(60)))
    return {"expired": [e["ref"] for e in exp], "expiring_within_60_days": soon}


def _plus(days):
    from datetime import timedelta
    return (date.fromisoformat(_today()) + timedelta(days=days)).isoformat()


# ---------- the helpers other modules call ----------
def is_cleared(subject_type, subject_ref):
    """True only for an APPROVED review of exactly this subject whose valid_until has not passed."""
    return bool(D("SELECT 1 FROM legal_reviews WHERE subject_type = ? AND subject_ref = ? AND status = 'APPROVED' AND valid_until >= ?", (subject_type, str(subject_ref), _today())))


def is_integration_cleared(system):
    return is_cleared("integration_contract", system) or is_cleared("data_sharing_agreement", system)


def require_cleared(subject_type, subject_ref, what):
    if gate_on() and not is_cleared(subject_type, subject_ref):
        raise ApiError(409, f"LEGAL_GATE: {what} needs an APPROVED, unexpired legal review ({subject_type}:{subject_ref}). Open Legal review, attach the opinion and obtain two legal approvals.")


def disclosure_published(ref):
    return (not gate_on()) or is_cleared("public_disclosure", ref)


# ---------- readiness register ----------
WORKFLOWS = [
    ("seizure-referral", "Seizure and referral of minerals/equipment to the prosecuting authority", "Which Act empowers an officer to seize, on what threshold of evidence, and who must authorise a referral?"),
    ("penalty-violation", "Issuing violations and administrative penalties", "Statutory penalty scale, right of reply and appeal periods; may the system calculate penalties or only suggest them?"),
    ("licence-suspension", "Licence suspension/revocation following non-compliance", "Notice periods, hearing rights and who is the deciding authority."),
    ("evidence-handling", "Evidence collection, hashing, chain of custody and disposal", "Admissibility of electronic evidence and hash-anchoring; retention and disposal rules."),
    ("whistleblower-anonymity", "Anonymous tips and whistleblower protection", "Protection of informants; handling of malicious or defamatory tips; data-protection basis for anonymous channels."),
    ("public-disclosure-publication", "Publishing licences, contracts and statistics on the public portal", "What the law requires, permits and forbids us to publish; small-group suppression; commercial confidentiality."),
    ("royalty-rule-approval", "Setting and applying royalty rates", "The instrument that sets each rate and the basis of valuation; who may amend."),
    ("ai-assisted-decisions", "Use of AI outputs in enforcement and licensing", "Whether any automated decision is permitted; human-review obligations; data-protection impact assessment."),
]


def _compliance_ids():
    try:
        txt = (Path(__file__).parent / "analytics.py").read_text(encoding="utf-8")
        return sorted(set(re.findall(r"DEMO-REG-\d\d", txt)))
    except OSError:
        return []


def seed_readiness(user):
    """Idempotent: create DRAFT review items (standing legal questions) for the legal team. Existing items are never touched."""
    from . import integrations
    items = [("enforcement_workflow", k, t, q) for k, t, q in WORKFLOWS]
    items += [("data_sharing_agreement", s, f"Data sharing with: {lbl}", "Legal basis for the exchange, data-protection impact assessment, agreement signatories, retention, onward transfer.") for s, lbl in integrations.SYSTEMS.items()]
    items += [("compliance_rule", c, f"Compliance rule {c} (placeholder identifier)", "Map this placeholder to the statutory provision it checks, and confirm the check reflects the provision's wording.") for c in _compliance_ids()]
    items += [("royalty_rule", r["id"], f"Royalty rule {r['mineral']} {r['version']} ({r['legal_status']})", "Cite the instrument that sets this rate and the valuation basis before the rule is approved.") for r in D("SELECT id, mineral, version, legal_status FROM royalty_rules")]
    made = 0
    for st, sref, title, q in items:
        if D("SELECT 1 FROM legal_reviews WHERE subject_type = ? AND subject_ref = ? AND seeded = 1", (st, sref)):
            continue
        insert("legal_reviews", dict(id=uid(), ref=next_ref("legal_reviews", "KN-LGL"), subject_type=st, subject_ref=sref, summary=(title + ". Question for the legal team: " + q)[:1500], status="DRAFT",
                                     requested_by="system:readiness", seeded=1, created_at=now(), updated_at=now()))
        made += 1
    audit(user["u"], "LEGAL_READINESS_SEEDED", "legal-reviews", "readiness", {"created": made})
    return {"created": made, "total_items": len(items)}


def readiness():
    rows = D("SELECT subject_type, status, valid_until FROM legal_reviews")
    by = {}
    for r in rows:
        cur = r["status"] == "APPROVED" and (r["valid_until"] or "") >= _today()
        k = by.setdefault(r["subject_type"], {"total": 0, "approved_current": 0, "in_review": 0, "draft": 0, "rejected": 0, "expired": 0})
        k["total"] += 1
        k["approved_current" if cur else r["status"].lower() if r["status"].lower() in k else "expired"] += (1)
    tot, ok = len(rows), sum(v["approved_current"] for v in by.values())
    return {"gate_enabled": gate_on(), "reviews": tot, "approved_current": ok, "ready_pct": round(100 * ok / tot, 1) if tot else None, "by_subject": by, "label": LABEL,
            "meaning": "ready_pct counts only current approvals of items on the register; an empty register is NOT readiness - run the readiness seed first."}


def pack():
    rows = [_view(r) for r in D("SELECT * FROM legal_reviews ORDER BY subject_type, subject_ref")]
    chain = state.verify_chain()
    return {"generated_at": now(), "label": LABEL, "readiness": readiness(), "audit_chain_ok": chain["ok"], "open_items": [r for r in rows if not r["current"]], "cleared_items": [r for r in rows if r["current"]]}


def pack_html():
    p = pack()
    e = lambda x: html.escape(str(x if x is not None else ""))
    def table(rows):
        if not rows:
            return "<p><i>None.</i></p>"
        return "<table><tr><th>Ref</th><th>Type</th><th>Subject</th><th>Status</th><th>Statutory reference</th><th>Reviewers</th><th>Valid until</th><th>Opinion sha256</th></tr>" + "".join(
            f"<tr><td>{e(r['ref'])}</td><td>{e(r['subject_type'])}</td><td>{e(r['subject_ref'])}</td><td>{e(r['status'])}</td><td>{e(r['statutory_reference'])}</td><td>{e(r['reviewer'])} / {e(r['second_reviewer'])}</td><td>{e(r['valid_until'])}</td><td>{e((r['opinion_hash'] or '')[:16])}</td></tr>" for r in rows) + "</table>"
    rd = p["readiness"]
    return ("<!doctype html><meta charset=utf-8><title>KNARIS legal readiness pack</title><style>body{font:14px sans-serif;margin:2em}table{border-collapse:collapse;width:100%;margin:1em 0}td,th{border:1px solid #999;padding:4px;text-align:left;vertical-align:top}</style>"
            f"<h1>KNARIS legal readiness pack</h1><p>Generated {e(p['generated_at'])}. Audit chain intact: {e(p['audit_chain_ok'])}. Legal gate enabled: {e(rd['gate_enabled'])}.</p><p><b>{e(p['label'])}</b></p>"
            f"<p>Register items: {rd['reviews']} - current approvals: {rd['approved_current']} - readiness: {e(rd['ready_pct'])}%</p><h2>Open items (not currently cleared)</h2>{table(p['open_items'])}<h2>Cleared items</h2>{table(p['cleared_items'])}")
