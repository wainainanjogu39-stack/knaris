#!/usr/bin/env python3
"""KNARIS one-command deploy (Linux/macOS). Python standard library only - nothing to install, no git needed.
Creates / updates: GitHub repo (pushed via API) -> Neon PostgreSQL -> Netlify site -> Render API service."""
import base64, getpass, json, os, secrets, sys, time, urllib.error, urllib.request, webbrowser, zipfile, io
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENVF = ROOT / "deploy" / "knaris.env"          # local only, never pushed
CREDF = ROOT / "deploy" / "knaris-credentials.txt"
SKIP_DIRS = {".git", "__pycache__", "node_modules"}   # plus the top-level data/ folder (local database); NOT services/api/app/data/ (the capability catalogue)
SKIP_FILES = {"knaris.env", "knaris-credentials.txt"}

TOKENS = {
    "GITHUB_TOKEN": ("GitHub", "https://github.com/settings/tokens/new?scopes=repo,workflow&description=KNARIS+deploy",
                     "Click 'Generate token' (scopes repo + workflow are pre-ticked), then paste the token"),
    "NEON_API_KEY": ("Neon", "https://console.neon.tech/app/settings/api-keys",
                     "Sign up with 'Continue with GitHub', create an API key, paste it"),
    "NETLIFY_TOKEN": ("Netlify", "https://app.netlify.com/user/applications#personal-access-tokens",
                      "Sign up with 'Continue with GitHub', create a personal access token, paste it"),
    "RENDER_API_KEY": ("Render", "https://dashboard.render.com/u/settings/api-keys",
                       "Sign up with 'Continue with GitHub', create an API key, paste it"),
}


WEBHOOK_SYSTEMS = ["collection", "customs", "laboratory", "cadastre", "nema", "kpa", "knbs", "kebs", "land", "county", "kenha", "eac", "identity", "docs", "marketdata", "ministry"]
VENDOR = {
    "react.production.min.js": "https://cdnjs.cloudflare.com/ajax/libs/react/18.3.1/umd/react.production.min.js",
    "react-dom.production.min.js": "https://cdnjs.cloudflare.com/ajax/libs/react-dom/18.3.1/umd/react-dom.production.min.js",
    "leaflet.js": "https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.js",
    "leaflet.css": "https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.css",
}


def ensure_vendor():
    """Save React + Leaflet next to the app so it works offline/self-hosted (the page falls back to the CDN if this fails)."""
    d = ROOT / "apps" / "web" / "vendor"
    d.mkdir(exist_ok=True)
    for name, url in VENDOR.items():
        if (d / name).exists() and (d / name).stat().st_size > 1000:
            continue
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "knaris-deploy"})
            (d / name).write_bytes(urllib.request.urlopen(req, timeout=60).read())
        except Exception as e:
            print(f"  note: could not save {name} ({e}); the site will load it from the CDN instead")


def load_env():
    env = {}
    if ENVF.exists():
        for line in ENVF.read_text().splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return {**env, **{k: v for k, v in os.environ.items() if k in env or k in TOKENS}}


def save_env(env):
    ENVF.write_text("# KNARIS local deploy settings - DO NOT SHARE\n" + "".join(f"{k}={v}\n" for k, v in env.items()))
    try:
        ENVF.chmod(0o600)
    except OSError:
        pass


def need_token(env, key):
    if env.get(key):
        return True
    name, url, hint = TOKENS[key]
    print(f"\n[{name}] no token saved yet. Opening {url}\n  {hint} (press Enter to skip {name}).")
    try:
        webbrowser.open(url)
    except Exception:
        pass
    v = getpass.getpass(f"  {name} token: ").strip()
    if v:
        env[key] = v
        save_env(env)
    return bool(v)


def http(method, url, token=None, body=None, raw=None, ctype="application/json", ok404=False, tries=3):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    hdr = {"User-Agent": "knaris-deploy", "Accept": "application/json"}
    if token:
        hdr["Authorization"] = "Bearer " + token
    if data is not None:
        hdr["Content-Type"] = ctype
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, method=method, headers=hdr), timeout=120) as r:
                txt = r.read()
                return json.loads(txt) if txt else {}
        except urllib.error.HTTPError as e:
            txt = e.read().decode(errors="replace")
            if e.code == 404 and ok404:
                return None
            if e.code >= 500 and i < tries - 1:
                time.sleep(3)
                continue
            raise RuntimeError(f"{method} {url} -> {e.code}: {txt[:400]}")
        except urllib.error.URLError as e:
            if i == tries - 1:
                raise RuntimeError(f"network error: {e.reason}")
            time.sleep(3)


