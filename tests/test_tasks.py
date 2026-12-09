import unittest, tempfile, os
from core import db, tasks

CFG = {"max_depth": 3, "max_children": 5, "max_open_per_owner": 10}


class TestTasks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = db.connect(os.path.join(self.tmp.name, "t.db"))
        db.init_schema(self.conn)

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_and_get(self):
        tid = tasks.create(self.conn, "Riset tren", "cari 3 tren",
                           "research", "bos", cfg=CFG)
        t = tasks.get(self.conn, tid)
        self.assertEqual(t["status"], "baru")
        self.assertEqual(t["owner"], "research")
        self.assertEqual(t["depth"], 0)

    def test_delegation_depth_limit(self):
        parent = tasks.create(self.conn, "a", "", "marketing", "bos", cfg=CFG)
        for depth in range(1, 4):
            parent = tasks.create(self.conn, f"anak{depth}", "", "research",
                                  "marketing", parent_id=parent, cfg=CFG)
            self.assertEqual(tasks.get(self.conn, parent)["depth"], depth)
        with self.assertRaises(tasks.TaskRejected):
            tasks.create(self.conn, "terlalu dalam", "", "finance",
                         "research", parent_id=parent, cfg=CFG)

    def test_children_limit(self):
        parent = tasks.create(self.conn, "induk", "", "marketing", "bos",
                              cfg=CFG)
        for i in range(5):
            tasks.create(self.conn, f"anak{i}", "", "research", "marketing",
                         parent_id=parent, cfg=CFG)
        with self.assertRaises(tasks.TaskRejected):
            tasks.create(self.conn, "anak6", "", "research", "marketing",
                         parent_id=parent, cfg=CFG)

    def test_open_per_owner_limit(self):
        cfg = dict(CFG, max_open_per_owner=2)
        tasks.create(self.conn, "1", "", "research", "bos", cfg=cfg)
        tasks.create(self.conn, "2", "", "research", "bos", cfg=cfg)
        with self.assertRaises(tasks.TaskRejected):
            tasks.create(self.conn, "3", "", "research", "bos", cfg=cfg)

    def test_transitions(self):
        tid = tasks.create(self.conn, "x", "", "research", "bos", cfg=CFG)
        tasks.update(self.conn, tid, "research", status="jalan")
        done = tasks.update(self.conn, tid, "research", status="selesai",
                            result="beres")
        self.assertEqual(done["result"], "beres")
        with self.assertRaises(tasks.TaskRejected):
            tasks.update(self.conn, tid, "research", status="jalan")

    def test_update_only_owner_or_bos(self):
        tid = tasks.create(self.conn, "x", "", "research", "bos", cfg=CFG)
        with self.assertRaises(tasks.TaskRejected):
            tasks.update(self.conn, tid, "marketing", status="jalan")
        tasks.update(self.conn, tid, "bos", status="gagal",
                     result="dibatalkan Bos")

    def test_active_for(self):
        a = tasks.create(self.conn, "a", "", "research", "bos", cfg=CFG)
        b = tasks.create(self.conn, "b", "", "research", "bos", cfg=CFG)
        tasks.update(self.conn, b, "research", status="selesai",
                     result="ok")
        active = tasks.active_for(self.conn, "research")
        self.assertEqual([t["id"] for t in active], [a])


if __name__ == "__main__":
    unittest.main()


class TestAgentTaskActions(unittest.TestCase):
    def test_agent_delegates_and_peer_wakes_with_task_context(self):
        from tests.test_heartbeat import make_company
        from core import context, profiles
        with tempfile.TemporaryDirectory() as d:
            replies = [
                '{"action":"create_task","title":"Cek tren AI",'
                '"description":"3 tren minggu ini","owner":"research"}',
                '{"action":"sleep"}']
            conn, q, sched = make_company(d, replies)
            try:
                sched.run_wake("marketing", "test")
                active = tasks.active_for(conn, "research")
                self.assertEqual(len(active), 1)
                self.assertEqual(active[0]["created_by"], "marketing")
                # research terbangun (wake antre) dan konteksnya memuat task
                self.assertIn("research", sched._queued)
                profile = profiles.load_profile(sched.agents_dir, "research")
                msgs = context.build_messages(
                    profile, "POLICY", [], {"llm_calls": 9, "messages": 9},
                    [], peers=[], active_tasks=active)
                self.assertIn("Cek tren AI", msgs[1]["content"])
            finally:
                q.stop()

    def test_agent_cannot_update_others_task(self):
        from tests.test_heartbeat import make_company
        with tempfile.TemporaryDirectory() as d:
            conn, q, sched = make_company(d, [])
            try:
                tid = tasks.create(conn, "milik research", "", "research",
                                   "bos", cfg=CFG)
                sched.cfg["lane"]["mock_replies"] = [
                    '{"action":"update_task","task_id":%d,'
                    '"status":"selesai","result":"nyolong"}' % tid,
                    '{"action":"sleep"}']
                sched.run_wake("marketing", "test")
                self.assertEqual(tasks.get(conn, tid)["status"], "baru")
            finally:
                q.stop()

    def test_delegation_chain_stops_at_depth(self):
        from tests.test_heartbeat import make_company
        with tempfile.TemporaryDirectory() as d:
            conn, q, sched = make_company(d, [])
            try:
                # rantai manual sampai depth 3, lalu agent coba delegasi lagi
                parent = tasks.create(conn, "0", "", "marketing", "bos",
                                      cfg=CFG)
                for i in range(3):
                    parent = tasks.create(conn, str(i + 1), "", "research",
                                          "marketing", parent_id=parent,
                                          cfg=CFG)
                sched.cfg["lane"]["mock_replies"] = [
                    '{"action":"create_task","title":"lagi",'
                    '"description":"","owner":"marketing",'
                    '"parent_id":%d}' % parent,
                    '{"action":"sleep"}']
                out = sched.run_wake("research", "test")
                self.assertEqual(
                    len(tasks.list_tasks(conn, owner="marketing")), 1)
            finally:
                q.stop()
