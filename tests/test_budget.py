import unittest, tempfile, os
from datetime import datetime, timezone, timedelta
from core import db, budget

CFG = {"llm_calls_per_agent_day": 3, "messages_per_agent_day": 2,
       "global_llm_calls_day": 4, "reset_hour_wib": 7}
WIB = timezone(timedelta(hours=7))

class TestBudget(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = db.connect(os.path.join(self.tmp.name,"t.db"))
        db.init_schema(self.conn)
    def tearDown(self): self.tmp.cleanup()

    def test_day_boundary_0700_wib(self):
        before = datetime(2026,12,10,6,59,tzinfo=WIB)
        after  = datetime(2026,12,10,7,0,tzinfo=WIB)
        self.assertEqual(budget.budget_day(before), "2026-12-09")
        self.assertEqual(budget.budget_day(after), "2026-12-10")
        # UTC input dikonversi benar: 00:30 UTC = 07:30 WIB
        self.assertEqual(budget.budget_day(
            datetime(2026,12,10,0,30,tzinfo=timezone.utc)), "2026-12-10")

    def test_agent_and_global_caps(self):
        now = datetime(2026,12,10,10,0,tzinfo=WIB)
        for _ in range(3):
            self.assertTrue(budget.try_consume_llm(self.conn,"marketing",CFG,now))
        self.assertFalse(budget.try_consume_llm(self.conn,"marketing",CFG,now))
        self.assertTrue(budget.try_consume_llm(self.conn,"finance",CFG,now))
        # global cap 4 tercapai
        self.assertFalse(budget.try_consume_llm(self.conn,"finance",CFG,now))

    def test_top_up_and_remaining(self):
        now = datetime(2026,12,10,10,0,tzinfo=WIB)
        for _ in range(3):
            budget.try_consume_llm(self.conn,"marketing",CFG,now)
        budget.top_up(self.conn,"marketing",2,now)
        self.assertTrue(budget.try_consume_llm(self.conn,"marketing",CFG,now))
        self.assertEqual(budget.remaining(self.conn,"marketing",CFG,now)["llm_calls"], 1)

if __name__ == "__main__":
    unittest.main()
