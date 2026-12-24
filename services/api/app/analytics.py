"""Scores, forecasts, decision support, natural-language query, reports, data quality, knowledge graph and command-centre feeds.
Everything here is deterministic and explainable. Nothing here makes a legal finding or takes an enforcement step."""
import json, math, re
from . import envmod, policy, resources, revenue, state
from .state import ApiError, now, kg
from .trace import days_until

D = lambda sql, p=(): state.DB.run(sql, p)
SYSU = {"u": "system", "r": "platform_admin"}
SEV = {"low": 1, "medium": 2, "high": 3, "critical": 4}


def holt(values, steps=3, alpha=0.5, beta=0.3):
    """Holt linear exponential smoothing with an empirical residual range. Returns None if too little history."""
    if len(values) < 3:
        return None
    level, trend, res = values[0], values[1] - values[0], []
    for v in values[1:]:
        res.append(v - (level + trend))
        nl = alpha * v + (1 - alpha) * (level + trend)
        trend = beta * (nl - level) + (1 - beta) * trend
        level = nl
    sd = (sum(r * r for r in res) / len(res)) ** 0.5
    return [{"step": i, "estimate": round(level + i * trend, 2), "low": round(level + i * trend - 1.96 * sd * math.sqrt(i), 2), "high": round(level + i * trend + 1.96 * sd * math.sqrt(i), 2)} for i in range(1, steps + 1)]


# ---------- scoring ----------
def operator_scores(user):
    comp = {r["ref"]: r for r in revenue.compliance_monitor(user)}
    env = {r["ref"]: r for r in envmod.compliance_scores(user)}
    out = []
    for op in resources.list_rows("operators", user):
        o, br = op["id"], []
        lics = D("SELECT valid_to, status FROM licences WHERE operator_id = ?", (o,))
        ok = bool(lics) and all(l["status"] == "ACTIVE" and (days_until(l["valid_to"]) or -1) >= 0 for l in lics)
        br.append(("licences valid and active", 20 if ok else 0, 20))
        pr = comp.get(op["ref"], {}).get("payment_ratio", 1)
        br.append(("royalty & fee payment ratio", round(25 * min(pr, 1), 1), 25))
        br.append(("environmental compliance", round(env.get(op["ref"], {}).get("score", 50) * 0.20, 1), 20))
        sigs = D("SELECT COUNT(*) AS c FROM risk_signals WHERE status = 'OPEN' AND entity_ref IN (SELECT ref FROM extraction_batches WHERE operator_id = ? UNION SELECT ref FROM consignments WHERE operator_id = ? UNION SELECT ref FROM export_declarations WHERE operator_id = ? UNION SELECT ref FROM operators WHERE id = ?)", (o, o, o, o))[0]["c"]
        br.append((f"{sigs} open risk signals", max(0, 15 - 5 * sigs), 15))
        recent = [b for b in D("SELECT created_at FROM extraction_batches WHERE operator_id = ?", (o,)) if (days_until(b["created_at"]) or -999) >= -45]
        br.append(("recent production reporting", 10 if recent else 0, 10))
        vio = D("SELECT COUNT(*) AS c FROM violations WHERE operator_id = ?", (o,))[0]["c"]
        br.append((f"{vio} violations", max(0, 10 - 4 * vio), 10))
        score = round(sum(b[1] for b in br), 1)
        out.append({"operator": op["name"], "ref": op["ref"], "score": score, "band": "LOW_RISK" if score >= 75 else "MEDIUM_RISK" if score >= 50 else "HIGH_RISK",
                    "breakdown": [{"factor": a, "points": b, "max": m} for a, b, m in br], "note": "Compliance score is a prioritisation aid for human officers, not a finding."})
    return sorted(out, key=lambda x: x["score"])


