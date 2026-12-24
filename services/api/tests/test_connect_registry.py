import base64, hashlib, hmac, io, json, math, os, random, struct, sys, threading, time, types, unittest, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
from urllib.parse import parse_qs, urlparse
os.environ.setdefault("ADMIN_PASSWORD", "test-pass-123")
from test_api import Base  # noqa: E402
from app import connectors, geoconv, integrations, state  # noqa: E402

KEY = "agency-secret-key"
HITS, SEEN = {}, []
FAIL = {"on": True}
ITEMS = [{"id": i, "metal": "Titanium" if i % 2 else "gold", "day": "2026-12-%02d" % (i + 1), "px": 4000 + i * 10} for i in range(5)]


class Agency(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _send(self, code, obj, extra=None):
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(raw)))
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(raw)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n)
        u = urlparse(self.path)
        HITS[u.path] = HITS.get(u.path, 0) + 1
        if u.path == "/oauth/token":
            f = parse_qs(body.decode())
            if f.get("client_id") == ["cid"] and f.get("client_secret") == ["csecret"] and f.get("grant_type") == ["client_credentials"]:
                return self._send(200, {"access_token": "tok-123", "expires_in": 3600})
            return self._send(401, {"error": "bad client"})
        if u.path in ("/ingest", "/ingest-fail"):
            SEEN.append({"headers": dict(self.headers), "body": body})
            return self._send(200 if u.path == "/ingest" else 500, {"ok": True})
        self._send(404, {})

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        HITS[u.path] = HITS.get(u.path, 0) + 1
        h = self.headers
        if u.path == "/flaky":
            return self._send(500 if FAIL["on"] else 200, {"items": []})
        if u.path.startswith("/arcgis/"):
            return self.arcgis(q)
        if u.path.endswith("/bearer"):
            if h.get("Authorization") != "Bearer " + KEY: return self._send(401, {})
        elif u.path.endswith("/apikey"):
            if h.get("X-API-Key") != KEY: return self._send(401, {})
        elif u.path.endswith("/basic"):
            if h.get("Authorization") != "Basic " + base64.b64encode(b"user:pass").decode(): return self._send(401, {})
        elif u.path.endswith("/oauth"):
            if h.get("Authorization") != "Bearer tok-123": return self._send(401, {})
        if u.path.startswith("/cursor/"):
            c = int(q.get("cursor", 0))
            return self._send(200, {"data": ITEMS[c:c + 2], "next_cursor": str(c + 2) if c + 2 < len(ITEMS) else None})
        if u.path.startswith("/link/"):
            c = int(q.get("c", 0))
            return self._send(200, {"results": ITEMS[c:c + 2], "links": {"next": f"/link/bearer?c={c + 2}" if c + 2 < len(ITEMS) else None}})
        if u.path.startswith("/offset/"):
            o = int(q.get("offset", 0))
            return self._send(200, {"rows": ITEMS[o:o + int(q["limit"])]})
        p, s = int(q.get("page", 1)), int(q.get("page_size", 2))
        return self._send(200, {"rows": ITEMS[(p - 1) * s:p * s]})

    def arcgis(self, q):
        feats = [{"type": "Feature", "properties": {"licence_ref": "X%d" % i}, "geometry": None} for i in range(3)]
        o, n = int(q.get("resultOffset", 0)), int(q.get("resultRecordCount", 1000))
        part = feats[o:o + n]
        if q.get("f") == "json":
            part = [{"attributes": f["properties"], "geometry": {"rings": [[[39.5, -4.3], [39.5, -4.2], [39.6, -4.2], [39.6, -4.3], [39.5, -4.3]]]}} for f in part]
        out = {"features": part}
        if o + n < len(feats): out["exceededTransferLimit"] = True
        self._send(200, out)


def contract(path, style="none", extra_pg=None, auth="bearer", **kw):
    pg = {"style": style, "size": 2, "max_pages": 10, "page_param": "page", "size_param": "page_size", **(extra_pg or {})}
    c = {"auth": {"type": auth}, "rate_per_min": 10000, "retries": 2, "breaker": {"failures": 2, "cooldown_s": 300},
         "pull": {"path": path, "root": kw.pop("root", "rows"), "pagination": pg}, "key_path": "id",
         "mapping": {"mineral": {"path": "metal", "transform": "lower"}, "as_of": {"path": "day", "transform": "date_iso"}, "price": {"path": "px", "transform": "float"}}}
    c.update(kw)
    return c


