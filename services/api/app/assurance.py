"""Assurance and readiness: live control checks plus an honest register of the eight go-live requirements.
Nothing here certifies the system. It shows what is configured now, what the software provides toward each requirement, and what
only outside parties (testers, agencies, lawyers, data owners) can supply."""
import json
from pathlib import Path
from . import policy, profile, state
from .state import cfg

D = lambda sql, p=(): state.DB.run(sql, p)
ROOT = Path(__file__).resolve().parents[3]
APPROVED_SQL = "SELECT COUNT(*) AS c FROM legal_reviews WHERE status = 'APPROVED'"


def _c(area, name, ok, detail, how=""):
    return {"area": area, "control": name, "status": "OK" if ok else "ATTENTION", "detail": detail, "how_to_fix": "" if ok else how}


def _count(sql):
    try:
        return D(sql)[0]["c"]
    except Exception:
        return 0


def controls():
    gov = cfg("DEPLOYMENT_PROFILE") == "government"
    probs = profile.problems()
    chain = state.verify_chain()
    try:
        in_sync = json.loads((ROOT / "services/gateway/policy.json").read_text()) == json.loads(json.dumps(policy.document(), sort_keys=True))
    except Exception:
        in_sync = None
    gate = lambda name: cfg(name, "1" if gov else "0") == "1"
    rows = [
        _c("deployment", "Production safeguards (government profile checks)", not probs, "all profile checks pass" if not probs else "; ".join(probs), "fix the listed settings, then restart"),
        _c("deployment", "Running in government profile", gov, "DEPLOYMENT_PROFILE=government" if gov else "demo/free-tier profile: do not load real data", "install with deploy/install-government.sh"),
        _c("access", "Gateway is the only entry point", bool(cfg("GATEWAY_KEY")), "API refuses traffic without the gateway key" if cfg("GATEWAY_KEY") else "API reachable directly", "set GATEWAY_KEY and expose only the gateway"),
        _c("access", "MFA required for privileged roles", cfg("REQUIRE_MFA", "1") == "1", f"REQUIRE_MFA={cfg('REQUIRE_MFA', '1')}", "set REQUIRE_MFA=1"),
        _c("access", "Gateway policy file matches the API policy", in_sync is True, "identical" if in_sync else ("cannot compare (file not found here)" if in_sync is None else "DIFFERENT"), "python -m app.policy to regenerate"),
        _c("access", "No ambiguous route rules", not policy.ambiguous(), "none" if not policy.ambiguous() else str(policy.ambiguous()[:3]), "make route patterns unambiguous"),
        _c("integrity", "Audit hash chain intact", chain["ok"], f"{chain.get('events', 0)} events verified" if chain["ok"] else f"broken at {chain.get('broken_at')}", "investigate immediately: treat as a security incident"),
        _c("integrity", "Audit checkpoint recorded", _count("SELECT COUNT(*) AS c FROM audit_checkpoints") > 0, f"{_count('SELECT COUNT(*) AS c FROM audit_checkpoints')} checkpoint(s) stored", "POST /admin/audit-checkpoint and store the result outside the database"),
        _c("resilience", "Encrypted backups configured", bool(cfg("BACKUP_PASSPHRASE")) or bool(cfg("BACKUP_COPY_DIR")), "backup passphrase present" if cfg("BACKUP_PASSPHRASE") else "no BACKUP_PASSPHRASE visible to the API process (the nightly job may hold it separately)", "see docs/GOVERNMENT.md"),
        _c("transport", "TLS terminated in front (government)", (not gov) or cfg("BEHIND_TLS_PROXY") == "1", "BEHIND_TLS_PROXY=1" if cfg("BEHIND_TLS_PROXY") == "1" else "not declared", "put a TLS reverse proxy with a government certificate in front and set BEHIND_TLS_PROXY=1"),
        _c("network", "Outbound calls restricted by allowlist", bool(cfg("EGRESS_ALLOWLIST")) or not gov, f"EGRESS_ALLOWLIST={cfg('EGRESS_ALLOWLIST') or '(any public https host; demo only)'}", "list approved agency/provider hosts in EGRESS_ALLOWLIST"),
        _c("governance", "Legal gate on (rules, live integrations, disclosures)", gate("LEGAL_GATE"), f"LEGAL_GATE={'1' if gate('LEGAL_GATE') else '0'}", "set LEGAL_GATE=1 before real use"),
        _c("governance", "Model validation gate on", gate("MODEL_VALIDATION_GATE"), f"MODEL_VALIDATION_GATE={'1' if gate('MODEL_VALIDATION_GATE') else '0'}", "set MODEL_VALIDATION_GATE=1"),
        _c("integrations", "Live integrations only with cleared agreements", cfg("INTEGRATION_MODE", "sandbox") != "live" or gate("LEGAL_GATE"), f"INTEGRATION_MODE={cfg('INTEGRATION_MODE', 'sandbox')}", "keep sandbox until each agreement is legally cleared"),
    ]
    return {"controls": rows, "attention": sum(r["status"] != "OK" for r in rows), "total": len(rows), "time": state.now()}


