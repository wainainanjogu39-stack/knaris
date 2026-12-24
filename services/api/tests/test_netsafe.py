import json, os, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock
from app import netsafe
from app.state import ApiError


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/redir":
            self.send_response(302); self.send_header("Location", "http://169.254.169.254/"); self.end_headers(); return
        raw = json.dumps({"ok": True}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)

    def log_message(self, *a): pass


class Netsafe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def test_loopback_and_metadata_are_refused_by_default(self):
        for u in (self.url + "/", "http://169.254.169.254/latest/meta-data", "https://localhost/", "ftp://example.org/x", "file:///etc/passwd"):
            with self.assertRaises(ApiError, msg=u):
                netsafe.request(u)

    def test_trusted_internal_host_can_be_listed(self):
        with mock.patch.dict(os.environ, {"EGRESS_ALLOW_PRIVATE": "127.0.0.1", "EGRESS_ALLOW_HTTP": "127.0.0.1"}):
            self.assertEqual(netsafe.get_json(self.url + "/")[1], {"ok": True})

    def test_redirects_are_not_followed(self):
        with mock.patch.dict(os.environ, {"EGRESS_ALLOW_PRIVATE": "127.0.0.1", "EGRESS_ALLOW_HTTP": "127.0.0.1"}):
            self.assertEqual(netsafe.request(self.url + "/redir")[0], 302)

    def test_government_profile_fails_closed_without_an_allowlist(self):
        with mock.patch.dict(os.environ, {"DEPLOYMENT_PROFILE": "government", "EGRESS_ALLOW_PRIVATE": "127.0.0.1", "EGRESS_ALLOW_HTTP": "127.0.0.1"}):
            with self.assertRaises(ApiError) as e:
                netsafe.request(self.url + "/")
            self.assertEqual(e.exception.code, 503)
            with mock.patch.dict(os.environ, {"EGRESS_ALLOWLIST": "127.0.0.1"}):
                self.assertEqual(netsafe.request(self.url + "/")[0], 200)

    def test_allowlist_blocks_other_hosts(self):
        with mock.patch.dict(os.environ, {"EGRESS_ALLOWLIST": "example.org"}):
            with self.assertRaises(ApiError) as e:
                netsafe.request("https://evil.example.net/")
            self.assertEqual(e.exception.code, 403)
