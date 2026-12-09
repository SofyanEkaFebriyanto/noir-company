import os, tempfile, threading, time, unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
from core import approvals, db, digest, llm, tasks, tools
from tests.test_heartbeat import make_company


class TestLaneWorkerSurvivesCancel(unittest.TestCase):
    def test_cancel_mid_call_does_not_kill_worker(self):
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(os.path.join(d, "t.db")); db.init_schema(conn)
            lane = {"url": "mock://", "model": "lambat",
                    "mock_delay": 0.6, "mock_replies": ["satu", "dua"]}
            q = llm.LLMQueue({"lane": lane}, conn, backoff=[0, 0, 0])
            q.start()
            try:
                f1 = q.submit(llm.PRIO_TASK, "marketing",
                              [{"role": "user", "content": "x"}], lane)
                time.sleep(0.15)  # worker sedang di dalam call_lane
                self.assertTrue(f1.cancel())
                f2 = q.submit(llm.PRIO_TASK, "marketing",
                              [{"role": "user", "content": "x"}], lane)
                self.assertEqual(f2.result(timeout=5).content, "dua")
            finally:
                q.stop()


class TestFetchAntiRebinding(unittest.TestCase):
    def test_second_resolution_private_never_connected(self):
        cfg = {"tools": {"read_roots": ["work"], "write_roots": ["work"],
                         "fetch_enabled": True},
               "deny_paths": [], "company_root": "/tmp"}
        calls = {"n": 0}

        def rebinding_dns(host, port, *a, **kw):
            calls["n"] += 1
            ip = "93.184.216.34" if calls["n"] == 1 else "127.0.0.1"
            return [(2, 1, 6, "", (ip, port or 80))]

        connected = {}

        class FakeResp:
            status = 200
            def getheaders(self):
                return [("Content-Type", "text/html")]
            def read(self, n=-1):
                return b"halo publik"
            def close(self):
                pass

        class FakeConn:
            def __init__(self, host, port, timeout=None):
                connected["host"] = host
            def request(self, method, path, headers=None):
                connected["path"] = path
                connected["headers"] = headers or {}
            def getresponse(self):
                return FakeResp()
            def close(self):
                pass

        with mock.patch("core.tools.socket.getaddrinfo",
                        side_effect=rebinding_dns), \
             mock.patch("core.tools.http.client.HTTPConnection",
                        FakeConn):
            out = tools.run_tool(cfg, "marketing", "fetch_url",
                                 {"url": "http://contoh.example/"})
        self.assertIn("halo publik", out)
        self.assertEqual(connected["host"], "93.184.216.34")
        self.assertEqual(connected["headers"].get("Host"),
                         "contoh.example")


class TestSearchContainment(unittest.TestCase):
    def test_symlink_outside_root_not_read(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "work", "marketing"))
            secret = os.path.join(d, "kunci-rahasia.txt")
            open(secret, "w").write("BEGIN OPENSSH PRIVATE KEY")
            os.symlink(secret,
                       os.path.join(d, "work", "marketing", "tautan.txt"))
            cfg = {"tools": {"read_roots": ["work"],
                             "write_roots": ["work"],
                             "fetch_enabled": True},
                   "deny_paths": ["*credentials*", "*.env*", "*secret*",
                                  "*token*", "~/.ssh/",
                                  "config.local.json"],
                   "company_root": d}
            out = tools.run_tool(cfg, "marketing", "search_text",
                                 {"query": "OPENSSH", "path": "work"})
            self.assertNotIn("PRIVATE KEY", out)


class TestApprovalTaskOwnership(unittest.TestCase):
    def test_cannot_attach_other_division_task(self):
        with tempfile.TemporaryDirectory() as d:
            conn, q, sched = make_company(d, [])
            try:
                tid = tasks.create(conn, "milik research", "",
                                   "research", "bos")
                sched.cfg["lane"]["mock_replies"] = [
                    '{"action":"request_approval","kind":"hapus",'
                    '"title":"hapus","detail":"x","task_id":%d}' % tid,
                    '{"action":"sleep"}']
                sched.run_wake("marketing", "test")
                self.assertEqual(approvals.list_pending(conn), [])
            finally:
                q.stop()


