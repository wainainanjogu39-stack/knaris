"""KNARIS API - standard-library HTTP server. Authorisation is enforced here AND by the Node.js gateway."""
import hmac, json, mimetypes, os, secrets, sys, time, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import auth, policy, resources, routes, security, state
from .db import DB
from .state import ApiError, now, uid, audit, cfg

HERE = Path(__file__).resolve().parent
V1 = "/api/v1"
ATTEMPTS = {}
mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("text/javascript", ".js")


# ---------- seed ----------
def _bootstrap_users(rows):
    """Demo mode creates every demo login. Otherwise (SEED_DEMO=0, e.g. the government profile) only the first administrator is created."""
    return rows if cfg("SEED_DEMO", "1") == "1" else rows[:1]


def seed():
    pw = cfg("ADMIN_PASSWORD")
    if not state.DB.run("SELECT 1 FROM users LIMIT 1"):
        if not pw:
            pw = secrets.token_urlsafe(12)
            print(f"[knaris] ADMIN_PASSWORD not set. Generated demo password: {pw}", flush=True)
        state.seed_pw = pw
        for m in ["titanium", "gold", "gemstones", "soda ash", "fluorspar"]:  # ILLUSTRATIVE placeholder rule only
            state.DB.run("INSERT INTO royalty_rules (id, mineral, rate, basis, effective_from, version, legal_status) VALUES (?,?,?,?,?,?,?)", (uid(), m, 0.05, "ILLUSTRATIVE value basis", "2026-01-01", "demo-0.1", "ILLUSTRATIVE_UNAPPROVED"))
            state.DB.run("INSERT INTO reference_prices VALUES (?,?,?,?,?,?,?)", (uid(), m, {"titanium": 40, "gold": 7000000, "gemstones": 900, "soda ash": 25, "fluorspar": 60}[m], "kg", "KES", "2026-12-01", "ILLUSTRATIVE demo reference"))
    if cfg("SEED_DEMO", "1") == "1" and not state.DB.run("SELECT 1 FROM operators LIMIT 1"):
        sysu, mo = {"u": "seed", "r": "platform_admin"}, {"u": "seed", "r": "mining_officer"}
        ops = []
        for name, county, mineral, site, lat, lon in [
                ("DEMO Kwale Titanium Ltd (synthetic)", "Kwale", "titanium", "Demo Kwale Dune Pit", -4.28, 39.55),
                ("DEMO Migori Gold Co (synthetic)", "Migori", "gold", "Demo Migori Shaft 1", -1.07, 34.47),
                ("DEMO Taita Gems Ltd (synthetic)", "Taita Taveta", "gemstones", "Demo Taita Gem Pit", -3.40, 38.35)]:
            op = resources.create("operators", sysu, {"name": name, "county": county, "type": "mining operator"})
            lic = resources.create("licences", sysu, {"operator_id": op["ref"], "mineral": mineral, "county": county, "valid_from": "2026-01-01", "valid_to": "2028-12-31"})
            st = resources.create("sites", sysu, {"licence_id": lic["ref"], "name": site, "county": county, "lat": lat, "lon": lon})
            for q in (1180, 1210, 1195, 1220, 9000 if mineral == "titanium" else 1200):  # last titanium batch is a deliberate outlier
                b = resources.create("extraction-batches", mo, {"site_id": st["ref"], "mineral": mineral, "quantity": q, "unit": "kg", "period": "2026-11"})
            resources.create("weight-tickets", mo, {"batch_id": b["ref"], "scale_id": "SCALE-DEMO-1", "calibration_ref": "CAL-DEMO", "gross": b["quantity"] + 300, "tare": 300, "unit": "kg"})
            resources.create("samples", mo, {"batch_id": b["ref"], "lab": "DEMO Lab"})
            ops.append(op)
        con = resources.create("consignments", mo, {"batch_ids": "KN-EXT-000001, KN-EXT-000002", "carrier": "DEMO Haulage", "destination": "Mombasa Port", "quantity": 1000, "unit": "kg", "operator_id": ops[0]["ref"]})
        resources.create("export-declarations", mo, {"consignment_id": con["ref"], "product": "titanium", "quantity": 1400, "unit": "kg", "destination": "DEMO Buyer, Country X", "declared_value": 28000, "invoice_no": "INV-DEMO-1"})
        resources.create("processing-batches", mo, {"facility": "DEMO Plant", "input_consignment_ids": con["ref"], "input_qty": 1000, "output_qty": 800, "tailings_qty": 100, "unit": "kg", "operator_id": ops[0]["ref"]})
        from .seed2 import seed2
        seed2()
        pw = pw or getattr(state, "seed_pw", None)
    if not state.DB.run("SELECT 1 FROM users LIMIT 1") or getattr(state, "seed_pw", None):
        ops = state.DB.run("SELECT id, county FROM operators ORDER BY created_at")
        o1, o2 = (ops[0]["id"], ops[1]["id"]) if len(ops) > 1 else (None, None)
        for u, r, o, c in _bootstrap_users([("admin", "platform_admin", None, None), ("officer", "mining_officer", None, None), ("revenue", "revenue_officer", None, None),
                           ("auditor", "auditor", None, None), ("security", "security_officer", None, None), ("inspector", "inspector", None, None),
                           ("lab", "laboratory_officer", None, None), ("county", "county_officer", None, "Kwale"), ("company", "company_admin", o1, None),
                           ("company2", "company_admin", o2, None), ("exporter", "exporter", o1, None), ("geologist", "geologist", None, None), ("enviro", "environment_officer", None, None),
                           ("investigator", "investigator", None, None), ("executive", "executive", None, None), ("asm", "asm_officer", None, None), ("transport", "transport_officer", None, None), ("legal", "legal_officer", None, None)]):
            state.DB.run("INSERT INTO users (id, username, pw_hash, role, created_at, operator_id, county, mfa_enabled) VALUES (?,?,?,?,?,?,?,0)", (uid(), u, auth.hash_pw(state.seed_pw), r, now(), o, c))
        state.seed_pw = None


