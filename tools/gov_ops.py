#!/usr/bin/env python3
"""Operations for the KNARIS government profile. Reads configuration from the environment (the installers load /etc/knaris/government.env).
  gov_ops.py backup  [DIR]   encrypted database backup + signed audit checkpoint; keeps BACKUP_KEEP (default 14) copies; also copies to BACKUP_COPY_DIR if set
  gov_ops.py verify          post-install safety checks (exit code 1 if any fails)"""
import json, os, subprocess, sys, time, urllib.error, urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "services" / "api"))
E = os.environ.get


def backup(out_dir):
    from app import admin, state
    from app.db import DB
    url = E("DATABASE_URL")
    if not url or not E("BACKUP_PASSPHRASE"):
        raise SystemExit("DATABASE_URL and BACKUP_PASSPHRASE must be set")
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    state.DB = DB(url)
    try:  # signed audit checkpoint, stored OUTSIDE the database next to the backup
        cp = admin.checkpoint({"u": "system-backup", "r": "security_officer"})
        (d / f"checkpoint-{stamp}.json").write_text(json.dumps(cp, indent=1))
    except state.ApiError as e:
        print(f"checkpoint skipped: {e.msg}")
    f = d / f"knaris-{stamp}.enc"
    subprocess.run([sys.executable, str(ROOT / "tools" / "backup.py"), "backup", str(f), url], check=True)
    for pattern in ("knaris-*.enc", "checkpoint-*.json"):  # retention
        for old in sorted(d.glob(pattern))[:-int(E("BACKUP_KEEP", "14"))]:
            old.unlink()
    extra = E("BACKUP_COPY_DIR")
    if extra:  # a mounted share / second-site disk; a failed copy fails the job so monitoring sees it
        Path(extra).mkdir(parents=True, exist_ok=True)
        for p in (f, *d.glob(f"checkpoint-{stamp}.json")):
            (Path(extra) / p.name).write_bytes(p.read_bytes())
        print("copied to", extra)


def http(url, headers=None):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, {}
    except Exception:
        return 0, {}


def verify():
    from app import profile
    from app.db import DB
    results = []

    def chk(name, ok, hint=""):
        results.append(ok)
        print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"  -> {hint}"))
    problems = profile.problems(dict(os.environ))
    chk("profile settings (secrets, MFA, no demo seed, gateway key, private API bind)", not problems, "; ".join(problems))
    api, gw = E("API_URL", "http://127.0.0.1:8001"), E("GATEWAY_URL", "http://127.0.0.1:8080")
    for _ in range(60):  # wait for the services to come up
        if http(gw + "/api/v1/health")[0] == 200:
            break
        time.sleep(1)
    s, h = http(gw + "/api/v1/health")
    chk("gateway is up and the API answers through it", s == 200 and h.get("status") == "ok", "check: systemctl status knaris-gateway knaris-api")
    try:
        with urllib.request.urlopen(gw + "/", timeout=10) as r:
            portal = r.status == 200 and b"<html" in r.read(2000).lower()
    except Exception:
        portal = False
    chk("web portal is served by the gateway (single public port)", portal, "gateway has no STATIC_DIR or the web files are missing")
    chk("API reports gateway enforcement active", h.get("gateway_enforced") is True, "GATEWAY_KEY missing on the API")
    chk("direct call to the API without the gateway key is refused", http(api + "/api/v1/operators")[0] in (401, 403), "the API accepts unauthenticated direct traffic")
    chk("internal endpoints are not exposed through the gateway", http(gw + "/api/v1/internal/security-events")[0] in (403, 404, 405), "gateway exposes /internal")
    demo = {"officer", "revenue", "auditor", "security", "inspector", "lab", "county", "company", "company2", "exporter", "geologist", "enviro", "investigator", "executive", "asm", "transport"}
    found = sorted(demo & {r["username"] for r in DB(E("DATABASE_URL")).run("SELECT username FROM users")})
    chk("no demo logins exist", not found, f"demo users present: {found}")
    ops = DB(E("DATABASE_URL")).run("SELECT COUNT(*) AS c FROM operators")[0]["c"]
    chk("no demo operators or records", ops == 0 or E("ALLOW_EXISTING_DATA") == "1", f"{ops} operators present")
    if E("LLM_BASE_URL"):
        chk("language model is a local/private address", any(x in E("LLM_BASE_URL") for x in ("127.0.0.1", "localhost", "10.", "192.168.", "172.", ".local", ".internal", ".go.ke")), "LLM_BASE_URL points at a public host")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "backup":
        backup(sys.argv[2] if len(sys.argv) > 2 else E("BACKUP_DIR", "/var/backups/knaris"))
    elif cmd == "verify":
        verify()
    else:
        raise SystemExit(__doc__)