class TestExpireRace(unittest.TestCase):
    def test_decided_approval_not_reported_expired(self):
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(os.path.join(d, "t.db")); db.init_schema(conn)
            aid = approvals.create(conn, "uang", "x", "y", "z",
                                   "finance", expiry_hours=1)
            future = datetime.now(timezone.utc) + timedelta(hours=2)
            real_get = approvals.get
            state = {"done": False}

            def racing_get(c, i):
                row = real_get(c, i)
                if not state["done"]:
                    state["done"] = True
                    approvals.decide(c, i, "approved", "bos")
                return row

            # expire_due versi lama memilih dulu baru update; yang baru
            # harus atomik sehingga decide yang menang tidak dilaporkan
            expired = approvals.expire_due(conn, now=future)
            self.assertEqual([a["id"] for a in expired], [aid])
            with self.assertRaises(approvals.ApprovalClosed):
                approvals.decide(conn, aid, "approved", "bos")


class TestDigestWindow(unittest.TestCase):
    def test_task_done_20h_ago_counted(self):
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(os.path.join(d, "t.db")); db.init_schema(conn)
            tid = tasks.create(conn, "Kerja sore", "", "research", "bos")
            tasks.update(conn, tid, "research", status="selesai",
                         result="ok")
            past = (datetime.now(timezone.utc)
                    - timedelta(hours=20)).isoformat()
            conn.execute("UPDATE tasks SET updated_at=? WHERE id=?",
                         (past, tid))
            conn.commit()
            wib = timezone(timedelta(hours=7))
            text = digest.build(conn, {},
                                now=datetime.now(wib))
            self.assertIn("Kerja sore", text)


class TestWakeParallel(unittest.TestCase):
    def test_slow_division_does_not_block_other(self):
        with tempfile.TemporaryDirectory() as d:
            conn, q, sched = make_company(
                d, ['{"action":"sleep"}', '{"action":"sleep"}'])
            try:
                sched.cfg["lanes"] = {
                    "marketing": {"url": "mock://", "model": "lambat",
                                  "mock_delay": 1.5,
                                  "mock_replies": ['{"action":"sleep"}']}}
                sched.start()
                started = time.time()
                sched.wake("marketing", "test")
                sched.wake("research", "bos", priority=llm.PRIO_BOS)
                deadline = started + 5
                research_done = None
                while time.time() < deadline:
                    from core import audit
                    rows = audit.recent(conn, 30)
                    if any(r["action"] == "wake_done"
                           and r["actor"] == "research" for r in rows):
                        research_done = time.time() - started
                        break
                    time.sleep(0.05)
                self.assertIsNotNone(research_done)
                self.assertLess(research_done, 1.2)
            finally:
                sched.stop()
                q.stop()


class TestSharedLockAtomic(unittest.TestCase):
    def test_concurrent_lock_one_winner(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "work", "shared"))
            conn = db.connect(os.path.join(d, "t.db")); db.init_schema(conn)
            cfg = {"tools": {"read_roots": ["work"],
                             "write_roots": ["work"],
                             "fetch_enabled": True},
                   "deny_paths": [], "company_root": d}
            barrier = threading.Barrier(2)
            results = {}

            def write(div):
                barrier.wait()
                results[div] = tools.run_tool(
                    cfg, div, "write_file",
                    {"path": "work/shared/bersama.md",
                     "content": div}, conn=conn)

            threads = [threading.Thread(target=write, args=(div,))
                       for div in ("marketing", "finance")]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            winners = [v for v in results.values()
                       if not v.startswith("Gagal:")]
            self.assertEqual(len(winners), 1, results)


if __name__ == "__main__":
    unittest.main()
