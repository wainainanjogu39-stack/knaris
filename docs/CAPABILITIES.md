# KNARIS 2.0 - capability status (all 324)

'built' means working code verified by automated tests on synthetic data. Nothing here has been penetration-tested, load-tested, legally reviewed or connected to a live government system.

| Status | Count | Meaning |
|---|---|---|
| **built** | 269 | Working and tested on synthetic data |
| **partial** | 20 | Built in part - see the note |
| **sandbox** | 26 | Works against simulated partners; live use needs agreements and credentials |
| **infra** | 5 | Needs infrastructure the software cannot supply; adapter or runbook provided |
| **platform** | 2 | Provided by the hosting platform / configuration |
| **org** | 2 | An organisational activity; tooling or runbook provided |

## National Mineral Registry

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 1 | National mineral deposits database | built | `reg:deposits` |  |
| 2 | Mineral reserve estimation module | built | `POST /exploration/reserve-estimate`; `reg:resource-estimates` |  |
| 3 | Mineral resource classification (measured, indicated and inferred) | built | `reg:resource-estimates` |  |
| 4 | Geological survey database | built | `reg:geological-surveys` |  |
| 5 | Mineral exploration history | built | `reg:exploration-activities` |  |
| 6 | Mining licence registration | built | `reg:licences` |  |
| 7 | Prospecting licence management | built | `reg:prospecting-licences` |  |
| 8 | Artisanal and small-scale mining registry | built | `reg:miners`; `reg:cooperatives` |  |
| 9 | Large-scale mining company registry | built | `reg:operators`; `reg:licences` |  |
| 10 | Mining ownership and beneficial ownership registry | built | `reg:ownership-records` |  |
| 11 | Licence expiry and renewal monitoring | built | `POST /intelligence/run`; `POST /analytics/query` | signals for licences expiring within 60 days and expired-but-active licences |
| 12 | Licence boundary verification | built | `POST /licences/*/boundary`; `POST /registry/sources` | boundary validation and inside/outside tests built; authoritative boundaries come from the cadastre (sandbox) |
| 13 | Mining concession ownership history | built | `reg:concession-history` |  |
| 14 | Illegal mining location registry | built | `reg:illegal-mining-locations` |  |
| 15 | National mineral occurrence mapping | built | `GET /geo/layers` |  |
| 16 | Historical mining production database | built | `reg:historical-production` |  |
| 17 | Mineral valuation database | built | `reg:market-prices`; `POST /sim/valuation` |  |
| 18 | Mining environmental compliance registry | built | `reg:env-compliance-registry` |  |

## Exploration and Geological Intelligence

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 19 | AI-assisted mineral prospectivity mapping | built | `GET /exploration/prospectivity`; `POST /modelval/runs` | heuristic evidence-weighted model, labelled as such; backtesting against ground truth is built, validation on real data is still to be done |
| 20 | Geological anomaly detection | built | `POST /intelligence/run` | robust-statistics geochemical anomaly signals |
| 21 | Geological survey data ingestion | partial | `POST /import/*`; `POST /registry/sources`; `reg:geological-surveys` | CSV/JSON, GeoJSON, WKT and zipped shapefiles are parsed; GeoTIFF rasters are not |
| 22 | Drill-hole data management | built | `reg:drill-holes`; `reg:drill-intervals` |  |
| 23 | Core sample tracking | built | `reg:core-samples` |  |
| 24 | Geochemical analysis integration | built | `reg:geochemical-samples`; `POST /import/*` |  |
| 25 | Geophysical survey integration | built | `reg:geophysical-surveys`; `POST /import/*` |  |
| 26 | Mineral deposit probability modelling | built | `POST /exploration/probability`; `POST /modelval/runs` | heuristic, not a validated geological prediction; the validation framework refuses VALIDATED status on synthetic data |
| 27 | Three-dimensional underground geological modelling | built | `GET /geo/3d` | drill-hole traces and grade intervals rendered in the 3D viewer |
| 28 | Mineral reserve depletion forecasting | built | `GET /exploration/depletion` |  |
| 29 | Exploration investment intelligence | built | `GET /exploration/investment-ranking` |  |
| 30 | Mineral discovery reporting | built | `reg:discovery-reports` |  |

