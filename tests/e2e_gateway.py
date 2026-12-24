"""End-to-end: real Python API + real Node.js gateway. Run: python3 tests/e2e_gateway.py  (needs node >= 18)"""
import hashlib, hmac, json, os, subprocess, sys, tempfile, time, urllib.error, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "services" / "api"))
from app import auth  # noqa: E402

API_PORT, GW_PORT, PW = 18101, 18102, "e2e-pass-1"
env = dict(os.environ, SECRET_KEY="e2e-secret", GATEWAY_KEY="e2e-gw", ADMIN_PASSWORD=PW, REQUIRE_MFA="1", LOGIN_RATE="1000", COLLECTION_WEBHOOK_SECRET="whsec",
           DATABASE_URL="sqlite:///" + tempfile.mkdtemp() + "/e2e.db", WEB_DIR="/nonexistent")
api = subprocess.Popen([sys.executable, "-m", "app"], cwd=ROOT / "services" / "api", env={**env, "PORT": str(API_PORT)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
gw = subprocess.Popen(["node", "server.js"], cwd=ROOT / "services" / "gateway", env={**env, "PORT": str(GW_PORT), "UPSTREAM_URL": f"http://127.0.0.1:{API_PORT}"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def call(port, method, path, body=None, tok=None, raw=None, headers=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    h = {"Content-Type": "application/json", **(headers or {}), **({"Authorization": "Bearer " + tok} if tok else {})}
    try:
        with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/api/v1{path}", data=data, method=method, headers=h), timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        raise SystemExit(1)


try:
    for _ in range(120):  # wait until the API (seeding takes a moment) answers THROUGH the gateway
        try:
            try_health = call(GW_PORT, "GET", "/health")[0] == 200 and call(API_PORT, "GET", "/health")[0] == 200
            if try_health:
                break
        except Exception:
            pass
        time.sleep(0.5)
    G = lambda *a, **k: call(GW_PORT, *a, **k)
    check("login through gateway (python issues token, node verifies it)", (lambda r: r[0] == 200 and "token" in r[1])(G("POST", "/auth/login", {"username": "officer", "password": PW})))
    tok = G("POST", "/auth/login", {"username": "officer", "password": PW})[1]["token"]
    check("officer reads registry via gateway", G("GET", "/operators", tok=tok)[0] == 200)
    check("direct call to Python API (bypassing gateway) is refused", call(API_PORT, "GET", "/operators", tok=tok)[0] == 403)
    check("gateway blocks forbidden role before API", G("POST", "/royalty-assessments", {"batch_id": "x", "unit_value": 1}, tok)[0] == 403)
    rev = G("POST", "/auth/login", {"username": "revenue", "password": PW})[1]
    check("MFA enforced for revenue officer until enrolled", rev["mfa_setup_required"] and G("GET", "/summary", tok=rev["token"])[0] == 403)
    sec = G("POST", "/auth/mfa/setup", tok=rev["token"])[1]["secret"]
    t2 = G("POST", "/auth/mfa/enable", {"code": auth.totp(sec)}, rev["token"])[1]["token"]
    check("after TOTP enrolment the MFA-verified token passes both gateway and API", G("GET", "/summary", tok=t2)[0] == 200)
    s, a = G("POST", "/royalty-assessments", {"batch_id": "KN-EXT-000001", "unit_value": 100}, t2)
    check("revenue officer can assess via gateway", s == 200)
    raw = json.dumps({"source_ref": "B1", "assessment_ref": a["ref"], "amount": a["gross"]}).encode()
    good = hmac.new(b"whsec", raw, hashlib.sha256).hexdigest()
    check("webhook with bad signature rejected through gateway", G("POST", "/integrations/collection/webhook", raw=raw, headers={"X-Signature": "00"})[0] == 401)
    check("webhook with valid signature (raw bytes preserved) accepted", G("POST", "/integrations/collection/webhook", raw=raw, headers={"X-Signature": good})[1].get("status") == "CONFIRMED")
    check("internal endpoints are not exposed publicly", G("POST", "/internal/security-events", {"kind": "RATE_LIMITED"})[0] == 404)
    for _ in range(6):
        G("POST", "/auth/login", {"username": "nobody", "password": "x"})
    sc = G("POST", "/auth/login", {"username": "security", "password": PW})[1]
    ssec = G("POST", "/auth/mfa/setup", tok=sc["token"])[1]["secret"]
    st = G("POST", "/auth/mfa/enable", {"code": auth.totp(ssec)}, sc["token"])[1]["token"]
    alerts = G("GET", "/security/alerts", tok=st)[1]
    check("brute-force login attempts raised a SIEM alert", any("LOGIN_FAILED" in x["rule"] for x in alerts))
    check("gateway security reports reached the API", any(e["kind"] == "AUTHZ_DENIED" for e in G("GET", "/security/events", tok=st)[1]))
    ex = G("POST", "/auth/login", {"username": "executive", "password": PW})[1]["token"]
    co = G("POST", "/auth/login", {"username": "company", "password": PW})[1]["token"]
    check("new analytics route works through the gateway for an executive", G("GET", "/analytics/compliance-scores", tok=ex)[0] == 200)
    check("gateway blocks a company user from analytics", G("GET", "/analytics/compliance-scores", tok=co)[0] == 403)
    check("public QR verification works through the gateway without login", G("GET", "/public/verify/KNB-000001-0000")[0] == 200)
    check("IDS blocks a hostile query at the gateway", G("GET", "/public/stats?x=%3Cscript%3Ealert(1)%3C/script%3E")[0] == 403)
    key = G("POST", "/admin/api-keys", {"name": "e2e", "scopes": "prices", "quota_per_min": 5}, st)[1]["api_key"]
    check("open-data API key accepted through the gateway", G("GET", "/open/prices", headers={"X-API-Key": key})[0] == 200)
    check("open-data without a key is refused", G("GET", "/open/prices")[0] == 401)
    check("SIEM export available to the security officer", G("GET", "/security/events", tok=st)[0] == 200)
    check("capability catalogue lists 324 items via the gateway", G("GET", "/capabilities", tok=ex)[1]["total"] == 324)
    print("ALL E2E CHECKS PASSED")
finally:
    api.terminate(); gw.terminate()
