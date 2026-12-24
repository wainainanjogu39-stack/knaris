# KNARIS - Kenya National Resource Intelligence System (prototype, v2.0)

A working prototype of the KNARIS Master Blueprint and the **KNARIS 2.0 capabilities list (324 items)**. **Synthetic data only.**
Every one of the 324 capabilities is listed with its honest status in [`docs/CAPABILITIES.md`](docs/CAPABILITIES.md) and inside the app (*About -> Capability catalogue*).

| Status | Count | Meaning |
|---|---|---|
| built | 269 | Working code, verified by automated tests on synthetic data |
| sandbox | 26 | Works against simulated partner systems; live use needs agreements and credentials |
| partial | 20 | Built in part; the catalogue says what is missing |
| infra / platform / org | 5 / 2 / 2 | Needs infrastructure, is provided by the hosting platform, or is an organisational activity; adapters, runbooks and tooling supplied |

```
Browser: React web app + public portal + offline field app (PWA)  ->  Netlify
        |  HTTPS
Node.js enforcement gateway  ->  Render   (token + role policy + MFA, rate limits, intrusion signatures, size limits, HSTS; reports attacks)
        |  private key header
Python API (rules + data)    ->  Render   (re-enforces everything; refuses traffic that bypasses the gateway)
        |
PostgreSQL  ->  Neon          Code and CI  ->  GitHub
```
Security is enforced in **two languages**. Each endpoint declares its roles next to its handler; the policy is generated to
`services/gateway/policy.json`, and both the Node gateway and the Python API check it. CI fails if the two ever differ or if any route is ambiguous.

## Deploy everything automatically (nothing to install)
| Your computer | Run |
|---|---|
| Windows | double-click `deploy\deploy.bat` (uses PowerShell built into Windows) |
| Linux / macOS | `./deploy/deploy.sh` (uses the python3 that ships with the OS) |

No git, Node or Python install is needed on your computer: code is pushed to GitHub through its API and the web app needs no build step.
First run: for each platform it opens the sign-up/token page (use **Continue with GitHub** on Netlify, Render, Neon); paste one token each; tokens are saved in `deploy/knaris.env` (never pushed).
It then creates the repo and pushes, the Neon database, the Netlify site, both Render services (all secrets and per-agency webhook secrets generated), uploads the portal wired to the gateway,
waits for health and prints links and logins (saved to `deploy/knaris-credentials.txt`). Re-run any time to push updates. **Rollback:** `deploy\rollback.bat` or `python3 deploy/deploy.py --rollback`.

## Government deployment (production safeguards on, one command)
`sudo bash deploy/install-government.sh` (Linux/systemd) or `bash deploy/install-government-docker.sh` (Docker): admin-only bootstrap (no demo data or logins), gateway as the single public port, API private,
generated secrets, encrypted nightly backups with signed audit checkpoints, optional signed-and-tested auto-updates with automatic rollback, optional government-hosted language model, and safety checks that fail the install if anything is unsafe.
Details and what still needs doing by you (TLS, secret storage, legal approval of rules): [`docs/GOVERNMENT.md`](docs/GOVERNMENT.md). Tested on every push by the `government-profile` CI job.

## Self-host on your own server (free, demo profile)
`sudo bash deploy/install-linux.sh` (Linux) or `deploy\install-windows.bat` (Windows): Python backend and portal on one port, same policy enforced, SQLite or `DATABASE_URL=postgres://...`.

## Demo logins
`admin, officer, revenue, auditor, security, inspector, lab, county, company, company2, exporter, geologist, enviro, investigator, executive, asm, transport` share one generated password.
admin / revenue / auditor / security must enrol an authenticator app at first sign-in. `company` and `company2` are different operators and cannot see each other's data; `county` sees only Kwale.
Public pages need no login: `#/public` (statistics, licence search, map, investment, complaints, anonymous tips) and `#/verify/<QR code>`.

## Go-live support (added in v2.1)
Tooling and workflows for the eight outstanding requirements; each says what only outside parties can do. See [`docs/ASSURANCE.md`](docs/ASSURANCE.md) and *Security & administration -> Assurance & readiness* in the app.
`tools/security_selftest.py` (black-box authorisation/injection/header checks) - `tools/loadtest.py` + `tools/devstack.sh` (load test with SLO gate) - legal review register and gate (`LEGAL_GATE`) -
contract-driven live connectors (`/connectors`) - Sentinel-2 imagery through STAC (`/imagery`) - signed weighbridge and GPS ingestion with `tools/edge_agent.py` (`/hw`) -
geological model validation with a status gate (`MODEL_VALIDATION_GATE`) - authoritative cadastre import from shapefile, GeoJSON, CSV or ArcGIS REST (`/registry`).
Demo login added: `legal` (legal_officer).

## What is in it (highlights)
Registers for the whole mineral value chain (about 100, generated from one catalogue: geology, drilling, operations, processing, traceability, transport, environment, markets, investment, artisanal mining, enforcement) -
batch QR codes, full lifecycle history and certificates of origin - royalty governance with dual-control rule approval, signed-webhook payments, reconciliation and leakage analysis -
explainable risk signals (30+ detectors) with mandatory human review, audit cases, two-person approvals, tamper-evident evidence and anonymous whistleblowing -
forecasts, simulators, valuation, digital twin, knowledge graph, 3D drill-hole viewer and a safe natural-language query (fixed intents, no language model) -
AI governance: agents queue outputs for four-eyes approval, model registry, performance from officer reviews, adversarial self-test, optional local-LLM adapter -
identity administration, session revocation, API keys with quotas for open data, signed audit checkpoints, encrypted backups, SBOM, secret scanning, SAST/CodeQL/Dependabot in CI -
offline field app with PIN-encrypted storage, signed records, geotagged photos, checklists, assignments, licence/QR verification and idempotent sync.

## Honest limits
* Royalty rates are **illustrative placeholders** until a rule is approved with a legal reference. Compliance rule IDs (`DEMO-REG-nn`) are placeholders for the statutory mapping.
* Partner integrations run in **sandbox**; `INTEGRATION_MODE=live` needs signed agreements, credentials and each agency's real API contract (live pull code is a documented stub, untested).
* Analytics are explainable rules and statistics, not trained machine-learning models. Prospectivity, valuation, climate and competitiveness outputs are labelled screening aids.
* Hardware security module, multi-region disaster recovery, independent penetration testing, drones, hosted language models and a native Android app need infrastructure or people the software cannot supply: see [`docs/INFRASTRUCTURE.md`](docs/INFRASTRUCTURE.md).
* Not independently penetration-tested, accessibility-audited or legally reviewed; load-tested only on one small machine (see `docs/ASSURANCE.md`). New connectors, imagery, hardware and registry code is tested against mock servers and simulated devices, never against the real systems. Do not load real government, personal or commercial data on free tiers.

## Tests (run on GitHub on every push)
`cd services/api && python3 -m unittest discover -s tests` (Python API, 40+ tests) - `cd services/gateway && node --test` - `python3 tests/e2e_gateway.py` (both servers together) -
`python3 tools/secret_scan.py` - `python3 tools/sbom.py` - `python3 tools/gen_capabilities_doc.py` regenerates the capability document.