def export_fraud_risk(user):
    out = []
    val = {v["export"]: v for v in revenue.export_valuation(user)}
    for e in resources.list_rows("export_declarations", user):
        f = []
        if e["status"] == "EXCEPTION": f.append(("exceeds source lineage or duplicate invoice", 0.30))
        if val.get(e["ref"], {}).get("result") == "UNDER_INVOICED": f.append(("declared value far below market reference", 0.25))
        if e["clearance_status"] == "HELD": f.append(("customs clearance on hold", 0.10))
        pc = D("SELECT cargo_weight, unit FROM port_cargo WHERE export_id = ?", (e["id"],))
        if pc and abs(kg(pc[0]["cargo_weight"], pc[0]["unit"]) - kg(e["quantity"], e["unit"])) / max(kg(e["quantity"], e["unit"]), 1) > 0.02: f.append(("port weight differs from declaration", 0.15))
        con = D("SELECT batch_ids FROM consignments WHERE id = ?", (e["consignment_id"],))
        if con and not re.findall(r"KN-EXT-\d{6}", con[0]["batch_ids"] or ""): f.append(("no registered batch lineage", 0.30))
        if D("SELECT COUNT(*) AS c FROM risk_signals WHERE entity_ref = ? AND status = 'OPEN'", (e["ref"],))[0]["c"]: f.append(("open risk signal on this export", 0.05))
        sc = round(min(1.0, sum(w for _, w in f)), 2)
        out.append({"export": e["ref"], "product": e["product"], "risk_score": sc, "band": "HIGH" if sc >= 0.5 else "MEDIUM" if sc >= 0.25 else "LOW", "factors": [{"factor": a, "weight": w} for a, w in f],
                    "note": "Risk score prioritises review; it is not evidence of fraud."})
    return sorted(out, key=lambda x: -x["risk_score"])


def illegal_mining_risk(user):
    from .geo2 import heatmap
    return {"cells": heatmap(user)["cells"][:15], "method": "weighted historical incident density per grid cell (illegal sites, activity outside licences, violations, exceedances)", "label": "INDICATOR - direct inspection resources toward high-density cells; not a prediction of any individual"}


# ---------- forecasts ----------
def production_forecast(user, mineral=None):
    by = {}
    for h in D("SELECT mineral, year, SUM(quantity) AS q FROM historical_production" + (" WHERE mineral = ?" if mineral else "") + " GROUP BY mineral, year ORDER BY year", (mineral,) if mineral else ()):
        by.setdefault(h["mineral"], []).append((int(h["year"]), h["q"]))
    out = []
    for m, s in by.items():
        f = holt([v for _, v in s], 3)
        if f:
            out.append({"mineral": m, "unit": "as recorded (kg)", "history": [{"year": y, "value": v} for y, v in s], "forecast": [{**x, "year": s[-1][0] + x["step"]} for x in f], "label": "ESTIMATE", "method": "Holt linear smoothing, 95% range from residuals"})
    return out


def price_forecast(mineral):
    s = [p["price"] for p in D("SELECT price FROM market_prices WHERE mineral = ? ORDER BY as_of", (mineral,))]
    f = holt(s, 3)
    return {"mineral": mineral, "history": s, "forecast": f, "label": "ESTIMATE", "status": None if f else "need at least 3 price observations"}


def demand_forecast(mineral):
    s = D("SELECT year, SUM(demand_t) AS d, SUM(supply_t) AS s FROM global_supply_demand WHERE mineral = ? GROUP BY year ORDER BY year", (mineral,))
    f = holt([x["d"] for x in s], 3) if len(s) >= 3 else None
    if not f and len(s) == 2:  # two points: straight-line extrapolation, clearly labelled
        step = s[1]["d"] - s[0]["d"]
        f = [{"step": i, "estimate": s[1]["d"] + i * step, "low": None, "high": None} for i in (1, 2, 3)]
    return {"mineral": mineral, "history": [{"year": x["year"], "demand_t": x["d"], "supply_t": x["s"]} for x in s], "forecast": f, "label": "ESTIMATE"}