## Mining Operations Monitoring

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 31 | Real-time mining production reporting | built | `reg:extraction-batches`; `POST /field/sync` | records appear as soon as they are submitted or synced |
| 32 | Digital mining site inspection | built | `reg:inspections`; `POST /field/sync` |  |
| 33 | Mining equipment registration | built | `reg:equipment` |  |
| 34 | Mining equipment operating-hour monitoring | built | `reg:equipment-hours`; `GET /analytics/ops-performance` |  |
| 35 | GPS-enabled mining equipment tracking | sandbox | `reg:equipment-pings`; `POST /hw/ingest/positions` | signed device ingestion (JSON, Traccar, OsmAnd, NMEA) built and tested with simulated devices; real trackers need a Traccar bridge and field acceptance |
| 36 | Production volume verification | built | `POST /intelligence/run` | declared-versus-weighed check |
| 37 | Extraction batch identification | built | `GET /trace/batch/*`; `reg:extraction-batches` |  |
| 38 | Weighbridge integration | sandbox | `reg:weight-tickets`; `POST /hw/ingest/weighbridge`; `tool:tools/edge_agent.py` | signed readings with replay protection, indicator-frame parsing and tamper checks tested with simulated frames; real indicators need field acceptance |
| 39 | Digital weighing tickets | built | `reg:weight-tickets` |  |
| 40 | Mine-to-processing plant material tracking | built | `GET /trace/batch/*`; `reg:ore-intake` |  |
| 41 | Production discrepancy detection | built | `POST /intelligence/run` | declared-vs-weighed and statistical production anomaly signals |
| 42 | Mining operation safety reporting | built | `reg:safety-reports` |  |
| 43 | Worker and contractor compliance records | built | `reg:workers` |  |
| 44 | Mining accident reporting | built | `reg:accidents` |  |
| 45 | Illegal extraction detection | sandbox | `POST /intelligence/run`; `GET /geo/heatmap` | activity-outside-boundary detection runs on satellite observations supplied by the sandbox provider |
| 46 | Mining operational performance analytics | built | `GET /analytics/ops-performance` |  |

## Satellite and Geospatial Intelligence

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 47 | Live GIS national mining map | built | `GET /geo/layers` | ui:Map |
| 48 | Satellite imagery integration | sandbox | `reg:imagery-observations`; `POST /imagery/search`; `POST /integrations/*/sync` | Sentinel-2 search through STAC (keyless) is integrated and tested against a mock of its published response shape; not exercised against the live service from here; analysts record detections |
| 49 | Historical satellite imagery comparison | built | `GET /geo/imagery` |  |
| 50 | Mining land-use change detection | built | `GET /geo/imagery`; `POST /intelligence/run` | built-up and excavated-area series with expansion signals |
| 51 | AI-assisted illegal excavation detection | partial | `POST /intelligence/run` | detects from supplied observations and area growth; no computer-vision on raw imagery |
| 52 | Mine expansion monitoring | built | `POST /intelligence/run` |  |
| 53 | Licence boundary encroachment detection | built | `POST /intelligence/run` |  |
| 54 | Environmental degradation monitoring | built | `GET /geo/imagery`; `POST /intelligence/run` |  |
| 55 | Vegetation loss monitoring | built | `POST /intelligence/run` |  |
| 56 | Water body contamination indicators | built | `POST /intelligence/run` | satellite indicator; confirm with sampling |
| 57 | Mine rehabilitation monitoring | built | `reg:rehabilitation`; `GET /environment/scores` |  |
| 58 | Drone imagery integration | partial | `reg:drone-surveys` | surveys registered with file fingerprint; drone-image analysis not included |
| 59 | GPS field inspection integration | built | `POST /field/sync` | GPS captured in the field app |
| 60 | Geospatial risk heatmaps | built | `GET /geo/heatmap` |  |

## Mineral Processing and Manufacturing

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 61 | Mineral processing plant registry | built | `reg:processing-plants` |  |
| 62 | Processing licence verification | built | `reg:ore-intake` | intake at an unlicensed plant is flagged EXCEPTION |
| 63 | Raw ore intake monitoring | built | `reg:ore-intake` |  |
| 64 | Processing volume monitoring | built | `GET /processing/analytics` |  |
| 65 | Mineral recovery rate calculations | built | `GET /processing/analytics` |  |
| 66 | Processing loss calculations | built | `GET /processing/analytics`; `reg:processing-batches` |  |
| 67 | Mineral purity verification | partial | `reg:refinery-runs`; `reg:finished-products` | purity recorded and reported; automated verification against laboratory certificates is not built |
| 68 | Concentrate production monitoring | built | `reg:concentrate-production` |  |
| 69 | Refinery management | built | `reg:refinery-runs` |  |
| 70 | Smelting operations monitoring | built | `reg:refinery-runs` | run_type smelting |
| 71 | Mineral stockpile management | built | `reg:stockpiles`; `GET /command/stockpiles` |  |
| 72 | Finished mineral product registration | built | `reg:finished-products` |  |
| 73 | Processing plant capacity monitoring | built | `GET /processing/analytics` |  |
| 74 | Mineral transformation tracking | built | `reg:transformation-records` |  |
| 75 | Industrial mineral consumption reporting | built | `reg:industrial-consumption`; `GET /analytics/market-structure` |  |

