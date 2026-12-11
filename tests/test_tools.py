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

        class FakeResp:
            status = 200
            def getheaders(self):
                return [("Content-Type", "text/html")]
            def read(self, n=-1):
                return b"<html>halo publik</html>"
            def close(self):
                pass

        class FakeConn:
            def __init__(self, host, port, timeout=None):
                pass
            def request(self, method, path, headers=None):
                pass
            def getresponse(self):
                return FakeResp()
            def close(self):
                pass

        with mock.patch("core.tools.socket.getaddrinfo",
                        return_value=fake_dns), \
             mock.patch("core.tools.http.client.HTTPConnection",
                        FakeConn):
            out = self.run_tool("fetch_url",
                                {"url": "http://contoh.example/"})
        self.assertIn("halo publik", out)
        self.assertNotIn("<html>", out)

    def test_unknown_tool_rejected(self):
        out = self.run_tool("run_shell", {"cmd": "ls"})
        self.assertTrue(out.startswith("Gagal:"), out)


if __name__ == "__main__":
    unittest.main()


class TestFetchRedirectGuard(unittest.TestCase):
    def test_redirect_to_private_rejected(self):
        cfg = {"tools": {"read_roots": ["work"],
                         "write_roots": ["work"],
                         "fetch_enabled": True},
               "deny_paths": [], "company_root": "/tmp"}
        dns_calls = {"n": 0}

        def dns(host, port, *a, **kw):
            dns_calls["n"] += 1
            ip = "93.184.216.34" if host == "contoh.example" \
                else "127.0.0.1"
            return [(2, 1, 6, "", (ip, port or 80))]

        class FakeResp:
            status = 302
            def getheaders(self):
                return [("Location", "http://127.0.0.1:20128/v1")]
            def read(self, n=-1):
                return b""
            def close(self):
                pass

        class FakeConn:
            def __init__(self, host, port, timeout=None):
                pass
            def request(self, method, path, headers=None):
                pass
            def getresponse(self):
                return FakeResp()
            def close(self):
                pass

        with mock.patch("core.tools.socket.getaddrinfo",
                        side_effect=dns), \
             mock.patch("core.tools.http.client.HTTPConnection",
                        FakeConn):
            out = tools.run_tool(cfg, "marketing", "fetch_url",
                                 {"url": "http://contoh.example/"})
        self.assertTrue(out.startswith("Gagal:"), out)
