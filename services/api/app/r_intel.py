"""Routes: analytics, forecasting, NL query, reports, simulators, digital twin, AI orchestration, command centre."""
from . import agents, analytics, analytics2, reports, resources, sims, state
from .roles import ALL, ANALYST, OFFICERS
from .routes import route
from .state import ApiError

AN = ANALYST
CMD = ANALYST + ["security_officer"]
PLAN = ["executive", "mining_officer", "revenue_officer", "platform_admin", "geologist"]
D = lambda sql, p=(): state.DB.run(sql, p)


@route("GET", "/analytics/compliance-scores", AN)
def a_scores(c): return analytics.operator_scores(c.user)


@route("GET", "/analytics/export-risk", AN)
def a_exp(c): return analytics.export_fraud_risk(c.user)


@route("GET", "/analytics/illegal-mining-risk", AN)
def a_ill(c): return analytics.illegal_mining_risk(c.user)


@route("GET", "/analytics/forecast/production", AN)
def a_fp(c): return analytics.production_forecast(c.user, c.arg("mineral"))


@route("GET", "/analytics/forecast/price", AN)
def a_fpr(c): return analytics.price_forecast(c.arg("mineral", ""))


@route("GET", "/analytics/forecast/demand", AN)
def a_fd(c): return analytics.demand_forecast(c.arg("mineral", ""))


@route("GET", "/analytics/price-alerts", AN)
def a_pa(c): return analytics.price_alerts(float(c.arg("threshold", "0.15")))


@route("GET", "/analytics/priorities", AN)
def a_pri(c): return analytics.case_priority()


@route("GET", "/analytics/decision-support", AN)
def a_ds(c): return analytics.decision_support(c.user)


@route("GET", "/analytics/regulatory-check", AN)
def a_reg(c): return analytics.regulatory_check(c.arg("operator", ""))


@route("POST", "/analytics/query")
def a_nl(c):
    out = analytics.nl_query(c.user, c.body.get("question", ""))
    state.audit(c.user["u"], "NL_QUERY", "analytics", "query", {"q": str(c.body.get("question", ""))[:120], "interpreted": out["interpreted_as"]})
    return out


@route("GET", "/analytics/data-quality", AN)
def a_dq(c): return analytics.data_quality(c.user)


@route("GET", "/analytics/graph", AN)
def a_kg(c): return analytics.knowledge_graph(c.user, c.arg("ref", ""), int(c.arg("depth", "1")))


@route("GET", "/command/situation", CMD)
def cmd_sit(c): return analytics.situation(c.user)


@route("GET", "/command/alerts", CMD)
def cmd_alerts(c): return analytics.alerts_feed(c.user, c.arg("since", ""))


@route("GET", "/command/rankings", CMD)
def cmd_rank(c): return analytics.rankings(c.user)


@route("GET", "/command/stockpiles", CMD)
def cmd_stock(c): return analytics.stockpile_monitor()


@route("GET", "/reports/executive", AN)
def r_exec(c): return reports.executive_briefing(c.user)


@route("GET", "/reports/annual", AN)
def r_ann(c): return reports.annual_sector_report(c.user, c.arg("year", state.now()[:4]))


@route("GET", "/reports/market", AN)
def r_mkt(c): return reports.market_intelligence()


@route("POST", "/reports/inspection-draft", OFFICERS + ["investigator"])
def r_insp(c):
    d = reports.inspection_draft(c.user, str(c.body.get("inspection_ref", "")))
    row = agents.queue_output(c.user, "inspection-report-drafter", {"kind": "inspection-report", "title": d["title"], "content": d["content"], "citations": d["citations"]})
    return {**d, "ai_output_ref": row["ref"], "status": row["status"], "notice": "AI-assisted DRAFT: queued for human review; it is not an official report."}


# ---- simulators & strategic models
@route("POST", "/sim/supply-demand", PLAN)
def s1(c): return sims.supply_demand(c.body)


@route("POST", "/sim/revenue", PLAN)
def s2(c): return sims.revenue_scenarios(c.body)


@route("POST", "/sim/policy", PLAN)
def s3(c): return sims.policy_impact(c.body)


@route("POST", "/sim/processing", PLAN)
def s4(c): return sims.processing_efficiency(c.body)


@route("POST", "/sim/infrastructure", PLAN)
def s5(c): return sims.infrastructure_plan(c.body)


@route("POST", "/sim/reserve-plan", PLAN)
def s6(c): return sims.strategic_reserve_plan(c.body)


@route("POST", "/sim/valuation", PLAN)
def s7(c): return sims.valuation(c.body)


@route("POST", "/sim/twin-step", PLAN)
def s8(c): return sims.twin_step(c.body)


@route("GET", "/sim/twin", PLAN + ["auditor"])
def s9(c): return sims.digital_twin(c.user)


@route("GET", "/sim/security-risk", PLAN)
def s10(c): return sims.security_risk()


@route("GET", "/sim/trade-intel", PLAN)
def s11(c): return sims.trade_intelligence(c.arg("mineral"))


@route("GET", "/sim/eac-dataset", ["executive", "mining_officer", "platform_admin"])
def s12(c): return sims.eac_dataset()


# ---- AI orchestration (all outputs queue for human review)
@route("POST", "/ai/run", ["platform_admin", "mining_officer", "revenue_officer", "auditor", "executive"])
def ai_run(c): return agents.run(c.user, c.body.get("agents"))


@route("GET", "/ai/outputs", AN)
def ai_out(c): return D("SELECT * FROM ai_outputs ORDER BY created_at DESC LIMIT 100")


@route("POST", "/ai/outputs/*/review", OFFICERS)
def ai_rev(c): return agents.review(c.user, c.args[0], c.body)


@route("GET", "/ai/models", AN)
def ai_models(c): return D("SELECT * FROM model_registry ORDER BY created_at DESC")


@route("GET", "/ai/models/performance", AN)
def ai_perf(c): return agents.model_performance()


@route("POST", "/ai/models/*/approve", OFFICERS)
def ai_mapp(c):
    from . import modelval
    modelval.gate(c.args[0])
    return agents.approve_model(c.user, c.args[0])


@route("GET", "/ai/adversarial-selftest", ["platform_admin", "security_officer", "auditor"])
def ai_adv(c): return agents.adversarial_selftest()


@route("GET", "/ai/audit", ["auditor", "security_officer", "platform_admin"])
def ai_audit(c):
    return {"outputs": D("SELECT ref, agent, kind, title, model, status, requested_by, reviewed_by, review_note, created_at FROM ai_outputs ORDER BY created_at DESC LIMIT 100"),
            "events": D("SELECT seq, ts, actor, action, entity_id FROM audit_events WHERE action LIKE 'AI_%' OR action = 'NL_QUERY' ORDER BY seq DESC LIMIT 100"), "agent_runs": D("SELECT * FROM agent_runs ORDER BY ts DESC LIMIT 20")}


@route("GET", "/analytics/ops-performance", AN + ["company_admin"])
def x1(c): return analytics2.ops_performance(c.user)


@route("GET", "/processing/analytics", AN + ["company_admin"])
def x2(c): return analytics2.processing_analytics(c.user)


@route("GET", "/analytics/market-structure", AN)
def x3(c): return analytics2.market_structure()


@route("GET", "/analytics/economic", AN)
def x4(c): return analytics2.economic(c.user)


@route("GET", "/analytics/asm-dashboard", AN + ["asm_officer"])
def x5(c): return analytics2.asm_dashboard()


@route("GET", "/analytics/competitiveness", AN)
def x6(c): return analytics2.competitiveness()
