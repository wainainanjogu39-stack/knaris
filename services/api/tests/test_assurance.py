import json, os, unittest
os.environ.setdefault("ADMIN_PASSWORD", "test-pass-123")
from test_api import Base  # noqa: E402


class Assurance(Base):
    def test_controls_requirements_and_pack(self):
        c = self.as_("security", "GET", "/assurance/controls")
        self.assertEqual(c[0], 200, c)
        self.assertTrue(any(r["control"].startswith("Audit hash chain") and r["status"] == "OK" for r in c[1]["controls"]))
        req = self.as_("auditor", "GET", "/assurance/requirements")[1]
        self.assertEqual([r["n"] for r in req], list(range(1, 9)))
        self.assertTrue(all(r["needs_outside_parties"] for r in req))  # nothing is presented as fully solved by software alone
        pk = self.as_("admin", "GET", "/assurance/pack")[1]
        self.assertIn("not a penetration test", pk["statement"])
        self.assertEqual(self.as_("company", "GET", "/assurance/controls")[0], 403)

    def test_certificate_list_regression(self):
        # found by tools/security_selftest.py: this listing used to fail with HTTP 500 (wrong ORDER BY column)
        self.assertEqual(self.as_("officer", "GET", "/certificates")[0], 200)
        self.assertEqual(self.as_("officer", "GET", "/certificates?q=1;%20DROP%20TABLE%20x")[0], 200)


if __name__ == "__main__":
    unittest.main()
