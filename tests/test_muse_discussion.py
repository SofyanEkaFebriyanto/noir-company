import unittest, tempfile, os, json
from core import auth, bus, db, discussions, tasks


class TestDivisionAuth(unittest.TestCase):
    CFG = {"auth": {
        "bos_token_hash": auth.hash_token("bos-tok"),
        "manager_token_hash": auth.hash_token("mgr-tok"),
        "division_token_hashes": {
            "research": auth.hash_token("tok-research"),
            "marketing": auth.hash_token("tok-marketing")}}}

    def test_division_token_scope(self):
        self.assertEqual(
            auth.check(self.CFG, "Bearer tok-research"),
            "divisi:research")
        self.assertEqual(
            auth.check(self.CFG, "Bearer tok-marketing"),
            "divisi:marketing")

    def test_unknown_token_none(self):
        self.assertIsNone(auth.check(self.CFG, "Bearer salah"))
        self.assertIsNone(auth.check(self.CFG, ""))
        self.assertIsNone(auth.check(self.CFG, None))

    def test_bos_and_manager_scopes_unchanged(self):
        self.assertEqual(auth.check(self.CFG, "Bearer bos-tok"), "bos")
        self.assertEqual(auth.check(self.CFG, "Bearer mgr-tok"),
                         "manajer")


OLD_DISCUSSIONS_DDL = """
CREATE TABLE discussions(
  id INTEGER PRIMARY KEY, thread_id INTEGER, topic TEXT,
  moderator TEXT, participants TEXT, rounds INTEGER,
  current_round INTEGER DEFAULT 1, turn_index INTEGER DEFAULT 0,
  status TEXT DEFAULT 'jalan', conclusion TEXT, task_id INTEGER,
  created_by TEXT, created_at TEXT, updated_at TEXT);"""


class TestExternalSchema(unittest.TestCase):
    def test_external_mode_column_and_migration(self):
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(os.path.join(d, "t.db"))
            conn.executescript(OLD_DISCUSSIONS_DDL)
            db.init_schema(conn)
            cols = {r["name"] for r in conn.execute(
                "PRAGMA table_info(discussions)").fetchall()}
            self.assertIn("external_mode", cols)
            self.assertIn("brief_mode", cols)

    def test_start_external_flag(self):
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(os.path.join(d, "t.db"))
            db.init_schema(conn)
            did, _ = discussions.start(
                conn, "Brief eksternal", ["research", "marketing"],
                moderator="research", rounds=1, created_by="bos",
                brief_mode=True, external_mode=True)
            disc = discussions.get(conn, did)
            self.assertEqual(disc["external_mode"], 1)
            self.assertEqual(disc["brief_mode"], 1)


if __name__ == "__main__":
    unittest.main()
