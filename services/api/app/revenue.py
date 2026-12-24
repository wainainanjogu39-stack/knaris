"""Revenue protection: royalty rule governance, tax reports, county revenue, leakage and export valuation checks."""
import csv, io
from . import resources, state
from .state import ApiError, now, uid, kg, audit, insert
from .trace import days_until

PER_KG = {"kg": 1.0, "t": 1 / 1000.0, "g": 1000.0, "ct": 5000.0}


def price_per_kg(mineral):
    """Latest market price converted to KES per kg (assumes KES unless the record says otherwise); falls back to the reference table."""
    r = state.DB.run("SELECT * FROM market_prices WHERE mineral = ? ORDER BY as_of DESC, created_at DESC", (mineral,))
    if r:
        return r[0]["price"] * PER_KG.get(str(r[0]["price_unit"] or "kg").lower(), 1.0), r[0]["as_of"], "market-prices"
    r = state.DB.run("SELECT * FROM reference_prices WHERE mineral = ? ORDER BY as_of DESC", (mineral,))
    return (r[0]["price"], r[0]["as_of"], "reference_prices") if r else (None, None, None)


def rate_for(mineral):
    r = state.DB.run("SELECT rate, legal_status FROM royalty_rules WHERE mineral = ? ORDER BY CASE WHEN legal_status = 'APPROVED' THEN 0 ELSE 1 END, effective_from DESC", (mineral,))
    return (r[0]["rate"], r[0]["legal_status"]) if r else (None, None)


def propose_rule(user, b):
    try:
        rate = float(b["rate"])
        assert 0 <= rate <= 1
    except Exception:
        raise ApiError(400, "rate must be a fraction between 0 and 1")
    for k in ("mineral", "basis", "effective_from", "version"):
        if not str(b.get(k, "")).strip():
            raise ApiError(400, f"'{k}' is required")
    row = dict(id=uid(), mineral=str(b["mineral"]).lower(), rate=rate, basis=str(b["basis"])[:200], effective_from=str(b["effective_from"])[:10], version=str(b["version"])[:30],
               legal_status="DRAFT_PROPOSED", created_by=user["u"])
    insert("royalty_rules", row)
    audit(user["u"], "RULE_PROPOSED", "royalty-rules", row["id"], {k: row[k] for k in ("mineral", "rate", "version")})
    return row


def approve_rule(user, rid, b):
    r = state.DB.run("SELECT * FROM royalty_rules WHERE id = ?", (rid,))
    if not r or r[0]["legal_status"] == "APPROVED":
        raise ApiError(404, "no unapproved rule with that id")
    if r[0]["created_by"] == user["u"]:
        raise ApiError(403, "dual control: a different officer must approve a royalty rule")
    ref = str(b.get("legal_reference", "")).strip()
    if not ref:
        raise ApiError(400, "legal_reference (the instrument that sets this rate) is required")
    state.DB.run("UPDATE royalty_rules SET legal_status = 'APPROVED', approved_by = ?, legal_reference = ? WHERE id = ?", (user["u"], ref, rid))
    audit(user["u"], "RULE_APPROVED", "royalty-rules", rid, {"legal_reference": ref})
    return state.DB.run("SELECT * FROM royalty_rules WHERE id = ?", (rid,))[0]


def _paid_by_assessment():
    return {r["aid"]: r["s"] for r in state.DB.run("SELECT assessment_id AS aid, SUM(amount) AS s FROM payments WHERE status = 'CONFIRMED' GROUP BY assessment_id")}


def annual_report(user, year):
    paid = _paid_by_assessment()
    rows = []
    for op in resources.list_rows("operators", user):
        o = op["id"]
        batches = [b for b in state.DB.run("SELECT * FROM extraction_batches WHERE operator_id = ?", (o,)) if b["created_at"][:4] == year or (b["period"] or "")[:4] == year]
        ass = [a for a in state.DB.run("SELECT * FROM royalty_assessments WHERE operator_id = ?", (o,)) if a["created_at"][:4] == year]
        fees = state.DB.run("SELECT lf.* FROM licence_fees lf JOIN licences l ON l.id = lf.licence_id WHERE l.operator_id = ?", (o,))
        rows.append({"operator": op["name"], "ref": op["ref"], "production_kg": round(sum(kg(b["quantity"], b["unit"]) for b in batches), 1),
                     "royalty_assessed": round(sum(a["gross"] for a in ass), 2), "royalty_paid": round(sum(paid.get(a["id"], 0) for a in ass), 2),
                     "fees_due": round(sum(f["amount_kes"] or 0 for f in fees), 2), "fees_paid": round(sum(f["paid_kes"] or 0 for f in fees), 2)})
    tot = {k: round(sum(r[k] for r in rows), 2) for k in ("production_kg", "royalty_assessed", "royalty_paid", "fees_due", "fees_paid")}
    return {"year": year, "rows": rows, "totals": tot, "legal_note": "Rates in this prototype are illustrative unless a rule shows APPROVED."}


