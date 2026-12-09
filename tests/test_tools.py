import unittest, tempfile, os
from unittest import mock
from core import tools


def make_cfg(root):
    return {"tools": {"read_roots": ["work", "agents"],
                      "write_roots": ["work"], "fetch_enabled": True},
            "deny_paths": ["*credentials*", "*.env*", "*secret*",
                           "*token*", "~/.ssh/", "config.local.json"],
            "company_root": root}


class TestReadTools(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "work", "marketing"))
        os.makedirs(os.path.join(self.root, "agents", "marketing"))
        open(os.path.join(self.root, "work", "marketing", "catatan.md"),
             "w").write("isi catatan tren")
        open(os.path.join(self.root, "config.local.json"), "w").write("{}")
        self.cfg = make_cfg(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def run_tool(self, name, args, division="marketing"):
        return tools.run_tool(self.cfg, division, name, args)

    def test_read_inside_root(self):
        out = self.run_tool("read_file",
                            {"path": "work/marketing/catatan.md"})
        self.assertIn("isi catatan tren", out)

    def test_traversal_rejected(self):
        out = self.run_tool("read_file",
                            {"path": "work/../config.local.json"})
        self.assertTrue(out.startswith("Gagal:"), out)

    def test_symlink_escape_rejected(self):
        link = os.path.join(self.root, "work", "marketing", "tautan")
        os.symlink(os.path.join(self.root, "config.local.json"), link)
        out = self.run_tool("read_file",
                            {"path": "work/marketing/tautan"})
        self.assertTrue(out.startswith("Gagal:"), out)

    def test_denied_name_inside_root(self):
        path = os.path.join(self.root, "work", "marketing",
                            "rahasia-token.txt")
        open(path, "w").write("x")
        out = self.run_tool("read_file",
                            {"path": "work/marketing/rahasia-token.txt"})
        self.assertTrue(out.startswith("Gagal:"), out)

    def test_list_and_search(self):
        out = self.run_tool("list_dir", {"path": "work/marketing"})
        self.assertIn("catatan.md", out)
        out = self.run_tool("search_text", {"query": "tren",
                                            "path": "work"})
        self.assertIn("catatan.md", out)

    def test_fetch_private_ip_rejected(self):
        out = self.run_tool("fetch_url",
                            {"url": "http://127.0.0.1:20128/v1/models"})
        self.assertTrue(out.startswith("Gagal:"), out)
        out = self.run_tool("fetch_url",
                            {"url": "http://100.86.6.15:8096/api/health"})
        self.assertTrue(out.startswith("Gagal:"), out)

    def test_fetch_hostname_resolving_private_rejected(self):
        fake = [(2, 1, 6, "", ("192.168.1.10", 80))]
        with mock.patch("core.tools.socket.getaddrinfo",
                        return_value=fake):
            out = self.run_tool("fetch_url",
                                {"url": "http://contoh.example/"})
        self.assertTrue(out.startswith("Gagal:"), out)

    def test_fetch_public_ok(self):
        fake_dns = [(2, 1, 6, "", ("93.184.216.34", 80))]

        class Resp:
            headers = {"Content-Type": "text/html"}
            def read(self, n=-1):
                return b"<html>halo publik</html>"
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False

        with mock.patch("core.tools.socket.getaddrinfo",
                        return_value=fake_dns), \
             mock.patch("core.tools.urllib.request.build_opener") as bo:
            bo.return_value.open.return_value = Resp()
            out = self.run_tool("fetch_url",
                                {"url": "http://contoh.example/"})
        self.assertIn("halo publik", out)

    def test_unknown_tool_rejected(self):
        out = self.run_tool("run_shell", {"cmd": "ls"})
        self.assertTrue(out.startswith("Gagal:"), out)


if __name__ == "__main__":
    unittest.main()


class TestFetchRedirectGuard(unittest.TestCase):
    def test_redirect_to_private_rejected_before_follow(self):
        handler = tools._SafeRedirectHandler()
        req = tools.urllib.request.Request("http://contoh.example/")
        with self.assertRaises(Exception):
            handler.redirect_request(
                req, None, 302, "Found", {},
                "http://127.0.0.1:20128/v1/models")