## National Mineral Traceability System

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 76 | Unique digital identification for every mineral batch | built | `GET /trace/batch/*` |  |
| 77 | QR-code mineral identification | built | `GET /trace/batch/*/qr` | QR verified by decoding with OpenCV in testing |
| 78 | Digital chain-of-custody records | built | `reg:custody-events` |  |
| 79 | Mine-to-warehouse tracking | built | `reg:custody-events` |  |
| 80 | Warehouse-to-processing tracking | built | `reg:custody-events`; `reg:ore-intake` |  |
| 81 | Processing-to-export tracking | built | `GET /trace/batch/*`; `reg:export-declarations` |  |
| 82 | Mineral ownership transfer records | built | `reg:ownership-transfers` |  |
| 83 | Mineral shipment tracking | built | `reg:gps-pings`; `GET /trace/transport` |  |
| 84 | Digital mineral certificates of origin | built | `POST /certificates`; `GET /public/certificates/*` |  |
| 85 | Export verification | built | `GET /revenue/export-valuation`; `POST /certificates` |  |
| 86 | Cross-border mineral movement monitoring | built | `reg:cross-border-movements` |  |
| 87 | Duplicate shipment detection | built | `POST /intelligence/run` |  |
| 88 | Unregistered mineral detection | built | `POST /intelligence/run` |  |
| 89 | Mineral stock reconciliation | built | `GET /trace/reconciliation` |  |
| 90 | Full mineral lifecycle history | built | `GET /trace/batch/*` |  |

## National Revenue Protection and Taxation

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 91 | Automated royalty calculations | built | `POST /royalty-assessments` | rates are illustrative until approved |
| 92 | Mineral-specific royalty rate management | built | `POST /royalty-rules`; `POST /royalty-rules/*/approve`; `POST /legal/reviews/*/approve` | dual control with a legal reference |
| 93 | Mining licence fee management | built | `reg:licence-fees` |  |
| 94 | Annual mineral production taxation reports | built | `GET /revenue/annual` |  |
| 95 | Export valuation verification | built | `GET /revenue/export-valuation` |  |
| 96 | Mineral market price integration | sandbox | `POST /integrations/*/sync`; `reg:market-prices` | sandbox price feed; a real market-data subscription is needed |
| 97 | Royalty payment tracking | built | `GET /payments`; `POST /payment-reconciliation-jobs` |  |
| 98 | KRA integration | sandbox | `POST /integrations/*/webhook`; `POST /integrations/*/sync`; `POST /connectors/run/*` | simulated; a contract-driven live connector exists but has only run against a mock agency; live use needs a KRA agreement and API specification |
| 99 | Treasury revenue reporting | sandbox | `POST /integrations/*/sync` | simulated treasury reconciliation |
| 100 | Mining tax compliance monitoring | built | `GET /revenue/compliance` |  |
| 101 | Under-declaration detection | built | `POST /intelligence/run` |  |
| 102 | Export under-invoicing detection | built | `POST /intelligence/run` |  |
| 103 | Production-versus-revenue discrepancy analysis | built | `GET /revenue/leakage` |  |
| 104 | Unpaid royalty alerts | built | `POST /intelligence/run` |  |
| 105 | Revenue leakage detection | built | `GET /revenue/leakage` |  |
| 106 | Mineral revenue forecasting | built | `GET /intelligence/forecast`; `GET /analytics/forecast/production` |  |
| 107 | County-level mineral revenue reporting | built | `GET /revenue/county` |  |
| 108 | National mineral revenue dashboards | built | `GET /summary`; `GET /revenue/annual` |  |

## Artificial Intelligence and Intelligence Analytics

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 109 | National mineral intelligence AI | partial | `GET /analytics/decision-support` | explainable rules and statistics; there are no trained machine-learning models |
| 110 | Automated anomaly detection | built | `POST /intelligence/run` |  |
| 111 | Illegal mining risk prediction | built | `GET /analytics/illegal-mining-risk` | incident-density indicator, not a prediction about individuals |
| 112 | Mineral production forecasting | built | `GET /analytics/forecast/production` |  |
| 113 | Revenue leakage prediction | partial | `GET /revenue/leakage` | detects and quantifies gaps; there is no separate predictive model |
| 114 | Export fraud risk scoring | built | `GET /analytics/export-risk` |  |
| 115 | Mining company compliance scoring | built | `GET /analytics/compliance-scores` |  |
| 116 | Geological prospectivity intelligence | built | `GET /exploration/prospectivity`; `POST /modelval/runs` |  |
| 117 | Mineral demand forecasting | built | `GET /analytics/forecast/demand` |  |
| 118 | International mineral market intelligence | built | `GET /reports/market` |  |
| 119 | Mineral price forecasting | built | `GET /analytics/forecast/price` |  |
| 120 | Automated regulatory compliance analysis | partial | `GET /analytics/regulatory-check`; `POST /legal/readiness/seed` | rule identifiers are placeholders; the legal review workflow tracks the mapping but the legal team must supply it |
| 121 | AI-generated inspection reports | built | `POST /reports/inspection-draft` | queued as a DRAFT for human review |
| 122 | Natural-language querying of national mineral data | built | `POST /analytics/query` | deterministic intent parser, not a language model |
| 123 | AI-assisted investigation case prioritisation | built | `GET /analytics/priorities` |  |
| 124 | National mineral resource decision-support engine | built | `GET /analytics/decision-support` |  |