def price_alerts(threshold=0.15):
    out = []
    for m in [r["mineral"] for r in D("SELECT DISTINCT mineral FROM market_prices")]:
        s = D("SELECT price, as_of FROM market_prices WHERE mineral = ? ORDER BY as_of", (m,))
        if len(s) >= 2 and s[-2]["price"]:
            ch = s[-1]["price"] / s[-2]["price"] - 1
            if abs(ch) >= threshold:
                out.append({"mineral": m, "change": round(ch, 3), "from": s[-2]["price"], "to": s[-1]["price"], "as_of": s[-1]["as_of"], "direction": "FALL" if ch < 0 else "RISE"})
    return out


# ---------- prioritisation & decision support ----------
def case_priority():
    out = []
    for s in D("SELECT * FROM risk_signals WHERE status = 'OPEN'"):
        age = -(days_until(s["created_at"]) or 0)
        out.append({"type": "signal", "ref": s["ref"], "title": s["explanation"][:140], "priority": round(SEV.get(s["severity"], 2) * (s["confidence"] or 0.5) * (1 + min(age, 90) / 30), 2), "severity": s["severity"], "age_days": age})
    for c in D("SELECT * FROM audit_cases WHERE status <> 'CLOSED'"):
        age = -(days_until(c["created_at"]) or 0)
        out.append({"type": "case", "ref": c["ref"], "title": c["title"], "priority": round(SEV.get(c["severity"], 2) * 0.9 * (1 + min(age, 90) / 30), 2), "severity": c["severity"], "age_days": age, "stage": c["status"]})
    return sorted(out, key=lambda x: -x["priority"])[:40]


def decision_support(user):
    recs = []
    for s in D("SELECT * FROM risk_signals WHERE status = 'OPEN' AND severity IN ('high','critical') ORDER BY confidence DESC LIMIT 5"):
        recs.append({"action": f"Review {s['kind'].replace('_', ' ')} signal and decide whether to open an audit case", "why": s["explanation"], "evidence": [s["ref"], s["entity_ref"]], "owner_role": "mining_officer / revenue_officer"})
    for a in price_alerts():
        recs.append({"action": f"Re-examine {a['mineral']} royalty valuations and strategic stock decisions after a {a['change']:.0%} price {a['direction'].lower()}", "why": f"{a['mineral']} moved {a['from']} -> {a['to']} ({a['as_of']})", "evidence": ["market-prices"], "owner_role": "revenue_officer / executive"})
    for r in D("SELECT * FROM strategic_reserves"):
        if r["current_t"] < r["target_t"]:
            recs.append({"action": f"Plan replenishment of strategic {r['mineral']} reserve", "why": f"{r['current_t']} t held against a {r['target_t']} t target ({r['current_t'] / r['target_t']:.0%})", "evidence": [r["ref"]], "owner_role": "executive"})
    for d in D("SELECT * FROM tailings_readings WHERE status = 'EXCEPTION' LIMIT 3"):
        recs.append({"action": "Dispatch inspector to tailings dam and require operator risk assessment", "why": f"freeboard {d['freeboard_m']} m below safety margin", "evidence": [d["ref"]], "owner_role": "environment_officer"})
    for sc in operator_scores(user)[:2]:
        if sc["band"] == "HIGH_RISK":
            recs.append({"action": f"Prioritise compliance inspection of {sc['operator']}", "why": f"compliance score {sc['score']}/100", "evidence": [sc["ref"]], "owner_role": "mining_officer"})
    return {"recommendations": recs, "notice": "Decision SUPPORT only: each item needs review and a decision by an authorised human officer."}


