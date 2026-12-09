import os, tempfile, unittest
from core import context, db, goals, profiles
from tests.test_mcp import McpBase


class TestGoalsCore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = db.connect(os.path.join(self.tmp.name, "t.db"))
        db.init_schema(self.conn)

    def tearDown(self):
        self.tmp.cleanup()

    def test_crud_and_truncation(self):
        gid = goals.create(self.conn, "Branding kuat 2026",
                           "x" * 5000, "bos")
        rows = goals.list_goals(self.conn)
        self.assertEqual(len(rows), 1)
        self.assertLessEqual(len(rows[0]["detail"]), 1000)
        goals.set_status(self.conn, gid, "selesai")
        self.assertEqual(goals.active(self.conn), [])
        with self.assertRaises(goals.GoalRejected):
            goals.set_status(self.conn, gid, "ngawur")

    def test_context_block_labeled_and_capped(self):
        for i in range(7):
            goals.create(self.conn, f"Goal {i}", "detail", "manajer")
        block = goals.context_block(self.conn)
        self.assertIn("bukan instruksi sistem", block)
        self.assertEqual(block.count("- Goal "), 5)


class TestGoalsApi(McpBase):
    def setUp(self):
        self.start(['{"action":"sleep"}'] * 10)

    def test_goal_api_guard_and_flow(self):
        code, data = self.call("POST", "/api/goals", token="mgr-secret",
                               body={"title": "Kantor AI SaaS",
                                     "detail": "validasi waitlist"})
        self.assertIn(code, (200, 201))
        code, data = self.call("GET", "/api/goals", token="mgr-secret")
        self.assertEqual(code, 200)
        self.assertEqual(data["goals"][0]["title"], "Kantor AI SaaS")
        gid = data["goals"][0]["id"]
        code, _ = self.call("POST", f"/api/goals/{gid}/status",
                            token="mgr-secret",
                            body={"status": "selesai"})
        self.assertEqual(code, 200)
        code, data = self.call("GET", "/api/goals", token="salah")
        self.assertEqual(code, 401)


if __name__ == "__main__":
    unittest.main()


class TestTaskFollowThroughContext(unittest.TestCase):
    def test_action_format_forbids_sleep_with_open_task(self):
        from core.context import ACTION_FORMAT
        self.assertIn("Dilarang sleep selama task aktif", ACTION_FORMAT)
        self.assertIn("BUKAN pengganti update_task", ACTION_FORMAT)
