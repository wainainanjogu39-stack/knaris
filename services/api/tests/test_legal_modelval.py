import json, os, random, unittest, urllib.request
from unittest import mock
os.environ.setdefault("ADMIN_PASSWORD", "test-pass-123")
from test_api import Base  # noqa: E402
from app import auth, geom, legal, modelval, resources, state  # noqa: E402
from app.state import now, uid  # noqa: E402

GEO = {"u": "seed", "r": "geologist"}


def far_from_all(lat, lon, pts, km):
    return all(geom.haversine(lat, lon, a, b) > km for a, b in pts)


def build_world(seed=7):
    """TEST-ONLY synthetic world: 12 mineralised clusters (anomalies + geochemistry on a 6 km ring) and far-away barren locations."""
    rng = random.Random(seed)
    existing = [(r["lat"], r["lon"]) for t in ("deposits", "geophysical_surveys", "geochemical_samples", "drill_holes") for r in state.DB.run(f"SELECT lat, lon FROM {t} WHERE lat IS NOT NULL")]
    centres = []
    while len(centres) < 12:
        la, lo = rng.uniform(-3.5, 2.5), rng.uniform(35, 41)
        if far_from_all(la, lo, centres + existing, 120):
            centres.append((la, lo))
    for la, lo in centres:
        for k in range(4):
            dla, dlo = 0.054 * (1 if k % 2 else -1) * (k < 2), 0.054 * (1 if k % 2 else -1) * (k >= 2)  # ~6 km N/S/E/W
            resources.create("geophysical-surveys", GEO, {"title": "synthetic anomaly", "method": "magnetic", "lat": la + dla, "lon": lo + dlo, "anomaly_score": 0.9})
            resources.create("geochemical-samples", GEO, {"lat": la - dlo, "lon": lo + dla, "element": "Cu", "value": 100, "unit": "ppm"})
    pos = [(la + rng.uniform(-0.004, 0.004), lo + rng.uniform(-0.004, 0.004)) for la, lo in centres for _ in range(3)]
    neg = []
    while len(neg) < 40:
        la, lo = rng.uniform(-3.5, 2.5), rng.uniform(35, 41)
        if far_from_all(la, lo, centres + existing, 60):
            neg.append((la, lo))
    return pos, neg