def regulatory_check(operator_ref):
    op = resources.find("operators", operator_ref)
    if not op:
        raise ApiError(404, "operator not found")
    o, checks = op["id"], []
    add = lambda rule, ok, cite, detail: checks.append({"rule": rule, "result": "PASS" if ok else "FAIL", "evidence": cite, "detail": detail})
    for l in D("SELECT * FROM licences WHERE operator_id = ?", (o,)):
        add("DEMO-REG-01 licence valid and active", l["status"] == "ACTIVE" and (days_until(l["valid_to"]) or -1) >= 0, l["ref"], f"status {l['status']}, valid to {l['valid_to']}")
    el = D("SELECT * FROM environmental_licences WHERE operator_id = ? ORDER BY valid_to DESC", (o,))
    add("DEMO-REG-02 environmental licence valid", bool(el) and (days_until(el[0]["valid_to"]) or -1) >= 0, el[0]["ref"] if el else "none", "no environmental licence on file" if not el else f"valid to {el[0]['valid_to']}")
    eia = D("SELECT * FROM eia_registry WHERE operator_id = ?", (o,))
    add("DEMO-REG-03 EIA approved", any(e["eia_status"] in ("approved", "conditional") for e in eia), eia[0]["ref"] if eia else "none", f"{len(eia)} EIA record(s)")
    fees = D("SELECT lf.* FROM licence_fees lf JOIN licences l ON l.id = lf.licence_id WHERE l.operator_id = ? AND lf.status <> 'PAID'", (o,))
    add("DEMO-REG-04 licence fees paid", not fees, ", ".join(f["ref"] for f in fees) or "all paid", f"{len(fees)} unpaid fee(s)")
    ws = [w for w in D("SELECT * FROM workers WHERE operator_id = ?", (o,)) if (w["medical_cert_expiry"] and (days_until(w["medical_cert_expiry"]) or 0) < 0) or (w["safety_cert_expiry"] and (days_until(w["safety_cert_expiry"]) or 0) < 0)]
    add("DEMO-REG-05 worker certification current", not ws, ", ".join(w["ref"] for w in ws) or "all current", f"{len(ws)} expired certificate record(s)")
    exc = D("SELECT m.ref FROM env_monitoring m JOIN sites s ON s.id = m.site_id WHERE s.operator_id = ? AND m.status = 'EXCEPTION'", (o,))
    add("DEMO-REG-06 monitoring within limits", not exc, ", ".join(x["ref"] for x in exc) or "none", f"{len(exc)} exceedance(s)")
    return {"operator": op["name"], "ref": op["ref"], "checks": checks, "passed": sum(c["result"] == "PASS" for c in checks), "failed": sum(c["result"] == "FAIL" for c in checks),
            "note": "Rule identifiers are placeholders (DEMO-REG-nn) - map them to the actual statutory provisions with the legal team."}


# ---------- natural-language query: fixed intents, bound parameters, scope enforced; NOT a language model ----------
def _known(col, table):
    return [r[col] for r in D(f"SELECT DISTINCT {col} FROM {table} WHERE {col} IS NOT NULL")]


