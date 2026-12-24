"""Resource catalogue + business rules (chain-of-custody, material balance, royalty, payments)."""
import json
from . import state
from .auth import OPERATOR_BOUND
from .state import ApiError, now, uid, kg, audit, insert, next_ref, cfg

REGISTRY_W = {"platform_admin", "mining_officer"}
# f = [name, type, required]. Types: text, num, date, unit, ref:<resource>. "w" = roles allowed to create.
RES = {
    "operators": dict(table="operators", prefix="KN-CO", w=REGISTRY_W, f=[
        ["name", "text", 1], ["reg_no", "text", 0], ["type", "text", 0], ["county", "text", 0]]),
    "licences": dict(table="licences", prefix="KN-LIC", w=REGISTRY_W, f=[
        ["operator_id", "ref:operators", 1], ["mineral", "text", 1], ["county", "text", 0], ["valid_from", "date", 0], ["valid_to", "date", 0]]),
    "sites": dict(table="sites", prefix="KN-MINE", w=REGISTRY_W, f=[
        ["licence_id", "ref:licences", 1], ["name", "text", 1], ["county", "text", 0], ["lat", "num", 0], ["lon", "num", 0]]),
    "extraction-batches": dict(table="extraction_batches", prefix="KN-EXT", w={"mining_officer", "company_admin"}, f=[
        ["site_id", "ref:sites", 1], ["mineral", "text", 1], ["quantity", "num", 1], ["unit", "unit", 1], ["period", "text", 0], ["evidence", "text", 0]]),
    "weight-tickets": dict(table="weight_tickets", prefix="KN-WT", w={"mining_officer", "company_admin"}, f=[
        ["batch_id", "ref:extraction-batches", 1], ["scale_id", "text", 1], ["calibration_ref", "text", 1], ["vehicle", "text", 0],
        ["gross", "num", 1], ["tare", "num", 1], ["unit", "unit", 1]]),
    "samples": dict(table="samples", prefix="KN-SMP", w={"mining_officer", "laboratory_officer"}, f=[
        ["batch_id", "ref:extraction-batches", 1], ["lab", "text", 1], ["method", "text", 0], ["grade", "num", 0], ["unit", "text", 0], ["uncertainty", "num", 0]]),
    "consignments": dict(table="consignments", prefix="KN-CON", w={"mining_officer", "company_admin"}, f=[
        ["batch_ids", "text", 1], ["carrier", "text", 1], ["vehicle", "text", 0], ["seal", "text", 0], ["origin", "text", 0],
        ["destination", "text", 1], ["quantity", "num", 1], ["unit", "unit", 1], ["operator_id", "ref:operators", 0]]),
    "processing-batches": dict(table="processing_batches", prefix="KN-PRC", w={"mining_officer", "company_admin"}, f=[
        ["facility", "text", 1], ["input_consignment_ids", "text", 1], ["input_qty", "num", 1], ["output_qty", "num", 1], ["byproduct_qty", "num", 0],
        ["tailings_qty", "num", 0], ["documented_loss_qty", "num", 0], ["unit", "unit", 1], ["operator_id", "ref:operators", 0]]),
    "sales": dict(table="sales", prefix="KN-SAL", w={"mining_officer", "company_admin", "exporter"}, f=[
        ["seller", "text", 1], ["buyer", "text", 1], ["product", "text", 1], ["quantity", "num", 1], ["unit", "unit", 1], ["value", "num", 1],
        ["currency", "text", 0], ["invoice_no", "text", 1], ["source_ref", "text", 0], ["operator_id", "ref:operators", 0]]),
    "export-declarations": dict(table="export_declarations", prefix="KN-EXP", w={"mining_officer", "company_admin", "exporter"}, f=[
        ["consignment_id", "ref:consignments", 1], ["product", "text", 1], ["quantity", "num", 1], ["unit", "unit", 1], ["destination", "text", 1],
        ["declared_value", "num", 1], ["currency", "text", 0], ["invoice_no", "text", 1]]),
    "inspections": dict(table="inspections", prefix="KN-INS", w={"mining_officer", "inspector"}, f=[
        ["site_id", "ref:sites", 1], ["findings", "text", 1], ["lat", "num", 0], ["lon", "num", 0]]),
}
from . import registers  # noqa: E402
RES.update(registers.build())
for _k, _v in RES.items():
    _v.setdefault("title", _k.replace("-", " ").title()); _v.setdefault("group", "Core"); _v.setdefault("r", ["*"]); _v.setdefault("extra", []); _v.setdefault("status0", None)