## Government Agency Integrations

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 125 | Kenya Revenue Authority (KRA) integration | sandbox | `POST /integrations/*/webhook` | simulated |
| 126 | National Treasury integration | sandbox | `POST /integrations/*/sync` | simulated |
| 127 | Ministry responsible for Mining integration | sandbox | `POST /integrations/*/sync` | generic exchange adapter; the ministry's real interface is not known |
| 128 | National Environment Management Authority (NEMA) integration | sandbox | `POST /integrations/*/sync`; `POST /integrations/*/webhook` | Simulated partner adapter: live use needs a data-sharing agreement, credentials and the agency's real API contract. |
| 129 | Kenya Ports Authority (KPA) integration | sandbox | `POST /integrations/*/sync`; `reg:port-cargo` | Simulated partner adapter: live use needs a data-sharing agreement, credentials and the agency's real API contract. |
| 130 | Kenya Revenue Authority Customs integration | sandbox | `POST /integrations/*/sync`; `POST /integrations/*/webhook` | Simulated partner adapter: live use needs a data-sharing agreement, credentials and the agency's real API contract. |
| 131 | Kenya National Bureau of Statistics (KNBS) integration | sandbox | `POST /integrations/*/sync`; `reg:economic-stats` | Simulated partner adapter: live use needs a data-sharing agreement, credentials and the agency's real API contract. |
| 132 | National Land Commission integration | sandbox | `POST /integrations/*/sync`; `POST /registry/overlaps` | land-overlap check; shares one adapter with the lands ministry |
| 133 | Ministry responsible for Lands integration | sandbox | `POST /integrations/*/sync` | shares the land adapter |
| 134 | County government integration | sandbox | `POST /integrations/*/sync` | Simulated partner adapter: live use needs a data-sharing agreement, credentials and the agency's real API contract. |
| 135 | Kenya National Highways Authority integration for relevant mineral transport corridors | sandbox | `POST /integrations/*/sync` | Simulated partner adapter: live use needs a data-sharing agreement, credentials and the agency's real API contract. |
| 136 | Kenya Bureau of Standards (KEBS) integration | sandbox | `POST /integrations/*/sync` | Simulated partner adapter: live use needs a data-sharing agreement, credentials and the agency's real API contract. |
| 137 | Government payment gateway integration | sandbox | `POST /integrations/*/webhook`; `POST /integrations/collection/simulate-payment` | signed collection webhook; simulator for sandbox |
| 138 | National government identity verification integration | sandbox | `POST /identity/verify` | sandbox applies a checksum only; live mode needs an agreement |
| 139 | Government document verification integration | sandbox | `POST /documents/verify` | verifies against KNARIS's own registers; a national document registry is not connected |
| 140 | Inter-agency intelligence exchange | sandbox | `POST /integrations/*/sync`; `reg:referrals`; `POST /referrals/*/send` | signed envelopes queued in an outbox |

## Environmental Protection and Climate Intelligence

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 141 | Environmental impact assessment registry | built | `reg:eia-registry` |  |
| 142 | Environmental licence management | built | `reg:environmental-licences` |  |
| 143 | Mining environmental compliance monitoring | built | `GET /environment/scores` |  |
| 144 | Water quality monitoring | built | `reg:env-monitoring` | kind = water |
| 145 | Air pollution monitoring | built | `reg:env-monitoring` | kind = air |
| 146 | Soil contamination monitoring | built | `reg:env-monitoring` | kind = soil |
| 147 | Mine waste management | built | `reg:mine-waste` |  |
| 148 | Tailings dam monitoring | built | `reg:tailings-dams`; `reg:tailings-readings` |  |
| 149 | Mine rehabilitation tracking | built | `reg:rehabilitation` |  |
| 150 | Environmental restoration cost estimation | built | `POST /environment/rehab-cost` | illustrative unit rates |
| 151 | Carbon emissions monitoring | built | `GET /environment/carbon-water` |  |
| 152 | Mining water consumption monitoring | built | `GET /environment/carbon-water` |  |
| 153 | Biodiversity impact monitoring | partial | `reg:env-monitoring` | field readings recorded; no remote-sensing biodiversity model |
| 154 | Environmental violation alerts | built | `POST /intelligence/run` |  |
| 155 | Environmental compliance scoring | built | `GET /environment/scores` |  |
| 156 | Climate risk assessment for mining operations | built | `GET /environment/climate-risk` | screening level, not an engineering assessment |

