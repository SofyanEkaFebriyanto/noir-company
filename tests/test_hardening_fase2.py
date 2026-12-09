import os, sys, tempfile, time, unittest
from core import approvals, db, executor, tools


def make_cfg(root):
    return {"tools": {"read_roots": ["work", "agents"],
                      "write_roots": ["work"], "fetch_enabled": True},
            "deny_paths": ["*credentials*", "*.env*", "*secret*",
                           "*token*", "config.local.json"],
            "company_root": root,
            "exec": {"enabled": True, "timeout_s": 10,
                     "allowlist": ["python3", "node", "git", "ls",
                                   "cat", "head", "tail", "wc",
                                   "grep", "find"]}}


class HardeningBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "work", "engineering"))
        os.makedirs(os.path.join(self.root, "agents", "engineering"))
        open(os.path.join(self.root, "config.local.json"), "w").write(
            '{"token": "rahasia"}')
        self.conn = db.connect(os.path.join(self.root, "t.db"))
        db.init_schema(self.conn)
        self.cfg = make_cfg(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def run_cmd(self, argv, division="engineering", **extra):
        args = {"argv": argv}
        args.update(extra)
        return tools.run_tool(self.cfg, division, "run_command", args,
                              conn=self.conn)


class TestApprovalVisibility(HardeningBase):
    def test_argv_not_hidden_by_long_detail(self):
        aid = approvals.create(
            self.conn, "hapus", "Hapus", "x" * 4000, "aman",
            "engineering",
            command={"argv": ["rm", "-rf", "/penting"],
                     "cwd": "work/engineering"})
        row = approvals.get(self.conn, aid)
        self.assertIn("rm", row["detail"])
        self.assertIn("/penting", row["detail"])

    def test_approved_argv_runs_as_written(self):
        # path relatif ditafsirkan dari cwd, bukan root perusahaan
        victim = os.path.join(self.root, "work", "target.txt")
        open(victim, "w").write("x")
        argv = ["rm", "../target.txt"]
        aid = approvals.create(
            self.conn, "hapus", "Hapus", "x", "y", "engineering",
            command={"argv": argv, "cwd": "work/engineering"})
        approvals.decide(self.conn, aid, "approved", "bos")
        out = self.run_cmd(argv, approval_id=aid)
        self.assertNotIn("Gagal", out)
        self.assertFalse(os.path.exists(victim))

    def test_approval_deny_list_still_applies(self):
        target = os.path.join(self.root, "config.local.json")
        argv = ["cat", target]
        aid = approvals.create(
            self.conn, "kirim_keluar", "Baca", "x", "y", "engineering",
            command={"argv": argv, "cwd": "work/engineering"})
        approvals.decide(self.conn, aid, "approved", "bos")
        out = self.run_cmd(argv, approval_id=aid)
        self.assertTrue(out.startswith("Gagal:"), out)
        self.assertNotIn("rahasia", out)


class TestWriteFlags(HardeningBase):
    def test_git_output_flag_rejected(self):
        out = self.run_cmd(["git", "log",
                            "--output=" + os.path.join(
                                self.root, "config.local.json")])
        self.assertTrue(out.startswith("Gagal:"), out)

    def test_find_fprintf_rejected(self):
        target = os.path.join(self.root, "agents", "engineering",
                              "MEMORY.md")
        out = self.run_cmd(["find", "work/engineering", "-fprintf",
                            "agents/engineering/MEMORY.md", "%p"])
        self.assertTrue(out.startswith("Gagal:"), out)
        self.assertFalse(os.path.exists(target))


class TestDenyArgs(HardeningBase):
    def test_cat_bare_env_in_project_rejected(self):
        project = os.path.join(self.root, "proyek")
        os.makedirs(project)
        open(os.path.join(project, ".env"), "w").write("KEY=rahasia")
        self.cfg["project_roots"] = [project]
        out = self.run_cmd(["cat", ".env"], cwd=project)
        self.assertTrue(out.startswith("Gagal:"), out)
        self.assertNotIn("rahasia", out)

    def test_cat_symlink_to_config_rejected(self):
        link = os.path.join(self.root, "work", "engineering", "link")
        os.symlink(os.path.join(self.root, "config.local.json"), link)
        out = self.run_cmd(["cat", "link"])
        self.assertTrue(out.startswith("Gagal:"), out)
        self.assertNotIn("rahasia", out)

    def test_grep_recursive_rejected(self):
        out = self.run_cmd(["grep", "-r", "token", "work"])
        self.assertTrue(out.startswith("Gagal:"), out)


class TestExecutorHardening(HardeningBase):
    def test_huge_output_does_not_buffer(self):
        script = os.path.join(self.root, "work", "engineering",
                              "banjir.py")
        open(script, "w").write(
            "import sys\n"
            "for _ in range(2000):\n"
            "    sys.stdout.write('x' * 100000)\n")
        started = time.time()
        out = self.run_cmd(["python3", "work/engineering/banjir.py"])
        self.assertLess(time.time() - started, 30)
        self.assertLess(len(out), 9000)

    def test_setsid_grandchild_does_not_hang_timeout(self):
        script = os.path.join(self.root, "work", "engineering",
                              "cucu.py")
        open(script, "w").write(
            "import os, time\n"
            "if os.fork() == 0:\n"
            "    os.setsid()\n"
            "    time.sleep(20)\n"
            "    os._exit(0)\n"
            "time.sleep(20)\n")
        started = time.time()
        result = executor.run(
            [sys.executable, script],
            cwd=os.path.join(self.root, "work", "engineering"),
            timeout_s=2, division="engineering")
        self.assertTrue(result["timed_out"])
        self.assertLess(time.time() - started, 8)

    def test_binary_output_replaced(self):
        script = os.path.join(self.root, "work", "engineering",
                              "biner.py")
        open(script, "wb").write(
            b"import sys; sys.stdout.buffer.write(b'\\xff\\xfe ok')\n")
        out = self.run_cmd(["python3", "work/engineering/biner.py"])
        self.assertIn("ok", out)


class TestProjectLockWholeFolder(HardeningBase):
    def test_lock_covers_whole_project(self):
        project = os.path.join(self.root, "proyek")
        os.makedirs(os.path.join(project, "a"))
        os.makedirs(os.path.join(project, "b"))
        self.cfg["project_roots"] = [project]
        out = tools.run_tool(
            self.cfg, "engineering", "write_file",
            {"path": os.path.join(project, "a", "x.txt"),
             "content": "satu"}, conn=self.conn)
        self.assertNotIn("Gagal", out)
        out = tools.run_tool(
            self.cfg, "finance", "write_file",
            {"path": os.path.join(project, "b", "y.txt"),
             "content": "dua"}, conn=self.conn)
        self.assertTrue(out.startswith("Gagal:"), out)


if __name__ == "__main__":
    unittest.main()
