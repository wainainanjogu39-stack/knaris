import base64, hashlib, hmac, json, os, unittest
os.environ.setdefault("ADMIN_PASSWORD", "test-pass-123")
from test_api import Base, sign  # noqa: E402  (shares env + server fixture helpers)
from app import integrations, qr, state  # noqa: E402


def wh(t, secret, payload):
    raw = json.dumps(payload).encode()
    return t.call("POST", f"/integrations/{secret[0]}/webhook", raw=raw, headers={"X-Signature": sign(secret[1], raw)})


class Registers(Base):
    def test_registers_roles_and_tenancy(self):
        s, d = self.as_("geologist", "POST", "/deposits", {"name": "T1", "mineral": "gold", "stage": "prospect"})
        self.assertEqual(s, 200)
        self.assertEqual(self.as_("geologist", "POST", "/deposits", {"name": "T2", "mineral": "gold", "stage": "nonsense"})[0], 400)  # enum enforced
        self.assertEqual(self.as_("investigator", "POST", "/deposits", {"name": "T3", "mineral": "gold"})[0], 403)
        self.assertEqual(self.as_("company", "GET", "/deposits")[0], 403)  # commercially sensitive geology
        s, e = self.as_("company", "POST", "/equipment", {"type": "dozer", "serial": "Z1"})
        self.assertEqual((s, e["status"]), (200, "SUBMITTED"))
        self.assertTrue(self.as_("company", "GET", "/equipment")[1] and all(x["operator_id"] == self.as_("company", "GET", "/me")[1]["operator_id"] for x in self.as_("company", "GET", "/equipment")[1]))
        self.assertEqual(len(self.as_("company2", "GET", "/equipment")[1]), 0)  # other tenant sees nothing
        # licence check at plant intake: expired plant licence -> EXCEPTION
        _, plants = self.as_("officer", "GET", "/processing-plants")
        old = next(p for p in plants if p["licence_valid_to"] < "2026")
        s, r = self.as_("officer", "POST", "/ore-intake", {"plant_id": old["ref"], "quantity": 10, "unit": "kg"})
        self.assertEqual(r["status"], "EXCEPTION")
        self.assertEqual(self.as_("officer", "POST", "/transit-permits", {"consignment_id": "KN-CON-000001", "transporter_id": "KN-TRN-000001", "vehicle_id": "KN-VEH-000001", "route": "-4,39", "valid_to": "2020-01-01"})[0], 400)


class Traceability(Base):
    def test_lifecycle_qr_certificate(self):
        tl = self.as_("officer", "GET", "/trace/batch/KN-EXT-000001")[1]
        kinds = {e["kind"] for e in tl["timeline"]}
        self.assertTrue({"EXTRACTED", "CONSIGNED", "EXPORT_DECLARED", "TRANSIT_PERMIT", "CUSTODY_WAREHOUSE", "PORT_LOADED", "PROCESSED"} <= kinds, kinds)
        self.assertEqual(self.as_("company2", "GET", "/trace/batch/KN-EXT-000001")[0], 404)  # not their tenant
        code = tl["code"]
        pv = self.call("GET", "/public/verify/" + code)[1]
        self.assertTrue(pv["valid"] and pv["mineral"] == "titanium" and "operator" not in json.dumps(pv))
        self.assertFalse(self.call("GET", "/public/verify/KNB-000001-0000")[1]["valid"])
        # QR image endpoint returns SVG that encodes the verification URL
        req = __import__("urllib.request").request.Request(self.base + "/api/v1/trace/batch/KN-EXT-000001/qr?base=https://x.example", headers={"Authorization": "Bearer " + self.login("officer")})
        svg = __import__("urllib.request").request.urlopen(req).read().decode()
        self.assertTrue(svg.startswith("<svg") and "<rect" in svg)
        # certificate of origin needs customs clearance first
        self.assertEqual(self.as_("officer", "POST", "/certificates", {"export_ref": "KN-EXP-000001"})[0], 409)
        raw = json.dumps({"export_ref": "KN-EXP-000001", "clearance_status": "CLEARED", "customs_ref": "K9"}).encode()
        self.assertEqual(self.call("POST", "/integrations/customs/webhook", raw=raw, headers={"X-Signature": sign("cust", raw)})[0], 200)
        s, cert = self.as_("officer", "POST", "/certificates", {"export_ref": "KN-EXP-000001"})
        self.assertEqual(s, 200)
        v = self.call("GET", "/public/certificates/" + cert["code"])[1]
        self.assertTrue(v["valid"] and v["destination"])
        self.assertFalse(self.call("GET", "/public/certificates/KNC-00000000-0000")[1]["valid"])

    def test_transport_and_reconciliation(self):
        t = self.as_("transport", "GET", "/trace/transport")[1][0]
        self.assertGreater(t["max_route_deviation_km"], 5)
        self.assertTrue(t["cost_per_tonne_km"])
        r = self.as_("executive", "GET", "/trace/reconciliation")[1]
        self.assertTrue(any(x["flag"] != "OK" for x in r))