class TestWriteTools(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "work", "marketing"))
        os.makedirs(os.path.join(self.root, "work", "finance"))
        os.makedirs(os.path.join(self.root, "work", "shared"))
        from core import db
        self.conn = db.connect(os.path.join(self.root, "t.db"))
        db.init_schema(self.conn)
        self.cfg = make_cfg(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def run_tool(self, name, args, division="marketing"):
        return tools.run_tool(self.cfg, division, name, args,
                              conn=self.conn)

    def test_write_own_division_folder(self):
        out = self.run_tool("write_file",
                            {"path": "work/marketing/laporan.md",
                             "content": "hasil riset"})
        self.assertNotIn("Gagal", out)
        with open(os.path.join(self.root, "work", "marketing",
                               "laporan.md")) as f:
            self.assertEqual(f.read(), "hasil riset")

    def test_write_other_division_rejected(self):
        out = self.run_tool("write_file",
                            {"path": "work/finance/nyuntik.md",
                             "content": "x"})
        self.assertTrue(out.startswith("Gagal:"), out)

    def test_write_outside_root_rejected(self):
        out = self.run_tool("write_file",
                            {"path": "agents/marketing/SOUL.md",
                             "content": "x"})
        self.assertTrue(out.startswith("Gagal:"), out)

    def test_shared_folder_lock(self):
        out = self.run_tool("write_file",
                            {"path": "work/shared/bersama.md",
                             "content": "dari marketing"})
        self.assertNotIn("Gagal", out)
        out = self.run_tool("write_file",
                            {"path": "work/shared/bersama.md",
                             "content": "dari finance"},
                            division="finance")
        self.assertTrue(out.startswith("Gagal:"), out)
        # lock kedaluwarsa: finance boleh menulis
        self.conn.execute(
            "UPDATE kv SET value=? WHERE key LIKE 'write_lock:%'",
            ('{"division":"marketing","expires":0}',))
        self.conn.commit()
        out = self.run_tool("write_file",
                            {"path": "work/shared/bersama.md",
                             "content": "dari finance"},
                            division="finance")
        self.assertNotIn("Gagal", out)

    def test_append_and_denied_name(self):
        self.run_tool("write_file", {"path": "work/marketing/a.md",
                                     "content": "satu\n"})
        self.run_tool("append_file", {"path": "work/marketing/a.md",
                                      "content": "dua\n"})
        with open(os.path.join(self.root, "work", "marketing",
                               "a.md")) as f:
            self.assertEqual(f.read(), "satu\ndua\n")
        out = self.run_tool("write_file",
                            {"path": "work/marketing/api-token.txt",
                             "content": "x"})
        self.assertTrue(out.startswith("Gagal:"), out)


class TestAgentToolAction(unittest.TestCase):
    def test_agent_reads_file_then_reports(self):
        from tests.test_heartbeat import make_company
        from core import audit as audit_mod
        with tempfile.TemporaryDirectory() as d:
            replies = [
                '{"action":"tool","name":"read_file",'
                '"args":{"path":"work/marketing/catatan.md"}}',
                '{"action":"report","title":"Isi catatan",'
                '"body":"sudah dibaca"}',
                '{"action":"sleep"}']
            conn, q, sched = make_company(d, replies)
            try:
                os.makedirs(os.path.join(d, "work", "marketing"))
                open(os.path.join(d, "work", "marketing",
                                  "catatan.md"), "w").write("tren AI")
                sched.cfg["company_root"] = d
                out = sched.run_wake("marketing", "test")
                self.assertEqual(out["steps"], 3)
                rows = audit_mod.recent(conn, 20)
                self.assertTrue(any(r["action"] == "tool_call"
                                    for r in rows))
            finally:
                q.stop()


class TestRunCommand(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "work", "engineering"))
        os.makedirs(os.path.join(self.root, "work", "finance"))
        open(os.path.join(self.root, "work", "engineering", "hitung.py"),
             "w").write("print('hasil', 6 * 7)\n")
        open(os.path.join(self.root, "work", "finance", "rahasia.py"),
             "w").write("print('finance')\n")
        open(os.path.join(self.root, "config.local.json"), "w").write("{}")
        from core import db
        self.conn = db.connect(os.path.join(self.root, "t.db"))
        db.init_schema(self.conn)
        self.cfg = make_cfg(self.root)
        self.cfg["exec"] = {"enabled": True, "timeout_s": 10,
                            "allowlist": ["python3", "node", "git",
                                          "ls", "cat", "head", "tail",
                                          "wc", "grep", "find"]}

    def tearDown(self):
        self.tmp.cleanup()

    def run_cmd(self, argv, division="engineering", **extra):
        args = {"argv": argv}
        args.update(extra)
        return tools.run_tool(self.cfg, division, "run_command", args,
                              conn=self.conn)

    def test_script_in_own_folder_runs(self):
        out = self.run_cmd(["python3", "work/engineering/hitung.py"])
        self.assertIn("hasil 42", out)

    def test_python_dash_c_rejected(self):
        out = self.run_cmd(["python3", "-c", "print(1)"])
        self.assertTrue(out.startswith("Gagal:"), out)

    def test_script_in_other_division_rejected(self):
        out = self.run_cmd(["python3", "work/finance/rahasia.py"])
        self.assertTrue(out.startswith("Gagal:"), out)

    def test_cat_outside_root_rejected(self):
        out = self.run_cmd(["cat", "work/../config.local.json"])
        self.assertTrue(out.startswith("Gagal:"), out)

    def test_git_push_rejected(self):
        out = self.run_cmd(["git", "push"])
        self.assertTrue(out.startswith("Gagal:"), out)

    def test_outside_allowlist_asks_approval(self):
        out = self.run_cmd(["rm", "work/engineering/hitung.py"])
        self.assertTrue(out.startswith("Gagal:"), out)
        self.assertIn("request_approval", out)
        self.assertTrue(os.path.isfile(os.path.join(
            self.root, "work", "engineering", "hitung.py")))

    def test_shell_metacharacters_are_text(self):
        out = self.run_cmd(["ls", "work/engineering; rm -rf /"])
        # tanpa shell: argumen itu satu path tidak ada, bukan perintah
        self.assertIn("exit 2", out)
        self.assertTrue(os.path.isfile(os.path.join(
            self.root, "work", "engineering", "hitung.py")))


