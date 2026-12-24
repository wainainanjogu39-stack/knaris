import os, tempfile, unittest
from unittest import mock

from app import profile, state
from app.server import build_server

GOOD = dict(SECRET_KEY="s" * 40, GATEWAY_KEY="g" * 24, SEED_DEMO="0", REQUIRE_MFA="1", DATABASE_URL="sqlite:///x.db", HOST="127.0.0.1")


class GovernmentProfile(unittest.TestCase):
    def test_good_configuration_has_no_problems(self):
        self.assertEqual(profile.problems(GOOD), [])

    def test_each_unsafe_setting_is_reported(self):
        for k, v in [("SEED_DEMO", "1"), ("GATEWAY_KEY", ""), ("SECRET_KEY", "short"), ("REQUIRE_MFA", "0"), ("DATABASE_URL", ""), ("HOST", "0.0.0.0")]:
            self.assertTrue(profile.problems({**GOOD, k: v}), k)

    def test_private_container_network_can_opt_in_to_wide_bind(self):
        self.assertEqual(profile.problems({**GOOD, "HOST": "0.0.0.0", "ALLOW_PUBLIC_API_BIND": "1"}), [])

    def test_enforce_exits_with_78_when_unsafe(self):
        with mock.patch.dict(os.environ, {"DEPLOYMENT_PROFILE": "government", "SEED_DEMO": "1"}):
            with self.assertRaises(SystemExit) as e:
                profile.enforce()
        self.assertEqual(e.exception.code, 78)

    def test_enforce_is_a_no_op_for_the_demo_profile(self):
        with mock.patch.dict(os.environ, {"SEED_DEMO": "1"}, clear=False):
            os.environ.pop("DEPLOYMENT_PROFILE", None)
            profile.enforce()


class AdminOnlyBootstrap(unittest.TestCase):
    def test_seed_demo_off_creates_only_the_administrator_and_no_demo_records(self):
        with mock.patch.dict(os.environ, {"SEED_DEMO": "0", "ADMIN_PASSWORD": "first-admin-pass"}):
            srv = build_server(port=0, db_url="sqlite:///" + tempfile.mkdtemp() + "/g.db")
            try:
                self.assertEqual([r["username"] for r in state.DB.run("SELECT username FROM users")], ["admin"])
                self.assertEqual(state.DB.run("SELECT COUNT(*) AS c FROM operators")[0]["c"], 0)
            finally:
                srv.server_close()

    def test_seed_demo_on_still_creates_the_demo_logins(self):
        with mock.patch.dict(os.environ, {"SEED_DEMO": "1", "ADMIN_PASSWORD": "pw-123456789"}):
            srv = build_server(port=0, db_url="sqlite:///" + tempfile.mkdtemp() + "/d.db")
            try:
                self.assertGreaterEqual(state.DB.run("SELECT COUNT(*) AS c FROM users")[0]["c"], 17)
            finally:
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
