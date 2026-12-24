"""Declarative registers (KNARIS 2.0). Each becomes a table + REST endpoints + policy + audit + web form automatically.
Field notation: name  name!(required)  name:n(number) :d(date) :u(unit) :l(long text) :@register(reference) :e(a|b|c)(enum)."""
from .roles import *  # noqa: F401,F403


def F(tok):
    req = tok.endswith("!")
    name, _, t = tok.rstrip("!").partition(":")
    typ = {"": "text", "n": "num", "d": "date", "u": "unit", "l": "long"}.get(t)
    if typ is None:
        typ = "ref:" + t[1:] if t.startswith("@") else "enum:" + t[2:-1] if t.startswith("e(") else "text"
    return [name, typ, 1 if req else 0]


REGISTERS = {}


def R(key, prefix, title, group, w, fields, r=None, extra=(), status0="SUBMITTED", note="", county=False, op=False):
    f = [F(t) for t in fields]
    REGISTERS[key] = dict(table=key.replace("-", "_"), prefix=prefix, title=title, group=group, w=set(w), f=f, r=r if r is not None else ["*"], extra=list(extra),
                          status0=status0, note=note, county=county or any(x[0] == "county" for x in f), op=op or any(x[0] == "operator_id" for x in f), gen=True)


G1, G2, G3, G4, G5, G6, G7, G8, G9, G10, G11, G12 = ("Exploration & geology", "Mining operations", "Processing", "Traceability", "Revenue", "Transport", "Environment",
                                                    "Market & economy", "Investment", "Artisanal mining", "Enforcement", "Strategy & planning")