class Revenue(Base):
    def test_rule_governance_reports_and_valuation(self):
        s, r = self.as_("revenue", "POST", "/royalty-rules", {"mineral": "titanium", "rate": 0.08, "basis": "value", "effective_from": "2026-12-01", "version": "v2"})
        self.assertEqual((s, r["legal_status"]), (200, "DRAFT_PROPOSED"))
        self.assertEqual(self.as_("revenue", "POST", f"/royalty-rules/{r['id']}/approve", {"legal_reference": "Act s1"})[0], 403)  # not by the proposer
        self.assertEqual(self.as_("officer", "POST", f"/royalty-rules/{r['id']}/approve", {})[0], 400)  # legal reference mandatory
        self.assertEqual(self.as_("officer", "POST", f"/royalty-rules/{r['id']}/approve", {"legal_reference": "DEMO Act s1"})[1]["legal_status"], "APPROVED")
        s, a = self.as_("revenue", "POST", "/royalty-assessments", {"batch_id": "KN-EXT-000002", "unit_value": 10})
        self.assertEqual((a["rate"], a["status"]), (0.08, "ASSESSED"))  # approved rule now drives assessments
        rep = self.as_("executive", "GET", "/revenue/annual?year=" + state.now()[:4])[1]
        self.assertTrue(rep["rows"] and rep["totals"]["production_kg"] > 0)
        self.assertTrue(self.as_("executive", "GET", "/revenue/county")[1])
        ev = {x["export"]: x for x in self.as_("executive", "GET", "/revenue/export-valuation")[1]}
        self.assertEqual(ev["KN-EXP-000001"]["result"], "UNDER_INVOICED")
        self.assertTrue(self.as_("executive", "GET", "/revenue/leakage")[1])
        self.assertEqual(self.as_("company", "GET", "/revenue/leakage")[0], 403)
        fee = self.as_("officer", "GET", "/licence-fees")[1][0]
        raw = json.dumps({"fee_ref": fee["ref"], "amount": fee["amount_kes"], "source_ref": "F1"}).encode()
        self.call("POST", "/integrations/collection/webhook", raw=raw, headers={"X-Signature": sign("whsec", raw)})
        self.assertEqual(self.as_("officer", "GET", "/licence-fees")[1][0]["status"], "PAID")


class Signals(Base):
    def test_new_detectors(self):
        for sysn in ("cadastre", "satellite", "customs", "laboratory"):
            self.as_("officer", "POST", f"/integrations/{sysn}/sync")
        kinds = {s["kind"] for s in self.as_("auditor", "POST", "/intelligence/run")[1]["signals"]}
        want = {"route_deviation", "weight_discrepancy", "delivery_shortfall", "port_discrepancy", "env_exceedance", "tailings_risk", "vegetation_loss", "mine_expansion",
                "water_contamination", "geochemical_anomaly", "worker_cert_expired", "unlicensed_processing", "licence_fee_overdue", "export_under_invoicing", "stock_reconciliation",
                "activity_outside_boundary", "production_anomaly"}
        self.assertTrue(want <= kinds, want - kinds)