class Legal(Base):
    def setUp(self):
        if not state.DB.run("SELECT 1 FROM users WHERE username = 'legal2'"):
            state.DB.run("INSERT INTO users (id, username, pw_hash, role, created_at, mfa_enabled) VALUES (?,?,?,?,?,0)", (uid(), "legal2", auth.hash_pw("test-pass-123"), "legal_officer", now()))

    def mk(self, who="revenue", subject=("royalty_rule", "r-1"), submit=True, ref="Mining Act s.9"):
        r = self.as_(who, "POST", "/legal/reviews", {"subject_type": subject[0], "subject_ref": subject[1], "statutory_reference": ref, "summary": "basis for rate"})
        self.assertEqual(r[0], 200, r)
        if submit:
            s = self.as_(who, "POST", f"/legal/reviews/{r[1]['ref']}/submit", {"opinion_text": "Opinion: lawful."})
            self.assertEqual(s[0], 200, s)
            self.assertEqual(s[1]["status"], "IN_REVIEW")
        return r[1]["ref"]

    def test_dual_control_flow_and_expiry(self):
        ref = self.mk()
        self.assertEqual(self.as_("admin", "POST", "/legal/reviews", {"subject_type": "bogus", "subject_ref": "x"})[0], 400)
        self.assertEqual(self.as_("revenue", "POST", f"/legal/reviews/{ref}/approve", {})[0], 403)  # not a legal role
        a1 = self.as_("legal", "POST", f"/legal/reviews/{ref}/approve", {})
        self.assertEqual((a1[0], a1[1]["status"], a1[1]["reviewer"]), (200, "IN_REVIEW", "legal"))
        self.assertEqual(self.as_("legal", "POST", f"/legal/reviews/{ref}/approve", {"valid_until": "2099-01-01"})[0], 403)  # same person twice
        self.assertEqual(self.as_("legal2", "POST", f"/legal/reviews/{ref}/approve", {"valid_until": "2000-01-01"})[0], 400)  # clearance must be future-dated
        self.assertEqual(self.as_("legal2", "POST", f"/legal/reviews/{ref}/approve", {})[0], 400)
        a2 = self.as_("legal2", "POST", f"/legal/reviews/{ref}/approve", {"valid_until": "2099-01-01"})[1]
        self.assertEqual((a2["status"], a2["second_reviewer"], a2["current"]), ("APPROVED", "legal2", True))
        self.assertTrue(legal.is_cleared("royalty_rule", "r-1"))
        self.assertEqual(self.as_("legal", "POST", f"/legal/reviews/{ref}/update", {"summary": "x"})[0], 409)  # frozen
        self.assertEqual(len(a2["opinion_hash"]), 64)
        state.DB.run("UPDATE legal_reviews SET valid_until = '2001-01-01' WHERE ref = ?", (ref,))
        self.assertFalse(legal.is_cleared("royalty_rule", "r-1"))  # expiry is enforced even before the sweep runs
        sw = self.as_("legal", "POST", "/legal/sweep-expiry")[1]
        self.assertIn(ref, sw["expired"])
        self.assertEqual(self.as_("legal", "GET", f"/legal/reviews/{ref}")[1]["status"], "EXPIRED")

    def test_requester_cannot_approve_own_and_reject_needs_note(self):
        ref = self.mk("legal", ("data_sharing_agreement", "kebs"))
        self.assertEqual(self.as_("legal", "POST", f"/legal/reviews/{ref}/approve", {})[0], 403)
        self.assertEqual(self.as_("legal2", "POST", f"/legal/reviews/{ref}/reject", {})[0], 400)
        self.assertEqual(self.as_("legal2", "POST", f"/legal/reviews/{ref}/reject", {"note": "cite the Act"})[1]["status"], "REJECTED")
        self.assertEqual(self.as_("legal", "POST", f"/legal/reviews/{ref}/submit", {})[1]["status"], "IN_REVIEW")  # fixable and resubmittable

    def test_submit_requires_statute_and_external_opinion_needs_hash(self):
        r = self.as_("revenue", "POST", "/legal/reviews", {"subject_type": "integration_contract", "subject_ref": "customs", "summary": "s"})[1]["ref"]
        self.assertEqual(self.as_("revenue", "POST", f"/legal/reviews/{r}/submit", {})[0], 400)
        self.assertEqual(self.as_("revenue", "POST", f"/legal/reviews/{r}/submit", {"statutory_reference": "KRA Act", "opinion_uri": "https://x/y.pdf"})[0], 200)  # submits; approval will need an opinion
        self.assertEqual(self.as_("legal", "POST", f"/legal/reviews/{r}/approve", {})[0], 400)  # no opinion attached
        self.assertEqual(self.as_("revenue", "POST", "/legal/reviews", {"subject_type": "integration_contract", "subject_ref": "kra", "opinion_uri": "u", "opinion_sha256": "zz"})[0], 400)

    def test_readiness_seed_idempotent_and_pack_escapes_html(self):
        a = self.as_("legal", "POST", "/legal/readiness/seed")[1]
        b = self.as_("legal", "POST", "/legal/readiness/seed")[1]
        self.assertGreater(a["created"], 25)
        self.assertEqual(b["created"], 0)
        self.assertEqual(self.as_("revenue", "POST", "/legal/readiness/seed")[0], 403)
        self.as_("revenue", "POST", "/legal/reviews", {"subject_type": "public_disclosure", "subject_ref": "z", "statutory_reference": "<script>alert(1)</script>"})
        req = urllib.request.Request(self.base + "/api/v1/legal/pack.html", headers={"Authorization": "Bearer " + self.login("auditor")})
        with urllib.request.urlopen(req) as r:
            page = r.read().decode()
        self.assertIn("legal readiness pack", page)
        self.assertNotIn("<script>alert(1)", page)
        self.assertIn("&lt;script&gt;", page)
        rd = self.as_("auditor", "GET", "/legal/readiness")[1]
        self.assertEqual(rd["approved_current"] >= 0, True)
        self.assertEqual(self.as_("company", "GET", "/legal/reviews")[0], 403)

    def test_gate_blocks_royalty_rule_until_two_legal_approvals(self):
        rule = self.as_("revenue", "POST", "/royalty-rules", {"mineral": "gold", "rate": 0.04, "basis": "value", "effective_from": "2027-01-01", "version": "gate-1"})[1]
        with mock.patch.dict(os.environ, {"LEGAL_GATE": "1"}):
            r = self.as_("officer", "POST", f"/royalty-rules/{rule['id']}/approve", {"legal_reference": "Mining Act Fourth Schedule"})
            self.assertEqual(r[0], 409)
            self.assertIn("LEGAL_GATE", r[1]["error"])
            ref = self.mk("revenue", ("royalty_rule", rule["id"]), ref="Mining Act Fourth Schedule")
            self.as_("legal", "POST", f"/legal/reviews/{ref}/approve", {})
            self.as_("legal2", "POST", f"/legal/reviews/{ref}/approve", {"valid_until": "2099-12-31"})
            self.assertEqual(self.as_("officer", "POST", f"/royalty-rules/{rule['id']}/approve", {"legal_reference": "Mining Act Fourth Schedule"})[1]["legal_status"], "APPROVED")

    def test_gate_default_follows_profile(self):
        with mock.patch.dict(os.environ, {"DEPLOYMENT_PROFILE": "government"}):
            os.environ.pop("LEGAL_GATE", None)
            self.assertTrue(legal.gate_on())
        with mock.patch.dict(os.environ, {"DEPLOYMENT_PROFILE": ""}):
            os.environ.pop("LEGAL_GATE", None)
            self.assertFalse(legal.gate_on())

    def test_public_disclosure_needs_review_only_when_gate_on(self):
        d = self.as_("officer", "POST", "/disclosures", {"title": "Concession X", "summary": "s", "public": "yes"})[1]
        titles = lambda: [x["title"] for x in self.call("GET", "/public/disclosures")[1]]
        self.assertIn("Concession X", titles())
        with mock.patch.dict(os.environ, {"LEGAL_GATE": "1"}):
            self.assertNotIn("Concession X", titles())
            ref = self.mk("officer", ("public_disclosure", d["ref"]))
            self.as_("legal", "POST", f"/legal/reviews/{ref}/approve", {})
            self.as_("legal2", "POST", f"/legal/reviews/{ref}/approve", {"valid_until": "2099-01-01"})
            self.assertIn("Concession X", titles())