def requirements():
    """The eight outstanding requirements from the project documentation, with what the software now provides and what it cannot."""
    def tool(p):
        return (ROOT / p).exists()
    gov = cfg("DEPLOYMENT_PROFILE") == "government"
    R = lambda n, title, status, provides, external, evidence: {"n": n, "requirement": title, "software_status": status, "provided_by_software": provides, "needs_outside_parties": external, "evidence": evidence}
    return [
        R(1, "Penetration testing and security certification", "tooling" if tool("tools/security_selftest.py") else "missing",
          ["Automated black-box self-test: anonymous sweep of every protected route, role matrix, token tampering, injection probes, headers, login throttling (tools/security_selftest.py, CI job)", "Live control checks (GET /assurance/controls)", "Scope checklist in docs/INFRASTRUCTURE.md; SAST, CodeQL, dependency audit in CI"],
          ["An independent qualified firm to test a staging copy and issue a report", "Any formal certification or accreditation (e.g. ISO 27001, national government security assessment) is awarded by an external body"],
          "run tools/security_selftest.py --report; keep the JSON with the release"),
        R(2, "Load testing for nationwide usage", "tooling" if tool("tools/loadtest.py") else "missing",
          ["Load generator with ramp, realistic read/write mix, percentiles and an SLO gate (tools/loadtest.py, tools/devstack.sh)", "Measured baseline in docs/ASSURANCE.md"],
          ["Tests on the real production topology (HA PostgreSQL, 2+ gateway and API instances) at a target set by the programme, with real traffic estimates"],
          "docs/ASSURANCE.md measured results"),
        R(3, "Legal review of royalty rules and enforcement workflows", "workflow",
          ["Legal review register with statutory reference, dual sign-off, expiry and opinion hash", "Seeded checklist of every enforcement workflow, agency data-sharing and rule awaiting review", "Legal gate: royalty rule approval, live integrations and public disclosures blocked until cleared (LEGAL_GATE)"],
          ["Qualified lawyers to give the opinions; the software records and enforces them, it does not provide them"],
          f"{_count(APPROVED_SQL)} approved review(s) recorded"),
        R(4, "Live KRA, Treasury and partner integrations", "framework",
          ["Contract-driven connector engine: OAuth2/mTLS/API-key auth, pagination, field mapping, retries, circuit breaker, dead-letter replay, signed outbound push, SSRF-guarded egress", "Contract templates and a contract linter"],
          ["Signed data-sharing agreements, credentials, network connectivity and each agency's real API specification; the templates' field names are guesses until then"],
          "tests run against a local mock agency only"),
        R(5, "Real satellite imagery provider integration", "integrated (keyless provider)",
          ["Sentinel-2 scene search through STAC (Earth Search or any STAC root), caching, new-scene monitoring per licence", "Analyst detections feed the existing outside-boundary checks; NASA GIBS map layers; optional self-hosted titiler hook"],
          ["Automatic excavation detection from pixels needs a remote-sensing pipeline or a paid analytics provider (detections can be imported); in government mode the STAC host must be on EGRESS_ALLOWLIST"],
          "tested against a mock STAC server built from the published response shape"),
        R(6, "Hardware integration for weighbridges and GPS telematics", "ingestion built",
          ["Per-device signed ingestion with replay protection, indicator-frame parsers, tamper and tare checks, GPS (JSON, Traccar, OsmAnd, NMEA) with corridor, stop and silence alerts", "Edge agent with offline queue (tools/edge_agent.py)"],
          ["Physical devices, indicator wiring and a Traccar bridge for real tracker protocols; field acceptance tests with the actual models used"],
          "tested with simulated frames and exact wire formats"),
        R(7, "Validation of geological prediction models against real-world data", "framework",
          ["Backtesting: AUC with bootstrap CI, success-rate curve, calibration, spatial block cross-validation, temporal holdout; validation status gate on model approval (MODEL_VALIDATION_GATE)", "Synthetic data can never produce VALIDATED"],
          ["Real ground-truth data (confirmed deposits and drilled-barren locations) from the geological survey and companies, and a geologist's judgement of the result"],
          "see /modelval/runs"),
        R(8, "Authoritative government mineral registry and cadastre data", "import pipeline",
          ["Shapefile, GeoJSON, CSV/WKT and ArcGIS REST import with CRS conversion, validation report, overlap checks, dual-control approval, provenance, rollback and reconciliation"],
          ["The data itself, a data-sharing agreement, and confirmation of the source CRS/datum; Arc 1960 conversion uses a 3-parameter shift (metres-level accuracy, not survey grade)"],
          f"{_count('SELECT COUNT(*) AS c FROM data_sources')} data source(s) registered"),
    ]


def pack(user=None):
    c = controls()
    return {"title": "KNARIS assurance and readiness pack", "generated_at": state.now(), "profile": "government" if cfg("DEPLOYMENT_PROFILE") == "government" else "demo/free tier",
            "statement": "This pack shows configuration and tooling. It is not a penetration test report, certification, legal opinion or capacity guarantee.",
            "controls": c, "requirements": requirements(), "how_to_run": {"security_self_test": "python3 tools/devstack.sh start; python3 tools/security_selftest.py --url ... --users ...", "load_test": "python3 tools/loadtest.py --url ... --users ..."}}