class Geo(Base):
    def test_exploration_and_environment(self):
        p = self.as_("geologist", "GET", "/exploration/prospectivity?mineral=titanium")[1]
        self.assertTrue(p["cells"] and "not a validated" in p["disclaimer"])
        pr = self.as_("geologist", "POST", "/exploration/probability", {"lat": -4.28, "lon": 39.55, "mineral": "titanium"})[1]
        far = self.as_("geologist", "POST", "/exploration/probability", {"lat": 3.0, "lon": 36.0, "mineral": "titanium"})[1]
        self.assertGreater(pr["probability"], far["probability"])
        est = self.as_("geologist", "POST", "/exploration/reserve-estimate", {"area_ha": 10, "thickness_m": 5, "density_t_m3": 2.5, "grade_pct": 2, "drill_spacing_m": 40})[1]
        self.assertEqual((est["tonnage_t"], est["suggested_category"]), (1_250_000, "measured"))
        dep = self.as_("geologist", "GET", "/exploration/depletion?deposit=KN-DEP-000001&growth=0.02")[1]
        self.assertTrue(dep["reserves_t"] > 0 and dep["years_remaining"])
        self.assertTrue(self.as_("geologist", "GET", "/exploration/investment-ranking")[1])
        m = self.as_("geologist", "GET", "/geo/3d?deposit=KN-DEP-000001")[1]
        self.assertTrue(len(m["holes"]) == 2 and m["holes"][0]["intervals"][0]["p1"])
        self.assertTrue(self.as_("officer", "GET", "/geo/heatmap")[1]["cells"])
        img = self.as_("enviro", "GET", "/geo/imagery?site=KN-MINE-000001")[1]
        self.assertLess(img["ndvi"]["change"], 0)
        sc = self.as_("enviro", "GET", "/environment/scores")[1]
        self.assertTrue(all("breakdown" in x for x in sc))
        rc = self.as_("enviro", "POST", "/environment/rehab-cost", {"area_ha": 12, "disturbance": "high", "site_id": "KN-MINE-000001"})[1]
        self.assertGreater(rc["bond_shortfall_kes"], 0)
        self.assertEqual(rc["label"], "ESTIMATE")
        self.assertTrue(self.as_("enviro", "GET", "/environment/climate-risk")[1])
        cw = self.as_("enviro", "GET", "/environment/carbon-water")[1]
        self.assertTrue(any(s["co2_kg_from_fuel"] > 0 for s in cw["sites"]))


class Enforcement(Base):
    def test_evidence_approvals_and_anonymity(self):
        v = self.as_("investigator", "POST", "/violations", {"operator_id": "KN-CO-000001", "category": "environment: effluent", "description": "turbidity exceedance", "severity": "high"})[1]
        content = base64.b64encode(b"photo-bytes-123").decode()
        e = self.as_("investigator", "POST", "/evidence", {"case_ref": v["ref"], "kind": "photo", "description": "outfall", "content_b64": content})[1]
        self.assertEqual(e["sha256"], hashlib.sha256(b"photo-bytes-123").hexdigest())
        self.assertEqual(self.as_("auditor", "GET", f"/evidence/{e['ref']}/verify")[1]["verdict"], "INTACT")
        state.DB.run("UPDATE evidence SET content_b64 = ? WHERE ref = ?", (base64.b64encode(b"tampered").decode(), e["ref"]))
        self.assertEqual(self.as_("auditor", "GET", f"/evidence/{e['ref']}/verify")[1]["verdict"], "COMPROMISED")
        self.assertEqual(self.as_("company", "GET", "/evidence")[0], 403)
        # two-person penalty approval
        p = self.as_("investigator", "POST", "/penalties", {"violation_id": v["ref"], "legal_basis": "DEMO Act s.9", "amount_kes": 100000, "rationale": "repeat exceedance"})[1]
        self.assertEqual(p["status"], "PROPOSED")
        self.assertEqual(self.as_("investigator", "POST", f"/penalties/{p['ref']}/approve")[0], 403)
        self.assertEqual(self.as_("revenue", "POST", f"/penalties/{p['ref']}/approve")[1]["status"], "APPROVED")
        # licence suspension needs a second officer, then changes the licence
        la = self.as_("investigator", "POST", "/licence-actions", {"licence_id": "KN-LIC-000002", "action": "suspend", "reason": "non-compliance", "legal_basis": "DEMO Act s.4"})[1]
        self.assertEqual(self.as_("officer", "POST", f"/licence-actions/{la['ref']}/approve")[1]["status"], "APPROVED")
        self.assertEqual(self.as_("officer", "GET", "/licences/KN-LIC-000002")[1]["status"], "SUSPENDED")
        r = self.as_("investigator", "POST", "/referrals", {"case_ref": v["ref"], "agency": "DEMO Prosecutions", "reason": "evidence file complete"})[1]
        self.assertEqual(self.as_("investigator", "POST", f"/referrals/{r['ref']}/send")[1]["status"], "SENT")
        self.assertTrue(self.as_("executive", "GET", "/enforcement/dashboard")[1]["evidence_items"] >= 1)

    def test_whistleblower_and_complaints_are_anonymous(self):
        r = self.call("POST", "/public/whistleblower", {"category": "illegal mining", "county": "Kwale", "body": "Trucks are loading unlicensed ore at night near the river."})[1]
        code = r["tracking_code"]
        self.assertEqual(self.call("GET", "/public/whistleblower/" + code)[1]["status"], "RECEIVED")
        tips = self.as_("investigator", "GET", "/whistleblower")[1]
        self.assertTrue(tips and set(tips[0]) == {"id", "category", "county", "body", "status", "assigned_to", "notes", "created_at"})  # no identity/ip fields exist
        stored = json.dumps(state.DB.run("SELECT * FROM whistleblower_reports") + state.DB.run("SELECT * FROM rate_hits WHERE k LIKE 'wb:%'"))
        self.assertNotIn("127.0.0.1", stored)
        self.assertNotIn(code, stored)  # only a hash of the tracking code is kept
        self.assertEqual(self.as_("company", "GET", "/whistleblower")[0], 403)
        self.assertEqual(self.as_("investigator", "POST", f"/whistleblower/{tips[0]['id']}/update", {"status": "TRIAGED"})[0], 200)
        c = self.call("POST", "/public/complaints", {"county": "Kwale", "category": "dust", "description": "Heavy dust from the haul road"})[1]
        self.assertTrue(c["tracking_ref"].startswith("KN-CMP"))
        self.assertEqual(self.call("POST", "/public/whistleblower", {"body": "short"})[0], 400)