HAS_OP = {"licences", "sites", "extraction_batches", "weight_tickets", "samples", "consignments", "processing_batches", "sales",
          "export_declarations", "inspections", "royalty_assessments", "payments"} | {v["table"] for v in RES.values() if v.get("op")}
HAS_COUNTY = {"operators", "licences", "sites", "extraction_batches", "inspections"} | {v["table"] for v in RES.values() if v.get("county")}


def ensure_register_tables():
    """Create tables for declarative registers (idempotent)."""
    for spec in RES.values():
        if not spec.get("gen"):
            continue
        cols = ["id TEXT PRIMARY KEY", "ref TEXT UNIQUE"]
        names = {f[0] for f in spec["f"]}
        for n, typ, _ in spec["f"]:
            cols.append(f"{n} {'DOUBLE PRECISION' if typ == 'num' else 'TEXT'}")
        for extra in (["operator_id"] if spec["op"] and "operator_id" not in names else []) + (["county"] if spec["county"] and "county" not in names else []) + spec["extra"]:
            cols.append(f"{extra} TEXT")
        cols += ["status TEXT", "created_at TEXT NOT NULL", "created_by TEXT"]
        state.DB.run(f"CREATE TABLE IF NOT EXISTS {spec['table']} ({', '.join(cols)})")


def find(res, ident):
    rows = state.DB.run(f"SELECT * FROM {RES[res]['table']} WHERE id = ? OR ref = ?", (ident, ident))
    return rows[0] if rows else None


def scope(table, user):
    """Attribute-based access control: returns (sql_fragment, params) limiting rows the user may see."""
    role = user["r"]
    if role == "county_officer":
        if table not in HAS_COUNTY:
            raise ApiError(403, "county officers may only access county-level registers")
        return " county = ?", (user.get("c"),)
    if role in OPERATOR_BOUND:
        if not user.get("o"):
            return " 1 = 0", ()
        if table == "operators":
            return " id = ?", (user["o"],)
        if table in HAS_OP:
            return " operator_id = ?", (user["o"],)
        raise ApiError(403, "not available to company users")
    return "", ()


def list_rows(table, user, order="created_at DESC", limit=200):
    frag, params = scope(table, user)
    return state.DB.run(f"SELECT * FROM {table}" + (f" WHERE{frag}" if frag else "") + f" ORDER BY {order} LIMIT {limit}", params)


def get_one(res, ident, user):
    t = RES[res]["table"]
    frag, params = scope(t, user)
    rows = state.DB.run(f"SELECT * FROM {t} WHERE (id = ? OR ref = ?)" + (f" AND{frag}" if frag else ""), (ident, ident) + params)
    if not rows:
        raise ApiError(404, "not found")
    return rows[0]


def _convert(res, name, typ, v, user):
    if typ == "num":
        try:
            return float(v)
        except (TypeError, ValueError):
            raise ApiError(400, f"'{name}' must be a number")
    if typ.startswith("enum:"):
        if str(v) not in typ[5:].split("|"):
            raise ApiError(400, f"'{name}' must be one of {typ[5:].split('|')}")
        return str(v)
    if typ == "long":
        return str(v).strip()[:4000]
    if typ == "unit":
        if v not in state.UNITS:
            raise ApiError(400, f"'{name}' must be one of {state.UNITS}")
        return v
    if typ.startswith("ref:"):
        target = find(typ[4:], str(v))
        tenant = None if not target else (target["id"] if typ == "ref:operators" else target.get("operator_id"))
        if target and user.get("o") and tenant and tenant != user["o"]:
            target = None  # cross-tenant references look like "not found"
        if not target and res == "extraction-batches" and name == "site_id":
            return None  # unknown site becomes an EXCEPTION for review rather than silent acceptance
        if not target:
            raise ApiError(400, f"'{name}': {v} not found")
        return target["id"]
    return str(v).strip()[:500]


def _fk_operator(row, spec):
    for name, typ, _ in spec["f"]:
        if typ.startswith("ref:") and row.get(name):
            tgt = RES[typ[4:]]["table"]
            if typ == "ref:operators":
                return row[name]
            if tgt in HAS_OP:
                r = state.DB.run(f"SELECT operator_id FROM {tgt} WHERE id = ?", (row[name],))
                if r and r[0]["operator_id"]:
                    return r[0]["operator_id"]
    return None


def _fk_county(row, spec):
    for name, typ, _ in spec["f"]:
        if typ.startswith("ref:") and row.get(name) and RES[typ[4:]]["table"] in HAS_COUNTY:
            r = state.DB.run(f"SELECT county FROM {RES[typ[4:]]['table']} WHERE id = ?", (row[name],))
            if r and r[0]["county"]:
                return r[0]["county"]
    return None


