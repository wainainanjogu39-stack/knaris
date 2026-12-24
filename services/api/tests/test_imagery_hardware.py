import hashlib, hmac, json, os, threading, time, unittest, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock
os.environ.setdefault("ADMIN_PASSWORD", "test-pass-123")
from test_api import Base  # noqa: E402
from app import nmea  # noqa: E402

FEATURE = {"id": "S2B_37MBM_20261210_0_L2A", "type": "Feature", "bbox": [39.4, -4.4, 39.7, -4.1],
           "geometry": {"type": "Polygon", "coordinates": [[[39.4, -4.4], [39.7, -4.4], [39.7, -4.1], [39.4, -4.1], [39.4, -4.4]]]},
           "properties": {"datetime": "2026-12-10T07:51:19Z", "eo:cloud_cover": 4.2, "s2:mgrs_tile": "37MBM"},
           "assets": {"thumbnail": {"href": "https://example.org/t.jpg"}, "visual": {"href": "https://example.org/v.tif"}}}
SEEN = []


class Stac(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append(body)
        raw = json.dumps({"type": "FeatureCollection", "features": [FEATURE]}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)

    def log_message(self, *a): pass


def hsign(key, raw, ts=None):
    ts = str(ts or int(time.time()))
    return {"X-Timestamp": ts, "X-Signature": hmac.new(key.encode(), f"{ts}.".encode() + raw, hashlib.sha256).hexdigest()}


class Frames(unittest.TestCase):
    def test_indicator_frames(self):
        self.assertEqual(nmea.parse_frame("S S     1234.5 kg")["weight"], 1234.5)
        self.assertFalse(nmea.parse_frame("US,GS,   12.0 kg")["stable"])
        self.assertEqual(nmea.parse_frame("W: 001234 kg")["weight"], 1234.0)

    def test_nmea_checksum_and_fix(self):
        s = nmea.make_sentence("GPRMC,123519,A,0417.000,S,03940.000,E,022.4,084.4,191226,003.1,W")
        self.assertTrue(nmea.checksum_ok(s))
        self.assertFalse(nmea.checksum_ok(s[:-2] + "00"))
        f = nmea.parse_sentence(s)
        self.assertAlmostEqual(f["lat"], -4.2833, places=3)
        self.assertAlmostEqual(f["lon"], 39.6667, places=3)


class Hardware(Base):
    def post_dev(self, path, key, body, serial):
        raw = json.dumps(body).encode()
        h = {"Content-Type": "application/json", "X-Device-Id": serial, **hsign(key, raw)}
        try:
            with urllib.request.urlopen(urllib.request.Request(self.base + "/api/v1" + path, data=raw, headers=h, method="POST")) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_weighbridge_lifecycle(self):
        r = self.as_("officer", "POST", "/hw/devices", {"kind": "weighbridge", "serial": "WB-TEST-1", "calibration_ref": "CAL-1", "calibration_valid_to": "2099-12-31"})
        self.assertEqual(r[0], 200, r)
        key = r[1]["device_key"]
        self.assertEqual(self.as_("company", "POST", "/hw/devices", {"kind": "weighbridge", "serial": "WB-X"})[0], 403)
        ok = self.post_dev("/hw/ingest/weighbridge", key, {"seq": 1, "gross": 1500, "tare": 300, "plate": "KXX000X", "unit": "kg", "raw_frame": "ST,GS,  1500.0 kg"}, "WB-TEST-1")
        self.assertEqual(ok[0], 200, ok)
        self.assertEqual(self.post_dev("/hw/ingest/weighbridge", key, {"seq": 1, "gross": 1500}, "WB-TEST-1")[0], 409)  # replay
        bad = self.post_dev("/hw/ingest/weighbridge", "0" * 64, {"seq": 5, "gross": 10}, "WB-TEST-1")
        self.assertIn(bad[0], (401, 403))
        mism = self.post_dev("/hw/ingest/weighbridge", key, {"seq": 2, "gross": 9000, "tare": 300, "raw_frame": "ST,GS,  1500.0 kg", "plate": "KXX000X"}, "WB-TEST-1")
        self.assertEqual(mism[0], 200)
        self.assertEqual(mism[1]["status"], "EXCEPTION")  # declared weight contradicts the indicator frame
        zero = self.post_dev("/hw/ingest/weighbridge", key, {"seq": 3, "type": "zero_check", "gross": 80}, "WB-TEST-1")
        self.assertEqual(zero[1]["status"], "EXCEPTION")
        self.as_("officer", "POST", "/hw/devices/WB-TEST-1/revoke", {"reason": "test"})
        self.assertEqual(self.post_dev("/hw/ingest/weighbridge", key, {"seq": 9, "gross": 1}, "WB-TEST-1")[0], 403)  # revocation is immediate

    def test_gps_tracker_static_key_and_nmea(self):
        veh = self.as_("officer", "GET", "/vehicles")[1][0]["ref"]
        r = self.as_("transport", "POST", "/hw/devices", {"kind": "gps_tracker", "serial": "GPS-TEST-1", "vehicle_ref": veh})
        self.assertEqual(r[0], 200, r)
        key = r[1]["device_key"]
        url = f"{self.base}/api/v1/hw/ingest/osmand?id=GPS-TEST-1&key={key}&lat=-4.28&lon=39.55&timestamp={int(time.time())}&speed=30"
        with urllib.request.urlopen(url) as resp:
            self.assertEqual(resp.status, 200)
        away = f"{self.base}/api/v1/hw/ingest/osmand?id=GPS-TEST-1&key={key}&lat=48.0&lon=2.0&timestamp={int(time.time()) + 5}"
        try:
            with urllib.request.urlopen(away) as resp:
                out = json.loads(resp.read())
        except urllib.error.HTTPError as ex:
            out = json.loads(ex.read())
        self.assertFalse(out.get("accepted")) if not out.get("rejected") else self.assertTrue(out["rejected"])  # a fix in France is rejected as impossible
        s = nmea.make_sentence("GPRMC,123519,A,0417.000,S,03940.000,E,022.4,084.4,191226,003.1,W")
        req = urllib.request.Request(self.base + "/api/v1/hw/ingest/nmea?id=GPS-TEST-1", data=(s + "\r\n").encode(), headers={"Authorization": "Bearer " + key}, method="POST")
        try:
            urllib.request.urlopen(req)
        except urllib.error.HTTPError as ex:
            self.assertNotEqual(ex.code, 401)


class Imagery(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.stac = HTTPServer(("127.0.0.1", 0), Stac)
        threading.Thread(target=cls.stac.serve_forever, daemon=True).start()
        cls.env = mock.patch.dict(os.environ, {"IMAGERY_STAC_URL": f"http://127.0.0.1:{cls.stac.server_port}", "EGRESS_ALLOW_PRIVATE": "127.0.0.1", "EGRESS_ALLOW_HTTP": "127.0.0.1"})
        cls.env.start()

    @classmethod
    def tearDownClass(cls):
        cls.env.stop(); cls.stac.shutdown(); super().tearDownClass()

    def test_search_caches_scenes_and_detections_feed_existing_observations(self):
        self.as_("admin", "POST", "/licences/KN-LIC-000001/boundary", {"geojson": {"type": "Polygon", "coordinates": [[[39.5, -4.3], [39.6, -4.3], [39.6, -4.2], [39.5, -4.2], [39.5, -4.3]]]}})
        r = self.as_("geologist", "POST", "/imagery/search", {"licence_ref": "KN-LIC-000001", "max_cloud": 20})
        self.assertEqual(r[0], 200, r)
        self.assertEqual(r[1]["scenes"][0]["scene_id"], FEATURE["id"])
        self.assertEqual(SEEN[-1]["collections"], ["sentinel-2-l2a"])
        self.assertEqual(self.as_("geologist", "GET", "/imagery/scenes?licence=KN-LIC-000001")[1]["scenes"][0]["scene_id"], FEATURE["id"])
        d = self.as_("geologist", "POST", "/imagery/detections", {"scene_id": FEATURE["id"], "licence_ref": "KN-LIC-000001", "kind": "excavation", "confidence": 0.8, "geojson": {"type": "Point", "coordinates": [39.9, -4.25]}, "note": "analyst"})
        self.assertEqual(d[0], 200, d)
        obs = self.as_("geologist", "GET", "/geo/layers")[1]["observations"]
        self.assertTrue(any(o["inside_boundary"] is False for o in obs))  # real detection reaches the existing outside-boundary logic
        self.assertEqual(self.as_("company", "POST", "/imagery/search", {"bbox": [39, -5, 40, -4]})[0], 403)

    def test_provider_outage_serves_cache_and_government_fails_closed(self):
        self.as_("geologist", "POST", "/imagery/search", {"licence_ref": "KN-LIC-000001"})
        with mock.patch.dict(os.environ, {"IMAGERY_STAC_URL": "http://127.0.0.1:9"}):
            r = self.as_("geologist", "POST", "/imagery/search", {"licence_ref": "KN-LIC-000001"})
            self.assertEqual(r[1]["source"], "cache")
        with mock.patch.dict(os.environ, {"DEPLOYMENT_PROFILE": "government", "EGRESS_ALLOWLIST": ""}):
            r = self.as_("geologist", "POST", "/imagery/search", {"licence_ref": "KN-LIC-000001"})
            self.assertEqual(r[1]["source"], "cache")

    def test_tiles_config_is_public_to_users(self):
        t = self.as_("officer", "GET", "/imagery/tiles")[1]
        self.assertTrue(json.dumps(t).lower().count("gibs") >= 1)


if __name__ == "__main__":
    unittest.main()