## National Mineral Transportation and Logistics

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 157 | Mineral transport permit management | built | `reg:transit-permits` |  |
| 158 | Registered mineral transporters | built | `reg:transporters` |  |
| 159 | Vehicle and transporter verification | built | `reg:vehicles`; `reg:transit-permits` | licence and vehicle checked when a permit is issued |
| 160 | GPS mineral shipment tracking | sandbox | `reg:gps-pings`; `POST /hw/ingest/positions` | shipment tracking with corridor, stop and silence alerts tested with simulated trackers; real trackers need a Traccar bridge |
| 161 | Digital transit permits | built | `reg:transit-permits` |  |
| 162 | Mineral cargo verification checkpoints | built | `reg:checkpoints` |  |
| 163 | Transport route monitoring | built | `GET /trace/transport` |  |
| 164 | Mineral shipment weight reconciliation | built | `POST /intelligence/run` |  |
| 165 | Transit permit expiry monitoring | built | `POST /intelligence/run` |  |
| 166 | Suspicious route deviation detection | built | `POST /intelligence/run` |  |
| 167 | Port mineral cargo reconciliation | built | `POST /intelligence/run` |  |
| 168 | Cross-border shipment verification | built | `POST /intelligence/run`; `reg:cross-border-movements` |  |
| 169 | Mineral transport cost analytics | built | `GET /trace/transport` |  |
| 170 | Digital delivery confirmation | built | `reg:delivery-confirmations` |  |

## National Mineral Market Intelligence

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 171 | International mineral prices dashboard | built | `reg:market-prices`; `GET /analytics/price-alerts` |  |
| 172 | Global mineral demand forecasting | built | `GET /analytics/forecast/demand` |  |
| 173 | Global mineral supply monitoring | built | `reg:global-supply-demand`; `POST /sim/supply-demand` |  |
| 174 | International mineral trade analytics | built | `GET /sim/trade-intel` |  |
| 175 | Mineral export destination analysis | built | `GET /sim/trade-intel` |  |
| 176 | Kenya's mineral export competitiveness index | built | `GET /analytics/competitiveness` | transparent composite index, not an international benchmark |
| 177 | Mineral market opportunity identification | built | `GET /exploration/investment-ranking`; `GET /analytics/market-structure` |  |
| 178 | International mining investment tracking | built | `reg:international-investments` |  |
| 179 | Mineral price fluctuation alerts | built | `GET /analytics/price-alerts` |  |
| 180 | Strategic mineral classification | built | `reg:mineral-classification` |  |
| 181 | Critical minerals monitoring | built | `GET /sim/security-risk` |  |
| 182 | Domestic mineral consumption analytics | built | `GET /analytics/market-structure` |  |
| 183 | Import substitution opportunity analysis | built | `GET /analytics/market-structure`; `reg:import-substitution` |  |
| 184 | Mineral value addition performance monitoring | built | `GET /analytics/market-structure`; `reg:value-addition-records` |  |

## Artisanal and Small-Scale Mining

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 185 | Artisanal miner registration | built | `reg:miners` |  |
| 186 | Mining cooperative registration | built | `reg:cooperatives` |  |
| 187 | Small-scale mining permits | built | `reg:asm-permits` |  |
| 188 | Digital miner identification | built | `reg:miners`; `POST /identity/verify` | the digital ID is the record reference |
| 189 | Artisanal mining site mapping | built | `reg:asm-sites`; `GET /geo/layers` |  |
| 190 | Daily production reporting | built | `reg:asm-daily-production`; `POST /field/sync` |  |
| 191 | Mineral buying centre registration | built | `reg:buying-centres` |  |
| 192 | Licensed mineral dealer management | built | `reg:dealers` |  |
| 193 | Artisanal mineral traceability | built | `reg:asm-purchases` |  |
| 194 | Occupational safety monitoring | partial | `reg:safety-reports`; `reg:accidents` | safety records reference licensed sites; artisanal sites sit in a separate register and are not yet linked |
| 195 | Training and certification records | built | `reg:training-records` |  |
| 196 | Formalisation progress dashboard | built | `GET /analytics/asm-dashboard` |  |
| 197 | Artisanal mining income analytics | built | `GET /analytics/asm-dashboard` |  |
| 198 | Community benefit monitoring | built | `reg:community-projects`; `GET /analytics/economic` |  |