class ModelValidation(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.pos, cls.neg = build_world()

    def dataset(self, labels=None, synthetic=True, who="geologist"):
        pts = [{"lat": a, "lon": b, "label": 1, "date_known": "2015-01-01" if i % 2 else "2022-06-01"} for i, (a, b) in enumerate(self.pos)] + [{"lat": a, "lon": b, "label": 0} for a, b in self.neg]
        if labels:
            for p, l in zip(pts, labels):
                p["label"] = l
        r = self.as_(who, "POST", "/modelval/datasets", {"name": "t", "mineral": "", "synthetic": synthetic, "source": "unit test world", "points": pts})
        self.assertEqual(r[0], 200, r)
        return r[1]["ref"]

    def run_(self, ref, **kw):
        r = self.as_("geologist", "POST", "/modelval/runs", {"dataset_ref": ref, "buffer_km": 1, "bootstrap": 100, "n_background": 60, "folds": 2, **kw})
        self.assertEqual(r[0], 200, r)
        return r[1]

    def test_metrics_unit(self):
        self.assertEqual(modelval.auc([1, 2, 3, 4], [0, 0, 1, 1]), 1.0)
        self.assertEqual(modelval.auc([1, 1, 1, 1], [0, 1, 0, 1]), 0.5)
        self.assertEqual(modelval.auc([4, 3, 2, 1], [0, 0, 1, 1]), 0.0)
        self.assertIsNone(modelval.auc([1, 2], [1, 1]))
        b = modelval.brier([0.9, 0.1, 0.8, 0.2], [1, 0, 1, 0])
        self.assertTrue(b["beats_base_rate"])
        self.assertFalse(modelval.brier([0.5] * 4, [1, 0, 1, 0])["beats_base_rate"])

    def test_known_signal_scores_high_but_synthetic_never_validates(self):
        run = self.run_(self.dataset(), cutoff_date="2020-01-01")
        m = run["metrics"]
        self.assertGreater(m["auc"]["auc"], 0.95)
        self.assertGreater(m["auc"]["ci95"][0], 0.6)
        self.assertGreater(m["success_rate_vs_area"]["auc_area"], 0.8)
        self.assertTrue(m["calibration"]["beats_base_rate"])
        self.assertEqual(run["suggested_status"], "PROVISIONAL")  # all checks pass, still not VALIDATED
        self.assertIn("prove the validation machinery", run["note"])
        self.assertEqual(m["temporal_holdout"]["tuning"][:4], "none")
        self.assertTrue(m["temporal_holdout"]["n_holdout"] > 0)
        self.assertEqual(len(run["dataset_sha256"]), 64)
        self.assertIn("sha256", run["model_version"])

    def test_leave_area_out_masking_removes_self_prediction(self):
        orig = modelval.geo2.D
        la, lo = self.pos[0]
        masked, _ = modelval.score_point(la, lo, None, 1)
        resources.create("deposits", GEO, {"name": "self", "mineral": "gold", "lat": la, "lon": lo})
        with_self = modelval.geo2.probability(la, lo, None)["evidence_score"]
        masked2, _ = modelval.score_point(la, lo, None, 1)
        self.assertGreater(with_self, masked + 0.3)  # unmasked, the deposit "predicts itself"
        self.assertEqual(masked, masked2)  # masked, it cannot
        self.assertIs(modelval.geo2.D, orig)  # the temporary patch is always restored

    def test_random_labels_do_not_validate(self):
        rng = random.Random(3)
        labels = [rng.randint(0, 1) for _ in range(len(self.pos) + len(self.neg))]
        run = self.run_(self.dataset(labels, synthetic=False))
        lo, hi = run["metrics"]["auc"]["ci95"]
        self.assertLessEqual(lo, 0.5)
        self.assertGreaterEqual(hi, 0.5)
        self.assertNotEqual(run["suggested_status"], "VALIDATED")

    def test_real_dataset_with_real_skill_can_validate_and_small_one_cannot(self):
        run = self.run_(self.dataset(synthetic=False))  # flag set only to exercise the status logic on the test world
        self.assertEqual(run["suggested_status"], "VALIDATED", run["checks"])
        small = self.as_("geologist", "POST", "/modelval/datasets", {"name": "tiny", "synthetic": False, "source": "x", "points": [{"lat": a, "lon": b, "label": 1} for a, b in self.pos[:5]] + [{"lat": a, "lon": b, "label": 0} for a, b in self.neg[:5]]})[1]["ref"]
        self.assertEqual(self.run_(small)["suggested_status"], "NOT_VALIDATED")

    def test_registry_gate(self):
        m = self.as_("officer", "GET", "/ai/models")[1][0]["ref"]
        with mock.patch.dict(os.environ, {"MODEL_VALIDATION_GATE": "1"}):
            self.assertEqual(self.as_("officer", "POST", f"/ai/models/{m}/approve")[0], 409)
            syn = self.as_("geologist", "POST", f"/ai/models/{m}/validate", {"dataset_ref": self.dataset(synthetic=True), "buffer_km": 1, "bootstrap": 100, "n_background": 50, "folds": 2})
            self.assertEqual(syn[1]["validation_status"], "PROVISIONAL")
            self.assertEqual(self.as_("officer", "POST", f"/ai/models/{m}/approve")[0], 409)
            ok = self.as_("geologist", "POST", f"/ai/models/{m}/validate", {"dataset_ref": self.dataset(synthetic=False), "buffer_km": 1, "bootstrap": 100, "n_background": 50, "folds": 2})
            self.assertEqual(ok[1]["validation_status"], "VALIDATED")
            self.assertEqual(self.as_("auditor", "GET", f"/ai/models/{m}/validation")[1]["validation_status"], "VALIDATED")
            self.assertEqual(self.as_("officer", "POST", f"/ai/models/{m}/approve")[0], 200)
        self.assertEqual(self.as_("company", "POST", f"/ai/models/{m}/validate", {})[0], 403)

    def test_importers_and_validation_of_input(self):
        self.assertEqual(self.as_("geologist", "POST", "/modelval/datasets", {"name": "x"})[0], 400)  # must say whether synthetic
        self.assertEqual(self.as_("geologist", "POST", "/modelval/datasets", {"name": "x", "synthetic": False})[0], 400)  # real data needs a source
        ref = self.as_("geologist", "POST", "/modelval/datasets", {"name": "imp", "synthetic": False, "source": "USGS MRDS extract"})[1]["ref"]
        csvt = "lon,lat,label,date_known\n37.1,-1.2,1,2010-01-01\n37.1,-1.2,1,2010-01-01\nabc,-1,1,\n50,0,1,\n38,0,maybe,\n38.5,0.5,0,2024-02-30\n38.5,0.5,0,\n"
        r = self.as_("geologist", "POST", f"/modelval/datasets/{ref}/import-csv", {"csv": csvt})[1]
        self.assertEqual((r["added"], r["duplicates_ignored"], r["rejected_count"]), (2, 1, 4))
        mr = "dep_id,site_name,latitude,longitude,commod1,commod2\n10001,A,-3.4,38.3,Gemstones,\n10002,B,-1.0,34.4,Gold,Silver\n10003,C,0.1,36.1,Copper,\n"
        r = self.as_("geologist", "POST", f"/modelval/datasets/{ref}/import-csv", {"csv": mr, "mapper": "usgs_mrds", "mineral": "gold"})[1]
        self.assertEqual((r["added"], r["skipped_by_filter"]), (1, 2))
        gj = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [36.5, -0.5]}, "properties": {"label": 0}}, {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": []}, "properties": {"label": 1}}]}
        r = self.as_("geologist", "POST", f"/modelval/datasets/{ref}/import-geojson", {"geojson": gj})[1]
        self.assertEqual((r["added"], r["rejected_count"]), (1, 1))
        d = self.as_("auditor", "GET", f"/modelval/datasets/{ref}")[1]
        self.assertEqual((d["n_pos"], d["n_neg"]), (2, 2))
        self.assertEqual(self.as_("auditor", "POST", f"/modelval/datasets/{ref}/import-csv", {"csv": csvt})[0], 403)
        self.assertEqual(self.as_("geologist", "POST", "/modelval/runs", {"dataset_ref": ref, "buffer_km": 9999})[0], 400)


if __name__ == "__main__":
    unittest.main()
