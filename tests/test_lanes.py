import unittest, tempfile, os, time
from core import db, llm, budget
from tests.test_heartbeat import make_company


class TestLaneRouting(unittest.TestCase):
    def test_lane_for_falls_back_to_global(self):
        cfg = {"lane": {"url": "mock://", "model": "global"},
               "lanes": {"marketing": {"url": "mock://", "model": "mkt"}}}
        self.assertEqual(llm.lane_for(cfg, "marketing")["model"], "mkt")
        self.assertEqual(llm.lane_for(cfg, "finance")["model"], "global")

    def test_slow_lane_does_not_block_other_lane(self):
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(os.path.join(d, "t.db")); db.init_schema(conn)
            cfg = {"lane": {"url": "mock://", "model": "global"}}
            q = llm.LLMQueue(cfg, conn, backoff=[0, 0, 0]); q.start()
            try:
                slow = {"url": "mock://", "model": "slow",
                        "mock_delay": 1.0, "mock_replies": ["lambat"]}
                fast = {"url": "mock://", "model": "fast",
                        "mock_replies": ["cepat"]}
                f_slow = q.submit(llm.PRIO_TASK, "marketing",
                                  [{"role": "user", "content": "x"}], slow)
                started = time.time()
                f_fast = q.submit(llm.PRIO_TASK, "finance",
                                  [{"role": "user", "content": "x"}], fast)
                self.assertEqual(f_fast.result(timeout=5).content, "cepat")
                fast_done = time.time() - started
                self.assertEqual(f_slow.result(timeout=5).content, "lambat")
                self.assertLess(fast_done, 0.8)
            finally:
                q.stop()

    def test_same_lane_still_serialized_by_priority(self):
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(os.path.join(d, "t.db")); db.init_schema(conn)
            lane = {"url": "mock://", "model": "satu",
                    "mock_replies": ["pertama", "kedua"]}
            q = llm.LLMQueue({"lane": lane}, conn, backoff=[0, 0, 0])
            f_low = q.submit(llm.PRIO_HEARTBEAT, "finance",
                             [{"role": "user", "content": "x"}], lane)
            f_high = q.submit(llm.PRIO_BOS, "marketing",
                              [{"role": "user", "content": "x"}], lane)
            q.start()
            try:
                self.assertEqual(f_high.result(timeout=5).content, "pertama")
                self.assertEqual(f_low.result(timeout=5).content, "kedua")
            finally:
                q.stop()

    def test_failing_lane_refunds_only_its_agent(self):
        with tempfile.TemporaryDirectory() as d:
            conn, q, sched = make_company(d, ['{"action":"sleep"}'])
            try:
                sched.cfg["lanes"] = {
                    "marketing": {"url": "mock://", "model": "rusak",
                                  "mock_fail": True}}
                sched.run_wake("marketing", "test")
                sched.run_wake("research", "test")
                bcfg = sched.cfg["budget"]
                # marketing lane gagal: budget utuh (refund)
                self.assertEqual(
                    budget.remaining(conn, "marketing", bcfg)["llm_calls"],
                    bcfg["llm_calls_per_agent_day"])
                # research lane global sukses: terpotong 1
                self.assertEqual(
                    budget.remaining(conn, "research", bcfg)["llm_calls"],
                    bcfg["llm_calls_per_agent_day"] - 1)
            finally:
                q.stop()


if __name__ == "__main__":
    unittest.main()