def nl_query(user, text):
    t = str(text or "").strip()[:300]
    low = t.lower()
    minerals, counties = _known("mineral", "extraction_batches"), _known("county", "sites")
    mineral = next((m for m in minerals if m.lower() in low), None)
    county = next((c for c in counties if c.lower() in low), None)
    res = lambda interp, rows, cites=None, answer=None: {"interpreted_as": interp, "answer": answer, "rows": rows, "citations": cites or [r.get("ref") for r in rows if isinstance(r, dict) and r.get("ref")][:20], "method": "deterministic intent parser (no language model; no SQL is built from the text)"}
    def readable(table):
        reg = next((k for k, v in resources.RES.items() if v["table"] == table), None)
        if reg and not policy.allowed("GET", "/api/v1/" + reg, user["r"]):
            raise ApiError(403, f"your role cannot read {reg}")
        return resources.scope(table, user)
    m = re.search(r"(?:expir\w+|ending)\D{0,20}(\d{1,3})\s*days", low)
    if "licen" in low and m:
        frag, p = readable("licences")
        end = days_until("2999-01-01")
        rows = [l for l in D("SELECT * FROM licences" + (f" WHERE{frag}" if frag else ""), p) if l["valid_to"] and 0 <= (days_until(l["valid_to"]) or -1) <= int(m.group(1))]
        return res(f"licences expiring within {m.group(1)} days", [{k: l[k] for k in ("ref", "mineral", "county", "valid_to")} for l in rows], answer=f"{len(rows)} licence(s)")
    if re.search(r"unpaid|arrears|outstanding", low) and ("royalt" in low or "assess" in low or "payment" in low):
        frag, p = readable("royalty_assessments")
        rows = [a for a in D("SELECT * FROM royalty_assessments" + (f" WHERE{frag}" if frag else ""), p) if a["recon_status"] in (None, "UNPAID", "PARTIAL")]
        return res("royalty assessments not fully paid", [{k: a[k] for k in ("ref", "mineral", "gross", "currency", "recon_status")} for a in rows], answer=f"{len(rows)} assessment(s), total {sum(a['gross'] for a in rows):,.2f}")
    if re.search(r"(top|rank|highest)\b.*count", low) and "produc" in low:
        frag, p = readable("extraction_batches")
        agg = {}
        for b in D("SELECT * FROM extraction_batches" + (f" WHERE{frag}" if frag else ""), p):
            if not mineral or b["mineral"] == mineral:
                agg[b["county"] or "unknown"] = agg.get(b["county"] or "unknown", 0) + kg(b["quantity"], b["unit"])
        rows = [{"county": c, "production_kg": round(v, 1)} for c, v in sorted(agg.items(), key=lambda x: -x[1])[:10]]
        return res("counties ranked by declared production" + (f" of {mineral}" if mineral else ""), rows)
    if "produc" in low and re.search(r"total|how much|sum", low):
        frag, p = readable("extraction_batches")
        tot, cites = 0.0, []
        for b in D("SELECT * FROM extraction_batches" + (f" WHERE{frag}" if frag else ""), p):
            if (not mineral or b["mineral"] == mineral) and (not county or b["county"] == county):
                tot += kg(b["quantity"], b["unit"]); cites.append(b["ref"])
        return res(f"total declared production{' of ' + mineral if mineral else ''}{' in ' + county if county else ''}", [], cites[:20], f"{tot:,.1f} kg across {len(cites)} batch(es)")
    if re.search(r"price", low) and mineral:
        p_, as_of, src = revenue.price_per_kg(mineral)
        return res(f"latest price of {mineral}", [{"mineral": mineral, "price_per_kg": p_, "as_of": as_of, "source": src}], answer=f"{p_} per kg as of {as_of}" if p_ else "no price available")
    if re.search(r"open|high|critical", low) and "signal" in low:
        if not policy.allowed("GET", "/api/v1/risk-signals", user["r"]):
            raise ApiError(403, "your role cannot read risk signals")
        rows = D("SELECT ref, kind, severity, explanation FROM risk_signals WHERE status = 'OPEN' ORDER BY created_at DESC LIMIT 15")
        return res("open risk signals", rows)
    m = re.search(r"how many ([a-z \-]+)", low)
    for key, spec in resources.RES.items():  # list/count any register the user may read (whitelist = register catalogue)
        names = {key, key.replace("-", " "), spec["title"].lower(), spec["table"].replace("_", " ")}
        if any(n in low for n in names if len(n) > 3):
            readable(spec["table"])
            if m or "count" in low:
                from .r_core import count
                n = count(spec["table"], user)
                return res(f"count of {spec['title']}", [], answer=f"{n} record(s) in {spec['title']}")
            rows = resources.list_rows(spec["table"], user, limit=10)
            return res(f"latest {spec['title']}", [{k: v for k, v in r.items() if k not in ("id", "created_by", "content_b64") and not k.endswith("_id")} for r in rows])
    return {"interpreted_as": "unrecognised", "answer": None, "rows": [], "citations": [], "method": "deterministic intent parser", "suggestions": [
        "total production of gold in Migori", "licences expiring in 90 days", "unpaid royalties", "top counties by production", "price of titanium", "open high signals", "how many deposits", "list accidents"]}