## Investigations, Enforcement and Compliance

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 199 | Digital mining investigation management | built | `reg:violations`; `POST /audit-cases`; `GET /enforcement/dashboard` |  |
| 200 | Investigation case files | built | `POST /audit-cases`; `POST /audit-cases/*/advance` |  |
| 201 | Evidence management | built | `POST /evidence` |  |
| 202 | Digital evidence timestamps and integrity verification | built | `GET /evidence/*/verify` | hash anchored in the tamper-evident audit chain |
| 203 | Inspection scheduling | built | `reg:inspection-schedule` |  |
| 204 | Inspector assignment management | built | `reg:inspection-schedule`; `GET /field/assignments` |  |
| 205 | Violation tracking | built | `reg:violations` |  |
| 206 | Compliance notices | built | `reg:compliance-notices` |  |
| 207 | Penalty assessment records | built | `reg:penalties`; `POST /penalties/*/approve` | two-person rule |
| 208 | Licence suspension and cancellation workflow | built | `reg:licence-actions`; `POST /licence-actions/*/approve` | two-person rule |
| 209 | Enforcement action tracking | built | `reg:enforcement-actions` |  |
| 210 | Repeat-offender identification | built | `GET /enforcement/repeat-offenders` |  |
| 211 | Whistleblower reporting portal | built | `POST /public/whistleblower` |  |
| 212 | Protected confidential reporting | built | `GET /public/whistleblower/*` | no identity or IP address is stored; content protection at rest relies on the database platform |
| 213 | Investigation performance dashboard | built | `GET /enforcement/dashboard` |  |
| 214 | Inter-agency case referrals | built | `reg:referrals`; `POST /referrals/*/send` |  |

## National Mineral Investment and Economic Planning

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 215 | National mineral investment portal | built | `GET /public/investment` |  |
| 216 | Mining investment opportunity catalogue | built | `reg:investment-opportunities` |  |
| 217 | Mineral deposit investment profiles | built | `GET /exploration/investment-ranking`; `reg:deposits` |  |
| 218 | Mining project registration | built | `reg:mining-projects` |  |
| 219 | Mining project progress tracking | built | `reg:project-milestones` |  |
| 220 | Investor due diligence workspace | built | `reg:due-diligence-items` |  |
| 221 | Mineral infrastructure requirements assessment | built | `reg:infrastructure-needs`; `POST /sim/infrastructure` |  |
| 222 | Processing plant investment opportunities | built | `reg:investment-opportunities` |  |
| 223 | Mineral value addition investment analysis | built | `GET /analytics/market-structure`; `POST /sim/policy` |  |
| 224 | Employment creation analytics | built | `GET /analytics/economic` |  |
| 225 | Local content monitoring | built | `GET /analytics/economic` |  |
| 226 | Mining community development tracking | built | `reg:community-projects`; `GET /analytics/economic` |  |
| 227 | Mining sector GDP contribution analytics | built | `GET /analytics/economic` |  |
| 228 | National mineral development strategy dashboard | built | `GET /analytics/economic`; `reg:strategy-goals` |  |

## Public Transparency and Citizen Participation

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 229 | Public mineral resource map | built | `GET /public/map` |  |
| 230 | Public mining licence search | built | `GET /public/licences` |  |
| 231 | Public mining company registry | built | `GET /public/companies` |  |
| 232 | Public mineral production statistics | built | `GET /public/stats` |  |
| 233 | Public royalty revenue statistics | built | `GET /public/royalty` | small-group suppression applied |
| 234 | Public mining project register | built | `GET /public/projects` |  |
| 235 | Community environmental complaints portal | built | `POST /public/complaints` |  |
| 236 | Public mining compliance reports | built | `GET /public/compliance` | aggregate only; no operator is named |
| 237 | Public contract and concession disclosures, subject to applicable law | built | `GET /public/disclosures`; `GET /legal/pack` | only items marked public; with LEGAL_GATE on, publication needs an approved legal review |
| 238 | Public mineral export statistics | built | `GET /public/exports` |  |
| 239 | Community development expenditure reports | built | `GET /public/community` |  |
| 240 | Open-data API for approved public datasets | built | `GET /open/*` | API keys with scopes and quotas |

## National Command and Control Dashboard

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 241 | National mineral situation room | built | `GET /command/situation` |  |
| 242 | Real-time operational alerts | built | `GET /command/alerts` | the web app polls every 10 seconds; there is no server push |
| 243 | National mining activity map | built | `GET /geo/layers` |  |
| 244 | National production dashboard | built | `GET /summary`; `GET /analytics/ops-performance` |  |
| 245 | National mineral revenue dashboard | built | `GET /revenue/annual`; `GET /revenue/county` |  |
| 246 | National export dashboard | built | `GET /revenue/export-valuation`; `GET /sim/trade-intel` |  |
| 247 | National environmental risk dashboard | built | `GET /environment/scores`; `GET /geo/heatmap` |  |
| 248 | County mineral performance rankings | built | `GET /command/rankings` |  |
| 249 | Mining company performance rankings | built | `GET /command/rankings` |  |
| 250 | Strategic mineral availability dashboard | built | `GET /command/stockpiles` |  |
| 251 | National mineral stockpile monitoring | built | `GET /command/stockpiles` |  |
| 252 | Government decision-support reports | built | `GET /reports/executive`; `GET /reports/annual` |  |
| 253 | Emergency incident monitoring | built | `reg:emergencies` |  |
| 254 | Executive briefing generator | built | `GET /reports/executive` |  |

