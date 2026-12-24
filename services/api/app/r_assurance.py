"""Routes: assurance and readiness (live control checks, the register of go-live requirements, exportable pack)."""
from . import assurance
from .routes import route

AS = ["platform_admin", "security_officer", "auditor"]


@route("GET", "/assurance/controls", AS)
def a_controls(c): return assurance.controls()


@route("GET", "/assurance/requirements", AS + ["executive", "mining_officer"])
def a_req(c): return assurance.requirements()


@route("GET", "/assurance/pack", AS)
def a_pack(c): return assurance.pack(c.user)