# ---------- data quality ----------
def data_quality(user):
    issues = []
    add = lambda check, rows, note: issues.append({"check": check, "count": len(rows), "examples": [r["ref"] for r in rows[:5]], "note": note}) if rows else None
    add("sites without coordinates", D("SELECT ref FROM sites WHERE lat IS NULL OR lon IS NULL"), "needed for mapping and boundary checks")
    add("batches without weighbridge ticket", D("SELECT ref FROM extraction_batches b WHERE NOT EXISTS (SELECT 1 FROM weight_tickets w WHERE w.batch_id = b.id)"), "declared quantity cannot be independently checked")
    add("samples without assay grade", D("SELECT ref FROM samples WHERE grade IS NULL"), "awaiting laboratory result")
    add("licences without boundary", D("SELECT ref FROM licences WHERE id NOT IN (SELECT licence_id FROM licence_boundaries)"), "cadastre boundary missing")
    add("operators without ownership records", D("SELECT ref FROM operators WHERE id NOT IN (SELECT operator_id FROM ownership_records)"), "beneficial ownership unknown")
    add("duplicate operator registration numbers", D("SELECT ref FROM operators WHERE reg_no IS NOT NULL AND reg_no IN (SELECT reg_no FROM operators GROUP BY reg_no HAVING COUNT(*) > 1)"), "possible duplicate entity")
    add("duplicate export invoice numbers", D("SELECT ref FROM export_declarations WHERE invoice_no IN (SELECT invoice_no FROM export_declarations GROUP BY invoice_no HAVING COUNT(*) > 1)"), "possible double counting")
    add("batches in exception (unlinked site)", D("SELECT ref FROM extraction_batches WHERE status = 'EXCEPTION'"), "cannot be traced to a licensed site")
    add("non-positive quantities", D("SELECT ref FROM extraction_batches WHERE quantity <= 0"), "invalid")
    add("transit permits past validity without delivery", [p for p in D("SELECT * FROM transit_permits") if (days_until(p["valid_to"]) or 0) < 0 and not D("SELECT 1 FROM delivery_confirmations WHERE permit_id = ?", (p["id"],))], "unresolved shipment")
    total = sum(i["count"] for i in issues)
    return {"issues": issues, "total_flagged_records": total, "generated_at": now()}


# ---------- knowledge graph ----------
def _table_for_ref(ref):
    pre = ref.rsplit("-", 1)[0]
    for k, v in resources.RES.items():
        if v["prefix"] == pre:
            return k
    return {"KN-ROY": "royalty_assessments", "KN-SIG": "risk_signals", "KN-AUD": "audit_cases", "KN-EVD": "evidence", "KN-COO": "certificates", "KN-PAY": "payments"}.get(pre)


def knowledge_graph(user, ref, depth=1):
    nodes, edges = {}, set()
    def readable(res):
        try:
            return policy.allowed("GET", "/api/v1/" + res, user["r"]) and resources.scope(resources.RES[res]["table"], user) is not None
        except ApiError:
            return False
    def node(res, row):
        nodes[row["ref"]] = {"ref": row["ref"], "type": resources.RES[res]["title"], "label": row.get("name") or row.get("title") or row.get("mineral") or row["ref"]}
    start = _table_for_ref(ref)
    if start not in resources.RES or not readable(start):
        raise ApiError(404, "entity not found or not visible to your role")
    row = resources.get_one(start, ref, user)
    node(start, row)
    frontier = [(start, row)]
    for _ in range(max(1, min(depth, 2))):
        nxt = []
        for res, r in frontier:
            for name, typ, _ in resources.RES[res]["f"]:           # outgoing references
                if typ.startswith("ref:") and r.get(name) and readable(typ[4:]):
                    t = resources.RES[typ[4:]]
                    q = D(f"SELECT * FROM {t['table']} WHERE id = ?", (r[name],))
                    if q:
                        node(typ[4:], q[0]); edges.add((r["ref"], q[0]["ref"], name.replace("_id", ""))); nxt.append((typ[4:], q[0]))
            for other, spec in resources.RES.items():              # incoming references
                for name, typ, _ in spec["f"]:
                    if typ == "ref:" + res and readable(other):
                        for q in D(f"SELECT * FROM {spec['table']} WHERE {name} = ? LIMIT 8", (r["id"],)):
                            node(other, q); edges.add((q["ref"], r["ref"], name.replace("_id", ""))); nxt.append((other, q))
            for s in D("SELECT ref, kind FROM risk_signals WHERE entity_ref = ?", (r["ref"],)):
                nodes[s["ref"]] = {"ref": s["ref"], "type": "Risk signal", "label": s["kind"]}; edges.add((s["ref"], r["ref"], "flags"))
        frontier = nxt[:40]
    return {"root": ref, "nodes": list(nodes.values())[:80], "edges": [{"from": a, "to": b, "rel": c} for a, b, c in sorted(edges)][:160]}