# ---------------- GitHub (push without git) ----------------
def project_files():
    for p in sorted(ROOT.rglob("*")):
        rel = p.relative_to(ROOT)
        if p.is_file() and not (set(rel.parts) & SKIP_DIRS) and rel.parts[0] != "data" and p.name not in SKIP_FILES and not p.name.endswith((".db", ".pyc")):
            yield rel.as_posix(), p


def github(env):
    t, api = env["GITHUB_TOKEN"], "https://api.github.com"
    login = http("GET", api + "/user", t)["login"]
    name = env.get("REPO_NAME", "knaris")
    repo = http("GET", f"{api}/repos/{login}/{name}", t, ok404=True)
    if not repo:
        vis = env.get("REPO_VISIBILITY", "public") == "private"
        repo = http("POST", api + "/user/repos", t, {"name": name, "private": vis, "auto_init": True,
                    "description": "KNARIS - Kenya National Resource Intelligence System (prototype)"})
        print(f"  created repo {login}/{name} ({'private' if vis else 'public'})")
        time.sleep(3)
    branch = repo.get("default_branch", "main")
    ref = http("GET", f"{api}/repos/{login}/{name}/git/ref/heads/{branch}", t)
    head = ref["object"]["sha"]
    old_tree = http("GET", f"{api}/repos/{login}/{name}/git/commits/{head}", t)["tree"]["sha"]
    tree = []
    for rel, p in project_files():
        blob = http("POST", f"{api}/repos/{login}/{name}/git/blobs", t,
                    {"content": base64.b64encode(p.read_bytes()).decode(), "encoding": "base64"})
        tree.append({"path": rel, "mode": "100755" if rel.endswith(".sh") else "100644", "type": "blob", "sha": blob["sha"]})
    new_tree = http("POST", f"{api}/repos/{login}/{name}/git/trees", t, {"tree": tree})["sha"]
    if new_tree == old_tree:
        print("  GitHub already up to date")
    else:
        c = http("POST", f"{api}/repos/{login}/{name}/git/commits", t,
                 {"message": "KNARIS deploy " + time.strftime("%Y-%m-%d %H:%M"), "tree": new_tree, "parents": [head]})
        http("PATCH", f"{api}/repos/{login}/{name}/git/refs/heads/{branch}", t, {"sha": c["sha"]})
        print(f"  pushed {len(tree)} files to {branch}")
    env["GITHUB_LOGIN"], env["REPO_NAME"], env["BRANCH"] = login, name, branch
    return f"https://github.com/{login}/{name}"


# ---------------- Neon ----------------
def neon(env):
    t, api, pname = env["NEON_API_KEY"], "https://console.neon.tech/api/v2", env.get("NEON_PROJECT", "knaris")
    if env.get("DATABASE_URL"):
        print("  reusing saved Neon database")
        return
    projects = http("GET", api + "/projects?limit=100", t).get("projects", [])
    proj = next((p for p in projects if p["name"] == pname), None)
    if not proj:
        res = http("POST", api + "/projects", t, {"project": {"name": pname}})
        env["DATABASE_URL"] = res["connection_uris"][0]["connection_uri"]
        print("  created Neon project", pname)
    else:
        pid = proj["id"]
        br = http("GET", f"{api}/projects/{pid}/branches", t)["branches"]
        br = next((b for b in br if b.get("default") or b.get("primary")), br[0])
        db = http("GET", f"{api}/projects/{pid}/branches/{br['id']}/databases", t)["databases"][0]["name"]
        role = http("GET", f"{api}/projects/{pid}/branches/{br['id']}/roles", t)["roles"][0]["name"]
        env["DATABASE_URL"] = http("GET", f"{api}/projects/{pid}/connection_uri?database_name={db}&role_name={role}", t)["uri"]
        print("  found existing Neon project", pname)
    save_env(env)