## Advanced Infrastructure and Cybersecurity

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 255 | PostgreSQL with PostGIS | partial | `file:services/api/migrations/003_postgis.pg.sql`; `doc:docs/INFRASTRUCTURE.md` | PostgreSQL supported; the PostGIS column is optional and spatial logic runs in application code |
| 256 | Distributed data architecture | partial | `doc:docs/INFRASTRUCTURE.md` | stateless API and gateway over a shared database (rate limits and sessions are shared); multi-node data distribution is not built |
| 257 | High-availability database cluster | infra | `doc:docs/INFRASTRUCTURE.md` | needs a managed HA PostgreSQL tier or a self-run cluster |
| 258 | Automated encrypted backups | built | `tool:tools/backup.py` | AES-256 encrypted export, round-trip tested; also use the database platform's point-in-time recovery |
| 259 | Disaster recovery infrastructure | infra | `doc:docs/INFRASTRUCTURE.md` | runbook and restore tooling provided; the standby environment is infrastructure |
| 260 | Multi-region or geographically separated backup | infra | `doc:docs/INFRASTRUCTURE.md` | needs a second region or provider |
| 261 | Centralised identity and access management | partial | `POST /admin/users`; `POST /admin/users/*/revoke-sessions` | central user administration, MFA and session revocation; SSO / OIDC federation is not built |
| 262 | Hardware security module (HSM) for cryptographic key protection | infra | `doc:docs/INFRASTRUCTURE.md` | needs an HSM or cloud KMS; not available in this software |
| 263 | Zero-trust security architecture | partial | `GET /admin/secrets-health` | every request is authenticated and authorised at two layers, with MFA and device revocation; network micro-segmentation is infrastructure |
| 264 | Centralised security information and event management (SIEM) | built | `GET /security/export`; `GET /security/alerts` | built-in event log, correlation rules and alerts; NDJSON export for an external SIEM |
| 265 | Intrusion detection and prevention | partial | `file:services/gateway/server.js` | application-layer signatures with blocking and alerting; network IPS is infrastructure |
| 266 | API security management | built | `POST /admin/api-keys` |  |
| 267 | Distributed rate limiting | built | `file:services/api/app/security.py` | counters held in the shared database so every instance sees the same totals |
| 268 | Secrets management | partial | `GET /admin/secrets-health` | environment-based secrets with health checks; integration with a managed vault is not built |
| 269 | Database encryption at rest | platform | `doc:docs/INFRASTRUCTURE.md` | provided by the database and hosting platforms; backups are additionally encrypted by the backup tool |
| 270 | Encryption in transit | platform | `doc:docs/INFRASTRUCTURE.md` | TLS provided by the hosting platforms; the gateway also sends HSTS |
| 271 | Immutable audit evidence storage | partial | `POST /admin/audit-checkpoint` | hash chain plus signed checkpoints; true write-once storage is infrastructure |
| 272 | Software supply-chain security | built | `tool:tools/sbom.py`; `file:.github/dependabot.yml`; `tool:tools/secret_scan.py` |  |
| 273 | Vulnerability scanning | built | `file:.github/workflows/ci.yml`; `file:.github/workflows/codeql.yml` | runs on GitHub on every push |
| 274 | Independent penetration testing | org | `doc:docs/INFRASTRUCTURE.md`; `tool:tools/security_selftest.py`; `GET /assurance/pack` | must be commissioned from an independent firm; scope checklist and an automated self-test provided |
| 275 | Disaster recovery exercises | org | `doc:docs/INFRASTRUCTURE.md`; `tool:tools/backup.py` | exercise runbook and restore tooling provided |
| 276 | Infrastructure monitoring | partial | `GET /security/health`; `GET /admin/secrets-health` | health checks built in; an external metrics and uptime stack is not included |
| 277 | Automated deployment and rollback | built | `file:deploy/deploy.py`; `file:deploy/rollback.bat` |  |
| 278 | Continuous integration and security testing | built | `file:.github/workflows/ci.yml` |  |

## Mobile Field Operations

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 279 | Android mining inspector application | partial | `file:apps/web/manifest.webmanifest` | installable web app (PWA) on Android; a native Android app is not built |
| 280 | Offline inspection capability | built | `POST /field/sync` | ui:Field app |
| 281 | Offline mineral production reporting | built | `POST /field/sync` | production_report records |
| 282 | GPS-tagged field evidence | built | `POST /field/sync` |  |
| 283 | Geotagged photographic evidence | built | `GET /inspections/*/photo` | compressed photo stored and checked against its SHA-256 fingerprint |
| 284 | Digital inspection signatures | built | `POST /field/sync` | each record is signed with a per-device key (tamper-evident); not a handwritten signature |
| 285 | Mobile licence verification | built | `GET /field/licence/*` |  |
| 286 | QR mineral batch scanning | built | `GET /field/batch/*` | camera scanning uses the browser BarcodeDetector API where available, otherwise manual entry |
| 287 | Digital inspection checklists | built | `GET /field/checklists` |  |
| 288 | Automatic data synchronisation | built | `POST /field/sync` |  |
| 289 | Inspector assignment management | built | `GET /field/assignments` |  |
| 290 | Field incident reporting | built | `reg:field-incidents`; `POST /field/sync` |  |
| 291 | Device registration and revocation | built | `POST /devices/register`; `POST /devices/*/revoke` |  |
| 292 | Encrypted local data storage | built | `file:apps/web/src/field.js` | AES-GCM with a PIN-derived key |

