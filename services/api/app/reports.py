"""Report generators. Deterministic summaries built from recorded data, each statement carrying record references."""
from . import analytics, envmod, resources, revenue, state, trace
from .state import now, kg

D = lambda sql, p=(): state.DB.run(sql, p)
S = analytics.SYSU


def _sec(h, text, cites=None):
    return {"heading": h, "text": text, "citations": cites or []}


def executive_briefing(user):
    from .r_core import summary
    s = summary(S)
    sig = D("SELECT ref, kind, severity FROM risk_signals WHERE status = 'OPEN' ORDER BY created_at DESC")
    hi = [x for x in sig if x["severity"] in ("high", "critical")]
    comp = analytics.operator_scores(S)
    pa = analytics.price_alerts()
    sr = D("SELECT * FROM strategic_reserves")
    sections = [
        _sec("Production and trade", f"{s['production']['batches']} extraction batches are on record ({s['production']['exceptions']} flagged for exception). {s['logistics']['exports']} export declarations are registered, {s['logistics']['exports_pending_clearance']} awaiting customs clearance and {s['logistics']['export_exceptions']} flagged for review."),
        _sec("Revenue", f"Royalty assessed to date is KES {s['revenue']['assessed']:,.0f}; confirmed collections are KES {s['revenue']['confirmed_payments']:,.0f}, leaving KES {s['revenue']['arrears']:,.0f} outstanding. Rates in this prototype are illustrative unless a rule is marked APPROVED.", ["/revenue/leakage"]),
        _sec("Compliance and enforcement", f"{len(hi)} high-severity risk signals are open of {len(sig)} total. {s['compliance']['open_cases']} audit cases are in progress. Lowest compliance score: {comp[0]['operator']} ({comp[0]['score']}/100)." if comp else "No operators registered.", [x["ref"] for x in hi[:5]]),
        _sec("Environment and safety", f"{D('SELECT COUNT(*) AS c FROM env_monitoring WHERE status = ?', ('EXCEPTION',))[0]['c']} monitoring exceedances, {D('SELECT COUNT(*) AS c FROM tailings_readings WHERE status = ?', ('EXCEPTION',))[0]['c']} tailings-dam freeboard alerts and {D('SELECT COUNT(*) AS c FROM emergencies WHERE status = ?', ('OPEN',))[0]['c']} open emergencies."),
        _sec("Markets and strategy", "; ".join(f"{a['mineral']} price {a['direction'].lower()} {abs(a['change']):.0%}" for a in pa) or "No price move beyond the alert threshold." + (" Strategic reserves: " + ", ".join(f"{r['mineral']} {r['current_t']}/{r['target_t']} t" for r in sr) if sr else ""), [r["ref"] for r in sr]),
    ]
    return {"title": "Executive briefing", "generated_at": now(), "sections": sections, "notice": "Generated from recorded data; figures are only as complete as the underlying records. For decision support only."}


