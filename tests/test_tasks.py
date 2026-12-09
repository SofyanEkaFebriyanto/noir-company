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