def create(res, user, body):
    spec = RES[res]
    if body.get("ai_generated") or body.get("ai_output_ref"):
        raise ApiError(400, "AI-generated content cannot be filed as a record; an officer must author or confirm it in their own words")
    if user["r"] not in spec["w"]:
        raise ApiError(403, f"role '{user['r']}' cannot create {res}")
    row, t = {}, spec["table"]
    for name, typ, req in spec["f"]:
        v = body.get(name)
        if v in (None, ""):
            if req:
                raise ApiError(400, f"'{name}' is required")
            continue
        row[name] = _convert(res, name, typ, v, user)
    status = spec.get("status0") or ("ACTIVE" if res in ("operators", "licences", "sites") else "SUBMITTED")
    if t in HAS_OP and not row.get("operator_id"):
        row["operator_id"] = user.get("o") or _fk_operator(row, spec)
    if spec.get("county") and not row.get("county"):
        row["county"] = _fk_county(row, spec)
    if user.get("o") and t in HAS_OP:
        row["operator_id"] = user["o"]  # operator-bound users can only create inside their own tenant
    signals = []
    if res == "sites" and row.get("licence_id"):
        row["operator_id"] = state.DB.run("SELECT operator_id FROM licences WHERE id = ?", (row["licence_id"],))[0]["operator_id"]
    if res == "extraction-batches":
        site = state.DB.run("SELECT * FROM sites WHERE id = ?", (row.get("site_id"),)) if row.get("site_id") else []
        row["licence_id"] = site[0]["licence_id"] if site else None
        row["county"] = site[0]["county"] if site else None
        row["operator_id"] = site[0]["operator_id"] if site else row.get("operator_id")
        status = "SUBMITTED" if site else "EXCEPTION"
    elif res == "weight-tickets":
        row["net"] = row["gross"] - row["tare"]
        if row["net"] <= 0:
            raise ApiError(400, "net weight must be positive (gross must exceed tare)")
    elif res == "processing-batches":
        outs = sum(row.get(k, 0) for k in ("output_qty", "byproduct_qty", "tailings_qty", "documented_loss_qty"))
        if row["input_qty"] <= 0:
            raise ApiError(400, "input_qty must be positive")
        row["variance_qty"] = round(row["input_qty"] - outs, 6)
        row["variance_pct"] = round(abs(row["variance_qty"]) / row["input_qty"], 6)
        if row["variance_pct"] > float(cfg("BALANCE_TOLERANCE", "0.02")):
            status = "EXCEPTION"
    elif res == "export-declarations":
        con = state.DB.run("SELECT * FROM consignments WHERE id = ?", (row["consignment_id"],))[0]
        done = sum(kg(r["quantity"], r["unit"]) for r in state.DB.run("SELECT quantity, unit FROM export_declarations WHERE consignment_id = ?", (con["id"],)))
        dup = state.DB.run("SELECT 1 FROM export_declarations WHERE invoice_no = ?", (row["invoice_no"],))
        if done + kg(row["quantity"], row["unit"]) > kg(con["quantity"], con["unit"]) * 1.0001 or dup:
            status = "EXCEPTION"  # exports exceed source lineage, or duplicate invoice
        row["clearance_status"] = "PENDING"
    elif res == "inspections":
        site = state.DB.run("SELECT * FROM sites WHERE id = ?", (row["site_id"],))[0]
        row["county"] = site["county"]
    from .hooks import PRE, FINAL
    if res in PRE:
        status = PRE[res](row, user, status) or status
    with state.LOCK:
        row.update(id=uid(), ref=next_ref(t, spec["prefix"]), status=status, created_at=now(), created_by=user["u"])
        if res in FINAL:
            FINAL[res](row)
        insert(t, row)
    audit(user["u"], "CREATE", res, row["ref"], {k: v for k, v in row.items() if k != "created_at"})
    return row


