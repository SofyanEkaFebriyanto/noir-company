import unittest, tempfile, os
from datetime import datetime, timezone, timedelta
from core import db, approvals, tasks
from tests.test_e2e import E2EBase


class TestApprovalsCore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = db.connect(os.path.join(self.tmp.name, "t.db"))
        db.init_schema(self.conn)

    def tearDown(self):
        self.tmp.cleanup()

    def test_kind_locked(self):
        with self.assertRaises(approvals.ApprovalRejected):
            approvals.create(self.conn, "bebas", "x", "y", "z",
                             "marketing")

    def test_decide_once(self):
        aid = approvals.create(self.conn, "kirim_keluar", "Posting IG",
                               "caption...", "setuju, faktual",
                               "marketing")
        decided = approvals.decide(self.conn, aid, "approved", "bos")
        self.assertEqual(decided["status"], "approved")
        with self.assertRaises(approvals.ApprovalClosed):
            approvals.decide(self.conn, aid, "rejected", "bos")

    def test_expiry(self):
        aid = approvals.create(self.conn, "uang", "Beli domain", "Rp150rb",
                               "perlu", "finance", expiry_hours=24)
        future = datetime.now(timezone.utc) + timedelta(hours=25)
        expired = approvals.expire_due(self.conn, now=future)
        self.assertEqual([a["id"] for a in expired], [aid])
        self.assertEqual(approvals.get(self.conn, aid)["status"],
                         "expired")
        self.assertEqual(approvals.expire_due(self.conn, now=future), [])


class TestApprovalsApi(E2EBase):
    def test_manager_cannot_decide_bos_can(self):
        self.start(['{"action":"sleep"}'] * 10)
        aid = approvals.create(self.app.conn, "hapus", "Hapus file lama",
                               "work/marketing/lama.md", "aman",
                               "marketing")
        code, out = self.call("GET", "/api/approvals", token="mgr-secret")
        self.assertEqual(code, 200)
        self.assertEqual(out["approvals"][0]["id"], aid)
        code, _ = self.call("POST", f"/api/approvals/{aid}/decide",
                            token="mgr-secret",
                            body={"decision": "approved"})
        self.assertEqual(code, 403)
        code, out = self.call("POST", f"/api/approvals/{aid}/decide",
                              token="bos-secret",
                              body={"decision": "approved",
                                    "note": "gas"})
        self.assertEqual(code, 200)
        code, _ = self.call("POST", f"/api/approvals/{aid}/decide",
                            token="bos-secret",
                            body={"decision": "rejected"})
        self.assertEqual(code, 409)

    def test_agent_requests_approval_and_task_waits(self):
        self.start([
            '{"action":"request_approval","kind":"kirim_keluar",'
            '"title":"Posting hasil riset","detail":"caption final",'
            '"recommendation":"faktual, layak"}',
            '{"action":"sleep"}'] + ['{"action":"sleep"}'] * 5)
        code, out = self.call("POST", "/api/threads", token="bos-secret",
                              body={"to": "marketing", "title": "Brief",
                                    "body": "posting hasil riset"})
        self.assertEqual(code, 200)
        from tests.test_e2e import wait_until
        self.assertTrue(wait_until(
            lambda: len(approvals.list_pending(self.app.conn)) == 1))
        pending = approvals.list_pending(self.app.conn)[0]
        self.assertEqual(pending["kind"], "kirim_keluar")
        self.assertEqual(pending["agent"], "marketing")


if __name__ == "__main__":
    unittest.main()


class TestCommandApprovalOnce(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "work", "engineering"))
        self.target = os.path.join(self.root, "work", "engineering",
                                   "sampah.txt")
        open(self.target, "w").write("x")
        self.conn = db.connect(os.path.join(self.root, "t.db"))
        db.init_schema(self.conn)
        self.cfg = {"tools": {"read_roots": ["work"],
                              "write_roots": ["work"],
                              "fetch_enabled": True},
                    "deny_paths": ["*token*"],
                    "company_root": self.root,
                    "exec": {"enabled": True, "timeout_s": 10,
                             "allowlist": ["ls"]}}

    def tearDown(self):
        self.tmp.cleanup()

    def _approved_rm(self):
        from core import approvals as appr
        argv = ["rm", "work/engineering/sampah.txt"]
        aid = appr.create(
            self.conn, "hapus", "Hapus sampah.txt", "file uji",
            "aman", "engineering",
            command={"argv": argv, "cwd": "work/engineering"})
        appr.decide(self.conn, aid, "approved", "bos")
        return aid, argv

    def test_approved_command_runs_once(self):
        from core import tools
        aid, argv = self._approved_rm()
        out = tools.run_tool(
            self.cfg, "engineering", "run_command",
            {"argv": argv, "approval_id": aid}, conn=self.conn)
        self.assertNotIn("Gagal", out)
        self.assertFalse(os.path.exists(self.target))
        open(self.target, "w").write("x")
        out = tools.run_tool(
            self.cfg, "engineering", "run_command",
            {"argv": argv, "approval_id": aid}, conn=self.conn)
        self.assertTrue(out.startswith("Gagal:"), out)
        self.assertTrue(os.path.exists(self.target))

    def test_other_division_and_changed_argv_rejected(self):
        from core import tools
        aid, argv = self._approved_rm()
        out = tools.run_tool(
            self.cfg, "finance", "run_command",
            {"argv": argv, "approval_id": aid}, conn=self.conn)
        self.assertTrue(out.startswith("Gagal:"), out)
        out = tools.run_tool(
            self.cfg, "engineering", "run_command",
            {"argv": ["rm", "work/engineering/lain.txt"],
             "approval_id": aid}, conn=self.conn)
        self.assertTrue(out.startswith("Gagal:"), out)
        self.assertTrue(os.path.exists(self.target))

    def test_pending_approval_rejected(self):
        from core import approvals as appr, tools
        argv = ["rm", "work/engineering/sampah.txt"]
        aid = appr.create(
            self.conn, "hapus", "Hapus", "x", "y", "engineering",
            command={"argv": argv, "cwd": "work/engineering"})
        out = tools.run_tool(
            self.cfg, "engineering", "run_command",
            {"argv": argv, "approval_id": aid}, conn=self.conn)
        self.assertTrue(out.startswith("Gagal:"), out)
        self.assertTrue(os.path.exists(self.target))