S = sorted(STAFF)
# ---- Exploration & geology / national mineral registry
R("deposits", "KN-DEP", "Mineral deposits", G1, GEO, ["name!", "mineral!", "county", "lat:n", "lon:n", "deposit_type", "stage:e(known|prospect|developing|producing|depleted)", "description:l"], r=S, note="National mineral deposits database and occurrence mapping.")
R("resource-estimates", "KN-RES", "Resource & reserve classification", G1, GEO, ["deposit_id:@deposits!", "category:e(measured|indicated|inferred|proven|probable)!", "tonnage_t:n!", "grade:n", "grade_unit", "density:n", "basis:l", "estimated_on:d"], r=S, note="Measured / indicated / inferred classification of each estimate.")
R("geological-surveys", "KN-GSV", "Geological surveys", G1, GEO, ["title!", "county", "survey_type", "year:n", "agency", "summary:l", "data_uri"], r=S)
R("exploration-activities", "KN-EXA", "Exploration history", G1, GEO, ["licence_id:@licences", "deposit_id:@deposits", "activity!", "year:n", "operator_name", "result:l", "spend_kes:n"], r=S)
R("drill-holes", "KN-DH", "Drill holes", G1, GEO, ["deposit_id:@deposits!", "hole_id!", "lat:n", "lon:n", "collar_elev:n", "depth_m:n!", "azimuth:n", "dip:n"], r=S)
R("drill-intervals", "KN-DI", "Drill intervals", G1, GEO, ["hole_id:@drill-holes!", "from_m:n!", "to_m:n!", "lithology", "grade:n", "unit"], r=S)
R("core-samples", "KN-CORE", "Core sample tracking", G1, GEO | {"laboratory_officer"}, ["hole_id:@drill-holes!", "from_m:n", "to_m:n", "box_no", "storage_location", "state:e(stored|assayed|dispatched|destroyed)", "custody_note"], r=S)
R("geochemical-samples", "KN-GCH", "Geochemical analysis", G1, GEO | {"laboratory_officer"}, ["deposit_id:@deposits", "lat:n", "lon:n", "element!", "value:n!", "unit", "lab", "sampled_on:d"], r=S)
R("geophysical-surveys", "KN-GPH", "Geophysical surveys", G1, GEO, ["title!", "method!", "county", "lat:n", "lon:n", "anomaly_score:n", "summary:l", "data_uri"], r=S)
R("discovery-reports", "KN-DSC", "Mineral discovery reports", G1, GEO | {"company_admin"}, ["title!", "mineral!", "county", "lat:n", "lon:n", "reported_by", "details:l"], r=S)
R("prospecting-licences", "KN-PRL", "Prospecting licences", G1, REG, ["operator_id:@operators!", "mineral", "county", "area_ha:n", "valid_from:d", "valid_to:d"])
R("ownership-records", "KN-OWN", "Beneficial ownership", G1, REG, ["operator_id:@operators!", "owner_name!", "owner_id_no", "share_pct:n!", "ownership_type:e(direct|indirect|trust|nominee)", "pep:e(yes|no|unknown)", "effective_from:d"], r=S)
R("concession-history", "KN-CNH", "Concession ownership history", G1, REG, ["licence_id:@licences!", "event:e(granted|transferred|renewed|suspended|cancelled)!", "from_party", "to_party", "event_date:d", "note"], r=S)
R("illegal-mining-locations", "KN-ILM", "Illegal mining locations", G1, ENV | INV | {"inspector"}, ["county!", "lat:n!", "lon:n!", "mineral", "source:e(inspection|satellite|tip|patrol)", "severity:e(low|medium|high)", "notes:l"], r=S, status0="OPEN")
R("historical-production", "KN-HPR", "Historical production", G1, REG, ["mineral!", "year:n!", "county", "quantity:n!", "unit:u", "source"], r=S)
R("market-prices", "KN-MPR", "Mineral market prices", G8, FIN | {"geologist"}, ["mineral!", "as_of:d!", "price:n!", "price_unit", "currency", "source", "kind:e(domestic|international)"])
R("env-compliance-registry", "KN-ECR", "Environmental compliance registry", G7, ENV, ["operator_id:@operators!", "licence_id:@licences", "requirement!", "due_on:d", "state:e(open|met|overdue|waived)"], r=S)
# ---- Mining operations
R("equipment", "KN-EQ", "Mining equipment", G2, OPS, ["operator_id:@operators", "site_id:@sites", "type!", "make", "serial!", "reg_no"])
R("equipment-hours", "KN-EQH", "Equipment operating hours", G2, OPS, ["equipment_id:@equipment!", "date:d!", "hours:n!", "fuel_l:n"])
R("equipment-pings", "KN-EQP", "Equipment GPS tracking", G2, OPS, ["equipment_id:@equipment!", "lat:n!", "lon:n!", "ts"])
R("safety-reports", "KN-SAF", "Safety reports", G2, OPS | {"inspector"}, ["site_id:@sites!", "category:e(hazard|near_miss|inspection|toolbox)", "description:l!", "severity:e(low|medium|high)"], county=True)
R("accidents", "KN-ACC", "Mining accidents", G2, OPS | {"inspector"}, ["site_id:@sites!", "occurred_on:d!", "severity:e(minor|serious|fatal)!", "injured:n", "fatalities:n", "cause", "description:l!"], county=True)
R("workers", "KN-WRK", "Worker & contractor compliance", G2, OPS, ["operator_id:@operators", "name!", "id_no", "role", "contractor", "medical_cert_expiry:d", "safety_cert_expiry:d"])
# ---- Processing
R("processing-plants", "KN-PLT", "Processing plants", G3, REG | {"company_admin"}, ["operator_id:@operators!", "name!", "county", "plant_type:e(crusher|concentrator|refinery|smelter|other)!", "capacity_t_per_day:n", "licence_no", "licence_valid_to:d", "lat:n", "lon:n"])
R("ore-intake", "KN-OIN", "Raw ore intake", G3, OPS, ["plant_id:@processing-plants!", "consignment_id:@consignments", "quantity:n!", "unit:u!", "grade:n", "received_on:d"], note="Intake at a plant without a valid processing licence is flagged EXCEPTION.")
R("concentrate-production", "KN-CNC", "Concentrate production", G3, OPS, ["plant_id:@processing-plants!", "product!", "quantity:n!", "unit:u!", "grade:n", "produced_on:d"])
R("refinery-runs", "KN-REF", "Refinery & smelting runs", G3, OPS, ["plant_id:@processing-plants!", "run_type:e(refining|smelting)!", "input_qty:n!", "output_qty:n!", "unit:u!", "purity_pct:n", "run_date:d"], note="Recovery = output / input; purity verified against the assay.")
R("stockpiles", "KN-STK", "Mineral stockpiles", G3, OPS, ["operator_id:@operators", "location!", "product!", "quantity:n!", "unit:u!", "as_of:d"])
R("finished-products", "KN-FIN", "Finished mineral products", G3, OPS, ["plant_id:@processing-plants!", "product!", "purity_pct:n", "quantity:n", "unit:u", "batch_code", "standard_ref"])
R("industrial-consumption", "KN-ICN", "Industrial mineral consumption", G3, REG | {"executive"}, ["sector!", "mineral!", "year:n", "quantity:n", "unit:u", "source"])
R("transformation-records", "KN-TRF", "Mineral transformation tracking", G3, OPS, ["plant_id:@processing-plants", "input_product!", "output_product!", "input_qty:n", "output_qty:n", "unit:u", "note"])
# ---- Traceability
R("warehouses", "KN-WH", "Warehouses", G4, OPS, ["operator_id:@operators", "name!", "county", "capacity_t:n", "licence_no"])
R("custody-events", "KN-CUS", "Chain-of-custody events", G4, OPS | {"transport_officer"}, ["batch_id:@extraction-batches!", "stage:e(mine|warehouse|plant|export|domestic)!", "from_party", "to_party", "location", "quantity:n", "unit:u", "doc_ref"], note="Mine -> warehouse -> plant -> export hand-overs.")
R("ownership-transfers", "KN-OTR", "Mineral ownership transfers", G4, OPS, ["batch_id:@extraction-batches!", "from_party!", "to_party!", "quantity:n", "unit:u", "transfer_date:d", "price:n", "doc_ref"])
R("cross-border-movements", "KN-XBM", "Cross-border movements", G4, TRANS, ["consignment_id:@consignments!", "border_post!", "direction:e(export|import|transit)!", "country", "crossed_on:d", "quantity:n", "unit:u", "customs_ref"])
# ---- Revenue
R("licence-fees", "KN-FEE", "Licence fees", G5, FIN, ["licence_id:@licences!", "fee_type!", "amount_kes:n!", "due_on:d", "paid_kes:n"], status0="UNPAID", note="Paid only through a signed collection confirmation (fee_ref).")
# ---- Transport
R("transporters", "KN-TRN", "Registered transporters", G6, {"transport_officer", "mining_officer"}, ["name!", "reg_no!", "licence_valid_to:d", "county", "contact"])
R("vehicles", "KN-VEH", "Vehicles", G6, {"transport_officer", "mining_officer"}, ["transporter_id:@transporters!", "reg_no!", "vehicle_type", "capacity_t:n", "verified:e(yes|no)"])
R("transit-permits", "KN-TPM", "Digital transit permits", G6, TRANS, ["consignment_id:@consignments!", "transporter_id:@transporters!", "vehicle_id:@vehicles!", "route!", "origin", "destination", "issued_on:d", "valid_to:d!", "cost_kes:n"], extra=["permit_code"], note="Route = waypoints 'lat,lon; lat,lon; ...'. Transporter licence and vehicle are verified at issue.")
R("gps-pings", "KN-GPS", "Shipment GPS tracking", G6, TRANS, ["permit_id:@transit-permits!", "lat:n!", "lon:n!", "ts"])
R("checkpoints", "KN-CHK", "Cargo verification checkpoints", G6, {"transport_officer", "mining_officer"}, ["permit_id:@transit-permits!", "checkpoint!", "lat:n", "lon:n", "verified_weight:n", "unit:u", "result:e(pass|discrepancy|fail)", "note"])
R("delivery-confirmations", "KN-DLV", "Delivery confirmations", G6, TRANS, ["permit_id:@transit-permits!", "received_by!", "received_weight:n", "unit:u", "received_on:d", "note"])
R("port-cargo", "KN-PRT", "Port cargo (KPA)", G6, {"transport_officer", "mining_officer"}, ["export_id:@export-declarations!", "port", "cargo_weight:n", "unit:u", "loaded_on:d", "vessel", "kpa_ref"])
# ---- Environment
R("eia-registry", "KN-EIA", "Environmental impact assessments", G7, ENV, ["operator_id:@operators!", "project_name!", "eia_no", "eia_status:e(submitted|approved|conditional|rejected)", "approved_on:d", "conditions:l", "nema_ref"])
R("environmental-licences", "KN-ENL", "Environmental licences", G7, ENV, ["operator_id:@operators!", "licence_no!", "issued_on:d", "valid_to:d!", "conditions:l"])
R("env-limits", "KN-LIM", "Environmental limits", G7, ENV, ["kind:e(water|air|soil|emissions|water_use|biodiversity)!", "parameter!", "max_value:n!", "unit!", "standard"], r=S)
R("env-monitoring", "KN-MON", "Environmental monitoring readings", G7, ENV | {"company_admin", "inspector"}, ["site_id:@sites!", "kind:e(water|air|soil|emissions|water_use|biodiversity)!", "parameter!", "value:n!", "unit!", "measured_on:d"], county=True, note="Readings above the configured limit raise an EXCEPTION and a violation alert.")
R("mine-waste", "KN-WST", "Mine waste management", G7, ENV | {"company_admin"}, ["site_id:@sites!", "waste_type!", "quantity_t:n", "disposal_method", "location", "reported_on:d"], county=True)
R("tailings-dams", "KN-TDM", "Tailings dams", G7, ENV | {"company_admin"}, ["site_id:@sites!", "name!", "capacity_m3:n", "current_volume_m3:n", "freeboard_m:n", "last_inspection:d"], county=True)
R("tailings-readings", "KN-TRD", "Tailings dam monitoring", G7, ENV | {"company_admin"}, ["dam_id:@tailings-dams!", "freeboard_m:n!", "seepage_lps:n", "piezometer_kpa:n", "read_on:d"], note="Freeboard below 1.0 m (or 15% of height) is flagged.")
R("rehabilitation", "KN-REH", "Mine rehabilitation tracking", G7, ENV | {"company_admin"}, ["site_id:@sites!", "area_ha:n!", "planned_cost_kes:n", "spent_kes:n", "bond_kes:n", "progress_pct:n", "year:n"], county=True)
R("county-hazards", "KN-HAZ", "County climate hazards", G7, ENV, ["county!", "flood:n", "drought:n", "heat:n", "landslide:n", "source"], r=S, note="Hazard indices 0-1 supplied by the climate authority; used for site climate-risk scoring.")
R("complaints", "KN-CMP", "Community environmental complaints", G7, ENV | INV, ["county!", "category!", "description:l!", "contact"], r=S, status0="RECEIVED", note="Citizens file these anonymously from the public portal.")
R("imagery-observations", "KN-IMG", "Satellite / imagery time series", G7, ENV | GEO, ["licence_id:@licences", "site_id:@sites", "obs_date:d!", "metric:e(ndvi|turbidity|excavated_area_ha|builtup_ha)!", "value:n!", "source"], r=S, note="Feeds vegetation-loss, mine-expansion, water-contamination and rehabilitation checks.")
R("drone-surveys", "KN-DRN", "Drone imagery", G7, ENV | GEO | {"inspector"}, ["site_id:@sites", "licence_id:@licences", "flown_on:d!", "provider", "uri", "sha256", "area_ha:n"], r=S)
# ---- Market & economy
R("global-supply-demand", "KN-GSD", "Global supply & demand", G8, {"revenue_officer", "mining_officer", "executive"}, ["mineral!", "year:n!", "region", "supply_t:n", "demand_t:n", "source"], r=S)
R("trade-flows", "KN-TFL", "International trade flows", G8, {"revenue_officer", "mining_officer", "executive"}, ["mineral!", "year:n", "partner_country!", "flow:e(export|import)!", "value_usd:n", "qty_t:n", "source"], r=S)
R("mineral-classification", "KN-CLS", "Strategic & critical minerals", G8, {"mining_officer", "executive", "platform_admin"}, ["mineral!", "class:e(strategic|critical|industrial|precious|gem)!", "rationale:l"], r=S)
R("value-addition-records", "KN-VAL", "Value-addition performance", G8, {"mining_officer", "executive"}, ["mineral!", "year:n", "raw_export_t:n", "processed_t:n", "value_added_kes:n"], r=S)
R("import-substitution", "KN-IMP", "Import-substitution opportunities", G8, {"mining_officer", "executive"}, ["product!", "annual_import_usd:n", "domestic_capacity_t:n", "opportunity:l"], r=S)
R("international-investments", "KN-IIV", "International mining investment", G8, {"mining_officer", "executive"}, ["investor!", "country", "mineral", "project", "amount_usd:n", "year:n"], r=S)
R("economic-stats", "KN-KNB", "Economic statistics (KNBS)", G8, {"mining_officer", "executive", "revenue_officer"}, ["year:n!", "gdp_kes:n", "mining_gdp_kes:n", "source"], r=S)
# ---- Investment & planning
R("investment-opportunities", "KN-OPP", "Investment opportunities", G9, {"mining_officer", "executive"}, ["title!", "mineral", "county", "description:l", "stage", "min_investment_usd:n", "contact", "public:e(yes|no)"], note="Items marked public appear on the public investment portal.")
R("mining-projects", "KN-PRJ", "Mining projects", G9, OPS, ["operator_id:@operators", "name!", "mineral", "county", "stage:e(exploration|feasibility|construction|operating|closure)!", "capex_usd:n", "jobs_planned:n", "start_date:d", "progress_pct:n"])
R("project-milestones", "KN-MIL", "Project progress milestones", G9, OPS, ["project_id:@mining-projects!", "milestone!", "due_on:d", "done_on:d", "note"])
R("due-diligence-items", "KN-DDI", "Investor due-diligence workspace", G9, {"mining_officer", "executive", "company_admin"}, ["project_id:@mining-projects!", "item!", "dd_state:e(open|received|verified|flagged)", "doc_ref", "note"])
R("infrastructure-needs", "KN-INF", "Infrastructure requirements", G9, {"mining_officer", "executive", "company_admin"}, ["project_id:@mining-projects!", "need:e(road|power|water|rail|port|other)!", "description:l", "est_cost_usd:n"])
R("employment-records", "KN-EMP", "Employment creation", G9, OPS, ["operator_id:@operators", "project_id:@mining-projects", "year:n!", "local_jobs:n", "foreign_jobs:n", "women_pct:n"])
R("local-content", "KN-LCT", "Local content monitoring", G9, OPS, ["operator_id:@operators", "year:n", "local_procurement_kes:n", "total_procurement_kes:n", "local_hires_pct:n"])
R("community-projects", "KN-COM", "Community development & expenditure", G9, OPS, ["operator_id:@operators", "county!", "title!", "category", "budget_kes:n", "spent_kes:n", "beneficiaries:n", "year:n"], note="Expenditure reports are published to the public portal.")
R("strategy-goals", "KN-GOL", "National mineral strategy goals", G12, {"executive", "mining_officer"}, ["goal!", "metric!", "baseline:n", "target:n!", "current:n", "year:n"], r=S)
R("strategic-reserves", "KN-SRV", "Strategic mineral reserves", G12, {"executive", "mining_officer"}, ["mineral!", "target_t:n!", "current_t:n!", "location", "as_of:d"], r=S)
R("emergencies", "KN-EMG", "Emergency incidents", G12, {"mining_officer", "environment_officer", "inspector", "executive"}, ["kind!", "county", "lat:n", "lon:n", "severity:e(low|medium|high|critical)!", "description:l!"], r=S, status0="OPEN")
R("policy-scenarios", "KN-SCN", "Saved policy scenarios", G12, {"executive", "mining_officer", "revenue_officer"}, ["name!", "kind!", "params:l", "result:l"], r=S)
R("disclosures", "KN-DIS", "Contract & concession disclosures", G12, {"mining_officer", "platform_admin"}, ["licence_id:@licences", "title!", "summary:l", "doc_uri", "public:e(yes|no)"], note="Published only where marked public and permitted by law.")
# ---- Artisanal & small-scale mining
R("cooperatives", "KN-COP", "Mining cooperatives", G10, ASM, ["name!", "county!", "reg_no", "members:n", "chair"])
R("miners", "KN-MNR", "Artisanal miners (digital ID)", G10, ASM, ["full_name!", "id_no!", "county!", "phone", "cooperative_id:@cooperatives"], r=S, note="The record reference is the miner's digital ID.")
R("asm-permits", "KN-ASP", "Small-scale mining permits", G10, ASM, ["miner_id:@miners", "cooperative_id:@cooperatives", "mineral", "county", "valid_from:d", "valid_to:d"], r=S)
R("asm-sites", "KN-ASS", "Artisanal mining sites", G10, ASM, ["cooperative_id:@cooperatives", "name!", "county", "lat:n", "lon:n", "mineral"], r=S)
R("asm-daily-production", "KN-ADP", "Daily production reports (ASM)", G10, ASM | {"inspector"}, ["miner_id:@miners", "site_id:@asm-sites", "date:d!", "mineral!", "quantity:n!", "unit:u!"], r=S)
R("buying-centres", "KN-BUY", "Mineral buying centres", G10, ASM, ["name!", "county!", "licence_no", "lat:n", "lon:n", "valid_to:d"], r=S)
R("dealers", "KN-DLR", "Licensed mineral dealers", G10, ASM, ["name!", "licence_no!", "county", "valid_to:d", "buying_centre_id:@buying-centres"], r=S)
R("asm-purchases", "KN-APU", "Dealer purchases (ASM traceability)", G10, ASM, ["dealer_id:@dealers!", "miner_id:@miners", "mineral!", "quantity:n!", "unit:u!", "price_kes:n", "date:d"], r=S)
R("training-records", "KN-TRC", "Training & certification", G10, ASM | OPS, ["person_name!", "person_id", "course!", "issuer", "completed_on:d", "valid_to:d", "miner_id:@miners"])
R("asm-income", "KN-INC", "Artisanal income analytics", G10, ASM, ["miner_id:@miners", "month!", "income_kes:n!", "expenses_kes:n"], r=S)
# ---- Enforcement
R("inspection-schedule", "KN-SCH", "Inspection scheduling & assignment", G11, {"mining_officer", "platform_admin"}, ["site_id:@sites!", "inspector!", "scheduled_for:d!", "purpose", "sched_state:e(scheduled|done|missed|cancelled)"], county=True, r=["*"], note="Inspectors see their own assignments in the field app.")
R("violations", "KN-VIO", "Violation tracking", G11, INV | {"environment_officer"}, ["operator_id:@operators!", "site_id:@sites", "category!", "description:l!", "severity:e(low|medium|high)", "detected_on:d", "signal_ref"], r=S)
R("compliance-notices", "KN-NTC", "Compliance notices", G11, INV, ["violation_id:@violations!", "notice_text:l!", "issued_on:d", "response_due:d"], r=S)
R("penalties", "KN-PEN", "Penalty assessment records", G11, INV | {"revenue_officer"}, ["violation_id:@violations!", "legal_basis!", "amount_kes:n", "rationale:l!"], r=S, extra=["approved_by", "approved_at"], status0="PROPOSED", note="A penalty is PROPOSED here and only takes effect when a DIFFERENT authorised officer approves it.")
R("licence-actions", "KN-LAC", "Licence suspension & cancellation", G11, INV | {"mining_officer"}, ["licence_id:@licences!", "action:e(suspend|reinstate|cancel)!", "reason:l!", "legal_basis!"], r=S, extra=["approved_by", "approved_at"], status0="REQUESTED", note="Two-person rule: a different officer must approve before the licence status changes.")
R("enforcement-actions", "KN-ENF", "Enforcement action tracking", G11, INV, ["violation_id:@violations", "action_type!", "action_date:d", "outcome"], r=S)
R("referrals", "KN-RFL", "Inter-agency case referrals", G11, INV, ["case_ref", "agency!", "reason:l!", "reference"], r=S, status0="DRAFT")
R("field-incidents", "KN-FLD", "Field incident reports", G11, {"inspector", "mining_officer", "company_admin"}, ["site_id:@sites", "category!", "description:l!", "lat:n", "lon:n", "severity:e(low|medium|high)"], county=True, extra=["client_id"])
R("checklist-templates", "KN-CLT", "Digital inspection checklists", G11, {"mining_officer", "platform_admin"}, ["name!", "items:l!", "version"], extra=[])
R("model-registry", "KN-MDL", "AI model registry", G12, {"platform_admin", "mining_officer"}, ["name!", "version!", "purpose", "owner", "metrics:l"], r=S, extra=["approved_by"], status0="CANDIDATE")


def build():
    return REGISTERS