# ---------------- royalty, payments, reconciliation ----------------
def assess_royalty(user, body):
    batch = find("extraction-batches", str(body.get("batch_id", "")))
    if not batch:
        raise ApiError(400, "batch_id not found")
    try:
        unit_value = float(body.get("unit_value"))
    except (TypeError, ValueError):
        raise ApiError(400, "unit_value must be a number")
    rules = state.DB.run("SELECT * FROM royalty_rules WHERE mineral = ? AND effective_from <= ? ORDER BY CASE WHEN legal_status = 'APPROVED' THEN 0 ELSE 1 END, effective_from DESC", (batch["mineral"], now()[:10]))
    if not rules:
        raise ApiError(409, f"no royalty rule configured for {batch['mineral']}")
    rule = rules[0]
    gross = round(batch["quantity"] * unit_value * rule["rate"], 2)
    trace = {"formula": "quantity x unit_value x rate", "quantity": batch["quantity"], "unit": batch["unit"], "unit_value": unit_value,
             "rate": rule["rate"], "rule_id": rule["id"], "rule_version": rule["version"], "basis": rule["basis"]}
    row = dict(id=uid(), ref=next_ref("royalty_assessments", "KN-ROY"), batch_id=batch["id"], operator_id=batch["operator_id"], mineral=batch["mineral"],
               quantity=batch["quantity"], unit_value=unit_value, currency=str(body.get("currency", "KES"))[:3], rate=rule["rate"],
               rule_version=rule["version"], legal_status=rule["legal_status"], gross=gross, trace=json.dumps(trace),
               status="ASSESSED" if rule["legal_status"] == "APPROVED" else "DRAFT", recon_status="UNPAID", created_at=now(), created_by=user["u"])
    insert("royalty_assessments", row)
    audit(user["u"], "ASSESS", "royalty-assessments", row["ref"], trace)
    return row


def confirm_payment(system, source_ref, assessment_ref, amount, currency="KES"):
    """The ONLY way a payment becomes CONFIRMED: called by an authorised collection source (signed webhook / sandbox adapter)."""
    ex = state.DB.run("SELECT * FROM payments WHERE source_ref = ?", (source_ref,))
    if ex:
        return ex[0]  # idempotent
    a = state.DB.run("SELECT * FROM royalty_assessments WHERE ref = ? OR id = ?", (assessment_ref, assessment_ref))
    row = dict(id=uid(), ref=next_ref("payments", "KN-PAY"), assessment_id=a[0]["id"] if a else None, operator_id=a[0]["operator_id"] if a else None,
               amount=float(amount), currency=currency, source=system, source_ref=source_ref, status="CONFIRMED" if a else "UNMATCHED",
               confirmed_at=now(), created_at=now())
    insert("payments", row)
    audit("system:" + system, "PAYMENT_" + row["status"], "payments", row["ref"], {"amount": row["amount"], "assessment": assessment_ref})
    return row


def reconcile(user):
    out = {"paid": 0, "partial": 0, "unpaid": 0, "overpaid": 0, "unmatched_receipts": 0, "arrears_total": 0.0, "arrears": []}
    for a in state.DB.run("SELECT * FROM royalty_assessments"):
        got = sum(p["amount"] for p in state.DB.run("SELECT amount FROM payments WHERE assessment_id = ? AND status = 'CONFIRMED'", (a["id"],)))
        st = "UNPAID" if got <= 0 else "PARTIAL" if got < a["gross"] - 0.01 else "OVERPAID" if got > a["gross"] + 0.01 else "PAID"
        state.DB.run("UPDATE royalty_assessments SET recon_status = ? WHERE id = ?", (st, a["id"]))
        out[st.lower()] += 1
        if st in ("UNPAID", "PARTIAL"):
            out["arrears_total"] += round(a["gross"] - got, 2)
            out["arrears"].append({"ref": a["ref"], "outstanding": round(a["gross"] - got, 2)})
    out["unmatched_receipts"] = state.DB.run("SELECT COUNT(*) AS c FROM payments WHERE status = 'UNMATCHED'")[0]["c"]
    audit(user["u"], "RECONCILE", "payments", "job", {k: v for k, v in out.items() if k != "arrears"})
    return out


# ---------------- corrections (finalised records are never silently edited) ----------------
CORRECTABLE = {"extraction-batches": ["quantity", "period", "mineral", "evidence"], "weight-tickets": ["gross", "tare"],
               "samples": ["grade", "uncertainty"], "consignments": ["quantity", "destination", "seal"], "operators": ["name", "county"]}


def request_correction(user, body):
    res, ref, field = body.get("entity"), body.get("ref"), body.get("field")
    if res not in CORRECTABLE or field not in CORRECTABLE[res]:
        raise ApiError(400, f"field not correctable; allowed: {CORRECTABLE}")
    if not str(body.get("reason", "")).strip() or body.get("new_value") in (None, ""):
        raise ApiError(400, "new_value and reason are required")
    rec = find(res, str(ref))
    if not rec:
        raise ApiError(404, "record not found")
    row = dict(id=uid(), ref=next_ref("corrections", "KN-COR"), entity=res, entity_ref=rec["ref"], field=field, old_value=str(rec[field]),
               new_value=str(body["new_value"]), reason=str(body["reason"])[:500], requested_by=user["u"], status="PENDING", created_at=now())
    insert("corrections", row)
    audit(user["u"], "CORRECTION_REQUESTED", res, rec["ref"], {k: row[k] for k in ("field", "old_value", "new_value", "reason")})
    return row