# ---------------- Netlify ----------------
def netlify_site(env):
    t, api = env["NETLIFY_TOKEN"], "https://api.netlify.com/api/v1"
    if env.get("NETLIFY_SITE_ID"):
        s = http("GET", f"{api}/sites/{env['NETLIFY_SITE_ID']}", t, ok404=True)
        if s:
            return s
    base = env.get("NETLIFY_NAME", "knaris")
    for i in range(6):
        name = base if i == 0 else f"{base}-{secrets.token_hex(3)}"
        try:
            s = http("POST", api + "/sites", t, {"name": name}, tries=1)
            env["NETLIFY_SITE_ID"] = s["id"]
            save_env(env)
            print("  created Netlify site", name)
            return s
        except RuntimeError as e:
            if "422" not in str(e):
                raise
    raise RuntimeError("could not find a free Netlify site name")


def netlify_deploy(env, site, api_url):
    web = ROOT / "apps" / "web"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in web.rglob("*"):
            if p.is_file():
                z.writestr(p.relative_to(web).as_posix(),
                           f'window.KNARIS_API = "{api_url}";\n' if p.name == "config.js" else p.read_bytes())
    http("POST", f"https://api.netlify.com/api/v1/sites/{site['id']}/deploys", env["NETLIFY_TOKEN"], raw=buf.getvalue(), ctype="application/zip")
    return site.get("ssl_url") or site["url"]


# ---------------- Render ----------------
def render_service(env, repo_url, name, root_dir, runtime, build, start, evars, health):
    t, api = env["RENDER_API_KEY"], "https://api.render.com/v1"
    svc = None
    for item in http("GET", f"{api}/services?name={name}&limit=20", t):
        if item["service"]["name"] == name:
            svc = item["service"]
    pairs = [{"key": k, "value": v} for k, v in evars.items()]
    if svc:
        http("PUT", f"{api}/services/{svc['id']}/env-vars", t, pairs)
        http("POST", f"{api}/services/{svc['id']}/deploys", t, {})
        print(f"  updated Render service {name} and triggered deploy")
    else:
        owner = http("GET", api + "/owners?limit=1", t)[0]["owner"]["id"]
        res = http("POST", api + "/services", t, {
            "type": "web_service", "name": name, "ownerId": owner, "repo": repo_url, "branch": env["BRANCH"], "autoDeploy": "yes", "rootDir": root_dir,
            "envVars": pairs, "serviceDetails": {"runtime": runtime, "plan": "free", "region": "oregon", "healthCheckPath": health,
                                                 "envSpecificDetails": {"buildCommand": build, "startCommand": start}}})
        svc = res["service"]
        print(f"  created Render service {name}")
    if "serviceDetails" not in svc or not svc["serviceDetails"].get("url"):
        svc = http("GET", f"{api}/services/{svc['id']}", t)
    return svc["serviceDetails"]["url"]


def render(env, repo_url, web_url):
    """Two services: the Python API (core rules + data) and the Node.js gateway (public entry point that enforces policy again)."""
    for k, n in [("SECRET_KEY", 32), ("GATEWAY_KEY", 24)] + [(s.upper() + "_WEBHOOK_SECRET", 24) for s in WEBHOOK_SYSTEMS]:
        env.setdefault(k, secrets.token_hex(n))
    env.setdefault("ADMIN_PASSWORD", secrets.token_urlsafe(12))
    save_env(env)
    api_env = {k: env[k] for k in ("DATABASE_URL", "SECRET_KEY", "ADMIN_PASSWORD", "GATEWAY_KEY", "COLLECTION_WEBHOOK_SECRET", "CUSTOMS_WEBHOOK_SECRET",
                                   "LABORATORY_WEBHOOK_SECRET", "CADASTRE_WEBHOOK_SECRET")}
    api_env.update(SEED_DEMO="1", PYTHON_VERSION="3.12.3", WEB_DIR="/nonexistent", REQUIRE_MFA="1", INTEGRATION_MODE="sandbox")
    api_url = render_service(env, repo_url, env.get("RENDER_NAME", "knaris-api"), "services/api", "python", "pip install -r requirements.txt", "python -m app", api_env, "/api/v1/health")
    gw_env = {"UPSTREAM_URL": api_url, "GATEWAY_KEY": env["GATEWAY_KEY"], "SECRET_KEY": env["SECRET_KEY"], "CORS_ORIGINS": web_url, "REQUIRE_MFA": "1", "NODE_VERSION": "22"}
    gw_url = render_service(env, repo_url, env.get("RENDER_GATEWAY_NAME", "knaris-gateway"), "services/gateway", "node", "node --version", "node server.js", gw_env, "/health")
    return api_url, gw_url


