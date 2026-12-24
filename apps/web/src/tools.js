// Tool pages: every analytics, simulator, exploration, environment, revenue-protection, report and enforcement endpoint with a form and a generic result view.
(function () {
  var K = window.K, T = K.toolPage;
  var M = { name: "mineral", label: "Mineral", def: "titanium" };
  var G = function (title, path, params, note, extra) { return Object.assign({ title: title, path: path, params: params || [], note: note }, extra || {}); };
  var P = function (title, path, params, note, extra) { return Object.assign({ title: title, method: "POST", path: path, params: params || [], note: note }, extra || {}); };
  var num = function (name, label, def) { return { name: name, label: label, type: "number", def: def }; };

  K.pages.analytics = T("Analytics & scoring", "Explainable scores and estimates for human officers. Nothing here is a legal finding.", [
    G("Operator compliance scores", "/analytics/compliance-scores", [], "Score breakdown shows exactly which factors earned or lost points.", { auto: true }),
    G("Export fraud-risk screening", "/analytics/export-risk", [], "Prioritises review; it is not evidence of fraud."),
    G("Illegal-mining risk heat (indicator)", "/analytics/illegal-mining-risk"),
    G("Production forecast (ESTIMATE)", "/analytics/forecast/production", [{ name: "mineral", label: "Mineral (optional)" }]),
    G("Price forecast (ESTIMATE)", "/analytics/forecast/price", [Object.assign({ required: true }, M)]),
    G("Demand forecast (ESTIMATE)", "/analytics/forecast/demand", [Object.assign({ required: true }, M)]),
    G("Price alerts", "/analytics/price-alerts", [num("threshold", "Threshold (fraction)", 0.15)]),
    G("Case & signal priorities", "/analytics/priorities"),
    G("Decision support", "/analytics/decision-support", [], "Recommendations need a decision by an authorised officer."),
    G("Regulatory compliance check", "/analytics/regulatory-check", [{ name: "operator", label: "Operator reference", required: true, def: "KN-CO-000001" }], "Rule identifiers are placeholders pending the legal mapping."),
    G("Data quality monitor", "/analytics/data-quality"),
    G("Mine operational performance", "/analytics/ops-performance"),
    G("Processing plant analytics", "/processing/analytics", [], "Recovery, losses, purity and capacity utilisation."),
    G("Market structure & import substitution", "/analytics/market-structure"),
    G("Economic contribution & local content", "/analytics/economic"),
    G("Artisanal mining formalisation", "/analytics/asm-dashboard"),
    G("Export competitiveness index", "/analytics/competitiveness", [], "A transparent composite, not an international benchmark.")]);

  K.pages.simulators = T("Simulators & strategic models", "Every result lists its assumptions and is labelled SCENARIO or ESTIMATE. These are planning aids, not predictions.", [
    P("Supply & demand simulator", "/sim/supply-demand", [Object.assign({ required: true }, M), num("years", "Years", 5), num("demand_growth", "Demand growth", 0.04), num("supply_growth", "Supply growth", 0.02), num("supply_shock_pct", "Year-1 supply shock %", 0)]),
    P("Revenue scenario model", "/sim/revenue", [Object.assign({ required: true }, M), num("production_kg", "Production kg (blank = recorded)"), { name: "scenarios", label: "Scenarios (JSON)", json: true, def: '[{"name":"price -20%","price_change":-0.2},{"name":"rate +2pts","rate_change":0.02}]' }]),
    P("Policy impact simulator", "/sim/policy", [Object.assign({ required: true }, M), { name: "policy", label: "Policy", required: true, options: ["royalty_rate_change", "raw_export_ban", "value_addition_incentive"], def: "royalty_rate_change" }, num("rate_change", "Rate change", 0.02), num("volume_elasticity", "Volume elasticity", -0.4)], "Elasticities are placeholders; replace with evidence."),
    P("Processing efficiency simulator", "/sim/processing", [num("recovery_gain_pts", "Recovery gain (points)", 2), num("value_per_kg", "Value per kg", 40)]),
    P("Infrastructure planning simulator", "/sim/infrastructure", [{ name: "corridors", label: "Corridors (JSON)", json: true, def: '[{"name":"Port road","capacity_t_per_year":50000,"flow_t_per_year":42000}]' }, num("flow_growth", "Flow growth", 0.08)]),
    P("Strategic reserve planning", "/sim/reserve-plan", [Object.assign({ required: true }, M), num("months", "Months to close the gap", 24)]),
    P("Resource valuation engine", "/sim/valuation", [num("tonnage_t", "Tonnage (t)", 1000000), num("grade_pct", "Grade %", 1), num("price_per_kg", "Price per kg", 100), num("recovery_pct", "Recovery %", 85), num("annual_ore_t", "Annual ore (t)", 100000), num("opex_per_t", "Opex per t", 300), num("capex", "Capex", 100000000), num("discount_rate", "Discount rate", 0.1)], "Screening valuation, not a JORC / NI 43-101 valuation."),
    P("Digital twin: what-if", "/sim/twin-step", [Object.assign({ required: true }, M), num("months", "Months", 6), num("price_change", "Price change", 0), num("volume_change", "Volume change", 0)]),
    G("Digital twin: current state", "/sim/twin", [], "Aggregate flow model of the sector.", { auto: true }),
    G("Mineral security risk assessment", "/sim/security-risk"),
    G("Cross-border trade intelligence", "/sim/trade-intel", [{ name: "mineral", label: "Mineral (optional)" }]),
    G("Regional exchange dataset (signed)", "/sim/eac-dataset", [], "Aggregated and small-group-suppressed; HMAC-signed for the partner.")]);

  K.pages.exploration = T("Exploration intelligence", "Heuristic, evidence-weighted aids for planning. They are not validated geological predictions.", [
    G("Prospectivity map (top cells)", "/exploration/prospectivity", [{ name: "mineral", label: "Mineral", def: "titanium" }, num("top", "Cells to return", 10)], "", { auto: true }),
    P("Deposit probability at a point", "/exploration/probability", [num("lat", "Latitude", -4.28), num("lon", "Longitude", 39.55), { name: "mineral", label: "Mineral", def: "titanium" }]),
    P("Reserve estimator", "/exploration/reserve-estimate", [num("area_ha", "Area (ha)", 10), num("thickness_m", "Thickness (m)", 5), num("density_t_m3", "Density (t/m³)", 2.5), num("grade_pct", "Grade %", 2), num("recovery_pct", "Recovery %", 85), num("drill_spacing_m", "Drill spacing (m)", 80)], "A competent person must classify real estimates."),
    G("Depletion forecast", "/exploration/depletion", [{ name: "deposit", label: "Deposit reference", required: true, def: "KN-DEP-000001" }, num("growth", "Annual extraction growth", 0.02)]),
    G("Exploration investment ranking", "/exploration/investment-ranking"),
    G("Imagery time series (change over time)", "/geo/imagery", [{ name: "site", label: "Site reference", def: "KN-MINE-000001" }])]);

  K.pages.environmentTools = T("Environmental intelligence", "Compliance scoring, rehabilitation costs, climate risk and emissions.", [
    G("Environmental compliance scores", "/environment/scores", [], "", { auto: true }),
    P("Rehabilitation cost estimator", "/environment/rehab-cost", [num("area_ha", "Area (ha)", 12), { name: "disturbance", label: "Disturbance", options: ["low", "medium", "high"], def: "medium" }, { name: "site_id", label: "Site reference (for bond check)" }], "Illustrative unit rates; replace with the approved schedule."),
    G("Climate risk by site", "/environment/climate-risk", [], "Screening level, not an engineering assessment."),
    G("Carbon and water use", "/environment/carbon-water")]);

  K.pages.revenueTools = T("Revenue protection", "Royalty governance, reports, leakage and valuation checks.", [
    G("Annual production & tax report", "/revenue/annual", [{ name: "year", label: "Year", def: String(new Date().getFullYear()) }], "Add format=csv in the address for a file.", { auto: true }),
    G("County revenue", "/revenue/county"), G("Operator payment compliance", "/revenue/compliance"), G("Export valuation verification", "/revenue/export-valuation"), G("Revenue leakage analysis", "/revenue/leakage"),
    G("Royalty rules", "/royalty-rules"),
    P("Propose a royalty rule", "/royalty-rules", [Object.assign({ required: true }, M), num("rate", "Rate (0-1)", 0.05), { name: "basis", label: "Basis", def: "value", required: true }, { name: "effective_from", label: "Effective from", required: true, def: new Date().toISOString().slice(0, 10) }, { name: "version", label: "Version", required: true, def: "v1" }], "Stays DRAFT until a different officer approves it with a legal reference.", { roles: ["revenue_officer"] }),
    P("Approve a royalty rule", "/royalty-rules/{id}/approve", [{ name: "id", label: "Rule id", required: true }, { name: "legal_reference", label: "Legal reference", required: true }], "", { roles: ["mining_officer", "revenue_officer"] }),
    P("Issue certificate of origin", "/certificates", [{ name: "export_ref", label: "Export declaration reference", required: true, def: "KN-EXP-000001" }], "Needs customs clearance and a registered batch lineage.", { roles: ["mining_officer", "exporter", "company_admin"] })]);

  K.pages.reports = T("Reports", "Generated from recorded data for decision support. Review before publication.", [
    G("Executive briefing", "/reports/executive", [], "", { auto: true }),
    G("Annual mineral sector report", "/reports/annual", [{ name: "year", label: "Year", def: String(new Date().getFullYear()) }]),
    G("Market intelligence report", "/reports/market"),
    P("Draft an inspection report", "/reports/inspection-draft", [{ name: "inspection_ref", label: "Inspection reference", required: true, def: "KN-INS-000001" }], "Creates an AI-assisted DRAFT that waits in the AI review queue.", { roles: ["mining_officer", "revenue_officer", "investigator"] })]);

  K.pages.enforcementTools = T("Enforcement overview & approvals", "Two-person approvals: the officer who proposes an action can never approve it.", [
    G("Investigation & enforcement dashboard", "/enforcement/dashboard", [], "", { auto: true }), G("Repeat offenders", "/enforcement/repeat-offenders"),
    P("Approve a penalty", "/penalties/{ref}/approve", [{ name: "ref", label: "Penalty reference", required: true }], "", { roles: ["mining_officer", "revenue_officer"] }),
    P("Approve a licence suspension / cancellation", "/licence-actions/{ref}/approve", [{ name: "ref", label: "Licence action reference", required: true }], "", { roles: ["mining_officer"] }),
    P("Send an inter-agency referral", "/referrals/{ref}/send", [{ name: "ref", label: "Referral reference", required: true }], "Queues a signed envelope for the receiving agency.", { roles: ["investigator", "mining_officer"] })]);

  K.pages.nationalDashboards = T("National dashboards", "Production, revenue, exports and environmental risk at a glance.", [
    G("Production, revenue & compliance summary", "/summary", [], "", { auto: true }), G("County mineral performance", "/command/rankings", [], "", { auto: true }),
    G("Revenue by county", "/revenue/county", [], "", { auto: true }), G("Export valuation", "/revenue/export-valuation", [], "", { auto: true }),
    G("Environmental risk by operator", "/environment/scores", [], "", { auto: true }), G("Risk heatmap cells", "/geo/heatmap", [], "", { auto: true }), G("Stockpiles & strategic reserves", "/command/stockpiles", [], "", { auto: true })]);

  K.pages.integrations2 = T("Verification services", "Identity and document checks.", [
    P("Verify a national ID number", "/identity/verify", [{ name: "id_no", label: "ID number (7-10 digits)", required: true }, { name: "name", label: "Name (optional)" }], "Sandbox rule: checksum only.", { roles: ["asm_officer", "mining_officer", "platform_admin"] }),
    P("Verify a document", "/documents/verify", [{ name: "doc_type", label: "Type", options: ["certificate", "licence", "evidence"], required: true }, { name: "doc_no", label: "Document number / reference", required: true }, { name: "sha256", label: "SHA-256 (evidence only)" }])]);
})();