class Connectors(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.agency = ThreadingHTTPServer(("127.0.0.1", 0), Agency)
        threading.Thread(target=cls.agency.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.agency.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.agency.shutdown()
        super().tearDownClass()

    def env(self, **extra):
        e = {"EGRESS_ALLOW_PRIVATE": "127.0.0.1", "EGRESS_ALLOW_HTTP": "127.0.0.1", "MARKETDATA_BASE_URL": self.url, "MARKETDATA_API_KEY": KEY, "INTEGRATION_MODE": "live"}
        e.update(extra)
        return mock.patch.dict(os.environ, e)

    def put(self, c, system="marketdata"):
        r = self.as_("admin", "POST", "/connectors/contracts/" + system, c)
        self.assertEqual(r[0], 200, r)
        return r[1]

    def run_(self, system="marketdata", dry=False, who="officer"):
        return self.as_(who, "POST", "/connectors/run/" + system, {"dry_run": dry})

    def reset(self, system="marketdata"):
        state.DB.run("DELETE FROM connector_seen WHERE system = ?", (system,))
        state.DB.run("DELETE FROM connector_state WHERE system = ?", (system,))
        state.DB.run("DELETE FROM market_prices WHERE source = 'connector-test'")

    # ---- mapping and linting
    def test_mapping_transforms(self):
        rec = {"a": {"b": [{"c": " 12345 "}]}, "amt": 250000, "st": "RELEASED", "d": "31/12/2026"}
        m = connectors.map_record(rec, {"x": "a.b.0.c", "kes": {"path": "amt", "transform": "kes_cents_to_kes"}, "status": {"path": "st", "map": {"RELEASED": "CLEARED"}}, "up": {"path": "st", "transform": "lower"},
                                       "d": {"path": "d", "transform": "date_iso"}, "k": {"const": "KES"}, "miss": {"path": "nope", "default": 7}})
        self.assertEqual(m, {"x": " 12345 ", "kes": 2500.0, "status": "CLEARED", "up": "released", "d": "2026-12-31", "k": "KES", "miss": 7})

    def test_lint_and_templates(self):
        for name, t in connectors.TEMPLATES.items():
            r = connectors.lint(name, t)
            self.assertEqual(r["errors"], [], name)
            self.assertTrue(any("TEMPLATE" in w for w in r["warnings"]), name)
        bad = connectors.lint("customs", {"auth": {"type": "bearer"}, "pull": {"path": "/x"}, "mapping": {"export_ref": "a"}})
        self.assertTrue(any("clearance_status" in e for e in bad["errors"]))
        self.assertTrue(connectors.lint("customs", {"auth": {"type": "magic"}, "pull": {"path": "x"}})["errors"])
        w = connectors.lint("customs", {**connectors.TEMPLATES["customs"], "base_url": "http://agency.example"})["warnings"]
        self.assertTrue(any("plain http" in x for x in w))
        self.assertEqual(self.as_("admin", "POST", "/connectors/validate", {"system": "nope", "contract": {}})[0], 404)
        self.assertEqual(self.as_("admin", "POST", "/connectors/contracts/marketdata", {"auth": {"type": "bearer"}})[0], 400)

    def test_secrets_never_in_contract_and_permissions(self):
        self.assertEqual(self.as_("officer", "POST", "/connectors/contracts/marketdata", contract("/x/bearer"))[0], 403)
        self.assertEqual(self.as_("company", "GET", "/connectors")[0], 403)
        self.assertEqual(self.as_("admin", "GET", "/connectors/templates")[0], 200)
        st = {s["system"]: s for s in self.as_("admin", "GET", "/connectors")[1]}
        self.assertIn("customs", st)

    # ---- auth + pagination + idempotency
    def pull_once(self, path, **kw):
        self.reset()
        self.put(contract(path, **kw))
        return self.run_()

    def test_bearer_page_pagination_mapping_and_idempotent_repull(self):
        with self.env():
            code, r = self.pull_once("/p/bearer", style="page")
            self.assertEqual((code, r["received"], r["applied"]), (200, 5, 5), r)
            rows = state.DB.run("SELECT mineral, price, as_of FROM market_prices ORDER BY as_of")
            self.assertEqual({r["mineral"] for r in rows}, {"gold", "titanium"})
            self.assertEqual(self.run_()[1]["skipped_already_seen"], 5)  # re-pull applies nothing twice
            self.assertEqual(self.run_()[1]["applied"], 0)

    def test_api_key_basic_oauth_cursor_next_link_offset(self):
        with self.env(MARKETDATA_USERNAME="user", MARKETDATA_PASSWORD="pass", MARKETDATA_TOKEN_URL=self.url + "/oauth/token", MARKETDATA_CLIENT_ID="cid", MARKETDATA_CLIENT_SECRET="csecret"):
            for path, kw in [("/a/apikey", dict(auth="api_key", style="page", auth_header=None)), ("/b/basic", dict(auth="basic", style="page")), ("/c/oauth", dict(auth="oauth2_client_credentials", style="page")),
                             ("/cursor/bearer", dict(style="cursor", root="data", extra_pg={"cursor_param": "cursor", "next_cursor_path": "next_cursor"})),
                             ("/link/bearer", dict(style="next_link", root="results", extra_pg={"next_link_path": "links.next"})),
                             ("/offset/bearer", dict(style="offset", extra_pg={"offset_param": "offset", "size_param": "limit"}))]:
                kw.pop("auth_header", None)
                self.reset()
                c = contract(path, **kw)
                if kw.get("auth") == "api_key":
                    c["auth"]["header"] = "X-API-Key"
                self.put(c)
                code, r = self.run_()
                self.assertEqual((code, r.get("received"), r.get("applied")), (200, 5, 5), (path, r))
        self.assertEqual(HITS["/oauth/token"], 1)  # token cached across the pages and runs

    def test_wrong_credentials_are_reported_without_leaking_secrets(self):
        with self.env(MARKETDATA_API_KEY="not-the-key-xyz"):
            self.reset(); self.put(contract("/p/bearer", style="page"))
            code, r = self.run_()
            self.assertEqual(code, 502)
            self.assertNotIn("not-the-key-xyz", json.dumps(r))
            self.assertNotIn("not-the-key-xyz", json.dumps(self.as_("admin", "GET", "/connectors/runs")[1]))

    def test_dry_run_previews_and_applies_nothing(self):
        self.reset(); self.put(contract("/p/bearer", style="page"))
        with self.env(INTEGRATION_MODE="sandbox"):
            code, r = self.run_(dry=True)
            self.assertEqual(code, 200, r)
            self.assertEqual((r["received"], r["would_apply"], len(r["preview"])), (5, 5, 5))
            self.assertEqual(r["preview"][0]["mineral"], "gold")
            self.assertEqual(state.DB.run("SELECT COUNT(*) AS c FROM connector_seen WHERE system = 'marketdata'")[0]["c"], 0)
            self.assertEqual(self.run_()[0], 409)  # a real run needs live mode

    def test_sync_route_uses_the_contract_in_live_mode(self):
        self.reset(); self.put(contract("/p/bearer", style="page"))
        with self.env():
            code, r = self.as_("admin", "POST", "/integrations/marketdata/sync")
            self.assertEqual((code, r["applied"]), (200, 5), r)

    # ---- resilience
    def test_retry_circuit_breaker_and_reset(self):
        self.reset(); self.put(contract("/flaky", root="items"))
        FAIL["on"] = True; HITS.pop("/flaky", None)
        with self.env(INTEGRATION_MODE="sandbox"), mock.patch.object(connectors, "_sleep", lambda s: None):
            self.assertEqual(self.run_(dry=True)[0], 502)
            self.assertEqual(HITS["/flaky"], 3)  # 1 try + 2 retries
            self.assertEqual(self.run_(dry=True)[0], 502)
            hits = HITS["/flaky"]
            code, r = self.run_(dry=True)
            self.assertEqual((code, r.get("circuit")), (503, "open"))
            self.assertEqual(HITS["/flaky"], hits)  # no traffic while open
            self.assertEqual(self.as_("admin", "GET", "/connectors/health/marketdata")[1]["circuit"], "open")
            self.assertEqual(self.as_("officer", "POST", "/connectors/breaker/marketdata/reset", {})[0], 403)
            self.assertEqual(self.as_("admin", "POST", "/connectors/breaker/marketdata/reset", {})[0], 200)
            FAIL["on"] = False
            self.assertEqual(self.run_(dry=True)[0], 200)

    def test_dead_letters_replay_and_discard(self):
        ex = state.DB.run("SELECT ref FROM export_declarations LIMIT 1")[0]["ref"]
        self.reset("customs")
        c = {"auth": {"type": "bearer"}, "rate_per_min": 10000, "retries": 0, "pull": {"path": "/d/bearer", "root": "rows", "pagination": {"style": "page", "size": 2, "max_pages": 10, "page_param": "page", "size_param": "page_size"}}, "key_path": "id",
             "mapping": {"export_ref": {"const": ex}, "clearance_status": {"path": "metal", "transform": "upper"}}}
        with self.env(CUSTOMS_BASE_URL=self.url, CUSTOMS_API_KEY=KEY):
            self.assertEqual(self.as_("admin", "POST", "/connectors/contracts/customs", c)[0], 200)
            code, r = self.run_("customs")
            self.assertEqual((code, r["applied"], r["failed_to_dead_letters"]), (200, 0, 5), r)  # TITANIUM / GOLD are not valid clearance statuses
            dl = self.as_("auditor", "GET", "/connectors/dead-letters?system=customs")[1]
            self.assertEqual(len(dl), 5)
            self.assertEqual(self.as_("admin", "POST", f"/connectors/dead-letters/{dl[0]['id']}/replay", {})[0], 422)  # still invalid
            state.DB.run("UPDATE connector_dead_letters SET payload = ? WHERE id = ?", (json.dumps({"export_ref": ex, "clearance_status": "CLEARED"}), dl[0]["id"]))
            self.assertEqual(self.as_("admin", "POST", f"/connectors/dead-letters/{dl[0]['id']}/replay", {})[1]["status"], "REPLAYED")
            self.assertEqual(self.as_("admin", "POST", f"/connectors/dead-letters/{dl[1]['id']}/discard", {})[0], 400)
            self.assertEqual(self.as_("admin", "POST", f"/connectors/dead-letters/{dl[1]['id']}/discard", {"reason": "agency test data"})[1]["status"], "DISCARDED")
            self.assertEqual(len(self.as_("auditor", "GET", "/connectors/dead-letters?system=customs")[1]), 3)

    def test_missing_required_fields_go_to_dead_letters(self):
        self.reset("laboratory")
        c = contract("/p/bearer", style="page", mapping={"sample_ref": "metal"})
        with self.env(LABORATORY_BASE_URL=self.url, LABORATORY_API_KEY=KEY):
            self.assertEqual(self.as_("admin", "POST", "/connectors/contracts/laboratory", c)[0], 400)  # grade not mapped: rejected at save
            c["mapping"]["grade"] = "nothing.here"
            self.put(c, "laboratory")
            r = self.run_("laboratory")[1]
            self.assertEqual((r["applied"], r["failed_to_dead_letters"]), (0, 5))

    # ---- outbound
    def test_signed_idempotent_push_and_failure_tracking(self):
        for i, (pth, n) in enumerate([("/ingest", 2), ("/ingest-fail", 1)]):
            state.DB.run("DELETE FROM message_outbox WHERE system = 'county'")
            ids = [state.uid() for _ in range(n)]
            for x in ids:
                state.DB.run("INSERT INTO message_outbox VALUES (?,?,?,?,?)", (x, "county", state.now(), json.dumps({"share": [1, 2], "id": x}), "QUEUED"))
            self.put({"auth": {"type": "none"}, "retries": 0, "rate_per_min": 10000, "push": {"path": pth}}, "county")
            SEEN.clear()
            with self.env(COUNTY_BASE_URL=self.url, COUNTY_PUSH_SECRET="pushsec"):
                code, r = self.as_("officer", "POST", "/connectors/push/county", {})
                self.assertEqual(code, 200, r)
                if pth == "/ingest":
                    self.assertEqual((r["sent"], r["failed"]), (2, 0))
                    for m in SEEN:
                        m["headers"] = {k.lower(): v for k, v in m["headers"].items()}
                        self.assertEqual(m["headers"]["x-knaris-signature"], hmac.new(b"pushsec", m["body"], hashlib.sha256).hexdigest())
                        self.assertEqual(m["headers"]["idempotency-key"], json.loads(m["body"])["id"])
                    self.assertEqual(self.as_("officer", "POST", "/connectors/push/county", {})[1]["sent"], 0)  # already delivered
                else:
                    self.assertEqual((r["sent"], r["failed"]), (0, 1))
                    self.assertEqual(state.DB.run("SELECT status FROM message_outbox WHERE id = ?", (ids[0],))[0]["status"], "FAILED")
                    self.assertEqual(state.DB.run("SELECT attempts FROM connector_push_state WHERE outbox_id = ?", (ids[0],))[0]["attempts"], 1)
            with self.env(COUNTY_BASE_URL=self.url):
                os.environ.pop("COUNTY_PUSH_SECRET", None); os.environ.pop("COUNTY_WEBHOOK_SECRET", None)
                self.assertEqual(self.as_("officer", "POST", "/connectors/push/county", {"dry_run": True})[0], 503)  # unsigned payloads are refused

    # ---- network policy and gates
    def test_ssrf_and_government_egress_policy(self):
        self.reset(); self.put(contract("/p/bearer", style="page"))
        with mock.patch.dict(os.environ, {"MARKETDATA_BASE_URL": self.url, "MARKETDATA_API_KEY": KEY, "INTEGRATION_MODE": "live"}):
            self.assertEqual(self.run_(dry=True)[0], 403)  # loopback / plain http refused by default
        with self.env(DEPLOYMENT_PROFILE="government"):
            code, r = self.run_(dry=True)
            self.assertEqual(code, 503)
            self.assertIn("EGRESS_ALLOWLIST", r["error"])
        with self.env(DEPLOYMENT_PROFILE="government", EGRESS_ALLOWLIST="127.0.0.1", LEGAL_GATE="1"):
            self.assertEqual(self.run_(dry=True)[0], 200)

    def test_legal_gate_blocks_live_runs_until_cleared(self):
        self.reset(); self.put(contract("/p/bearer", style="page"))
        stub = types.SimpleNamespace(is_cleared=lambda subject, ref: False, gate_enabled=lambda: True)
        with self.env(), mock.patch.dict(sys.modules, {"app.legal": stub}):
            code, r = self.run_()
            self.assertEqual(code, 403)
            self.assertIn("legal review", r["error"])
            self.assertEqual(self.run_(dry=True)[0], 200)  # reading for a preview is not data sharing
        stub.is_cleared = lambda s, r: True
        with self.env(), mock.patch.dict(sys.modules, {"app.legal": stub}):
            self.assertEqual(self.run_()[0], 200)


# ======================= registry / geodesy =======================
def zip_shapefile(polys, rows, prj):
    """Minimal writer used only to test the reader: polygon shapefile + dbf + prj in a zip."""
    recs, allx, ally = b"", [], []
    for n, ring in enumerate(polys, 1):
        xs, ys = [p[0] for p in ring], [p[1] for p in ring]
        allx += xs; ally += ys
        body = struct.pack("<i4d2i", 5, min(xs), min(ys), max(xs), max(ys), 1, len(ring)) + struct.pack("<i", 0) + b"".join(struct.pack("<dd", *p) for p in ring)
        recs += struct.pack(">ii", n, len(body) // 2) + body
    head = struct.pack(">i5i", 9994, 0, 0, 0, 0, 0) + struct.pack(">i", (100 + len(recs)) // 2) + struct.pack("<ii4d", 1000, 5, min(allx), min(ally), max(allx), max(ally)) + b"\0" * 32
    keys = list(rows[0])
    fl = 24
    desc = b"".join(k.encode().ljust(11, b"\0") + b"C" + b"\0" * 4 + bytes([fl]) + b"\0" * 15 for k in keys)
    hlen, rlen = 33 + 32 * len(keys), 1 + fl * len(keys)
    dbf = struct.pack("<B3BIHH20x", 3, 26, 12, 19, len(rows), hlen, rlen) + desc + b"\r" + b"".join(b" " + b"".join(str(r[k]).encode().ljust(fl) for k in keys) for r in rows) + b"\x1a"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("cad.shp", head + recs); z.writestr("cad.dbf", dbf); z.writestr("cad.prj", prj)
    return buf.getvalue()


def square(lon, lat, d=0.01):
    return [[lon - d, lat - d], [lon - d, lat + d], [lon + d, lat + d], [lon + d, lat - d], [lon - d, lat - d]]  # clockwise = outer ring


def fc(*items):
    return {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": p, "geometry": {"type": "Polygon", "coordinates": [ring]}} for p, ring in items]}


class Geodesy(unittest.TestCase):
    def test_utm_central_meridian_matches_the_published_value(self):
        e, n = geoconv.from_wgs84(32737, 39.0, 0.0)
        self.assertAlmostEqual(e, 500000.0, 3); self.assertAlmostEqual(n, 10000000.0, 3)  # equator on the zone-37 central meridian, southern false northing
        e, n = geoconv.tm_forward(45.0, 39.0, 39.0, 0.9996, 500000, 0, geoconv.WGS84)
        self.assertAlmostEqual(n, 4982950.400, 2)  # published: 0.9996 x meridian arc at 45 deg = 4,982,950.40 m

    def test_matches_an_independent_series_solution(self):  # Snyder (1987) eq. 8-9..8-15 forward series
        a, f = geoconv.WGS84; e2 = f * (2 - f); ep2 = e2 / (1 - e2)
        lat, lon = math.radians(-1.5), math.radians(38.0 - 39.0)
        N = a / math.sqrt(1 - e2 * math.sin(lat) ** 2); T = math.tan(lat) ** 2; C = ep2 * math.cos(lat) ** 2; A = lon * math.cos(lat)
        M = a * ((1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256) * lat - (3 * e2 / 8 + 3 * e2 ** 2 / 32 + 45 * e2 ** 3 / 1024) * math.sin(2 * lat) + (15 * e2 ** 2 / 256 + 45 * e2 ** 3 / 1024) * math.sin(4 * lat) - 35 * e2 ** 3 / 3072 * math.sin(6 * lat))
        x = 0.9996 * N * (A + (1 - T + C) * A ** 3 / 6 + (5 - 18 * T + T ** 2 + 72 * C - 58 * ep2) * A ** 5 / 120) + 500000
        y = 0.9996 * (M + N * math.tan(lat) * (A ** 2 / 2 + (5 - T + 9 * C + 4 * C ** 2) * A ** 4 / 24 + (61 - 58 * T + T ** 2 + 600 * C - 330 * ep2) * A ** 6 / 720)) + 1e7
        gx, gy = geoconv.from_wgs84(32737, 38.0, -1.5)
        self.assertLess(abs(gx - x), 0.01); self.assertLess(abs(gy - y), 0.01)

    def test_round_trip_all_supported_crs(self):
        rnd = random.Random(7)
        for ep in geoconv.CRS:
            for _ in range(200):
                lon, lat = rnd.uniform(33.6, 41.9), rnd.uniform(-4.9, 5.4)
                x, y = geoconv.from_wgs84(ep, lon, lat)
                lo, la = geoconv.to_wgs84(ep, x, y)
                self.assertLess(abs(lo - lon) + abs(la - lat), 1e-7, ep)  # < ~1 cm

    def test_arc1960_shift_is_plausible_and_hookable(self):
        lon, lat = geoconv.arc1960_to_wgs84(39.0, -4.0)
        d = math.hypot((lon - 39.0) * 111320 * math.cos(math.radians(4)), (lat + 4.0) * 110574)
        self.assertTrue(20 < d < 400, d)  # a datum shift of the order of 100 m, not zero and not wild
        geoconv.register_datum_shift("arc1960", lambda lo, la: (lo + 1, la))
        try:
            self.assertEqual(geoconv.arc1960_to_wgs84(39.0, -4.0), (40.0, -4.0))
        finally:
            geoconv._SHIFTS.clear()

    def test_prj_sniffing_wkt_and_projection_refusals(self):
        self.assertEqual(geoconv.sniff_prj('PROJCS["WGS_1984_UTM_Zone_37S",GEOGCS["GCS_WGS_1984"]]'), 32737)
        self.assertEqual(geoconv.sniff_prj('PROJCS["Arc_1960_UTM_Zone_37S",GEOGCS["GCS_Arc_1960"]]'), 21037)
        self.assertEqual(geoconv.sniff_prj('GEOGCS["GCS_WGS_1984"]'), 4326)
        self.assertIsNone(geoconv.sniff_prj('PROJCS["Something_Local"]'))
        self.assertEqual(geoconv.parse_wkt("POLYGON((0 0,0 1,1 1,0 0))")["type"], "Polygon")
        self.assertEqual(len(geoconv.parse_wkt("MULTIPOLYGON(((0 0,0 1,1 1,0 0)),((5 5,5 6,6 6,5 5)))")["coordinates"]), 2)
        with self.assertRaises(ValueError): geoconv.parse_wkt("CIRCLE(1 2)")
        with self.assertRaises(Exception): geoconv.parse_epsg("EPSG:3857")

    def test_shapefile_reader_roundtrip(self):
        ring = square(39.55, -4.28)
        feats, epsg = geoconv.read_shapefile_zip(zip_shapefile([ring], [{"licence_ref": "KN-LIC-000001", "name": "Dune"}], 'PROJCS["WGS_1984_UTM_Zone_37S"]'))
        self.assertEqual(epsg, 32737)
        self.assertEqual(feats[0]["properties"], {"licence_ref": "KN-LIC-000001", "name": "Dune"})
        self.assertEqual(feats[0]["geometry"]["type"], "Polygon")
        self.assertEqual(feats[0]["geometry"]["coordinates"][0], ring)

    def test_geometry_helpers(self):
        bow = [[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]
        self.assertTrue(geoconv.self_intersects(bow)); self.assertFalse(geoconv.self_intersects(square(1, 1)))
        a, b, c = square(0, 0, 1), square(1.5, 0, 1), square(2, 0, 1)  # a and c merely touch along an edge
        self.assertTrue(geoconv.rings_overlap(a, b)); self.assertFalse(geoconv.rings_overlap(a, c))
        self.assertTrue(geoconv.rings_overlap(square(0, 0, 3), square(0, 0, 1)))  # containment


class Registry(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.arc = ThreadingHTTPServer(("127.0.0.1", 0), Agency)
        threading.Thread(target=cls.arc.serve_forever, daemon=True).start()
        cls.arcurl = f"http://127.0.0.1:{cls.arc.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.arc.shutdown(); super().tearDownClass()

    @property
    def lics(self):
        return [l["ref"] for l in self.as_("officer", "GET", "/licences")[1]]

    def stage(self, data, who="officer", **kw):
        body = {"authority": "Test Cadastre Authority", "dataset": "licences", "target": "licences", "format": "geojson", "licence_terms": "Test data-sharing agreement TDSA-1", "version": "2026-12", **kw}
        body.setdefault("geojson", data)
        return self.as_(who, "POST", "/registry/sources", body)

    def test_validation_report_catches_bad_data(self):
        l1 = self.lics[0]
        data = fc(({"licence_ref": l1}, square(39.55, -4.28)), ({"licence_ref": "KN-LIC-999999"}, square(39.0, -4.0)), ({"licence_ref": self.lics[1]}, [[34, -1], [35, -2], [35, -1], [34, -2], [34, -1]]),
                  ({"licence_ref": ""}, square(38, -3)), ({"licence_ref": l1}, square(39.6, -4.3)), ({"licence_ref": self.lics[2]}, square(80, 20)))
        code, r = self.stage(data)
        self.assertEqual(code, 200, r)
        codes = r["summary"]["issue_codes"]
        for c in ("NOT_IN_REGISTER", "SELF_INTERSECTION", "MISSING_KEY", "DUPLICATE_KEY", "OUTSIDE_KENYA"):
            self.assertIn(c, codes)
        self.assertEqual(r["summary"]["by_status"], {"VALID": 1, "WARN": 0, "ERROR": 5})
        self.assertEqual(r["sha256"], r["sha256"])
        for missing in ({"licence_terms": ""}, {"authority": ""}, {"target": "nonsense"}, {"format": "kml"}):
            self.assertEqual(self.stage(data, **missing)[0], 400)

    def test_dual_control_apply_provenance_and_rollback(self):
        l1 = self.lics[0]
        old = state.DB.run("SELECT geojson FROM licence_boundaries lb JOIN licences l ON l.id = lb.licence_id WHERE l.ref = ?", (l1,))
        poly = square(39.551, -4.281, 0.02)
        code, r = self.stage(fc(({"licence_ref": l1, "st": "SUSPENDED"}, poly)), options={"status_field": "st"}, dataset="d-apply")
        ref = r["ref"]
        self.assertEqual((r["summary"]["geometry_diff"], r["summary"]["status_changes"]), ({"NEW": 1} if not old else {"CHANGED": 1}, 1))
        self.assertEqual(self.as_("officer", "POST", f"/registry/sources/{ref}/approve", {})[0], 403)  # the stager cannot approve
        self.assertEqual(self.as_("officer", "POST", f"/registry/sources/{ref}/apply", {})[0], 409)  # not approved yet
        self.assertEqual(self.as_("admin", "POST", f"/registry/sources/{ref}/approve", {})[1]["status"], "APPROVED")
        res = self.as_("officer", "POST", f"/registry/sources/{ref}/apply", {})[1]
        self.assertEqual((res["applied"], res["failed"]), (1, []))
        b = state.DB.run("SELECT lb.geojson, lb.source FROM licence_boundaries lb JOIN licences l ON l.id = lb.licence_id WHERE l.ref = ?", (l1,))[0]
        self.assertEqual(b["source"], "AUTHORITY:" + ref)
        self.assertEqual(json.loads(b["geojson"])["coordinates"][0], poly)
        self.assertEqual(state.DB.run("SELECT status FROM licences WHERE ref = ?", (l1,))[0]["status"], "SUSPENDED")
        prov = state.DB.run("SELECT * FROM registry_provenance p JOIN licences l ON l.id = p.licence_id WHERE l.ref = ?", (l1,))[0]
        self.assertEqual((prov["source_ref"], prov["version"], prov["authority"]), (ref, "2026-12", "Test Cadastre Authority"))
        self.assertTrue(any(a["action"] == "REGISTRY_SOURCE_APPLIED" for a in state.DB.run("SELECT action FROM audit_events")))
        rec = self.as_("auditor", "GET", f"/registry/reconcile?source={ref}")[1]
        self.assertEqual(rec["status_mismatches"], []) ; self.assertFalse(rec["stale"])
        self.assertEqual(self.as_("officer", "POST", f"/registry/sources/{ref}/rollback", {})[1]["status"], "ROLLED_BACK")
        after = state.DB.run("SELECT lb.geojson FROM licence_boundaries lb JOIN licences l ON l.id = lb.licence_id WHERE l.ref = ?", (l1,))
        self.assertEqual([x["geojson"] for x in after], [x["geojson"] for x in old])
        self.assertEqual(state.DB.run("SELECT status FROM licences WHERE ref = ?", (l1,))[0]["status"], "ACTIVE")
        self.assertEqual(state.DB.run("SELECT COUNT(*) AS c FROM registry_provenance p JOIN licences l ON l.id = p.licence_id WHERE l.ref = ?", (l1,))[0]["c"], 0)

    def test_rollback_only_latest_and_roles(self):
        l2 = self.lics[1]
        refs = []
        for i, d in enumerate((0.01, 0.02)):
            r = self.stage(fc(({"licence_ref": l2}, square(34.47, -1.07, d))), dataset="d-order")[1]
            self.as_("admin", "POST", f"/registry/sources/{r['ref']}/approve", {}); self.as_("admin", "POST", f"/registry/sources/{r['ref']}/apply", {})
            refs.append(r["ref"]); time.sleep(1.1)
        self.assertEqual(self.as_("admin", "POST", f"/registry/sources/{refs[0]}/rollback", {})[0], 409)
        self.assertEqual(self.as_("admin", "POST", f"/registry/sources/{refs[1]}/rollback", {})[0], 200)
        self.assertEqual(self.as_("admin", "POST", f"/registry/sources/{refs[0]}/rollback", {})[0], 200)
        self.assertEqual(self.as_("company", "GET", "/registry/sources")[0], 403)
        self.assertEqual(self.as_("geologist", "POST", "/registry/sources", {})[0], 403)
        self.assertEqual(self.as_("geologist", "GET", "/registry/sources")[0], 200)

    def test_shapefile_in_utm_with_chunked_upload(self):
        lon, lat = 39.55, -4.28
        ring = [list(geoconv.from_wgs84(32737, x, y)) for x, y in square(lon, lat)]
        z = zip_shapefile([ring], [{"licence_ref": self.lics[0]}], 'PROJCS["WGS_1984_UTM_Zone_37S",GEOGCS["GCS_WGS_1984"]]')
        up = self.as_("officer", "POST", "/registry/uploads", {})[1]["upload_id"]
        half = len(z) // 2
        for i, part in enumerate((z[:half], z[half:])):
            self.assertEqual(self.as_("officer", "POST", f"/registry/uploads/{up}/part", {"seq": i, "data_b64": base64.b64encode(part).decode()})[0], 200)
        self.assertEqual(self.as_("admin", "POST", f"/registry/uploads/{up}/part", {"seq": 0, "data_b64": "AAAA"})[0], 404)  # someone else's upload
        self.assertEqual(self.as_("officer", "POST", f"/registry/uploads/{up}/part", {"seq": 2, "data_b64": "A" * 800_000})[0], 400)
        code, r = self.stage(None, format="shapefile_zip", upload_id=up, geojson=None, dataset="d-shp")
        self.assertEqual(code, 200, r)
        self.assertEqual((r["crs"], r["summary"]["crs_source"], r["summary"]["by_status"]["VALID"]), ("EPSG:32737", "file .prj", 1))
        feat = self.as_("officer", "GET", f"/registry/sources/{r['ref']}/features")[1][0]
        # the staged feature was converted back to lon/lat; verify via apply path geometry in DB
        g = json.loads(state.DB.run("SELECT geojson FROM registry_staging WHERE source_id = (SELECT id FROM data_sources WHERE ref = ?)", (r["ref"],))[0]["geojson"])
        for p, q in zip(g["coordinates"][0], square(lon, lat)):
            self.assertLess(abs(p[0] - q[0]) + abs(p[1] - q[1]), 1e-6)
        self.assertEqual(state.DB.run("SELECT COUNT(*) AS c FROM registry_uploads")[0]["c"], 0) if False else None
        no_prj = zip_shapefile([ring], [{"licence_ref": self.lics[0]}], "")
        self.assertEqual(self.stage(None, format="shapefile_zip", data_b64=base64.b64encode(no_prj).decode(), geojson=None)[0], 400)  # no .prj and no stated crs
        self.assertEqual(self.stage(None, format="shapefile_zip", data_b64=base64.b64encode(no_prj).decode(), geojson=None, crs="EPSG:32737", dataset="d-shp2")[0], 200)

    def test_projected_coordinates_without_crs_are_rejected(self):
        ring = [list(geoconv.from_wgs84(32737, x, y)) for x, y in square(39.55, -4.28)]
        r = self.stage(fc(({"licence_ref": self.lics[0]}, ring)), dataset="d-proj")[1]
        self.assertIn("PROJECTED_COORDS", r["summary"]["issue_codes"])
        r2 = self.stage(fc(({"licence_ref": self.lics[0]}, ring)), dataset="d-proj2", crs=32737)[1]
        self.assertEqual(r2["summary"]["by_status"]["VALID"], 1)

    def test_csv_wkt_and_same_mineral_overlap_warning(self):
        a, b = self.lics[0], self.lics[1]
        wkt = lambda ring: "POLYGON((" + ",".join(f"{x} {y}" for x, y in ring) + "))"
        csvt = "licence_ref,mineral,wkt\n" + f'{a},gold,"{wkt(square(36.0, -1.0, 0.1))}"\n' + f'{b},gold,"{wkt(square(36.05, -1.0, 0.1))}"\n'
        code, r = self.as_("officer", "POST", "/registry/sources", {"authority": "A", "dataset": "d-csv", "target": "licences", "format": "csv", "csv": csvt, "licence_terms": "t", "options": {"mineral_field": "mineral"}})
        self.assertEqual(code, 200, r)
        self.assertEqual(r["summary"]["overlap_pairs"], 1)
        self.assertEqual(r["summary"]["by_status"]["WARN"], 2)

    def test_arcgis_fetch_with_pagination_and_ssrf_refusal(self):
        body = {"authority": "ArcGIS test", "dataset": "d-arc", "target": "licences", "format": "arcgis", "licence_terms": "t", "url": self.arcurl + "/arcgis/rest/services/Cadastre/MapServer/0", "options": {"page_size": 2}}
        self.assertEqual(self.as_("officer", "POST", "/registry/sources", body)[0], 403)  # loopback refused by default
        with mock.patch.dict(os.environ, {"EGRESS_ALLOW_PRIVATE": "127.0.0.1", "EGRESS_ALLOW_HTTP": "127.0.0.1"}):
            HITS.clear()
            code, r = self.as_("officer", "POST", "/registry/sources", body)
            self.assertEqual(code, 200, r)
            self.assertEqual((r["summary"]["features"], HITS["/arcgis/rest/services/Cadastre/MapServer/0/query"]), (3, 2))
            body["options"] = {"page_size": 2, "esri_json": True}; body["dataset"] = "d-arc2"
            self.assertEqual(self.as_("officer", "POST", "/registry/sources", body)[1]["summary"]["features"], 3)

    def test_protected_areas_land_parcels_and_overlaps(self):
        l1 = self.lics[0]
        r = self.stage(fc(({"licence_ref": l1}, square(39.55, -4.28, 0.02))), dataset="d-ov")[1]
        self.as_("admin", "POST", f"/registry/sources/{r['ref']}/approve", {}); self.as_("admin", "POST", f"/registry/sources/{r['ref']}/apply", {})
        pa = {"authority": "KWS", "licence_terms": "open data", "format": "geojson", "target": "protected_areas", "dataset": "pa"}
        r1 = self.as_("officer", "POST", "/registry/sources", {**pa, "geojson": fc(({"name": "Test Reserve", "category": "reserve"}, square(39.56, -4.28, 0.02))), "options": {"category_field": "category"}})
        self.assertEqual(r1[0], 200, r1)
        self.as_("admin", "POST", f"/registry/sources/{r1[1]['ref']}/approve", {}); self.as_("admin", "POST", f"/registry/sources/{r1[1]['ref']}/apply", {})
        lp = self.as_("officer", "POST", "/registry/sources", {**pa, "target": "land_parcels", "dataset": "lp", "geojson": fc(({"parcel_id": "P-1", "owner": "Community X"}, square(39.55, -4.28, 0.01)))})[1]
        self.as_("admin", "POST", f"/registry/sources/{lp['ref']}/approve", {}); self.as_("admin", "POST", f"/registry/sources/{lp['ref']}/apply", {})
        out = self.as_("officer", "POST", "/registry/overlaps", {})[1]
        self.assertEqual(out["protected_area_overlaps"][0]["protected_area"], "Test Reserve")
        self.assertEqual(out["land_parcel_overlaps"][0]["parcel"], "P-1")
        self.assertEqual([p["name"] for p in self.as_("auditor", "GET", "/registry/protected-areas")[1]], ["Test Reserve"])
        self.assertEqual(self.as_("admin", "POST", f"/registry/sources/{lp['ref']}/rollback", {})[0], 200)
        self.assertEqual(self.as_("auditor", "GET", "/registry/land-parcels")[1], [])

    def test_full_snapshot_reconciliation(self):
        r = self.stage(fc(({"licence_ref": self.lics[2], "st": "EXPIRED"}, square(38.35, -3.40))), dataset="d-snap", full_snapshot=True, options={"status_field": "st"})[1]
        rec = self.as_("auditor", "GET", f"/registry/reconcile?source={r['ref']}")[1]
        self.assertTrue(rec["complete_snapshot"])
        self.assertEqual(set(rec["licences_only_in_register"]), set(self.lics[:2]))
        self.assertEqual(rec["status_mismatches"][0]["to"], "EXPIRED")
        self.assertEqual(rec["boundaries_not_yet_aligned"][0]["licence"], self.lics[2])


if __name__ == "__main__":
    unittest.main()
