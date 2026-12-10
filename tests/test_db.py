import unittest, tempfile, os
from core import db

class TestDb(unittest.TestCase):
    def test_schema_created_and_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(os.path.join(d, "t.db"))
            v1 = db.init_schema(conn)
            v2 = db.init_schema(conn)  # jalan dua kali tidak error
            self.assertEqual(v1, v2)
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue({"agents","threads","thread_participants",
                "messages","budget","audit","kv"} <= tables)

    def test_config_defaults(self):
        cfg = db.load_config("/nonexistent/config.json")
        self.assertEqual(cfg["port"], 8096)
        self.assertEqual(cfg["budget"]["llm_calls_per_agent_day"], 120)
        self.assertEqual(cfg["budget"]["global_llm_calls_day"], 1500)
        self.assertEqual(cfg["heartbeat"]["routine_hours"], 2)

if __name__ == "__main__":
    unittest.main()
