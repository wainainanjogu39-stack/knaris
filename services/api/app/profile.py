"""Deployment profile guard. With DEPLOYMENT_PROFILE=government the API refuses to start unless the production safeguards are in place,
so a mis-configured government install fails loudly instead of running with demo defaults."""
import sys
from . import state


def problems(env=None):
    c = (lambda k, d="": (env or {}).get(k, d)) if env is not None else state.cfg
    out = []
    if len(c("SECRET_KEY")) < 32:
        out.append("SECRET_KEY must be set to at least 32 characters")
    if not c("GATEWAY_KEY"):
        out.append("GATEWAY_KEY must be set (the API must only accept traffic that passed the enforcement gateway)")
    if c("SEED_DEMO", "1") == "1":
        out.append("SEED_DEMO must be 0 (no demo data or demo logins)")
    if c("REQUIRE_MFA", "1") != "1":
        out.append("REQUIRE_MFA must be 1")
    if not c("DATABASE_URL"):
        out.append("DATABASE_URL must be set explicitly")
    if c("HOST", "0.0.0.0") not in ("127.0.0.1", "localhost", "::1") and not c("ALLOW_PUBLIC_API_BIND"):
        out.append("HOST must be 127.0.0.1 so only the gateway can reach the API (set ALLOW_PUBLIC_API_BIND=1 only inside a private container network)")
    return out


def enforce():
    if state.cfg("DEPLOYMENT_PROFILE") != "government":
        return
    bad = problems()
    if bad:
        print("[knaris] DEPLOYMENT_PROFILE=government refused to start:\n  - " + "\n  - ".join(bad), file=sys.stderr, flush=True)
        sys.exit(78)
    print("[knaris] government profile checks passed", flush=True)