# ---------- HTTP ----------
class Handler(BaseHTTPRequestHandler):
    server_version = "KNARIS"
    _raw = None

    def log_message(self, fmt, *a):
        sys.stderr.write("[knaris] %s %s\n" % (self.address_string(), fmt % a))

    def ip(self):
        if self.trusted_gateway():
            return (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip() or self.client_address[0]
        return self.client_address[0]

    def trusted_gateway(self):
        k = cfg("GATEWAY_KEY")
        return bool(k) and hmac.compare_digest(self.headers.get("X-Gateway-Key", ""), k)

    def _headers(self, code, ctype, length, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        origin = (self.headers.get("Origin") or "").rstrip("/")
        if origin and origin in [o.strip().rstrip("/") for o in cfg("CORS_ORIGINS").split(",") if o.strip()]:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Vary", "Origin")
        self.end_headers()

    def send_json(self, code, obj):
        raw = json.dumps(obj, default=str).encode()
        self._headers(code, "application/json", len(raw))
        self.wfile.write(raw)

    def do_OPTIONS(self):
        self._headers(204, "text/plain", 0)

    def do_GET(self):
        self.handle_any("GET")

    def do_POST(self):
        self.handle_any("POST")

    def handle_any(self, method):
        self._raw = None
        try:
            u = urlparse(self.path)
            path = u.path.rstrip("/") or "/"
            if path.startswith("/api/"):
                out = self.api(method, path, parse_qs(u.query))
                if isinstance(out, routes.Raw):
                    self._headers(200, out.ctype, len(out.body), out.headers)
                    return self.wfile.write(out.body)
                return self.send_json(200, out)
            if method == "GET":
                return self.static(path)
            raise ApiError(404, "not found")
        except ApiError as e:
            self.send_json(e.code, {"error": e.msg, **e.extra})
        except Exception:
            traceback.print_exc()
            self.send_json(500, {"error": "internal error"})

    def raw_body(self):
        if self._raw is None:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 1_000_000:
                raise ApiError(413, "request too large")
            self._raw = self.rfile.read(n) if n else b""
        return self._raw

    def body(self):
        try:
            return json.loads(self.raw_body() or b"{}")
        except ValueError:
            raise ApiError(400, "invalid JSON")

    def claims(self):
        h = self.headers.get("Authorization", "")
        if not h.startswith("Bearer "):
            raise ApiError(401, "login required")
        return auth.read_token(h[7:])

    def api(self, method, path, q):
        ip = self.ip()
        if cfg("GATEWAY_KEY") and path != V1 + "/health" and not self.trusted_gateway():  # backend refuses traffic that bypasses the gateway
            security.log_event("GATEWAY_BYPASS", ip=self.client_address[0], severity="critical", detail={"path": path})
            raise ApiError(403, "direct access is not permitted")
        parts = path[len(V1) + 1:].split("/")
        if parts == ["internal", "security-events"] and method == "POST":
            if not self.trusted_gateway():
                raise ApiError(403, "gateway only")
            b = self.body()
            if b.get("kind") in ("RATE_LIMITED", "AUTHZ_DENIED", "TOKEN_INVALID", "MFA_BLOCKED", "BODY_TOO_LARGE", "IDS_BLOCKED"):
                security.log_event(b["kind"], str(b.get("actor", ""))[:60], str(b.get("ip", ""))[:60], "medium", {"source": "gateway", "path": str(b.get("path", ""))[:120]})
            return {"ok": True}
        r, args = routes.find(method, path)
        user = None
        if not (r and r["public"]):
            user = self.claims()
            row = state.DB.run("SELECT disabled, token_epoch FROM users WHERE username = ?", (user["u"],))
            if not row or row[0].get("disabled") or int(row[0].get("token_epoch") or 0) != int(user.get("ep") or 0):
                raise ApiError(401, "session revoked or account disabled")
            role = user["r"]
            if auth.mfa_required(role) and not user.get("m") and path not in policy.MFA_EXEMPT:
                raise ApiError(403, "multi-factor authentication required for your role", {"mfa_required": True})
            if not policy.allowed(method, path, role):
                security.log_event("AUTHZ_DENIED", user["u"], ip, "medium", {"path": path, "method": method})
                raise ApiError(403, f"role '{role}' is not permitted to {method} this resource")
        ctx = routes.Ctx(self, method, path, parts, user, q, ip)
        if r:
            ctx.args = args
            return r["fn"](ctx)
        return self.register_route(method, parts, ctx)

    def register_route(self, method, parts, c):
        p0 = parts[0]
        if p0 in resources.RES:
            res = p0
            if len(parts) == 1 and method == "GET":
                return resources.list_rows(resources.RES[res]["table"], c.user)
            if len(parts) == 1 and method == "POST":
                return resources.create(res, c.user, c.body)
            if len(parts) == 2 and method == "GET":
                return resources.get_one(res, parts[1], c.user)
        raise ApiError(404, "unknown endpoint")

    def static(self, path):
        web = Path(cfg("WEB_DIR") or HERE.parents[2] / "apps" / "web")
        if not web.is_dir():
            raise ApiError(404, "KNARIS API is running. Web portal is hosted separately.")
        f = (web / ("index.html" if path == "/" else path.lstrip("/"))).resolve()
        if web.resolve() not in f.parents or not f.is_file():
            if "." in path.rsplit("/", 1)[-1]:
                raise ApiError(404, "not found")  # missing asset: a real 404 lets the browser fall back to the CDN copy
            f = web / "index.html"
        raw = f.read_bytes()
        self._headers(200, mimetypes.guess_type(f.name)[0] or "application/octet-stream", len(raw))
        self.wfile.write(raw)


def build_server(host=None, port=8000, db_url=None):
    state.DB = DB(db_url or cfg("DATABASE_URL") or "sqlite:///" + str(HERE.parents[2] / "data" / "knaris.db"))
    state.DB.migrate(HERE.parent / "migrations")
    resources.ensure_register_tables()
    seed()
    return ThreadingHTTPServer((host or cfg("HOST", "0.0.0.0"), port), Handler)


def main():
    from . import profile
    profile.enforce()  # no-op unless DEPLOYMENT_PROFILE=government
    port = int(cfg("PORT", "8000"))
    srv = build_server(port=port)
    print(f"[knaris] listening on :{port} ({'postgres' if state.DB.pg else 'sqlite'})", flush=True)
    srv.serve_forever()