# ---------- command centre ----------
def situation(user):
    sig = D("SELECT ref, kind, severity, explanation, created_at FROM risk_signals WHERE status = 'OPEN' AND severity IN ('high','critical') ORDER BY created_at DESC LIMIT 10")
    em = D("SELECT ref, kind, county, severity, description, lat, lon, created_at FROM emergencies WHERE status = 'OPEN' ORDER BY created_at DESC LIMIT 10")
    alerts = D("SELECT ts, rule, severity, detail FROM security_alerts WHERE status = 'OPEN' ORDER BY ts DESC LIMIT 5") if policy.allowed("GET", "/api/v1/security/alerts", user["r"]) else []
    from .r_core import summary
    return {"generated_at": now(), "kpis": summary(user), "critical_signals": sig, "emergencies": em, "security_alerts": alerts, "price_alerts": price_alerts(),
            "overdue_fees": D("SELECT COUNT(*) AS c FROM licence_fees WHERE status <> 'PAID' AND due_on < ?", (now()[:10],))[0]["c"],
            "map_markers": [{"kind": "emergency", "lat": e["lat"], "lon": e["lon"], "label": e["kind"]} for e in em if e["lat"] is not None] +
                           [{"kind": "illegal mining", "lat": i["lat"], "lon": i["lon"], "label": i["severity"]} for i in D("SELECT * FROM illegal_mining_locations WHERE status = 'OPEN'")]}


def alerts_feed(user, since=""):
    items = [{"ts": s["created_at"], "kind": "signal", "severity": s["severity"], "text": s["explanation"][:160], "ref": s["ref"]} for s in D("SELECT * FROM risk_signals WHERE created_at > ? AND status = 'OPEN'", (since,))]
    items += [{"ts": e["created_at"], "kind": "emergency", "severity": e["severity"], "text": f"{e['kind']} - {e['county']}", "ref": e["ref"]} for e in D("SELECT * FROM emergencies WHERE created_at > ?", (since,))]
    if policy.allowed("GET", "/api/v1/security/alerts", user["r"]):
        items += [{"ts": a["ts"], "kind": "security", "severity": a["severity"], "text": a["rule"], "ref": a["id"][:8]} for a in D("SELECT * FROM security_alerts WHERE ts > ?", (since,))]
    return sorted(items, key=lambda x: x["ts"], reverse=True)[:50]


def rankings(user):
    agg = {}
    for b in D("SELECT county, quantity, unit FROM extraction_batches"):
        agg[b["county"] or "unknown"] = agg.get(b["county"] or "unknown", 0) + kg(b["quantity"], b["unit"])
    return {"counties_by_production_kg": [{"county": c, "production_kg": round(v, 1)} for c, v in sorted(agg.items(), key=lambda x: -x[1])],
            "companies_by_compliance": [{"operator": s["operator"], "score": s["score"], "band": s["band"]} for s in sorted(operator_scores(SYSU), key=lambda x: -x["score"])],
            "county_revenue": revenue.county_revenue(SYSU)}


def stockpile_monitor():
    by = {}
    for s in D("SELECT * FROM stockpiles"):
        d = by.setdefault((s["product"], s["location"]), {"product": s["product"], "location": s["location"], "kg": 0.0})
        d["kg"] += kg(s["quantity"], s["unit"])
    strategic = [{"mineral": r["mineral"], "current_t": r["current_t"], "target_t": r["target_t"], "cover_pct": round(100 * r["current_t"] / r["target_t"], 1) if r["target_t"] else None} for r in D("SELECT * FROM strategic_reserves")]
    return {"stockpiles": list(by.values()), "strategic_reserves": strategic}
