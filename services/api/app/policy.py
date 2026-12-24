"""Single source of truth for who may call what. Enforced here (Python) AND by the Node.js gateway (policy.json is generated)."""
import json
from . import routes
from .resources import RES

V1 = "/api/v1"
MFA_EXEMPT = [V1 + "/me", V1 + "/auth/mfa/setup", V1 + "/auth/mfa/enable"]


def _load():
    from . import r_core  # noqa: F401  (importing registers all routes)
    from . import r_domain  # noqa: F401
    from . import r_intel  # noqa: F401
    from . import r_platform  # noqa: F401
    from . import r_assurance, r_legal, r_connect, r_fieldtech  # noqa: F401


_load()
routes.ROUTES.sort(key=lambda r: (r["pattern"].count("*"), r["pattern"], r["method"]))  # deterministic, most specific first


def public():
    return [(r["method"], r["pattern"]) for r in routes.ROUTES if r["public"]]


def rules():
    out = []
    for res, s in RES.items():
        out += [{"method": "GET", "pattern": f"{V1}/{res}", "roles": s["r"]}, {"method": "GET", "pattern": f"{V1}/{res}/*", "roles": s["r"]},
                {"method": "POST", "pattern": f"{V1}/{res}", "roles": sorted(s["w"])}]
    out += [{"method": r["method"], "pattern": r["pattern"], "roles": r["roles"]} for r in routes.ROUTES if not r["public"]]
    return sorted(out, key=lambda r: (r["pattern"].count("*"), r["pattern"], r["method"]))


def ambiguous():
    """Pairs of rules (same method) that could match the same path with different role sets - must be empty."""
    rs, bad = rules(), []
    for i, a in enumerate(rs):
        for b in rs[i + 1:]:
            if a["method"] != b["method"] or a["roles"] == b["roles"]:
                continue
            x, y = a["pattern"].strip("/").split("/"), b["pattern"].strip("/").split("/")
            if len(x) == len(y) and all(p == q or "*" in (p, q) for p, q in zip(x, y)) and a["pattern"].count("*") == b["pattern"].count("*"):
                bad.append((a["method"], a["pattern"], b["pattern"]))
    return bad


def document():
    from .auth import MFA_ROLES
    return {"public": [{"method": m, "pattern": p} for m, p in public()], "mfa_roles": sorted(MFA_ROLES), "mfa_exempt": MFA_EXEMPT, "rules": rules()}


def match(pattern, path):
    return routes.seg_match(pattern, path) is not None


def is_public(method, path):
    return any(m == method and match(p, path) for m, p in public())


def allowed(method, path, role):
    for r in rules():
        if r["method"] == method and match(r["pattern"], path):
            return "*" in r["roles"] or role in r["roles"]
    return False


if __name__ == "__main__":  # regenerate the gateway's copy:  python -m app.policy
    from pathlib import Path
    out = Path(__file__).resolve().parents[2] / "gateway" / "policy.json"
    out.write_text(json.dumps(document(), indent=1, sort_keys=True) + "\n")
    print("wrote", out)