def to_csv(rows):
    if not rows:
        return ""
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def county_revenue(user):
    paid = _paid_by_assessment()
    agg = {}
    for a in resources.list_rows("royalty_assessments", user):
        b = state.DB.run("SELECT county FROM extraction_batches WHERE id = ?", (a["batch_id"],))
        c = (b[0]["county"] if b else None) or "unknown"
        d = agg.setdefault(c, {"county": c, "assessed": 0.0, "paid": 0.0, "assessments": 0})
        d["assessed"] += a["gross"]; d["paid"] += paid.get(a["id"], 0); d["assessments"] += 1
    return sorted(({**v, "assessed": round(v["assessed"], 2), "paid": round(v["paid"], 2)} for v in agg.values()), key=lambda x: -x["assessed"])


def compliance_monitor(user):
    paid = _paid_by_assessment()
    out = []
    for op in resources.list_rows("operators", user):
        a = state.DB.run("SELECT * FROM royalty_assessments WHERE operator_id = ?", (op["id"],))
        fees = state.DB.run("SELECT lf.* FROM licence_fees lf JOIN licences l ON l.id = lf.licence_id WHERE l.operator_id = ?", (op["id"],))
        ag, ap = sum(x["gross"] for x in a), sum(paid.get(x["id"], 0) for x in a)
        fd, fp = sum(f["amount_kes"] or 0 for f in fees), sum(f["paid_kes"] or 0 for f in fees)
        overdue = [x for x in a if (days_until(x["created_at"]) or 0) < -30 and paid.get(x["id"], 0) < x["gross"] - 0.01]
        ratio = 1.0 if ag + fd == 0 else (ap + fp) / (ag + fd)
        out.append({"operator": op["name"], "ref": op["ref"], "assessed": round(ag, 2), "paid": round(ap, 2), "fees_due": fd, "fees_paid": fp, "overdue_assessments": len(overdue),
                    "payment_ratio": round(ratio, 3), "status": "COMPLIANT" if ratio >= 0.95 and not overdue else ("PARTIAL" if ratio >= 0.5 else "NON_COMPLIANT")})
    return out


def export_valuation(user):
    out = []
    for e in resources.list_rows("export_declarations", user):
        k = kg(e["quantity"], e["unit"])
        price, as_of, src = price_per_kg(e["product"])
        if not price or k <= 0:
            out.append({"export": e["ref"], "product": e["product"], "result": "NO_REFERENCE_PRICE"}); continue
        declared = e["declared_value"] / k
        ratio = declared / price
        out.append({"export": e["ref"], "product": e["product"], "declared_per_kg": round(declared, 2), "market_per_kg": round(price, 2), "price_source": src, "price_as_of": as_of,
                    "ratio": round(ratio, 3), "result": "UNDER_INVOICED" if ratio < 0.7 else ("OVER_INVOICED" if ratio > 1.5 else "WITHIN_RANGE"),
                    "note": "Comparison assumes values in KES per kg; indicator only, not a valuation determination."})
    return out


def leakage(user):
    out = []
    for op in resources.list_rows("operators", user):
        paid = _paid_by_assessment()
        for mineral, in [(m["mineral"],) for m in state.DB.run("SELECT DISTINCT mineral FROM extraction_batches WHERE operator_id = ?", (op["id"],))]:
            price, _, _ = price_per_kg(mineral)
            rate, legal = rate_for(mineral)
            if not price or rate is None:
                continue
            kgs = sum(kg(b["quantity"], b["unit"]) for b in state.DB.run("SELECT quantity, unit FROM extraction_batches WHERE operator_id = ? AND mineral = ?", (op["id"], mineral)))
            expected = kgs * price * rate
            asd = state.DB.run("SELECT * FROM royalty_assessments WHERE operator_id = ? AND mineral = ?", (op["id"], mineral))
            assessed, pd = sum(a["gross"] for a in asd), sum(paid.get(a["id"], 0) for a in asd)
            out.append({"operator": op["name"], "mineral": mineral, "declared_kg": round(kgs, 1), "expected_royalty": round(expected, 2), "assessed": round(assessed, 2), "paid": round(pd, 2),
                        "assessment_gap": round(expected - assessed, 2), "collection_gap": round(assessed - pd, 2), "rate_legal_status": legal,
                        "flag": "POSSIBLE_LEAKAGE" if expected > 0 and (expected - assessed) / expected > 0.20 else "OK"})
    return out
