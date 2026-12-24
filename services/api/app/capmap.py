"""KNARIS 2.0 capability catalogue: every one of the 324 requested capabilities, how it is delivered and how honest the claim is.
Status: built = working code verified by automated tests on synthetic data | sandbox = works against simulated partner systems; live use needs agreements/credentials |
partial = built in part (note says what is missing) | platform = provided by the hosting platform/configuration | infra = needs infrastructure the code cannot supply (adapter/runbook provided) | org = organisational activity (tooling/runbook provided).
where tokens: 'GET /path' route | reg:<register> | file:<path> | tool:<path> | doc:<path> | ui:<page>"""
import json
from collections import Counter
from pathlib import Path

DATA = Path(__file__).parent / "data" / "capabilities_base.json"
I = "doc:docs/INFRASTRUCTURE.md"
RAW = """
1|built|reg:deposits
2|built|POST /exploration/reserve-estimate;reg:resource-estimates
3|built|reg:resource-estimates
4|built|reg:geological-surveys
5|built|reg:exploration-activities
6|built|reg:licences
7|built|reg:prospecting-licences
8|built|reg:miners;reg:cooperatives
9|built|reg:operators;reg:licences
10|built|reg:ownership-records
11|built|POST /intelligence/run;POST /analytics/query|signals for licences expiring within 60 days and expired-but-active licences
12|built|POST /licences/*/boundary;POST /registry/sources|boundary validation and inside/outside tests built; authoritative boundaries come from the cadastre (sandbox)
13|built|reg:concession-history
14|built|reg:illegal-mining-locations
15|built|GET /geo/layers
16|built|reg:historical-production
17|built|reg:market-prices;POST /sim/valuation
18|built|reg:env-compliance-registry
19|built|GET /exploration/prospectivity;POST /modelval/runs|heuristic evidence-weighted model, labelled as such; backtesting against ground truth is built, validation on real data is still to be done
20|built|POST /intelligence/run|robust-statistics geochemical anomaly signals
21|partial|POST /import/*;POST /registry/sources;reg:geological-surveys|CSV/JSON, GeoJSON, WKT and zipped shapefiles are parsed; GeoTIFF rasters are not
22|built|reg:drill-holes;reg:drill-intervals
23|built|reg:core-samples
24|built|reg:geochemical-samples;POST /import/*
25|built|reg:geophysical-surveys;POST /import/*
26|built|POST /exploration/probability;POST /modelval/runs|heuristic, not a validated geological prediction; the validation framework refuses VALIDATED status on synthetic data
27|built|GET /geo/3d|drill-hole traces and grade intervals rendered in the 3D viewer
28|built|GET /exploration/depletion
29|built|GET /exploration/investment-ranking
30|built|reg:discovery-reports
31|built|reg:extraction-batches;POST /field/sync|records appear as soon as they are submitted or synced
32|built|reg:inspections;POST /field/sync
33|built|reg:equipment
34|built|reg:equipment-hours;GET /analytics/ops-performance
35|sandbox|reg:equipment-pings;POST /hw/ingest/positions|signed device ingestion (JSON, Traccar, OsmAnd, NMEA) built and tested with simulated devices; real trackers need a Traccar bridge and field acceptance
36|built|POST /intelligence/run|declared-versus-weighed check
37|built|GET /trace/batch/*;reg:extraction-batches
38|sandbox|reg:weight-tickets;POST /hw/ingest/weighbridge;tool:tools/edge_agent.py|signed readings with replay protection, indicator-frame parsing and tamper checks tested with simulated frames; real indicators need field acceptance
39|built|reg:weight-tickets
40|built|GET /trace/batch/*;reg:ore-intake
41|built|POST /intelligence/run|declared-vs-weighed and statistical production anomaly signals
42|built|reg:safety-reports
43|built|reg:workers
44|built|reg:accidents
45|sandbox|POST /intelligence/run;GET /geo/heatmap|activity-outside-boundary detection runs on satellite observations supplied by the sandbox provider
46|built|GET /analytics/ops-performance
47|built|GET /geo/layers|ui:Map
48|sandbox|reg:imagery-observations;POST /imagery/search;POST /integrations/*/sync|Sentinel-2 search through STAC (keyless) is integrated and tested against a mock of its published response shape; not exercised against the live service from here; analysts record detections
49|built|GET /geo/imagery
50|built|GET /geo/imagery;POST /intelligence/run|built-up and excavated-area series with expansion signals
51|partial|POST /intelligence/run|detects from supplied observations and area growth; no computer-vision on raw imagery
52|built|POST /intelligence/run
53|built|POST /intelligence/run
54|built|GET /geo/imagery;POST /intelligence/run
55|built|POST /intelligence/run
56|built|POST /intelligence/run|satellite indicator; confirm with sampling
57|built|reg:rehabilitation;GET /environment/scores
58|partial|reg:drone-surveys|surveys registered with file fingerprint; drone-image analysis not included
59|built|POST /field/sync|GPS captured in the field app
60|built|GET /geo/heatmap
61|built|reg:processing-plants
62|built|reg:ore-intake|intake at an unlicensed plant is flagged EXCEPTION
63|built|reg:ore-intake
64|built|GET /processing/analytics
65|built|GET /processing/analytics
66|built|GET /processing/analytics;reg:processing-batches
67|partial|reg:refinery-runs;reg:finished-products|purity recorded and reported; automated verification against laboratory certificates is not built
68|built|reg:concentrate-production
69|built|reg:refinery-runs
70|built|reg:refinery-runs|run_type smelting
71|built|reg:stockpiles;GET /command/stockpiles
72|built|reg:finished-products
73|built|GET /processing/analytics
74|built|reg:transformation-records
75|built|reg:industrial-consumption;GET /analytics/market-structure
76|built|GET /trace/batch/*
77|built|GET /trace/batch/*/qr|QR verified by decoding with OpenCV in testing
78|built|reg:custody-events
79|built|reg:custody-events
80|built|reg:custody-events;reg:ore-intake
81|built|GET /trace/batch/*;reg:export-declarations
82|built|reg:ownership-transfers
83|built|reg:gps-pings;GET /trace/transport
84|built|POST /certificates;GET /public/certificates/*
85|built|GET /revenue/export-valuation;POST /certificates
86|built|reg:cross-border-movements
87|built|POST /intelligence/run
88|built|POST /intelligence/run
89|built|GET /trace/reconciliation
90|built|GET /trace/batch/*
91|built|POST /royalty-assessments|rates are illustrative until approved
92|built|POST /royalty-rules;POST /royalty-rules/*/approve;POST /legal/reviews/*/approve|dual control with a legal reference
93|built|reg:licence-fees
94|built|GET /revenue/annual
95|built|GET /revenue/export-valuation
96|sandbox|POST /integrations/*/sync;reg:market-prices|sandbox price feed; a real market-data subscription is needed
97|built|GET /payments;POST /payment-reconciliation-jobs
98|sandbox|POST /integrations/*/webhook;POST /integrations/*/sync;POST /connectors/run/*|simulated; a contract-driven live connector exists but has only run against a mock agency; live use needs a KRA agreement and API specification
99|sandbox|POST /integrations/*/sync|simulated treasury reconciliation
100|built|GET /revenue/compliance
101|built|POST /intelligence/run
102|built|POST /intelligence/run
103|built|GET /revenue/leakage
104|built|POST /intelligence/run
105|built|GET /revenue/leakage
106|built|GET /intelligence/forecast;GET /analytics/forecast/production
107|built|GET /revenue/county
108|built|GET /summary;GET /revenue/annual
109|partial|GET /analytics/decision-support|explainable rules and statistics; there are no trained machine-learning models
110|built|POST /intelligence/run
111|built|GET /analytics/illegal-mining-risk|incident-density indicator, not a prediction about individuals
112|built|GET /analytics/forecast/production
113|partial|GET /revenue/leakage|detects and quantifies gaps; there is no separate predictive model
114|built|GET /analytics/export-risk
115|built|GET /analytics/compliance-scores
116|built|GET /exploration/prospectivity;POST /modelval/runs
117|built|GET /analytics/forecast/demand
118|built|GET /reports/market
119|built|GET /analytics/forecast/price
120|partial|GET /analytics/regulatory-check;POST /legal/readiness/seed|rule identifiers are placeholders; the legal review workflow tracks the mapping but the legal team must supply it
121|built|POST /reports/inspection-draft|queued as a DRAFT for human review
122|built|POST /analytics/query|deterministic intent parser, not a language model
123|built|GET /analytics/priorities
124|built|GET /analytics/decision-support
125|sandbox|POST /integrations/*/webhook|simulated
126|sandbox|POST /integrations/*/sync|simulated
127|sandbox|POST /integrations/*/sync|generic exchange adapter; the ministry's real interface is not known
128|sandbox|POST /integrations/*/sync;POST /integrations/*/webhook
129|sandbox|POST /integrations/*/sync;reg:port-cargo
130|sandbox|POST /integrations/*/sync;POST /integrations/*/webhook
131|sandbox|POST /integrations/*/sync;reg:economic-stats
132|sandbox|POST /integrations/*/sync;POST /registry/overlaps|land-overlap check; shares one adapter with the lands ministry
133|sandbox|POST /integrations/*/sync|shares the land adapter
134|sandbox|POST /integrations/*/sync
135|sandbox|POST /integrations/*/sync
136|sandbox|POST /integrations/*/sync
137|sandbox|POST /integrations/*/webhook;POST /integrations/collection/simulate-payment|signed collection webhook; simulator for sandbox
138|sandbox|POST /identity/verify|sandbox applies a checksum only; live mode needs an agreement
139|sandbox|POST /documents/verify|verifies against KNARIS's own registers; a national document registry is not connected
140|sandbox|POST /integrations/*/sync;reg:referrals;POST /referrals/*/send|signed envelopes queued in an outbox
141|built|reg:eia-registry
142|built|reg:environmental-licences
143|built|GET /environment/scores
144|built|reg:env-monitoring|kind = water
145|built|reg:env-monitoring|kind = air
146|built|reg:env-monitoring|kind = soil
147|built|reg:mine-waste
148|built|reg:tailings-dams;reg:tailings-readings
149|built|reg:rehabilitation
150|built|POST /environment/rehab-cost|illustrative unit rates
151|built|GET /environment/carbon-water
152|built|GET /environment/carbon-water
153|partial|reg:env-monitoring|field readings recorded; no remote-sensing biodiversity model
154|built|POST /intelligence/run
155|built|GET /environment/scores
156|built|GET /environment/climate-risk|screening level, not an engineering assessment
157|built|reg:transit-permits
158|built|reg:transporters
159|built|reg:vehicles;reg:transit-permits|licence and vehicle checked when a permit is issued
160|sandbox|reg:gps-pings;POST /hw/ingest/positions|shipment tracking with corridor, stop and silence alerts tested with simulated trackers; real trackers need a Traccar bridge
161|built|reg:transit-permits
162|built|reg:checkpoints
163|built|GET /trace/transport
164|built|POST /intelligence/run
165|built|POST /intelligence/run
166|built|POST /intelligence/run
167|built|POST /intelligence/run
168|built|POST /intelligence/run;reg:cross-border-movements
169|built|GET /trace/transport
170|built|reg:delivery-confirmations
171|built|reg:market-prices;GET /analytics/price-alerts
172|built|GET /analytics/forecast/demand
173|built|reg:global-supply-demand;POST /sim/supply-demand
174|built|GET /sim/trade-intel
175|built|GET /sim/trade-intel
176|built|GET /analytics/competitiveness|transparent composite index, not an international benchmark
177|built|GET /exploration/investment-ranking;GET /analytics/market-structure
178|built|reg:international-investments
179|built|GET /analytics/price-alerts
180|built|reg:mineral-classification
181|built|GET /sim/security-risk
182|built|GET /analytics/market-structure
183|built|GET /analytics/market-structure;reg:import-substitution
184|built|GET /analytics/market-structure;reg:value-addition-records
185|built|reg:miners
186|built|reg:cooperatives
187|built|reg:asm-permits
188|built|reg:miners;POST /identity/verify|the digital ID is the record reference
189|built|reg:asm-sites;GET /geo/layers
190|built|reg:asm-daily-production;POST /field/sync
191|built|reg:buying-centres
192|built|reg:dealers
193|built|reg:asm-purchases
194|partial|reg:safety-reports;reg:accidents|safety records reference licensed sites; artisanal sites sit in a separate register and are not yet linked
195|built|reg:training-records
196|built|GET /analytics/asm-dashboard
197|built|GET /analytics/asm-dashboard
198|built|reg:community-projects;GET /analytics/economic
199|built|reg:violations;POST /audit-cases;GET /enforcement/dashboard
200|built|POST /audit-cases;POST /audit-cases/*/advance
201|built|POST /evidence
202|built|GET /evidence/*/verify|hash anchored in the tamper-evident audit chain
203|built|reg:inspection-schedule
204|built|reg:inspection-schedule;GET /field/assignments
205|built|reg:violations
206|built|reg:compliance-notices
207|built|reg:penalties;POST /penalties/*/approve|two-person rule
208|built|reg:licence-actions;POST /licence-actions/*/approve|two-person rule
209|built|reg:enforcement-actions
210|built|GET /enforcement/repeat-offenders
211|built|POST /public/whistleblower
212|built|GET /public/whistleblower/*|no identity or IP address is stored; content protection at rest relies on the database platform
213|built|GET /enforcement/dashboard
214|built|reg:referrals;POST /referrals/*/send
215|built|GET /public/investment
216|built|reg:investment-opportunities
217|built|GET /exploration/investment-ranking;reg:deposits
218|built|reg:mining-projects
219|built|reg:project-milestones
220|built|reg:due-diligence-items
221|built|reg:infrastructure-needs;POST /sim/infrastructure
222|built|reg:investment-opportunities
223|built|GET /analytics/market-structure;POST /sim/policy
224|built|GET /analytics/economic
225|built|GET /analytics/economic
226|built|reg:community-projects;GET /analytics/economic
227|built|GET /analytics/economic
228|built|GET /analytics/economic;reg:strategy-goals
229|built|GET /public/map
230|built|GET /public/licences
231|built|GET /public/companies
232|built|GET /public/stats
233|built|GET /public/royalty|small-group suppression applied
234|built|GET /public/projects
235|built|POST /public/complaints
236|built|GET /public/compliance|aggregate only; no operator is named
237|built|GET /public/disclosures;GET /legal/pack|only items marked public; with LEGAL_GATE on, publication needs an approved legal review
238|built|GET /public/exports
239|built|GET /public/community
240|built|GET /open/*|API keys with scopes and quotas
241|built|GET /command/situation
242|built|GET /command/alerts|the web app polls every 10 seconds; there is no server push
243|built|GET /geo/layers
244|built|GET /summary;GET /analytics/ops-performance
245|built|GET /revenue/annual;GET /revenue/county
246|built|GET /revenue/export-valuation;GET /sim/trade-intel
247|built|GET /environment/scores;GET /geo/heatmap
248|built|GET /command/rankings
249|built|GET /command/rankings
250|built|GET /command/stockpiles
251|built|GET /command/stockpiles
252|built|GET /reports/executive;GET /reports/annual
253|built|reg:emergencies
254|built|GET /reports/executive
255|partial|file:services/api/migrations/003_postgis.pg.sql;doc:docs/INFRASTRUCTURE.md|PostgreSQL supported; the PostGIS column is optional and spatial logic runs in application code
256|partial|doc:docs/INFRASTRUCTURE.md|stateless API and gateway over a shared database (rate limits and sessions are shared); multi-node data distribution is not built
257|infra|doc:docs/INFRASTRUCTURE.md|needs a managed HA PostgreSQL tier or a self-run cluster
258|built|tool:tools/backup.py|AES-256 encrypted export, round-trip tested; also use the database platform's point-in-time recovery
259|infra|doc:docs/INFRASTRUCTURE.md|runbook and restore tooling provided; the standby environment is infrastructure
260|infra|doc:docs/INFRASTRUCTURE.md|needs a second region or provider
261|partial|POST /admin/users;POST /admin/users/*/revoke-sessions|central user administration, MFA and session revocation; SSO / OIDC federation is not built
262|infra|doc:docs/INFRASTRUCTURE.md|needs an HSM or cloud KMS; not available in this software
263|partial|GET /admin/secrets-health|every request is authenticated and authorised at two layers, with MFA and device revocation; network micro-segmentation is infrastructure
264|built|GET /security/export;GET /security/alerts|built-in event log, correlation rules and alerts; NDJSON export for an external SIEM
265|partial|file:services/gateway/server.js|application-layer signatures with blocking and alerting; network IPS is infrastructure
266|built|POST /admin/api-keys
267|built|file:services/api/app/security.py|counters held in the shared database so every instance sees the same totals
268|partial|GET /admin/secrets-health|environment-based secrets with health checks; integration with a managed vault is not built
269|platform|doc:docs/INFRASTRUCTURE.md|provided by the database and hosting platforms; backups are additionally encrypted by the backup tool
270|platform|doc:docs/INFRASTRUCTURE.md|TLS provided by the hosting platforms; the gateway also sends HSTS
271|partial|POST /admin/audit-checkpoint|hash chain plus signed checkpoints; true write-once storage is infrastructure
272|built|tool:tools/sbom.py;file:.github/dependabot.yml;tool:tools/secret_scan.py
273|built|file:.github/workflows/ci.yml;file:.github/workflows/codeql.yml|runs on GitHub on every push
274|org|doc:docs/INFRASTRUCTURE.md;tool:tools/security_selftest.py;GET /assurance/pack|must be commissioned from an independent firm; scope checklist and an automated self-test provided
275|org|doc:docs/INFRASTRUCTURE.md;tool:tools/backup.py|exercise runbook and restore tooling provided
276|partial|GET /security/health;GET /admin/secrets-health|health checks built in; an external metrics and uptime stack is not included
277|built|file:deploy/deploy.py;file:deploy/rollback.bat
278|built|file:.github/workflows/ci.yml
279|partial|file:apps/web/manifest.webmanifest|installable web app (PWA) on Android; a native Android app is not built
280|built|POST /field/sync|ui:Field app
281|built|POST /field/sync|production_report records
282|built|POST /field/sync
283|built|GET /inspections/*/photo|compressed photo stored and checked against its SHA-256 fingerprint
284|built|POST /field/sync|each record is signed with a per-device key (tamper-evident); not a handwritten signature
285|built|GET /field/licence/*
286|built|GET /field/batch/*|camera scanning uses the browser BarcodeDetector API where available, otherwise manual entry
287|built|GET /field/checklists
288|built|POST /field/sync
289|built|GET /field/assignments
290|built|reg:field-incidents;POST /field/sync
291|built|POST /devices/register;POST /devices/*/revoke
292|built|file:apps/web/src/field.js|AES-GCM with a PIN-derived key
293|built|GET /analytics/graph
294|infra|file:services/api/app/llm.py;doc:docs/INFRASTRUCTURE.md;doc:docs/GOVERNMENT.md|adapter built and wired by the government installer (LLM_BASE_URL, checked to be a private address); the government-controlled inference servers are infrastructure
295|partial|file:services/api/app/llm.py|adapter tested against a stub server; hosting an actual model is infrastructure
296|partial|POST /analytics/query;GET /reports/market|deterministic query and reports; there is no language-model research assistant
297|built|POST /ai/run|deterministic analyser agents with an orchestrator and a review queue
298|built|GET /analytics/data-quality
299|sandbox|GET /analytics/graph;POST /integrations/*/sync;POST /connectors/run/*|analysis spans agency data that is simulated until live links exist
300|built|GET /analytics/forecast/production;GET /intelligence/forecast
301|built|POST /sim/policy|elasticities are analyst-supplied placeholders
302|built|GET /reports/market
303|built|GET /ai/outputs|every AI output carries citations to records
304|built|GET /ai/models/performance|precision measured from officer review dispositions
305|built|reg:model-registry;POST /ai/models/*/approve;POST /ai/models/*/validate
306|built|POST /ai/outputs/*/review|four-eyes approval
307|built|GET /ai/audit
308|built|GET /ai/adversarial-selftest|prompt-injection, SQL-injection and data-poisoning cases
309|built|POST /ai/outputs/*/review;POST /legal/reviews/*/approve;file:services/api/tests/test_platform.py|AI content cannot be filed as a record; legal actions need a named officer and a second approver
310|built|GET /sim/twin|aggregate flow model of the sector, not an asset-level twin
311|built|GET /geo/3d
312|built|GET /exploration/depletion
313|built|POST /sim/supply-demand
314|built|POST /sim/infrastructure
315|built|POST /sim/processing
316|built|POST /sim/revenue
317|built|POST /sim/policy
318|built|POST /sim/reserve-plan
319|built|GET /sim/security-risk
320|built|GET /sim/trade-intel
321|sandbox|GET /sim/eac-dataset;POST /integrations/*/sync|signed aggregated dataset; partner endpoints are simulated
322|built|GET /analytics/forecast/production
323|built|GET /reports/annual
324|built|POST /sim/valuation|screening valuation, not a JORC / NI 43-101 valuation
"""
LEGEND = {"built": "Working and tested on synthetic data", "sandbox": "Works against simulated partners; live use needs agreements and credentials", "partial": "Built in part - see the note",
          "platform": "Provided by the hosting platform / configuration", "infra": "Needs infrastructure the software cannot supply; adapter or runbook provided", "org": "An organisational activity; tooling or runbook provided"}


DEFAULT_NOTE = {"sandbox": "Simulated partner adapter: live use needs a data-sharing agreement, credentials and the agency's real API contract.",
                "infra": "Needs infrastructure outside this software - see the infrastructure plan.", "org": "Organisational activity - see the infrastructure plan.", "platform": "Provided by the hosting platform."}


def parse():
    out = {}
    for line in RAW.strip().splitlines():
        parts = line.split("|")
        note = parts[3] if len(parts) > 3 else ""
        out[int(parts[0])] = {"status": parts[1], "where": [w for w in parts[2].split(";") if w], "note": note or DEFAULT_NOTE.get(parts[1], "")}
    return out


def catalogue():
    base, m = json.loads(DATA.read_text(encoding="utf-8")), parse()
    items = [{**b, **m[b["id"]]} for b in base]
    return {"total": len(items), "summary": dict(Counter(i["status"] for i in items)), "legend": LEGEND, "items": items,
            "statement": "'built' means working code verified by automated tests on synthetic data. Nothing here has been penetration-tested, load-tested, legally reviewed or connected to a live government system."}
