import unittest, tempfile, os, json, threading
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

    def test_revision_and_report_over_mcp(self):
        did = self.open_discussion()
        self.tool_result("discussion_speak", {
            "discussion_id": did, "body": "usul"}, token="tok-research")
        self.tool_result("discussion_speak", {
            "discussion_id": did, "body": "siap"}, token="tok-marketing")
        is_err, out = self.tool_result("discussion_conclude", {
            "discussion_id": did, "conclusion": "marketing draft",
            "task_owner": "marketing", "task_title": "Draft"},
            token="tok-research")
        self.assertFalse(is_err)
        tid = out["task_id"]
        is_err, _ = self.tool_result("task_update", {
            "task_id": tid, "status": "selesai", "result": "beres"},
            token="tok-marketing")
        self.assertFalse(is_err)
        is_err, out = self.tool_result("discussion_request_revision", {
            "discussion_id": did, "title": "Perbaiki draft",
            "description": "tambah sumber"}, token="tok-research")
        self.assertFalse(is_err)
        disc = discussions.get(self.app.conn, did)
        self.assertEqual(disc["review_task_id"], out["task_id"])
        is_err, out = self.tool_result("report_to_boss", {
            "discussion_id": did, "body": "final beres"},
            token="tok-research")
        self.assertFalse(is_err)
        msgs = bus.thread_messages(self.app.conn, out["thread_id"])
        self.assertTrue(any(
            f"[diskusi#{did} final]" in m["body"] for m in msgs))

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


class TestDiscussionWait(MuseBase):
    def _wait_async(self, token, timeout_s=10):
        box = {}

        def run():
            box["is_err"], box["out"] = self.tool_result(
                "discussion_wait", {"timeout_s": timeout_s}, token=token)
        t = threading.Thread(target=run, daemon=True)
        t.start()
        return t, box

    def test_wait_timeout(self):
        is_err, out = self.tool_result(
            "discussion_wait", {"timeout_s": 1}, token="tok-research")
        self.assertFalse(is_err)
        self.assertEqual(out["event"], "timeout")

    def test_wait_returns_your_turn(self):
        did = self.open_discussion()
        t, box = self._wait_async("tok-research")
        t.join(15)
        self.assertFalse(t.is_alive())
        self.assertEqual(box["out"]["event"], "your_turn")
        self.assertEqual(box["out"]["discussion_id"], did)
        self.assertEqual(box["out"]["phase"], "proposal")

    def test_second_wait_rejected_already_waiting(self):
        # Server uji berjalan in-process: tunggu waiter pertama benar-
        # benar terdaftar di registry sebelum memprobe. Tanpa ini,
        # panggilan probe bisa memenangkan race menjadi waiter pertama
        # dan waiter asli yang justru ditolak (flake yang ditemukan
        # saat eksekusi plan).
        from core import mcp as mcp_mod
        did = self.open_discussion()
        t, box = self._wait_async("tok-marketing", timeout_s=25)
        for _ in range(100):
            if "marketing" in mcp_mod._WAITING:
                break
            import time as _time
            _time.sleep(0.05)
        self.assertIn("marketing", mcp_mod._WAITING)
        code, data = self.call("POST", "/mcp", token="tok-marketing",
                               body={"jsonrpc": "2.0", "id": 9,
                                     "method": "tools/call",
                                     "params": {"name": "discussion_wait",
                                              "arguments": {"timeout_s": 1}}})
        text = data["result"]["content"][0]["text"]
        self.assertIn("already_waiting", text)
        is_err, _ = self.tool_result("discussion_speak", {
            "discussion_id": did, "body": "usul riset"},
            token="tok-research")
        self.assertFalse(is_err)
        t.join(15)
        self.assertFalse(t.is_alive())
        self.assertEqual(box["out"]["event"], "your_turn")


class TestExternalReview(unittest.TestCase):
    def test_external_completion_sets_pending_not_internal_inbox(self):
        with tempfile.TemporaryDirectory() as d:
            from tests.test_discussions import make_company
            conn, q, sched = make_company(d, [])
            try:
                did, _ = discussions.start(
                    conn, "Brief eksternal", ["marketing", "research"],
                    moderator="marketing", rounds=1, created_by="bos",
                    brief_mode=True, external_mode=True)
                discussions.reply(conn, did, "marketing", "usul")
                discussions.reply(conn, did, "research", "data")
                _, tid = discussions.conclude(
                    conn, did, "marketing", "keputusan",
                    task_owner="research", task_title="Kerjakan")
                done = tasks.update(conn, tid, "research",
                                    status="selesai", result="beres")
                self.assertEqual(
                    sched._maybe_review_discussion_result(done), did)
                pending = conn.execute(
                    "SELECT value FROM kv WHERE key=?",
                    (f"disc_review_pending:{did}",)).fetchone()
                self.assertEqual(pending["value"], str(tid))
                bodies = [m["body"] for m in bus.inbox(conn, "marketing")]
                self.assertFalse(any(
                    "Review hasil diskusi" in b for b in bodies))
            finally:
                q.stop()


class TestMuseEndToEnd(MuseBase):
    def test_two_fake_muses_full_loop(self):
        """Dua klien palsu berperan sebagai dua akun Muse: loop
        wait->speak/conclude->task->review->final sampai tuntas."""
        did = self.open_discussion()
        done = {"research": False, "marketing": False}
        errors = []

        def muse(division, token):
            try:
                for _ in range(60):
                    is_err, ev = self.tool_result(
                        "discussion_wait", {"timeout_s": 5}, token=token)
                    if is_err:
                        errors.append((division, ev))
                        return
                    kind = ev.get("event")
                    if kind == "your_turn":
                        if ev.get("phase") == "kesimpulan":
                            self.tool_result("discussion_conclude", {
                                "discussion_id": did,
                                "conclusion": "marketing draft konten",
                                "task_owner": "marketing",
                                "task_title": "Draft konten"},
                                token=token)
                        else:
                            self.tool_result("discussion_speak", {
                                "discussion_id": did,
                                "body": f"pendapat {division}"},
                                token=token)
                    elif kind == "task_assigned":
                        tid = ev["task"]["id"]
                        self.tool_result("task_update", {
                            "task_id": tid, "status": "selesai",
                            "result": "draft beres"}, token=token)
                    elif kind == "review_requested":
                        if ev.get("final"):
                            self.tool_result("report_to_boss", {
                                "discussion_id": did,
                                "body": "final: draft selesai"},
                                token=token)
                        else:
                            self.tool_result("report_to_boss", {
                                "discussion_id": did,
                                "body": "final: draft memenuhi brief"},
                                token=token)
                        done[division] = True
                        return
                    elif kind == "concluded":
                        if division != "research":
                            done[division] = True
                            return
                errors.append((division, "loop habis"))
            except Exception as e:
                errors.append((division, str(e)))

        threads = [
            threading.Thread(target=muse,
                             args=("research", "tok-research"),
                             daemon=True),
            threading.Thread(target=muse,
                             args=("marketing", "tok-marketing"),
                             daemon=True),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        self.assertEqual(errors, [])
        self.assertTrue(all(done.values()), done)
        disc = discussions.get(self.app.conn, did)
        self.assertEqual(disc["status"], "selesai")
        self.assertIsNotNone(disc["task_id"])


if __name__ == "__main__":
    unittest.main()