## Advanced Sovereign AI Infrastructure

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 293 | National mineral knowledge graph | built | `GET /analytics/graph` |  |
| 294 | Government-controlled AI inference infrastructure | infra | `file:services/api/app/llm.py`; `doc:docs/INFRASTRUCTURE.md`; `doc:docs/GOVERNMENT.md` | adapter built and wired by the government installer (LLM_BASE_URL, checked to be a private address); the government-controlled inference servers are infrastructure |
| 295 | Locally hosted language models | partial | `file:services/api/app/llm.py` | adapter tested against a stub server; hosting an actual model is infrastructure |
| 296 | AI-assisted national mineral research | partial | `POST /analytics/query`; `GET /reports/market` | deterministic query and reports; there is no language-model research assistant |
| 297 | Multi-agent intelligence architecture | built | `POST /ai/run` | deterministic analyser agents with an orchestrator and a review queue |
| 298 | Automated data quality monitoring | built | `GET /analytics/data-quality` |  |
| 299 | Cross-agency mineral intelligence analysis | sandbox | `GET /analytics/graph`; `POST /integrations/*/sync`; `POST /connectors/run/*` | analysis spans agency data that is simulated until live links exist |
| 300 | AI-generated national resource forecasts | built | `GET /analytics/forecast/production`; `GET /intelligence/forecast` |  |
| 301 | AI-assisted policy impact simulations | built | `POST /sim/policy` | elasticities are analyst-supplied placeholders |
| 302 | Automated mineral market intelligence reports | built | `GET /reports/market` |  |
| 303 | AI decision explanation and evidence citations | built | `GET /ai/outputs` | every AI output carries citations to records |
| 304 | Model performance monitoring | built | `GET /ai/models/performance` | precision measured from officer review dispositions |
| 305 | AI model version management | built | `reg:model-registry`; `POST /ai/models/*/approve`; `POST /ai/models/*/validate` |  |
| 306 | Human approval workflows | built | `POST /ai/outputs/*/review` | four-eyes approval |
| 307 | AI output auditing | built | `GET /ai/audit` |  |
| 308 | AI security and adversarial testing | built | `GET /ai/adversarial-selftest` | prompt-injection, SQL-injection and data-poisoning cases |
| 309 | Strict separation between AI recommendations and legally authorised government actions | built | `POST /ai/outputs/*/review`; `POST /legal/reviews/*/approve`; `file:services/api/tests/test_platform.py` | AI content cannot be filed as a record; legal actions need a named officer and a second approver |

## Additional Advanced National Resource Capabilities

| # | Capability | Status | Delivered by | Note |
|---|---|---|---|---|
| 310 | National mineral digital twin | built | `GET /sim/twin` | aggregate flow model of the sector, not an asset-level twin |
| 311 | Three-dimensional national mineral resource model | built | `GET /geo/3d` |  |
| 312 | Mineral deposit depletion simulation | built | `GET /exploration/depletion` |  |
| 313 | National mineral supply and demand simulator | built | `POST /sim/supply-demand` |  |
| 314 | Mining infrastructure planning simulator | built | `POST /sim/infrastructure` |  |
| 315 | Mineral processing efficiency simulator | built | `POST /sim/processing` |  |
| 316 | National mineral revenue scenario modelling | built | `POST /sim/revenue` |  |
| 317 | Mining policy impact simulator | built | `POST /sim/policy` |  |
| 318 | Strategic mineral reserve planning | built | `POST /sim/reserve-plan` |  |
| 319 | National mineral security risk assessment | built | `GET /sim/security-risk` |  |
| 320 | Cross-border mineral trade intelligence | built | `GET /sim/trade-intel` |  |
| 321 | Regional East African mineral intelligence exchange | sandbox | `GET /sim/eac-dataset`; `POST /integrations/*/sync` | signed aggregated dataset; partner endpoints are simulated |
| 322 | Historical mineral production forecasting | built | `GET /analytics/forecast/production` |  |
| 323 | Automated annual mineral sector reports | built | `GET /reports/annual` |  |
| 324 | National mineral resource valuation engine | built | `POST /sim/valuation` | screening valuation, not a JORC / NI 43-101 valuation |