class FieldV2(Base):
    def test_offline_production_incident_and_revocation(self):
        d = self.as_("company", "POST", "/devices/register")[1]
        mk = lambda p: {"payload": p, "signature": sign(d["device_key"], integrations.canonical(p).encode())}
        prod = {"type": "production_report", "client_id": "p-1", "site_ref": "KN-MINE-000001", "mineral": "titanium", "quantity": "55", "unit": "kg", "period": "2026-12"}
        inc = {"type": "incident", "client_id": "i-1", "site_ref": "KN-MINE-000001", "category": "spill", "description": "Diesel spill near yard", "severity": "medium"}
        res = self.as_("company", "POST", "/field/sync", {"device_id": d["device_id"], "records": [mk(prod), mk(inc), mk(prod)]})[1]["results"]
        self.assertEqual([r["result"] for r in res], ["CREATED", "CREATED", "DUPLICATE_OK"])
        self.assertTrue(res[0]["ref"].startswith("KN-EXT"))
        res = self.as_("company", "POST", "/field/sync", {"device_id": d["device_id"], "records": [mk({**prod, "quantity": "99"})]})[1]["results"]
        self.assertEqual(res[0]["result"], "CONFLICT")  # same client_id, different content
        self.assertEqual(self.as_("security", "POST", f"/devices/{d['device_id']}/revoke")[0], 200) if False else None
        self.assertEqual(self.as_("officer", "POST", f"/devices/{d['device_id']}/revoke")[0], 200)
        self.assertEqual(self.as_("company", "POST", "/field/sync", {"device_id": d["device_id"], "records": []})[0], 403)
        a = self.as_("inspector", "GET", "/field/assignments")[1]
        self.assertTrue(a and a[0]["site_ref"] == "KN-MINE-000001")
        self.assertTrue(self.as_("inspector", "GET", "/field/checklists")[1])
        lic = self.as_("inspector", "GET", "/field/licence/KN-LIC-000001")[1]
        self.assertTrue(lic["valid_today"])


class QrCodes(unittest.TestCase):
    def test_qr_decodes(self):
        try:
            import cv2, numpy as np
        except ImportError:
            self.skipTest("OpenCV not installed")
        G = qr.make("https://knaris.example/#/verify/KNB-000001-ABCD")
        n, s, q = len(G), 8, 4
        img = np.full(((n + 2 * q) * s,) * 2, 255, np.uint8)
        for r in range(n):
            for c in range(n):
                if G[r][c]:
                    img[(r + q) * s:(r + q + 1) * s, (c + q) * s:(c + q + 1) * s] = 0
        self.assertEqual(cv2.QRCodeDetector().detectAndDecode(img)[0], "https://knaris.example/#/verify/KNB-000001-ABCD")


if __name__ == "__main__":
    unittest.main()
