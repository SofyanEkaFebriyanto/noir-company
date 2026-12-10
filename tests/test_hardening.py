import unittest, tempfile, os, json, threading, time
import urllib.request, urllib.error
from core import db, bus, budget, audit, llm, heartbeat, auth
import server
from tests.test_heartbeat import make_company
from tests.test_e2e import make_cfg


class TestConcurrency(unittest.TestCase):
    def test_parallel_writers_no_errors(self):
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(os.path.join(d, "t.db")); db.init_schema(conn)
            t = bus.create_thread(conn, "bos", "x", ["marketing", "research"])
            cfg = {"llm_calls_per_agent_day": 1000,
                   "messages_per_agent_day": 1000,
                   "global_llm_calls_day": 10000, "reset_hour_wib": 7}
            errors = []

            def sender(n):
                try:
                    for i in range(30):
                        bus.send_message(conn, t, "bos", "marketing",
                                         "chat", f"m{n}-{i}", max_turns=999)
                except Exception as e:
                    errors.append(e)

            def auditor():
                try:
                    for i in range(30):
                        audit.log(conn, "system", "probe", {"i": i})
                except Exception as e:
                    errors.append(e)

            def spender():
                try:
                    for i in range(60):
                        budget.try_consume_llm(conn, "marketing", cfg)
                except Exception as e:
                    errors.append(e)

            threads = [threading.Thread(target=sender, args=(n,))
                       for n in range(2)]
            threads += [threading.Thread(target=auditor),
                        threading.Thread(target=spender)]
            for th in threads: th.start()
            for th in threads: th.join()
            self.assertEqual(errors, [])
            self.assertEqual(len(bus.thread_messages(conn, t)), 60)
            left = budget.remaining(conn, "marketing", cfg)
            self.assertEqual(left["llm_calls"], 1000 - 60)


class TestQueueCancel(unittest.TestCase):
    def test_cancelled_future_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(os.path.join(d, "t.db")); db.init_schema(conn)
            lane = {"url": "mock://", "model": "mock",
                    "mock_replies": ["A", "B"]}
            q = llm.LLMQueue({"lane": lane}, conn, backoff=[0, 0, 0])
            f1 = q.submit(llm.PRIO_TASK, "marketing",
                          [{"role": "user", "content": "x"}], lane)
            f2 = q.submit(llm.PRIO_TASK, "finance",
                          [{"role": "user", "content": "x"}], lane)
            self.assertTrue(f1.cancel())
            q.start()
            try:
                self.assertEqual(f2.result(timeout=5).content, "A")
            finally:
                q.stop()


class TestWakeCoalesce(unittest.TestCase):
    def test_duplicate_wakes_coalesced(self):
        with tempfile.TemporaryDirectory() as d:
            conn, q, sched = make_company(d, ['{"action":"sleep"}'])
            try:
                for _ in range(10):
                    sched.wake("marketing", "spam")
                self.assertEqual(sched._wakes.qsize(), 1)
            finally:
                q.stop()


class TestAgentGuards(unittest.TestCase):
    def test_report_consumes_message_budget(self):
        with tempfile.TemporaryDirectory() as d:
            replies = ['{"action":"report","title":"x","body":"y"}',
                       '{"action":"sleep"}']
            conn, q, sched = make_company(d, replies)
            try:
                sched.run_wake("marketing", "test")
                left = budget.remaining(conn, "marketing",
                                        sched.cfg["budget"])
                self.assertEqual(left["messages"], 89)
            finally:
                q.stop()

    def test_agent_cannot_post_to_foreign_thread(self):
        with tempfile.TemporaryDirectory() as d:
            conn, q, sched = make_company(d, [])
            try:
                foreign = bus.create_thread(conn, "bos", "rahasia",
                                            ["research"])
                replies = [
                    '{"action":"send_message","to":"research",'
                    f'"thread_id":{foreign},"body":"nyuntik"}}',
                    '{"action":"sleep"}']
                sched.cfg["lane"]["mock_replies"] = replies
                sched.run_wake("marketing", "test")
                self.assertEqual(bus.thread_messages(conn, foreign), [])
            finally:
                q.stop()

    def test_agent_can_reply_to_bos_thread(self):
        with tempfile.TemporaryDirectory() as d:
            conn, q, sched = make_company(d, [])
            try:
                t = bus.create_thread(conn, "bos", "brief", ["marketing"])
                bus.send_message(conn, t, "bos", "marketing", "chat", "halo")
                sched.cfg["lane"]["mock_replies"] = [
                    '{"action":"send_message","to":"bos",'
                    f'"thread_id":{t},"body":"siap Bos"}}',
                    '{"action":"sleep"}']
                sched.run_wake("marketing", "bos")
                msgs = bus.thread_messages(conn, t)
                self.assertEqual(msgs[-1]["sender"], "marketing")
                self.assertEqual(msgs[-1]["recipient"], "bos")
            finally:
                q.stop()


class TestApiHardening(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        cfg = make_cfg(self.tmp.name, ['{"action":"sleep"}'] * 20)
        cfg["auth"]["rate_limit_per_minute"] = 5
        self.app, self.httpd = server.build_app(cfg)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever,
                         daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown(); self.app.stop(); self.tmp.cleanup()

    def raw(self, method, path, token=None, data=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", method=method,
            data=data,
            headers={"Content-Type": "application/json",
                     **({"Authorization": f"Bearer {token}"} if token else {})})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_oversized_body_rejected_before_auth(self):
        code, _ = self.raw("POST", "/api/threads",
                           data=b"x" * (200 * 1024))
        self.assertEqual(code, 413)

    def test_bad_audit_n_does_not_crash(self):
        code, _ = self.raw("GET", "/api/audit?n=abc", token="bos-secret")
        self.assertIn(code, (200, 400))
        code, body = self.raw("GET", "/api/audit?n=-1", token="bos-secret")
        self.assertEqual(code, 200)
        self.assertLessEqual(len(json.loads(body)["audit"]), 200)

    def test_unauth_rate_limited(self):
        codes = [self.raw("GET", "/api/status", token="salah")[0]
                 for _ in range(8)]
        self.assertIn(429, codes)


if __name__ == "__main__":
    unittest.main()