def decide_correction(user, ref, approve):
    c = state.DB.run("SELECT * FROM corrections WHERE ref = ?", (ref,))
    if not c or c[0]["status"] != "PENDING":
        raise ApiError(404, "no pending correction with that reference")
    c = c[0]
    if c["requested_by"] == user["u"]:
        raise ApiError(403, "dual approval: a different officer must decide this correction")
    if approve:
        spec = RES[c["entity"]]
        typ = next(t for n, t, _ in spec["f"] if n == c["field"])
        val = _convert(c["entity"], c["field"], typ if typ in ("num", "unit") else "text", c["new_value"], user)
        state.DB.run(f"UPDATE {spec['table']} SET {c['field']} = ? WHERE ref = ?", (val, c["entity_ref"]))
        if c["entity"] == "weight-tickets":
            state.DB.run("UPDATE weight_tickets SET net = gross - tare WHERE ref = ?", (c["entity_ref"],))
    state.DB.run("UPDATE corrections SET status = ?, decided_by = ?, decided_at = ? WHERE ref = ?", ("APPROVED" if approve else "REJECTED", user["u"], now(), ref))
    audit(user["u"], "CORRECTION_" + ("APPROVED" if approve else "REJECTED"), c["entity"], c["entity_ref"], {"correction": ref, "field": c["field"], "old": c["old_value"], "new": c["new_value"]})
    return state.DB.run("SELECT * FROM corrections WHERE ref = ?", (ref,))[0]


# ---------------- audit-case workflow: humans decide, software never sanctions ----------------
STAGES = ["DETECTED", "TRIAGE", "EVIDENCE_REVIEW", "NOTICE", "OPERATOR_RESPONSE", "DETERMINATION", "APPEAL_REVIEW", "CLOSED"]


def open_case(user, body):
    sig = None
    if body.get("signal_ref"):
        sig = state.DB.run("SELECT * FROM risk_signals WHERE ref = ?", (body["signal_ref"],))
        if not sig:
            raise ApiError(400, "signal_ref not found")
    title = str(body.get("title") or (sig[0]["explanation"][:120] if sig else "")).strip()
    if not title:
        raise ApiError(400, "title is required")
    row = dict(id=uid(), ref=next_ref("audit_cases", "KN-AUD"), signal_ref=body.get("signal_ref"), title=title, severity=(sig[0]["severity"] if sig else body.get("severity", "medium")),
               status="DETECTED", assigned_to=str(body.get("assigned_to", user["u"])), history=json.dumps([{"ts": now(), "by": user["u"], "to": "DETECTED", "text": "case opened"}]),
               created_at=now(), updated_at=now(), created_by=user["u"])
    insert("audit_cases", row)
    audit(user["u"], "CASE_OPENED", "audit-cases", row["ref"], {"signal": row["signal_ref"]})
    return row


def advance_case(user, ref, body):
    c = state.DB.run("SELECT * FROM audit_cases WHERE ref = ?", (ref,))
    if not c:
        raise ApiError(404, "case not found")
    c, to, text = c[0], body.get("to"), str(body.get("text", "")).strip()
    if to not in STAGES or STAGES.index(to) != STAGES.index(c["status"]) + 1 and not (c["status"] == "DETERMINATION" and to == "CLOSED"):
        raise ApiError(409, f"cannot move from {c['status']} to {to}; stages are {STAGES}")
    if not text:
        raise ApiError(400, "a reasoned note is required for every stage")
    legal = c["legal_basis"]
    if to == "DETERMINATION" or (to == "CLOSED" and c["status"] == "DETERMINATION"):
        legal = str(body.get("legal_basis", "")).strip() or legal
        if not legal:
            raise ApiError(400, "a determination must state its legal basis")
    hist = json.loads(c["history"]) + [{"ts": now(), "by": user["u"], "to": to, "text": text}]
    state.DB.run("UPDATE audit_cases SET status = ?, history = ?, legal_basis = ?, determined_by = ?, updated_at = ? WHERE ref = ?",
                 (to, json.dumps(hist), legal, user["u"] if to == "DETERMINATION" else c["determined_by"], now(), ref))
    audit(user["u"], "CASE_" + to, "audit-cases", ref, {"text": text})
    return state.DB.run("SELECT * FROM audit_cases WHERE ref = ?", (ref,))[0]