class TestProjectRoots(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "company")
        self.project = os.path.join(self.tmp.name, "proyek-uji")
        os.makedirs(os.path.join(self.root, "work", "engineering"))
        os.makedirs(self.project)
        open(os.path.join(self.project, "README.md"), "w").write("proyek")
        open(os.path.join(self.project, "rahasia.env"), "w").write("x")
        from core import db
        self.conn = db.connect(os.path.join(self.root, "t.db"))
        db.init_schema(self.conn)
        self.cfg = make_cfg(self.root)
        self.cfg["project_roots"] = [self.project]
        self.cfg["exec"] = {"enabled": True, "timeout_s": 10,
                            "allowlist": ["ls", "python3"]}

    def tearDown(self):
        self.tmp.cleanup()

    def run_tool(self, name, args, division="engineering"):
        return tools.run_tool(self.cfg, division, name, args,
                              conn=self.conn)

    def test_read_write_project(self):
        out = self.run_tool("read_file",
                            {"path": os.path.join(self.project,
                                                  "README.md")})
        self.assertIn("proyek", out)
        out = self.run_tool("write_file",
                            {"path": os.path.join(self.project,
                                                  "catatan.md"),
                             "content": "dari engineering"})
        self.assertNotIn("Gagal", out)

    def test_unregistered_folder_rejected(self):
        other = os.path.join(self.tmp.name, "lain")
        os.makedirs(other)
        open(os.path.join(other, "x.md"), "w").write("x")
        out = self.run_tool("read_file",
                            {"path": os.path.join(other, "x.md")})
        self.assertTrue(out.startswith("Gagal:"), out)

    def test_project_lock_and_deny(self):
        self.run_tool("write_file",
                      {"path": os.path.join(self.project, "a.md"),
                       "content": "satu"})
        out = self.run_tool("write_file",
                            {"path": os.path.join(self.project, "a.md"),
                             "content": "dua"}, division="finance")
        self.assertTrue(out.startswith("Gagal:"), out)
        out = self.run_tool("read_file",
                            {"path": os.path.join(self.project,
                                                  "rahasia.env")})
        self.assertTrue(out.startswith("Gagal:"), out)


class TestRunCommandBareScriptName(unittest.TestCase):
    def test_bare_filename_in_own_folder_runs(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "work", "engineering"))
            open(os.path.join(root, "work", "engineering", "fib.py"),
                 "w").write("print('fib ok')\n")
            from core import db
            conn = db.connect(os.path.join(root, "t.db"))
            db.init_schema(conn)
            cfg = make_cfg(root)
            cfg["exec"] = {"enabled": True, "timeout_s": 10,
                           "allowlist": ["python3"]}
            out = tools.run_tool(
                cfg, "engineering", "run_command",
                {"argv": ["python3", "fib.py"]}, conn=conn)
            self.assertIn("fib ok", out)
