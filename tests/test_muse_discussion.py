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


class TestExternalPlanner(unittest.TestCase):
    def _agents(self, d):
        agents = os.path.join(d, "agents")
        for div, name, ident in [
                ("research", "Sinta", "Riset tren teknologi AI"),
                ("marketing", "Nadia", "Konten branding"),
                ("product", "Laras", "Prioritas goal"),
                ("finance", "Faris", "Saham emas")]:
            os.makedirs(os.path.join(agents, div))
            open(os.path.join(agents, div, "IDENTITY.md"), "w").write(
                f"# {name}\n{ident}")
            open(os.path.join(agents, div, "SOUL.md"), "w").write("x")
            open(os.path.join(agents, div, "MEMORY.md"), "w").write("")
            json.dump({"name": name}, open(os.path.join(
                agents, div, "agent.json"), "w"))
        return agents

    def test_candidates_only_registered_accounts(self):
        with tempfile.TemporaryDirectory() as d:
            agents = self._agents(d)
            cfg = {"auth": {"division_token_hashes": {
                "research": "h1", "marketing": "h2", "product": "h3"}}}
            cands = discussions.external_candidates(agents, cfg)
            self.assertEqual(
                sorted(c["division"] for c in cands),
                ["marketing", "product", "research"])
            self.assertTrue(all(c["active"] for c in cands))

    def test_start_external_brief_records_flags(self):
        with tempfile.TemporaryDirectory() as d:
            agents = self._agents(d)
            conn = db.connect(os.path.join(d, "t.db"))
            db.init_schema(conn)
            cfg = {"auth": {"division_token_hashes": {
                "research": "h1", "marketing": "h2", "product": "h3"}}}
            did, plan = discussions.start_external_brief(
                conn, "riset tren AI untuk konten", agents,
                created_by="bos", cfg=cfg)
            self.assertEqual(plan["moderator"], "product")
            disc = discussions.get(conn, did)
            self.assertEqual(
                (disc["brief_mode"], disc["external_mode"]), (1, 1))
            self.assertNotIn("finance", disc["participants"])


from tests.test_mcp import McpBase


class MuseBase(McpBase):
    def setUp(self):
        def activate(cfg, tmp):
            cfg["auth"]["division_token_hashes"] = {
                "research": auth.hash_token("tok-research"),
                "marketing": auth.hash_token("tok-marketing")}
        self.start(['{"action":"sleep"}'] * 20, cfg_extra=activate)

    def open_discussion(self):
        did, _ = discussions.start(
            self.app.conn, "Brief eksternal", ["research", "marketing"],
            moderator="research", rounds=1, created_by="bos",
            brief_mode=True, external_mode=True)
        return did


class TestMuseTools(MuseBase):
    def test_tools_list_division_subset(self):
        _, data = self.mcp("tools/list", token="tok-research")
        names = [t["name"] for t in data["result"]["tools"]]
        self.assertIn("discussion_speak", names)
        self.assertNotIn("company_status", names)
        self.assertNotIn("decide_approval", names)
        self.assertNotIn("brief_agent", names)

    def test_speak_enforces_turn_and_conclude(self):
        did = self.open_discussion()
        is_err, _ = self.tool_result("discussion_speak", {
            "discussion_id": did, "body": "nyela"}, token="tok-marketing")
        self.assertTrue(is_err)
        is_err, out = self.tool_result("discussion_speak", {
            "discussion_id": did, "body": "usul riset"},
            token="tok-research")
        self.assertFalse(is_err)
        is_err, out = self.tool_result("discussion_speak", {
            "discussion_id": did, "body": "setuju"}, token="tok-marketing")
        self.assertFalse(is_err)
        is_err, _ = self.tool_result("discussion_conclude", {
            "discussion_id": did, "conclusion": "jalan"},
            token="tok-research")
        self.assertTrue(is_err)
        is_err, out = self.tool_result("discussion_conclude", {
            "discussion_id": did, "conclusion": "riset dulu",
            "task_owner": "marketing", "task_title": "Draft konten"},
            token="tok-research")
        self.assertFalse(is_err)
        self.assertIsNotNone(out["task_id"])

    def test_my_tasks_and_task_update_owner_only(self):
        did = self.open_discussion()
        discussions.reply(self.app.conn, did, "research", "usul")
        discussions.reply(self.app.conn, did, "marketing", "siap")
        _, tid = discussions.conclude(
            self.app.conn, did, "research", "draft",
            task_owner="marketing", task_title="Draft")
        is_err, out = self.tool_result("my_tasks", {},
                                       token="tok-marketing")
        self.assertFalse(is_err)
        self.assertEqual([t["id"] for t in out["tasks"]], [tid])
        is_err, out = self.tool_result("my_tasks", {},
                                       token="tok-research")
        self.assertEqual(out["tasks"], [])
        is_err, _ = self.tool_result("task_update", {
            "task_id": tid, "status": "selesai", "result": "beres"},
            token="tok-research")
        self.assertTrue(is_err)
        is_err, out = self.tool_result("task_update", {
            "task_id": tid, "status": "selesai", "result": "beres"},
            token="tok-marketing")
        self.assertFalse(is_err)


if __name__ == "__main__":
    unittest.main()