def wait_healthy(url, minutes=15):
    print(f"  waiting for {url} to build and start (free tier: a few minutes)...", flush=True)
    end = time.time() + minutes * 60
    while time.time() < end:
        try:
            with urllib.request.urlopen(url + "/api/v1/health", timeout=30) as r:
                if r.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(10)
    return False


def rollback(env):
    """Point the GitHub branch back at the previous commit; Render redeploys it automatically (backend rollback)."""
    t, api = env["GITHUB_TOKEN"], "https://api.github.com"
    login = http("GET", api + "/user", t)["login"]
    name = env.get("REPO_NAME", "knaris")
    repo = http("GET", f"{api}/repos/{login}/{name}", t)
    branch = repo.get("default_branch", "main")
    commits = http("GET", f"{api}/repos/{login}/{name}/commits?sha={branch}&per_page=2", t)
    if len(commits) < 2:
        raise RuntimeError("no earlier commit to roll back to")
    http("PATCH", f"{api}/repos/{login}/{name}/git/refs/heads/{branch}", t, {"sha": commits[1]["sha"], "force": True})
    print(f"  rolled {login}/{name}@{branch} back to {commits[1]['sha'][:7]} - Render will redeploy it.")
    print("  NOTE: running deploy again re-publishes your CURRENT local files. The web portal is not rolled back by this command.")


def main():
    print("KNARIS deploy - GitHub -> Neon -> Netlify -> Render (nothing is installed on this computer)")
    env = load_env()
    if "--rollback" in sys.argv:
        if not need_token(env, "GITHUB_TOKEN"):
            sys.exit("a GitHub token is needed to roll back")
        try:
            rollback(env)
        except RuntimeError as e:
            sys.exit("ERROR: " + str(e))
        return
    on = {k: need_token(env, k) for k in TOKENS}
    result, repo_url, db_ok = {}, None, False
    steps = [("GitHub", "GITHUB_TOKEN"), ("Neon", "NEON_API_KEY"), ("Netlify", "NETLIFY_TOKEN"), ("Render", "RENDER_API_KEY")]
    for n, k in steps:
        if not on[k]:
            print(f"  skipping {n} (no token)")
    try:
        ensure_vendor()
        if on["GITHUB_TOKEN"]:
            print("\n[1/4] GitHub"); repo_url = github(env); result["GitHub"] = repo_url
        if on["NEON_API_KEY"]:
            print("\n[2/4] Neon PostgreSQL"); neon(env); db_ok = True; result["Neon"] = "project 'knaris' (connection string saved locally)"
        site = None
        if on["NETLIFY_TOKEN"]:
            print("\n[3/4] Netlify"); site = netlify_site(env)
        api_url = gw_url = ""
        if on["RENDER_API_KEY"] and repo_url and db_ok:
            print("\n[4/4] Render (API + gateway)"); api_url, gw_url = render(env, repo_url, (site.get("ssl_url") or site["url"]) if site else "")
            result["API (private to gateway)"] = api_url; result["Gateway (public API address)"] = gw_url
        elif on["RENDER_API_KEY"]:
            print("  Render needs GitHub + Neon in the same run; skipped")
        if site:
            result["Web portal"] = netlify_deploy(env, site, gw_url)
        if gw_url:
            print("\n  Backend is building on Render...")
            wait_healthy(gw_url)
    except RuntimeError as e:
        print("\nERROR:", e, "\nFix the cause above and run the same command again - it picks up where it left off.")
        save_env(env)
        sys.exit(1)
    save_env(env)
    lines = [f"{k}: {v}" for k, v in result.items()] + [
        "Login users: admin, officer, revenue, auditor, security, inspector, lab, county, company, company2, exporter, geologist, enviro, investigator, executive, asm, transport",
        f"Password: {env.get('ADMIN_PASSWORD', '(see Render env)')}",
        "Privileged roles (admin, revenue, auditor, security) must enrol an authenticator app on first sign-in.",
        "Webhook secrets for partner systems (HMAC-SHA256 over the raw body, header X-Signature) are in deploy/knaris.env:",
        "  <SYSTEM>_WEBHOOK_SECRET  ->  POST <gateway>/api/v1/integrations/<system>/webhook   (systems: " + ", ".join(WEBHOOK_SYSTEMS) + ")"]
    CREDF.write_text("\n".join(lines) + "\n")
    print("\n=== DONE ===\n" + "\n".join(lines) + f"\n(saved in {CREDF})")


if __name__ == "__main__":
    main()
