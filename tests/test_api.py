import unittest, tempfile, os, json, threading, urllib.request, urllib.error
from core import db, auth
import server

class TestApi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        cfg = db.load_config("/nonexistent")
        cfg["port"] = 0  # port bebas untuk test
        cfg["db_path"] = os.path.join(self.tmp.name, "t.db")
        cfg["agents_dir"] = os.path.join(self.tmp.name, "agents")
        cfg["lane"] = {"url":"mock://","model":"mock",
                       "mock_replies":['{"action":"sleep"}']*50}
        cfg["auth"]["bos_token_hash"] = auth.hash_token("bos-secret")
        cfg["auth"]["manager_token_hash"] = auth.hash_token("mgr-secret")
        os.makedirs(cfg["agents_dir"])
        self.app, self.httpd = server.build_app(cfg)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
    def tearDown(self):
        self.httpd.shutdown(); self.app.stop(); self.tmp.cleanup()

    def call(self, method, path, token=None, body=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type":"application/json",
                     **({"Authorization":f"Bearer {token}"} if token else {})})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_auth_scopes(self):
        self.assertEqual(self.call("GET","/api/status")[0], 401)
        self.assertEqual(self.call("GET","/api/status","salah")[0], 401)
        self.assertEqual(self.call("GET","/api/status","mgr-secret")[0], 200)
        # manajer tidak bisa kill switch
        self.assertEqual(self.call("POST","/api/kill-switch",
                                   "mgr-secret",{"on":True})[0], 403)
        self.assertEqual(self.call("POST","/api/kill-switch",
                                   "bos-secret",{"on":True})[0], 200)

    def test_static_cache_headers(self):
        # HTML tidak boleh lengket di cache CDN/browser; aset berversi
        # boleh dicache terbatas. Tanpa ini Cloudflare menyajikan CSS
        # lama berjam-jam setelah deploy (cache HIT default 4 jam).
        for path, needle in [("/", "no-cache"),
                             ("/static/style.css?v=2", "max-age=3600")]:
            req = urllib.request.Request(
                f"http://127.0.0.1:{self.port}{path}")
            with urllib.request.urlopen(req, timeout=5) as r:
                self.assertEqual(r.status, 200)
                self.assertIn(needle, r.headers.get("Cache-Control", ""))

    def test_health_public(self):
        code, data = self.call("GET", "/api/health")
        self.assertEqual(code, 200)
        self.assertTrue(data["ok"])

if __name__ == "__main__":
    unittest.main()
