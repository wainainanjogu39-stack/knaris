# KNARIS go-live support: the eight outstanding requirements

For each requirement: what the software now provides (works on the free-tier demo profile **and** the government profile), what it cannot provide, and how to use it.
The in-app page *Security & administration -> Assurance & readiness* shows live control checks and exports this as a pack (`GET /assurance/pack`).

| # | Requirement | Provided now | Still needs outside parties |
|---|---|---|---|
| 1 | Penetration test and certification | `tools/security_selftest.py`, live control checks, CI job | An independent qualified firm; any certificate is issued by an external body |
| 2 | Load testing for nationwide use | `tools/loadtest.py`, `tools/devstack.sh`, SLO gate, measured baseline below | A test on the real production topology against a target the programme sets |
| 3 | Legal review of royalty and enforcement rules | Review register, dual sign-off, expiry, `LEGAL_GATE`, readiness checklist | Lawyers to give the opinions |
| 4 | Live KRA, Treasury and partner links | Connector engine (`/connectors`), templates, linter | Agreements, credentials, each agency's API specification |
| 5 | Satellite imagery | Sentinel-2 via STAC (`/imagery`), monitoring, analyst detections, NASA GIBS layers | Automatic pixel analysis (remote-sensing pipeline or paid provider) |
| 6 | Weighbridge and GPS hardware | Signed ingestion (`/hw`), frame/NMEA parsers, alerts, `tools/edge_agent.py` | Devices, wiring, a Traccar bridge, field acceptance tests |
| 7 | Geological model validation | Backtesting and status gate (`/modelval`, `MODEL_VALIDATION_GATE`) | Real ground-truth data and a geologist's judgement |
| 8 | Authoritative registry/cadastre data | Import pipeline (`/registry`) with CRS conversion, validation, approval, rollback, reconciliation | The data, an agreement, confirmation of datum |

## 1. Security self-test
```
tools/devstack.sh start                       # throwaway stack with synthetic data (gateway on :18080)
python3 tools/security_selftest.py --url http://127.0.0.1:18080 --users officer:knaris-test-pass,company:knaris-test-pass,... --report selftest.json
```
Checks: every protected route refuses anonymous callers; a role matrix (denied roles must get 403; state-changing calls are only ever sent with roles that must be refused);
forged tokens; injection and traversal probes never produce 5xx or leak internals; oversize and malformed bodies; webhook signature; security headers; login throttling.
On its first run it found a real defect (the certificate listing returned HTTP 500), now fixed and covered by a regression test.
It is **not** a penetration test: give testers a staging copy, the scope list in `INFRASTRUCTURE.md`, and this report as their starting point.

## 2. Load test
```
LOGIN_RATE=1000 tools/devstack.sh start
python3 tools/loadtest.py --url http://127.0.0.1:18080 --users officer:knaris-test-pass,executive:knaris-test-pass --vus 60 --duration 25 --ramp 5 --write-ratio 0.1
```
Mix: 50% anonymous public-portal reads, the rest signed-in staff reads, `--write-ratio` real writes (extraction batches). SLO default: p95 <= 800 ms, errors <= 1%.

Measured here (one 2-core sandbox running the generator, gateway, API and SQLite together, so conservative for CPU but not representative of PostgreSQL or a cluster):

| Virtual users | Throughput | p50 | p95 | p99 | Errors | SLO |
|---|---|---|---|---|---|---|
| 20 | 118 req/s | 3.9 ms | 8.2 ms | 12 ms | 0% | pass |
| 60 | 332 req/s | 8.0 ms | 34 ms | 67 ms | 0% | pass |
| 150 | 319 req/s | 147 ms | 1114 ms | 1646 ms | 0% | **fail (p95)** |

Reading: this configuration saturates near 320 requests/second; beyond that latency grows rather than throughput. That is evidence for sizing (add API/gateway instances and use PostgreSQL),
not a statement about nationwide capacity. Repeat on the real topology.

## 3. Legal review
Create reviews at *Legal review*; the readiness checklist (`POST /legal/readiness/seed`) lists the standing legal questions for each enforcement workflow, agency data-sharing and rule.
A review needs a statutory reference and an opinion (text is hashed, or register an external document with its hash), then **two different** legal officers/administrators approve it and set an expiry.
With `LEGAL_GATE=1` (the default in the government profile): royalty rules cannot be approved, a system cannot go live, and items cannot be published as public without an approved, unexpired review.
`GET /legal/pack` / `/legal/pack.html` exports the register.

## 4. Live connectors
Save a contract per agency (`POST /connectors/contracts/<system>`; start from `/connectors/templates` and lint with `/connectors/validate`), put secrets in environment variables
(`<SYSTEM>_BASE_URL`, `_API_KEY` or `_CLIENT_ID/_CLIENT_SECRET/_TOKEN_URL`, or `_CLIENT_CERT/_CLIENT_KEY/_CA_FILE` for mTLS), list the host in `EGRESS_ALLOWLIST`, dry-run, then run.
Failures retry with backoff, trip a circuit breaker, and unprocessable records go to a dead-letter queue you can replay. All outbound calls go through `app/netsafe.py` (blocks private/metadata addresses, no redirects, size caps).
The government profile refuses all outbound traffic until `EGRESS_ALLOWLIST` is set. The templates' field names are guesses until the agency provides its specification.

## 5. Satellite imagery
Defaults to Element84 Earth Search (`IMAGERY_STAC_URL`), collection `sentinel-2-l2a`; point it at Copernicus or a self-hosted STAC for government use. Results are cached so the app works through outages.
Imagery shows what the satellite saw; an analyst records a detection, which feeds the existing outside-boundary check. `IMAGERY_TILE_URL` adds a government tile server to the map; `TITILER_URL` is an optional, untested hook.

## 6. Hardware
Register devices in *Weighbridge & GPS devices*; each gets a key shown once. Weighbridges must sign requests (timestamp window, strictly increasing `seq`); their readings are checked against calibration validity, registered tare, repeated weights, zero drift and the indicator's own frame.
Real tracker protocols are not handled in-process (free web tiers cannot host raw TCP listeners): run Traccar (free, open source) and forward positions to `/hw/ingest/positions`.
`python3 tools/edge_agent.py --url ... --device WB-001 --key ... --tcp host:port` runs beside the indicator with an offline queue; `--simulate 3 --once` tests the link.

## 7. Model validation
Load ground truth (confirmed deposits label 1, drilled-barren label 0) into a dataset, run validation (AUC with bootstrap interval, success-rate curve, calibration, spatial-block cross-validation, temporal holdout).
Minimums (`MV_MIN_POS`, `MV_MIN_NEG`, `MV_MIN_BLOCKS`, `MV_MIN_AUC_LOWER`) decide NOT_VALIDATED / FAILED / PROVISIONAL / VALIDATED. A dataset flagged synthetic can never be VALIDATED.
With `MODEL_VALIDATION_GATE=1` a model cannot be approved for decision use unless VALIDATED. Results on synthetic data prove the machinery only.

## 8. Authoritative data
*Authoritative data import*: upload a shapefile (.zip), GeoJSON or CSV, or fetch an ArcGIS REST layer; set the source CRS (WGS84, UTM 36/37, Arc 1960). Review the validation report (invalid or out-of-Kenya geometry, duplicates, overlaps, diff against the register),
approve with a second person, apply (provenance recorded), roll back if wrong, and reconcile regularly. Arc 1960 -> WGS84 uses a 3-parameter shift (metre-level, not survey grade); confirm the datum with the data owner.
