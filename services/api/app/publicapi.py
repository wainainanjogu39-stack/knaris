"""Public transparency data and API-key open data. Aggregates only; small groups suppressed; no personal data."""
import json
from . import admin, state
from .state import cfg, kg

D = lambda sql, p=(): state.DB.run(sql, p)
K = lambda: int(cfg("PUBLIC_MIN_OPERATORS", "3"))


def licences(county=None, mineral=None):
    q = "SELECT l.ref, l.mineral, l.county, l.status, l.valid_to, o.name AS operator FROM licences l JOIN operators o ON o.id = l.operator_id WHERE 1=1"
    p = []
    if county: q += " AND l.county = ?"; p.append(county)
    if mineral: q += " AND l.mineral = ?"; p.append(mineral)
    return D(q + " ORDER BY l.ref LIMIT 500", tuple(p))


def companies():
    return D("SELECT o.name, o.county, COUNT(l.id) AS licences FROM operators o LEFT JOIN licences l ON l.operator_id = o.id GROUP BY o.id, o.name, o.county ORDER BY o.name")


def public_map():
    b = {r["licence_id"]: json.loads(r["geojson"]) for r in D("SELECT * FROM licence_boundaries")}
    return {"licences": [{"ref": l["ref"], "mineral": l["mineral"], "county": l["county"], "boundary": b.get(l["id"])} for l in D("SELECT * FROM licences")],
            "sites": [{"name": s["name"], "county": s["county"], "lat": round(s["lat"], 2), "lon": round(s["lon"], 2)} for s in D("SELECT * FROM sites WHERE lat IS NOT NULL")],
            "note": "site positions generalised to ~1 km; compliance and enforcement layers are not published"}


def projects():
    return D("SELECT name, mineral, county, stage, jobs_planned, progress_pct FROM mining_projects ORDER BY name")


def investment():
    return D("SELECT title, mineral, county, description, stage, min_investment_usd, contact FROM investment_opportunities WHERE public = 'yes'")


def disclosures():
    from . import legal
    return [{k: r[k] for k in ("title", "summary", "doc_uri")} for r in D("SELECT ref, title, summary, doc_uri FROM disclosures WHERE public = 'yes'") if legal.disclosure_published(r["ref"])]


def community():
    return D("SELECT county, year, COUNT(*) AS projects, SUM(spent_kes) AS spent_kes, SUM(beneficiaries) AS beneficiaries FROM community_projects GROUP BY county, year")


def exports():
    out = []
    for r in D("SELECT product, destination, COUNT(DISTINCT operator_id) AS exporters, SUM(declared_value) AS v FROM export_declarations GROUP BY product, destination"):
        out.append({"product": r["product"], "destination": r["destination"], "declared_value": r["v"] if r["exporters"] >= K() else None, "note": None if r["exporters"] >= K() else f"suppressed: fewer than {K()} exporters"})
    return out


def royalty():
    a = D("SELECT COALESCE(SUM(gross),0) AS g, COUNT(DISTINCT operator_id) AS ops FROM royalty_assessments")[0]
    p = D("SELECT COALESCE(SUM(amount),0) AS s FROM payments WHERE status = 'CONFIRMED'")[0]["s"]
    show = a["ops"] >= K()
    return {"assessed": a["g"] if show else None, "collected": p if show else None, "note": None if show else f"suppressed: fewer than {K()} operators", "legal_status": "prototype rates are illustrative"}


def production():
    return [{"mineral": r["mineral"], "declared_production_kg_approx": round(r["q"]) if r["ops"] >= K() else None} for r in D("SELECT mineral, COUNT(DISTINCT operator_id) AS ops, SUM(quantity) AS q FROM extraction_batches GROUP BY mineral")]


def prices():
    return [{"mineral": r["mineral"], "as_of": r["as_of"], "price": r["price"], "unit": r["price_unit"], "currency": r["currency"]} for r in D("SELECT * FROM market_prices ORDER BY as_of DESC LIMIT 200")]


DATASETS = {"production": production, "licences": licences, "prices": prices, "exports": exports, "projects": projects, "community": community}


def open_data(key, name, ip):
    if name == "datasets":
        admin.check_key(key, "production", ip)
        return {"datasets": list(DATASETS)}
    if name not in DATASETS:
        from .state import ApiError
        raise ApiError(404, f"unknown dataset; available: {list(DATASETS)}")
    admin.check_key(key, name, ip)
    return {"dataset": name, "generated_at": state.now(), "data": DATASETS[name](), "licence": "open data - synthetic prototype"}
