import base64, hashlib, json, os, unittest, urllib.request
os.environ.setdefault("ADMIN_PASSWORD", "test-pass-123")
from test_api import Base, sign  # noqa: E402
from app import integrations, state  # noqa: E402


class Extras(Base):
    def test_csv_import_with_row_errors(self):
        csvt = "deposit_id,element,value,unit,lab\nKN-DEP-000001,Cu,55,ppm,L1\nKN-DEP-000001,Cu,not-a-number,ppm,L1\nKN-DEP-999999,Cu,10,ppm,L1\nKN-DEP-000001,Zn,12,ppm,L1\n"
        r = self.as_("geologist", "POST", "/import/geochemical-samples", {"csv": csvt})[1]
        self.assertEqual(r["created"], 2)
        self.assertEqual([f["line"] for f in r["failed"]], [3, 4])
        self.assertEqual(self.as_("inspector", "POST", "/import/geochemical-samples", {"csv": csvt})[0], 403)  # needs write rights on that register
        self.assertEqual(self.as_("geologist", "POST", "/import/users", {"csv": "a\nb"})[0], 403)  # only catalogue registers

    def test_analytics_extras(self):
        ops = self.as_("executive", "GET", "/analytics/ops-performance")[1]
        self.assertTrue(any(s["kg_per_equipment_hour"] for s in ops))
        pa = {p["plant"]: p for p in self.as_("executive", "GET", "/processing/analytics")[1]}
        self.assertAlmostEqual(pa["KN-PLT-000001"]["recovery_rate"], 0.95, places=3)
        self.assertFalse(pa["KN-PLT-000002"]["licence_valid"])
        ms = self.as_("executive", "GET", "/analytics/market-structure")[1]
        self.assertTrue(ms["consumption"] and ms["import_substitution"] and ms["value_addition"][0]["processed_share"] is not None)
        ec = self.as_("executive", "GET", "/analytics/economic")[1]
        self.assertTrue(ec["gdp_contribution"][0]["mining_share_pct"] > 0 and ec["employment"]["local_share"] and ec["strategy_goals"])
        asm = self.as_("asm", "GET", "/analytics/asm-dashboard")[1]
        self.assertEqual(asm["formalisation"]["miners_with_valid_permit_pct"], 100.0)
        self.assertEqual(asm["purchase_traceability_pct"], 100.0)
        cp = self.as_("executive", "GET", "/analytics/competitiveness")[1]
        self.assertTrue(cp and 0 <= cp[0]["index"] <= 100)
        self.assertEqual(self.as_("company", "GET", "/analytics/economic")[0], 403)
        self.assertTrue(self.as_("company", "GET", "/processing/analytics")[0] == 200)  # scoped to own plants
        pc = self.call("GET", "/public/compliance")[1]
        self.assertTrue(pc["by_band"])  # 3 operators meets the minimum group size of 3
        self.assertNotIn("DEMO Kwale", json.dumps(pc))  # no operator is named
        os.environ["PUBLIC_MIN_OPERATORS"] = "5"
        try:
            self.assertIsNone(self.call("GET", "/public/compliance")[1]["by_band"])  # small-group suppression
        finally:
            del os.environ["PUBLIC_MIN_OPERATORS"]

    def test_feeds_siem_export_and_border_signal(self):
        r = self.as_("revenue", "POST", "/integrations/marketdata/sync")
        self.assertEqual(r[0], 200)
        self.assertTrue(r[1]["price_points_received"] >= 1)
        self.assertEqual(self.as_("officer", "POST", "/integrations/ministry/sync")[0], 200)
        self.as_("auditor", "POST", "/intelligence/run")
        self.assertTrue(any(s["kind"] == "border_discrepancy" for s in self.as_("auditor", "GET", "/risk-signals")[1]))
        req = urllib.request.Request(self.base + "/api/v1/security/export", headers={"Authorization": "Bearer " + self.login("security")})
        lines = [json.loads(x) for x in urllib.request.urlopen(req).read().decode().splitlines()]
        self.assertTrue({"audit", "security_event"} <= {x["type"] for x in lines} or {"audit"} <= {x["type"] for x in lines})
        self.assertEqual(self.as_("officer", "GET", "/security/export")[0], 403)

    def test_geo_layers_and_photos(self):
        gl = self.as_("officer", "GET", "/geo/layers")[1]
        self.assertTrue(gl["deposits"] and gl["asm_sites"])
        self.assertEqual(self.as_("company", "GET", "/geo/layers")[1]["deposits"], [])
        d = self.as_("inspector", "POST", "/devices/register")[1]
        photo = b"\xff\xd8\xff\xe0" + b"fake-jpeg-bytes" * 50
        p = {"type": "inspection", "client_id": "ph-1", "site_ref": "KN-MINE-000001", "findings": "Photo taken", "lat": "-4.280000", "lon": "39.550000",
             "photo_hash": hashlib.sha256(photo).hexdigest(), "photo_b64": base64.b64encode(photo).decode(), "captured_at": "2026-12-18T08:00:00Z"}
        rec = {"payload": p, "signature": sign(d["device_key"], integrations.canonical(p).encode())}
        res = self.as_("inspector", "POST", "/field/sync", {"device_id": d["device_id"], "records": [rec]})[1]["results"][0]
        self.assertEqual(res["result"], "CREATED")
        req = urllib.request.Request(self.base + f"/api/v1/inspections/{res['ref']}/photo", headers={"Authorization": "Bearer " + self.login("inspector")})
        got = urllib.request.urlopen(req)
        self.assertEqual(got.read(), photo)
        bad = {**p, "client_id": "ph-2", "photo_hash": "0" * 64}
        rec2 = {"payload": bad, "signature": sign(d["device_key"], integrations.canonical(bad).encode())}
        self.assertEqual(self.as_("inspector", "POST", "/field/sync", {"device_id": d["device_id"], "records": [rec2]})[1]["results"][0]["result"], "REJECTED")  # photo must match its fingerprint


if __name__ == "__main__":
    unittest.main()