def annual_sector_report(user, year):
    by_m = D("SELECT mineral, SUM(quantity) AS q, unit FROM extraction_batches GROUP BY mineral, unit")
    ex = D("SELECT product, destination, SUM(declared_value) AS v FROM export_declarations GROUP BY product, destination")
    rv = revenue.annual_report(S, year)
    emp = D("SELECT SUM(local_jobs) AS l, SUM(foreign_jobs) AS f FROM employment_records WHERE year = ?", (int(year),))[0]
    com = D("SELECT SUM(spent_kes) AS s, SUM(beneficiaries) AS b FROM community_projects WHERE year = ?", (int(year),))[0]
    acc = D("SELECT COUNT(*) AS c, COALESCE(SUM(fatalities),0) AS f FROM accidents WHERE occurred_on LIKE ?", (year + "%",))[0]
    sections = [
        _sec("Declared production", "; ".join(f"{m['mineral']}: {kg(m['q'], m['unit']):,.0f} kg" for m in by_m) or "none"),
        _sec("Exports", "; ".join(f"{e['product']} to {e['destination']}: declared value {e['v']:,.0f}" for e in ex) or "none"),
        _sec("Revenue", f"Assessed {rv['totals']['royalty_assessed']:,.0f}, paid {rv['totals']['royalty_paid']:,.0f}; licence fees due {rv['totals']['fees_due']:,.0f}, paid {rv['totals']['fees_paid']:,.0f}."),
        _sec("Employment and community", f"Local jobs {int(emp['l'] or 0)}, foreign jobs {int(emp['f'] or 0)}; community spend KES {com['s'] or 0:,.0f} benefiting {int(com['b'] or 0)} people."),
        _sec("Safety", f"{acc['c']} accidents recorded in {year}, {acc['f']:.0f} fatalities."),
        _sec("Oversight", f"{D('SELECT COUNT(*) AS c FROM risk_signals')[0]['c']} risk signals raised, {D('SELECT COUNT(*) AS c FROM risk_signals WHERE status = ?', ('REVIEWED',))[0]['c']} reviewed by officers; {D('SELECT COUNT(*) AS c FROM audit_cases')[0]['c']} audit cases opened."),
    ]
    return {"title": f"Annual mineral sector report {year}", "generated_at": now(), "sections": sections, "notice": "Auto-generated draft from system records; requires editorial and legal review before publication."}


def market_intelligence():
    sections = []
    for m in [r["mineral"] for r in D("SELECT DISTINCT mineral FROM market_prices")]:
        pf = analytics.price_forecast(m)
        df = analytics.demand_forecast(m)
        txt = f"Latest price {pf['history'][-1]}; "
        txt += f"3-step estimate {pf['forecast'][0]['estimate']} (range {pf['forecast'][0]['low']}-{pf['forecast'][0]['high']}). " if pf["forecast"] else "forecast needs more price history. "
        if df["history"]:
            h = df["history"][-1]
            txt += f"Global {h['year']}: demand {h['demand_t']:,.0f} t vs supply {h['supply_t']:,.0f} t."
        sections.append(_sec(m.title(), txt))
    from .sims import trade_intelligence
    sections.append(_sec("Export partners", "; ".join(f"{f['mineral']} -> {f['partner']}: {f.get('share', 0):.0%} of export value" for f in trade_intelligence()["flows"] if f["flow"] == "export")))
    return {"title": "Market intelligence", "generated_at": now(), "sections": sections, "notice": "Estimates are labelled as such; prices from registered sources only."}


def inspection_draft(user, ref):
    i = resources.get_one("inspections", ref, user)
    site = D("SELECT * FROM sites WHERE id = ?", (i["site_id"],))[0]
    sig = D("SELECT ref, kind, explanation FROM risk_signals WHERE entity_ref IN (?, ?)", (site["ref"], i["ref"]))
    env = D("SELECT ref, parameter, value, unit, status FROM env_monitoring WHERE site_id = ? ORDER BY measured_on DESC LIMIT 5", (site["id"],))
    lines = [f"Inspection {i['ref']} at {site['name']} ({site['county']}), captured {i['captured_at'] or i['created_at']}.", f"Inspector findings: {i['findings']}"]
    if i["lat"] is not None: lines.append(f"Recorded position {i['lat']:.5f}, {i['lon']:.5f}.")
    if env: lines.append("Recent environmental readings: " + "; ".join(f"{e['parameter']} {e['value']} {e['unit']} ({e['status']})" for e in env) + ".")
    if sig: lines.append("Related open signals: " + "; ".join(f"{s['kind']} ({s['ref']})" for s in sig) + ".")
    lines.append("Recommended follow-up (for officer decision): verify items above on site and confirm whether any compliance notice is warranted.")
    return {"title": f"DRAFT inspection report - {i['ref']}", "content": "\n".join(lines), "citations": [i["ref"], site["ref"]] + [s["ref"] for s in sig] + [e["ref"] for e in env]}
