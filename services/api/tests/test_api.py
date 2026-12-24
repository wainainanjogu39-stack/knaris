import hashlib, hmac, json, os, tempfile, threading, unittest, urllib.request, urllib.error
os.environ.update(ADMIN_PASSWORD="test-pass-123", REQUIRE_MFA="0", LOGIN_RATE="1000", COLLECTION_WEBHOOK_SECRET="whsec", CUSTOMS_WEBHOOK_SECRET="cust", LABORATORY_WEBHOOK_SECRET="lab")
from app import auth, integrations, policy, server, state


def sign(secret, raw):
    return hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.srv = server.build_server("127.0.0.1", 0, "sqlite:///" + cls.tmp + "/t.db")
        cls.base = f"http://127.0.0.1:{cls.srv.server_port}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.tok = {}

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def call(self, method, path, body=None, tok=None, raw=None, headers=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        h = {"Content-Type": "application/json", **(headers or {}), **({"Authorization": "Bearer " + tok} if tok else {})}
        try:
            with urllib.request.urlopen(urllib.request.Request(self.base + "/api/v1" + path, method=method, data=data, headers=h)) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def login(self, u):
        if u not in self.tok:
            self.tok[u] = self.call("POST", "/auth/login", {"username": u, "password": "test-pass-123"})[1]["token"]
        return self.tok[u]

    def as_(self, u, method, path, body=None):
        return self.call(method, path, body, self.login(u))


class Core(Base):
    def test_auth_and_health(self):
        self.assertEqual(self.call("GET", "/health")[1]["status"], "ok")
        self.assertEqual(self.call("GET", "/operators")[0], 401)
        self.assertEqual(self.call("POST", "/auth/login", {"username": "admin", "password": "x"})[0], 401)

    def test_chain_rbac_and_segregation(self):
        _, sites = self.as_("officer", "GET", "/sites")
        s, b = self.as_("officer", "POST", "/extraction-batches", {"site_id": sites[0]["ref"], "mineral": "gold", "quantity": 10, "unit": "kg"})
        self.assertEqual((s, b["status"]), (200, "SUBMITTED"))
        self.assertEqual(self.as_("officer", "POST", "/extraction-batches", {"site_id": "KN-MINE-999999", "mineral": "gold", "quantity": 1, "unit": "kg"})[1]["status"], "EXCEPTION")
        self.assertEqual(self.as_("officer", "POST", "/weight-tickets", {"batch_id": b["ref"], "scale_id": "S", "calibration_ref": "C", "gross": 5, "tare": 9, "unit": "kg"})[0], 400)
        self.assertEqual(self.as_("auditor", "POST", "/extraction-batches", {"site_id": sites[0]["ref"], "mineral": "gold", "quantity": 1, "unit": "kg"})[0], 403)
        self.assertEqual(self.as_("admin", "POST", "/royalty-assessments", {"batch_id": b["ref"], "unit_value": 100})[0], 403)
        s, a = self.as_("revenue", "POST", "/royalty-assessments", {"batch_id": b["ref"], "unit_value": 100})
        self.assertAlmostEqual(a["gross"], 50.0)
        self.assertEqual(a["status"], "DRAFT")
        self.assertTrue(self.as_("auditor", "GET", "/audit/verify")[1]["ok"])

    def test_no_ambiguous_routes(self):
        self.assertEqual(policy.ambiguous(), [])

    def test_policy_file_matches_code(self):  # the Node gateway enforces the SAME generated policy
        path = os.path.join(os.path.dirname(__file__), "..", "..", "gateway", "policy.json")
        self.assertEqual(json.load(open(path)), json.loads(json.dumps(policy.document())))


class Tenancy(Base):
    def test_company_isolation(self):
        _, mine = self.as_("company", "GET", "/extraction-batches")
        _, theirs = self.as_("company2", "GET", "/extraction-batches")
        self.assertTrue(mine and theirs)
        self.assertFalse({b["ref"] for b in mine} & {b["ref"] for b in theirs})
        self.assertEqual(self.as_("company2", "GET", "/extraction-batches/" + mine[0]["ref"])[0], 404)
        s, _ = self.as_("company2", "POST", "/weight-tickets", {"batch_id": mine[0]["ref"], "scale_id": "S", "calibration_ref": "C", "gross": 9, "tare": 1, "unit": "kg"})
        self.assertEqual(s, 400)  # cross-tenant reference looks like "not found"
        self.assertEqual(len(self.as_("company", "GET", "/operators")[1]), 1)
        self.assertEqual(self.as_("company", "GET", "/risk-signals")[0], 403)

    def test_county_officer_scope(self):
        _, ops = self.as_("county", "GET", "/operators")
        self.assertTrue(ops and all(o["county"] == "Kwale" for o in ops))
        self.assertEqual(self.as_("county", "GET", "/consignments")[0], 403)


class Mfa(Base):
    def test_mfa_enrolment_and_login(self):
        os.environ["REQUIRE_MFA"] = "1"
        try:
            r = self.call("POST", "/auth/login", {"username": "security", "password": "test-pass-123"})[1]
            self.assertTrue(r["mfa_setup_required"])
            s, e = self.call("GET", "/security/health", tok=r["token"])
            self.assertEqual((s, e.get("mfa_required")), (403, True))  # blocked until MFA enrolled
            sec = self.call("POST", "/auth/mfa/setup", tok=r["token"])[1]["secret"]
            self.assertEqual(self.call("POST", "/auth/mfa/enable", {"code": "000000"}, r["token"])[0], 400)
            tok2 = self.call("POST", "/auth/mfa/enable", {"code": auth.totp(sec)}, r["token"])[1]["token"]
            self.assertEqual(self.call("GET", "/security/health", tok=tok2)[0], 200)
            self.assertEqual(self.call("POST", "/auth/login", {"username": "security", "password": "test-pass-123"})[0], 401)  # code now required
            self.assertEqual(self.call("POST", "/auth/login", {"username": "security", "password": "test-pass-123", "code": auth.totp(sec)})[0], 200)
            self.assertEqual(self.call("POST", "/auth/login", {"username": "security", "password": "test-pass-123", "code": "111111"})[0], 401)
        finally:
            os.environ["REQUIRE_MFA"] = "0"


class Revenue(Base):
    def test_payments_only_via_signed_webhook_and_reconcile(self):
        _, a = self.as_("revenue", "POST", "/royalty-assessments", {"batch_id": "KN-EXT-000001", "unit_value": 100})
        raw = json.dumps({"source_ref": "BANK-1", "assessment_ref": a["ref"], "amount": a["gross"] / 2}).encode()
        self.assertEqual(self.call("POST", "/integrations/collection/webhook", raw=raw, headers={"X-Signature": "bad"})[0], 401)
        self.assertEqual(self.call("POST", "/integrations/collection/webhook", raw=raw, headers={"X-Signature": sign("whsec", raw)})[1]["status"], "CONFIRMED")
        self.call("POST", "/integrations/collection/webhook", raw=raw, headers={"X-Signature": sign("whsec", raw)})  # replay
        self.assertEqual(len(self.as_("revenue", "GET", f"/royalty-assessments/{a['ref']}/payments")[1]), 1)  # idempotent
        raw2 = json.dumps({"source_ref": "BANK-2", "assessment_ref": "NOPE", "amount": 5}).encode()
        self.assertEqual(self.call("POST", "/integrations/collection/webhook", raw=raw2, headers={"X-Signature": sign("whsec", raw2)})[1]["status"], "UNMATCHED")
        self.assertEqual(self.as_("revenue", "POST", "/payments", {"amount": 1})[0], 403)  # no human endpoint can confirm a payment
        r = self.as_("revenue", "POST", "/payment-reconciliation-jobs")[1]
        self.assertGreaterEqual(r["partial"], 1)
        self.assertGreaterEqual(r["unmatched_receipts"], 1)
        self.as_("revenue", "POST", "/integrations/collection/simulate-payment", {"assessment_ref": a["ref"], "amount": a["gross"] / 2})
        self.assertGreaterEqual(self.as_("revenue", "POST", "/payment-reconciliation-jobs")[1]["paid"], 1)
        self.assertTrue(any(e["kind"] == "WEBHOOK_BAD_SIGNATURE" for e in self.as_("auditor", "GET", "/security/events")[1]))


class Intelligence(Base):
    def test_signals_cases_corrections_geo(self):
        for sysname in ("cadastre", "satellite", "customs", "laboratory"):
            self.assertEqual(self.as_("officer", "POST", f"/integrations/{sysname}/sync")[0], 200)
        r = self.as_("auditor", "POST", "/intelligence/run")[1]
        kinds = {s["kind"] for s in r["signals"]}
        self.assertTrue({"production_anomaly", "export_exceeds_lineage", "material_balance", "activity_outside_boundary"} <= kinds, kinds)
        self.assertTrue(all(s["explanation"] and s["model_version"] for s in r["signals"]))
        sig = next(s for s in r["signals"] if s["kind"] == "production_anomaly")
        self.assertEqual(self.as_("auditor", "POST", f"/risk-signals/{sig['ref']}/review", {"disposition": "CONFIRMED"})[0], 403)  # auditor is read-only
        rv = self.as_("officer", "POST", f"/risk-signals/{sig['ref']}/review", {"disposition": "CONFIRMED", "note": "checked"})[1]
        self.assertEqual((rv["reviewer"], rv["status"]), ("officer", "REVIEWED"))
        self.assertEqual(self.as_("auditor", "POST", "/intelligence/run")[1]["new_signals"], 0)  # no duplicates
        case = self.as_("officer", "POST", "/audit-cases", {"signal_ref": sig["ref"]})[1]
        self.assertEqual(self.as_("admin", "POST", f"/audit-cases/{case['ref']}/advance", {"to": "TRIAGE", "text": "x"})[0], 403)
        self.assertEqual(self.as_("officer", "POST", f"/audit-cases/{case['ref']}/advance", {"to": "NOTICE", "text": "skip"})[0], 409)
        for to in ("TRIAGE", "EVIDENCE_REVIEW", "NOTICE", "OPERATOR_RESPONSE"):
            self.assertEqual(self.as_("officer", "POST", f"/audit-cases/{case['ref']}/advance", {"to": to, "text": "ok"})[0], 200)
        self.assertEqual(self.as_("officer", "POST", f"/audit-cases/{case['ref']}/advance", {"to": "DETERMINATION", "text": "decided"})[0], 400)
        d = self.as_("officer", "POST", f"/audit-cases/{case['ref']}/advance", {"to": "DETERMINATION", "text": "decided", "legal_basis": "Demo Act s.1"})[1]
        self.assertEqual((d["status"], d["determined_by"]), ("DETERMINATION", "officer"))
        c = self.as_("officer", "POST", "/corrections", {"entity": "extraction-batches", "ref": "KN-EXT-000001", "field": "quantity", "new_value": 1111, "reason": "typo"})[1]
        self.assertEqual(self.as_("officer", "POST", f"/corrections/{c['ref']}/approve")[0], 403)  # dual approval
        self.assertEqual(self.as_("revenue", "POST", f"/corrections/{c['ref']}/approve")[1]["status"], "APPROVED")
        self.assertEqual(self.as_("officer", "GET", "/extraction-batches/KN-EXT-000001")[1]["quantity"], 1111)
        self.assertEqual(self.as_("revenue", "GET", "/intelligence/forecast")[1]["label"], "ESTIMATE")
        self.assertTrue(any(l["boundary"] for l in self.as_("officer", "GET", "/geo/layers")[1]["licences"]))
        raw = json.dumps({"export_ref": "KN-EXP-000001", "clearance_status": "CLEARED", "customs_ref": "K1"}).encode()
        self.assertEqual(self.call("POST", "/integrations/customs/webhook", raw=raw, headers={"X-Signature": sign("cust", raw)})[0], 200)


class Field(Base):
    def test_signed_offline_sync(self):
        d = self.as_("inspector", "POST", "/devices/register")[1]
        p = {"client_id": "c-1", "site_ref": "KN-MINE-000001", "findings": "pit active", "lat": "-4.280000", "lon": "39.550000", "photo_hash": "ab", "captured_at": "2026-12-15T08:00:00Z"}
        rec = {"payload": p, "signature": sign(d["device_key"], integrations.canonical(p).encode())}
        res = lambda recs: self.as_("inspector", "POST", "/inspections/sync", {"device_id": d["device_id"], "records": recs})[1]["results"][0]["result"]
        self.assertEqual(res([rec]), "CREATED")
        self.assertEqual(res([rec]), "DUPLICATE_OK")
        self.assertEqual(res([dict(rec, payload={**p, "findings": "tampered"})]), "REJECTED")
        self.assertEqual(self.as_("company", "POST", "/inspections/sync", {"device_id": d["device_id"], "records": []})[0], 403)


class Gateway(Base):
    def test_backend_refuses_direct_traffic_when_gateway_key_set(self):
        os.environ["GATEWAY_KEY"] = "gwkey"
        try:
            self.assertEqual(self.call("GET", "/health")[0], 200)
            self.assertEqual(self.call("GET", "/public/stats")[0], 403)
            self.assertEqual(self.call("GET", "/public/stats", headers={"X-Gateway-Key": "gwkey"})[0], 200)
            self.assertEqual(self.call("POST", "/internal/security-events", {"kind": "RATE_LIMITED", "ip": "9.9.9.9"}, headers={"X-Gateway-Key": "gwkey"})[0], 200)
        finally:
            del os.environ["GATEWAY_KEY"]
        kinds = {e["kind"] for e in state.DB.run("SELECT kind FROM security_events")}
        self.assertTrue({"GATEWAY_BYPASS", "RATE_LIMITED"} <= kinds)

    def test_public_stats_suppress_small_groups(self):
        self.assertTrue(all(p["declared_production_kg_approx"] is None for p in self.call("GET", "/public/stats")[1]["production"]))

    def test_alerts_and_tamper_detection(self):
        for _ in range(5):
            self.call("POST", "/auth/login", {"username": "nobody", "password": "x"})
        self.assertTrue(any("LOGIN_FAILED" in a["rule"] for a in self.as_("security", "GET", "/security/alerts")[1]))
        orig = state.DB.run("SELECT actor FROM audit_events WHERE seq=2")[0]["actor"]
        state.DB.run("UPDATE audit_events SET actor='attacker' WHERE seq=2")
        self.assertFalse(self.as_("security", "GET", "/security/health")[1]["audit_chain"]["ok"])
        state.DB.run("UPDATE audit_events SET actor=? WHERE seq=2", (orig,))


if __name__ == "__main__":
    unittest.main()
