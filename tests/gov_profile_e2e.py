"""End-to-end check of the GOVERNMENT profile with real processes (Python API + Node gateway). Run: python3 tests/gov_profile_e2e.py"""
import json, os, subprocess, sys, tempfile, time, urllib.error, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API_PORT, GW_PORT, PW = 18201, 18202, "Gov-first-admin-1"
tmp = tempfile.mkdtemp()
base = dict(os.environ, DEPLOYMENT_PROFILE="government", SECRET_KEY="s" * 48, GATEWAY_KEY="g" * 32, SEED_DEMO="0", REQUIRE_MFA="1", HOST="127.0.0.1",
            DATABASE_URL=f"sqlite:///{tmp}/gov.db", ADMIN_PASSWORD=PW, WEB_DIR=str(ROOT / "apps" / "web"), BACKUP_PASSPHRASE="p" * 40, BACKUP_DIR=f"{tmp}/bk",
            BACKUP_COPY_DIR=f"{tmp}/copy", API_URL=f"http://127.0.0.1:{API_PORT}", GATEWAY_URL=f"http://127.0.0.1:{GW_PORT}")


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        sys.exit(1)


def post(port, path, body):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/v1{path}", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, {}


API = ROOT / "services" / "api"
# 1. unsafe configurations must refuse to start
for label, patch in [("demo seed on", {"SEED_DEMO": "1"}), ("no gateway key", {"GATEWAY_KEY": ""}), ("short secret", {"SECRET_KEY": "short"}),
                     ("MFA off", {"REQUIRE_MFA": "0"}), ("API bound publicly", {"HOST": "0.0.0.0"})]:
    p = subprocess.run([sys.executable, "-m", "app"], cwd=API, env={**base, "PORT": str(API_PORT), **patch}, capture_output=True, timeout=30)
    check(f"government profile refuses to start: {label}", p.returncode == 78)

# 2. safe configuration starts, behind the gateway
api = subprocess.Popen([sys.executable, "-m", "app"], cwd=API, env={**base, "PORT": str(API_PORT)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
gw = subprocess.Popen(["node", "server.js"], cwd=ROOT / "services" / "gateway", env={**base, "PORT": str(GW_PORT), "UPSTREAM_URL": f"http://127.0.0.1:{API_PORT}", "STATIC_DIR": str(ROOT / "apps" / "web")},
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    v = subprocess.run([sys.executable, "tools/gov_ops.py", "verify"], cwd=ROOT, env=base, capture_output=True, text=True, timeout=120)
    print(v.stdout)
    check("gov_ops verify passes on a correct install", v.returncode == 0)
    s, r = post(GW_PORT, "/auth/login", {"username": "admin", "password": PW})
    check("first administrator can log in and must enrol MFA", s == 200 and r.get("mfa_setup_required"))
    check("demo login 'officer' does not exist", post(GW_PORT, "/auth/login", {"username": "officer", "password": PW})[0] == 401)
    b = subprocess.run([sys.executable, "tools/gov_ops.py", "backup"], cwd=ROOT, env=base, capture_output=True, text=True, timeout=120)
    print(b.stdout, b.stderr[-300:])
    check("encrypted backup written and copied to second location", b.returncode == 0 and list(Path(tmp, "bk").glob("knaris-*.enc")) and list(Path(tmp, "copy").glob("knaris-*.enc")))
    for f in Path(tmp, "bk").glob("knaris-*.enc"):
        check("backup file is encrypted (no plaintext)", b"platform_admin" not in f.read_bytes())
    # 3. verify must FAIL on a bad install (demo users present)
    bad = subprocess.run([sys.executable, "tools/gov_ops.py", "verify"], cwd=ROOT, env={**base, "GATEWAY_URL": "http://127.0.0.1:1"}, capture_output=True, text=True, timeout=120)
    check("gov_ops verify fails when the gateway is unreachable", bad.returncode == 1)
finally:
    api.terminate(); gw.terminate()
print("government profile e2e: all checks passed")
