"""Routes: live connectors (contract-driven pull / signed push, dead letters, health) and authoritative registry / cadastre import.
Mock-agency tests prove the machinery only; no real agency system has been contacted."""
from . import connectors, integrations, registry_import as ri, state
from .routes import route
from .state import ApiError

VIEW = ["platform_admin", "mining_officer", "revenue_officer", "auditor", "security_officer"]
OPS = ["platform_admin", "mining_officer", "revenue_officer"]
ADM = ["platform_admin", "security_officer"]
RVIEW = ["platform_admin", "mining_officer", "auditor", "geologist"]
RIMP = ["platform_admin", "mining_officer"]


def _sys(s):
    if s not in integrations.SYSTEMS:
        raise ApiError(404, "unknown system")
    return s


# ---------- connectors ----------
@route("GET", "/connectors", VIEW)
def cn_list(c): return connectors.status()


@route("GET", "/connectors/templates", VIEW)
def cn_tpl(c): return connectors.TEMPLATES


@route("GET", "/connectors/runs", VIEW)
def cn_runs(c): return connectors.runs(c.arg("system"))


@route("GET", "/connectors/dead-letters", VIEW)
def cn_dl(c): return connectors.dead_letters(c.arg("system"), c.arg("status", "OPEN"))


@route("POST", "/connectors/validate", VIEW)
def cn_validate(c):
    b = c.body
    return connectors.lint(_sys(str(b.get("system", ""))), b.get("contract"))


@route("GET", "/connectors/contracts/*", VIEW)
def cn_get(c): return connectors.get_contract(_sys(c.args[0])) or {}


@route("POST", "/connectors/contracts/*", ADM)
def cn_put(c): return connectors.save_contract(c.user, _sys(c.args[0]), c.body)


@route("GET", "/connectors/health/*", VIEW)
def cn_health(c): return connectors.health(c.args[0])


@route("POST", "/connectors/run/*", OPS)
def cn_run(c): return connectors.run(c.user, _sys(c.args[0]), bool(c.body.get("dry_run")))


@route("POST", "/connectors/push/*", OPS)
def cn_push(c): return connectors.push(c.user, _sys(c.args[0]), bool(c.body.get("dry_run")), int(c.body.get("limit", 50)))


@route("POST", "/connectors/dead-letters/*/replay", OPS)
def cn_replay(c): return connectors.replay(c.user, c.args[0])


@route("POST", "/connectors/dead-letters/*/discard", OPS)
def cn_discard(c): return connectors.discard(c.user, c.args[0], c.body)


@route("POST", "/connectors/breaker/*/reset", ADM)
def cn_reset(c): return connectors.reset_breaker(c.user, _sys(c.args[0]))


# ---------- authoritative registry import ----------
@route("GET", "/registry/sources", RVIEW)
def rg_list(c): return ri.list_sources()


@route("POST", "/registry/sources", RIMP)
def rg_new(c): return ri.create_source(c.user, c.body)


@route("GET", "/registry/sources/*", RVIEW)
def rg_get(c): return ri.detail(c.args[0])


@route("GET", "/registry/sources/*/features", RVIEW)
def rg_feats(c): return ri.features(c.args[0], c.arg("status"), int(c.arg("limit", "100")))


@route("POST", "/registry/sources/*/approve", RIMP)
def rg_appr(c): return ri.approve(c.user, c.args[0], c.body)


@route("POST", "/registry/sources/*/reject", RIMP)
def rg_rej(c): return ri.reject(c.user, c.args[0], c.body)


@route("POST", "/registry/sources/*/apply", RIMP)
def rg_apply(c): return ri.apply(c.user, c.args[0])


@route("POST", "/registry/sources/*/rollback", RIMP)
def rg_rb(c): return ri.rollback(c.user, c.args[0])


@route("GET", "/registry/reconcile", RVIEW)
def rg_rec(c): return ri.reconcile(c.arg("source"))


@route("POST", "/registry/overlaps", RIMP)
def rg_ov(c): return ri.run_overlaps(c.user)


@route("GET", "/registry/protected-areas", RVIEW)
def rg_pa(c): return ri.list_layer("protected-areas")


@route("GET", "/registry/land-parcels", RVIEW)
def rg_lp(c): return ri.list_layer("land-parcels")


@route("POST", "/registry/uploads", RIMP)
def rg_up(c): return ri.upload_start(c.user)


@route("POST", "/registry/uploads/*/part", RIMP)
def rg_part(c): return ri.upload_part(c.user, c.args[0], c.body)
