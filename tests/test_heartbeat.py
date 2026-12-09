import unittest, tempfile, os, json
from datetime import datetime, timezone, timedelta
from core import db, bus, llm, heartbeat

WIB = timezone(timedelta(hours=7))

def make_company(d, mock_replies):
    agents = os.path.join(d, "agents")
    for div, name in [("marketing","Nadia"), ("research","Raka")]:
        os.makedirs(os.path.join(agents, div))
        open(os.path.join(agents,div,"IDENTITY.md"),"w").write(f"# {name}")
        open(os.path.join(agents,div,"SOUL.md"),"w").write("Faktual.")
        open(os.path.join(agents,div,"MEMORY.md"),"w").write("")
        json.dump({"name":name,"heartbeat_hours":2},
                  open(os.path.join(agents,div,"agent.json"),"w"))
    conn = db.connect(os.path.join(d,"t.db")); db.init_schema(conn)
    cfg = db.load_config("/nonexistent")
    cfg["lane"] = {"url":"mock://","model":"mock","mock_replies":mock_replies}
    q = llm.LLMQueue(cfg, conn, backoff=[0,0,0]); q.start()
    sched = heartbeat.Scheduler(conn, cfg, q, agents, "POLICY TEST")
    return conn, q, sched

class TestHeartbeat(unittest.TestCase):
    def test_agent_messages_peer_then_sleeps(self):
        with tempfile.TemporaryDirectory() as d:
            replies = [
              '{"action":"send_message","to":"research","thread_id":null,'
              '"title":"Tren","body":"Ada tren apa?"}',
              '{"action":"sleep","reason":"sudah delegasi"}']
            conn, q, sched = make_company(d, replies)
            try:
                out = sched.run_wake("marketing", "test")
                self.assertEqual(out["steps"], 2)
                self.assertEqual(len(bus.inbox(conn, "research")), 1)
            finally: q.stop()

    def test_budget_stops_loop(self):
        with tempfile.TemporaryDirectory() as d:
            replies = ['{"action":"report","title":"x","body":"y"}'] * 20
            conn, q, sched = make_company(d, replies)
            sched.cfg["budget"]["llm_calls_per_agent_day"] = 3
            try:
                out = sched.run_wake("marketing", "test")
                self.assertEqual(out["steps"], 3)
                self.assertEqual(out["stopped"], "budget")
            finally: q.stop()

    def test_killed_agent_does_not_run(self):
        with tempfile.TemporaryDirectory() as d:
            conn, q, sched = make_company(d, ['{"action":"sleep"}'])
            try:
                sched.kill("marketing")
                out = sched.run_wake("marketing", "test")
                self.assertEqual(out["steps"], 0)
            finally: q.stop()

    def test_lane_failure_refunds_budget(self):
        with tempfile.TemporaryDirectory() as d:
            conn, q, sched = make_company(d, [])
            # lane mati: ganti queue dengan lane tidak terjangkau
            q.stop()
            sched.cfg["lane"] = {"url":"http://127.0.0.1:9/v1","model":"x",
                                 "api_key_env":"","fallback_urls":[]}
            q2 = llm.LLMQueue(sched.cfg, conn, backoff=[0,0,0]); q2.start()
            sched.queue = q2
            try:
                out = sched.run_wake("marketing", "test")
                self.assertEqual(out["stopped"], "lane_error")
                from core import budget
                left = budget.remaining(conn, "marketing",
                                        sched.cfg["budget"])
                self.assertEqual(left["llm_calls"],
                                 sched.cfg["budget"]["llm_calls_per_agent_day"])
            finally: q2.stop()

    def test_quiet_hours(self):
        cfg = db.load_config("/nonexistent")
        self.assertTrue(heartbeat.is_quiet(
            datetime(2026,12,10,2,0,tzinfo=WIB), cfg))    # Kamis 02:00
        self.assertFalse(heartbeat.is_quiet(
            datetime(2026,12,10,10,0,tzinfo=WIB), cfg))   # Kamis 10:00
        self.assertTrue(heartbeat.is_quiet(
            datetime(2026,12,12,22,0,tzinfo=WIB), cfg))   # Sabtu 22:00

if __name__ == "__main__":
    unittest.main()
