import unittest, tempfile, os
from core import db, audit

class TestAudit(unittest.TestCase):
    def test_log_and_recent(self):
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(os.path.join(d,"t.db")); db.init_schema(conn)
            audit.log(conn, "marketing", "send_message", {"thread": 1})
            audit.log(conn, "bos", "kill_switch", {"scope": "global"})
            rows = audit.recent(conn, 10)
            self.assertEqual(rows[0]["actor"], "bos")
            self.assertEqual(rows[1]["detail"]["thread"], 1)

if __name__ == "__main__":
    unittest.main()
