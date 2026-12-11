import unittest, tempfile, os, json
from core import db, bus, llm, heartbeat, tasks


def make_company(d, mock_replies, research_cfg=None):
    agents = os.path.join(d, "agents")
    for div, name in [("marketing", "Nadia"), ("research", "Sinta")]:
        os.makedirs(os.path.join(agents, div))
        for fname, body in [("IDENTITY.md", f"# {name}"),
                            ("SOUL.md", "Faktual."),
                            ("MEMORY.md", "")]:
            with open(os.path.join(agents, div, fname), "w") as f:
                f.write(body)
        cfg = {"name": name, "heartbeat_hours": 2}
        if div == "research" and research_cfg:
            cfg.update(research_cfg)
        with open(os.path.join(agents, div, "agent.json"), "w") as f:
            json.dump(cfg, f)
    conn = db.connect(os.path.join(d, "t.db"))
    db.init_schema(conn)
    cfg = db.load_config("/nonexistent")
    cfg["lane"] = {"url": "mock://", "model": "mock",
                   "mock_replies": mock_replies}
    q = llm.LLMQueue(cfg, conn, backoff=[0, 0, 0])
    q.start()
    sched = heartbeat.Scheduler(conn, cfg, q, agents, "POLICY TEST")
    return conn, q, sched


class TestTaskContinuation(unittest.TestCase):
    def test_max_steps_with_open_task_auto_continues(self):
        with tempfile.TemporaryDirectory() as d:
            replies = ['{"action":"report","title":"x","body":"y"}'] * 8
            conn, q, sched = make_company(d, replies)
            try:
                tid = tasks.create(conn, "Riset tren", "detail",
                                   "research", "bos")
                out = sched.run_wake("research", "task baru")
                self.assertEqual(out["stopped"], "max_steps")
                self.assertEqual(out["continued"], tid)
                inbox = bus.inbox(conn, "research")
                self.assertTrue(any("Lanjutkan task" in m["body"]
                                    for m in inbox))
            finally:
                q.stop()

    def test_continuation_limit(self):
        with tempfile.TemporaryDirectory() as d:
            conn, q, sched = make_company(d, [])
            try:
                tid = tasks.create(conn, "Riset", "", "research", "bos")
                for _ in range(3):
                    self.assertEqual(
                        sched._maybe_continue_task(
                            "research", "max_steps"), tid)
                self.assertIsNone(
                    sched._maybe_continue_task("research", "max_steps"))
            finally:
                q.stop()

    def test_sleep_with_untouched_task_continues_but_not_jalan(self):
        with tempfile.TemporaryDirectory() as d:
            conn, q, sched = make_company(d, [])
            try:
                tid = tasks.create(conn, "Riset", "", "research", "bos")
                self.assertEqual(
                    sched._maybe_continue_task("research", "sleep"),
                    tid)
                tasks.update(conn, tid, "research", status="jalan")
                self.assertIsNone(
                    sched._maybe_continue_task("research", "sleep"))
            finally:
                q.stop()

    def test_lane_error_with_open_task_continues(self):
        with tempfile.TemporaryDirectory() as d:
            conn, q, sched = make_company(d, [])
            try:
                tid = tasks.create(conn, "Riset", "", "research", "bos")
                tasks.update(conn, tid, "research", status="jalan")
                self.assertEqual(
                    sched._maybe_continue_task(
                        "research", "lane_error"), tid)
                self.assertIsNone(
                    sched._maybe_continue_task("research", "budget"))
            finally:
                q.stop()

    def test_per_division_max_steps(self):
        with tempfile.TemporaryDirectory() as d:
            replies = ['{"action":"report","title":"x","body":"y"}'] * 20
            conn, q, sched = make_company(
                d, replies, research_cfg={"max_steps_per_wake": 12})
            try:
                out = sched.run_wake("research", "test")
                self.assertEqual(out["steps"], 12)
            finally:
                q.stop()


if __name__ == "__main__":
    unittest.main()
