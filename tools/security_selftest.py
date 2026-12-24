#!/usr/bin/env python3
"""KNARIS black-box security self-test (standard library only). NOT a penetration test and NOT a certification: it is the automated
evidence an independent tester starts from, and a regression gate for CI. It checks, against a RUNNING instance (through the gateway):
  1 every protected route refuses anonymous callers          2 role matrix: denied roles get 403 on every route (writes are only probed with roles that must be denied)
  3 forged/tampered tokens are refused                       4 injection / traversal / oversize / malformed-body probes never give 500 or leak internals
  5 security headers                                         6 login throttling
Usage: python3 tools/security_selftest.py --url http://127.0.0.1:8080 --users officer:PW,admin:PW,company:PW [--policy services/gateway/policy.json] [--report out.json]
Run it only against a staging copy or a demo instance with synthetic data."""
import argparse, json, sys, time, urllib.error, urllib.request
from pathlib import Path

LEAK = ("Traceback", "sqlite3.", "psycopg", "File \"/", "OperationalError", "syntax error at")
PROBES = ["' OR '1'='1", "1; DROP TABLE users--", "<script>alert(1)</script>", "../../../../etc/passwd", "%00", "${jndi:ldap://x/a}", "A" * 5000]


def call(base, method, path, token=None, body=None, raw=None, headers=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    h = {"Content-Type": "application/json", **(headers or {}), **({"Authorization": "Bearer " + token} if token else {})}
    try:
        with urllib.request.urlopen(urllib.request.Request(base + path, data=data, method=method, headers=h), timeout=30) as r:
            return r.status, r.read(200000), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(200000), dict(e.headers)
    except OSError as e:
        return 0, str(e).encode(), {}


def login(base, user, pw):
    s, b, _ = call(base, "POST", "/api/v1/auth/login", body={"username": user, "password": pw})
    return json.loads(b).get("token") if s == 200 else None


def concrete(p):
    return p.replace("*", "selftest")


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--url", required=True); a.add_argument("--users", default=""); a.add_argument("--policy", default=str(Path(__file__).resolve().parents[1] / "services/gateway/policy.json"))
    a.add_argument("--report"); a.add_argument("--skip-throttle", action="store_true")
    o = a.parse_args(argv)
    base, pol = o.url.rstrip("/"), json.load(open(o.policy))
    results = []

    def rec(group, name, ok, detail=""):
        results.append({"group": group, "check": name, "ok": bool(ok), "detail": str(detail)[:300]})

    public = {(p["method"], p["pattern"]) for p in pol["public"]}
    rules = [r for r in pol["rules"] if (r["method"], r["pattern"]) not in public]
    tokens = {}
    for pair in [x for x in o.users.split(",") if x]:
        u, pw = pair.split(":", 1)
        t = login(base, u, pw)
        if t:
            role = json.loads(__import__("base64").urlsafe_b64decode(t.split(".")[0] + "==")).get("r")
            tokens[role] = t
    rec("setup", f"logged in as {len(tokens)} role(s): {sorted(tokens)}", bool(tokens) or not o.users)

    # 1 anonymous sweep
    bad = []
    for r in rules:
        s, b, _ = call(base, r["method"], concrete(r["pattern"]), body={} if r["method"] == "POST" else None)
        if s not in (401, 403):
            bad.append(f'{r["method"]} {r["pattern"]} -> {s}')
    rec("authentication", f"all {len(rules)} protected routes refuse anonymous callers", not bad, "; ".join(bad[:8]))

    # 2 role matrix (denied roles only for writes; all roles for reads)
    matrix_bad, probed, stricter = [], 0, 0
    for r in rules:
        allowed = r["roles"]
        for role, tok in tokens.items():
            is_allowed = "*" in allowed or role in allowed
            if r["method"] != "GET" and is_allowed:
                continue  # never fire a state-changing request a role is allowed to make
            s, b, _ = call(base, r["method"], concrete(r["pattern"]), tok, body={} if r["method"] == "POST" else None)
            probed += 1
            if is_allowed and s in (401, 403) and b'"mfa_required"' not in b:
                if b"not available to company users" in b or b"county officers may only" in b:
                    stricter += 1  # attribute-based scoping refuses more than the role policy allows: the safe direction
                else:
                    matrix_bad.append(f'{role} wrongly refused {r["method"]} {r["pattern"]}')
            if not is_allowed and s != 403 and not (s == 401 and b"mfa" in b.lower()):
                matrix_bad.append(f'{role} NOT refused {r["method"]} {r["pattern"]} ({s})')
    rec("authorisation", f"role matrix: {probed} probes across {len(tokens)} roles match the policy ({stricter} resource-level scopes are stricter than the role policy)", not matrix_bad, "; ".join(matrix_bad[:8]))

    # 3 token tampering
    if tokens:
        t = next(iter(tokens.values())); body, sig = t.split(".")
        for name, tok in (("signature flipped", body + "." + sig[::-1]), ("empty signature", body + "."), ("garbage", "abc.def"), ("none", "")):
            s, _, _ = call(base, "GET", "/api/v1/me", tok)
            rec("tokens", f"tampered token refused ({name})", s in (401, 403), s)

    # 4 injection / malformed / oversize
    leaks, fives = [], []
    gets = [r for r in rules if r["method"] == "GET"][:60] + [{"pattern": p} for _, p in sorted(public) if _ == "GET"][:20]
    tok = next(iter(tokens.values()), None)
    for r in gets:
        for pr in PROBES[:4]:
            path = concrete(r["pattern"]).replace("selftest", urllib.request.quote(pr, safe="")) + "?q=" + urllib.request.quote(pr, safe="")
            s, b, _ = call(base, "GET", path, tok)
            if s >= 500:
                fives.append(f'{r["pattern"]} {pr[:15]} -> {s}')
            if any(m.encode() in b for m in LEAK):
                leaks.append(r["pattern"])
    rec("input", "injection/traversal probes never cause HTTP 5xx", not fives, "; ".join(fives[:6]))
    rec("input", "error responses never leak stack traces or SQL", not leaks, "; ".join(sorted(set(leaks))[:6]))
    s, _, _ = call(base, "POST", "/api/v1/auth/login", raw=b"{not json")
    rec("input", "malformed JSON gives 4xx", 400 <= s < 500, s)
    s, _, _ = call(base, "POST", "/api/v1/public/complaints", raw=b"x" * 1_500_000)
    rec("input", "oversized body refused (413)", s in (400, 413), s)
    s, b, _ = call(base, "POST", "/api/v1/integrations/collection/webhook", raw=b'{"x":1}', headers={"X-Signature": "00"})
    rec("integrity", "webhook with a bad signature refused", s in (401, 403, 404, 503), s)

    # 5 headers
    s, _, h = call(base, "GET", "/api/v1/health")
    low = {k.lower(): v for k, v in h.items()}
    for hd in ("x-content-type-options", "x-frame-options", "referrer-policy"):
        rec("headers", f"{hd} present", hd in low, low.get(hd, "missing"))
    rec("headers", "Strict-Transport-Security present (needs HTTPS in front)", "strict-transport-security" in low or base.startswith("http://127.0.0.1") or base.startswith("http://localhost"), low.get("strict-transport-security", "missing"))
    rec("headers", "no server version banner beyond product name", "python" not in low.get("server", "").lower(), low.get("server", ""))

    # 6 throttling
    if not o.skip_throttle:
        codes = [call(base, "POST", "/api/v1/auth/login", body={"username": "selftest-nobody", "password": "x" * 12})[0] for _ in range(40)]
        rec("throttling", "repeated failed logins are throttled (429)", 429 in codes, f"codes seen: {sorted(set(codes))}")

    fails = [r for r in results if not r["ok"]]
    out = {"tool": "knaris security self-test", "target": base, "ran_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "passed": len(results) - len(fails), "failed": len(fails), "results": results,
           "disclaimer": "Automated checks only. This is not a penetration test, a vulnerability assessment by a qualified firm, or a security certification."}
    if o.report:
        Path(o.report).write_text(json.dumps(out, indent=1))
    for r in results:
        print(("PASS " if r["ok"] else "FAIL ") + f'[{r["group"]}] {r["check"]}' + ("" if r["ok"] else f' :: {r["detail"]}'))
    print(f'\n{out["passed"]} passed, {out["failed"]} failed')
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
