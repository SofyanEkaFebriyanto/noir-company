import unittest, tempfile, os, json
from core import db, bus, discussions, tasks, actions, llm, heartbeat


class TestDiscussions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = db.connect(os.path.join(self.tmp.name, "t.db"))
        db.init_schema(self.conn)

    def tearDown(self):
        self.tmp.cleanup()

    def test_full_flow_rounds_then_conclusion_creates_task(self):
        did, first = discussions.start(
            self.conn, "Harga langganan", ["marketing", "finance"],
            moderator="marketing", rounds=2, created_by="bos")
        self.assertEqual(first, "marketing")
        # bukan gilirannya ditolak
        with self.assertRaises(discussions.DiscussionRejected):
            discussions.reply(self.conn, did, "finance", "nyela")
        _, nxt = discussions.reply(self.conn, did, "marketing", "naikkan")
        self.assertEqual(nxt, "finance")
        _, nxt = discussions.reply(self.conn, did, "finance", "tahan")
        self.assertEqual(nxt, "marketing")  # ronde 2
        discussions.reply(self.conn, did, "marketing", "uji A/B")
        disc, nxt = discussions.reply(self.conn, did, "finance", "setuju")
        self.assertEqual(disc["status"], "kesimpulan")
        self.assertEqual(nxt, "marketing")  # moderator menutup
        # bukan moderator tidak bisa menutup
        with self.assertRaises(discussions.DiscussionRejected):
            discussions.conclude(self.conn, did, "finance", "beres")
        disc, task_id = discussions.conclude(
            self.conn, did, "marketing", "Uji A/B harga minggu ini.",
            task_owner="finance", task_title="Siapkan uji A/B harga")
        self.assertEqual(disc["status"], "selesai")
        self.assertIsNotNone(task_id)
        task = tasks.get(self.conn, task_id)
        self.assertEqual(task["owner"], "finance")
        self.assertIn("Uji A/B", task["description"])
        kinds = [m["kind"] for m in
                 bus.thread_messages(self.conn, disc["thread_id"])]
        self.assertEqual(kinds.count("discuss"), 4)
        self.assertEqual(kinds.count("conclusion"), 1)

    def test_validation(self):
        with self.assertRaises(discussions.DiscussionRejected):
            discussions.start(self.conn, "x", ["marketing"])
        with self.assertRaises(discussions.DiscussionRejected):
            discussions.start(self.conn, "x",
                              ["marketing", "finance"], rounds=9)
        with self.assertRaises(discussions.DiscussionRejected):
            discussions.start(self.conn, "x",
                              ["marketing", "finance"],
                              moderator="research")
        with self.assertRaises(discussions.DiscussionRejected):
            discussions.start(self.conn, "  ",
                              ["marketing", "finance"])

    def test_max_open_and_close(self):
        ids = []
        for i in range(3):
            did, _ = discussions.start(
                self.conn, f"topik {i}", ["marketing", "finance"])
            ids.append(did)
        with self.assertRaises(discussions.DiscussionRejected):
            discussions.start(self.conn, "keempat",
                              ["marketing", "finance"])
        disc = discussions.close(self.conn, ids[0], "bos")
        self.assertEqual(disc["status"], "ditutup")
        did, _ = discussions.start(self.conn, "pengganti",
                                   ["marketing", "finance"])
        self.assertIsNotNone(did)

    def test_prompt_contains_transcript_and_turn(self):
        did, _ = discussions.start(
            self.conn, "Topik uji", ["marketing", "finance"], rounds=1)
        discussions.reply(self.conn, did, "marketing", "pendapat awal")
        disc = discussions.get(self.conn, did)
        prompt = discussions.prompt_for(self.conn, disc)
        self.assertIn("pendapat awal", prompt)
        self.assertIn("giliranmu (finance)", prompt)
        self.assertIn("discuss_reply", prompt)

    def test_brief_prompt_round2_is_critique_phase(self):
        did, _ = discussions.start(
            self.conn, "Brief Bos: riset tren", ["marketing", "research"],
            moderator="marketing", rounds=2, created_by="bos",
            brief_mode=True)
        discussions.reply(self.conn, did, "marketing", "usul awal")
        discussions.reply(self.conn, did, "research", "data awal")
        disc = discussions.get(self.conn, did)
        self.assertEqual(disc["current_round"], 2)
        prompt = discussions.prompt_for(self.conn, disc)
        self.assertIn("ronde kritik", prompt)
        self.assertIn("kritik usulan peserta lain yang paling lemah",
                      prompt)

    def test_brief_conclusion_requires_task_with_brief_text(self):
        did, _ = discussions.start(
            self.conn, "Brief Bos: riset tren AI minggu ini",
            ["marketing", "research"], moderator="marketing", rounds=1,
            created_by="bos", brief_mode=True)
        discussions.reply(self.conn, did, "marketing", "usul")
        discussions.reply(self.conn, did, "research", "setuju")
        with self.assertRaises(discussions.DiscussionRejected):
            discussions.conclude(
                self.conn, did, "marketing", "kesimpulan tanpa task")
        disc, task_id = discussions.conclude(
            self.conn, did, "marketing", "Fokus agent otonom.",
            task_owner="research", task_title="Riset tren AI")
        task = tasks.get(self.conn, task_id)
        self.assertIn("Brief Bos: riset tren AI minggu ini",
                      task["description"])
        self.assertIn("Fokus agent otonom.", task["description"])
        self.assertEqual(discussions.get_by_task(
            self.conn, task_id)["id"], did)

    def test_action_parsing(self):
        a = actions.parse_action(
            '{"action":"discuss_reply","discussion_id":3,"body":"ok"}')
        self.assertEqual(a.type, "discuss_reply")
        coerced = actions.parse_action(
            '{"action":"discuss_reply","discussion_id":"3",'
            '"body":"ok"}')
        self.assertEqual(coerced.params["discussion_id"], 3)
        with self.assertRaises(actions.ActionInvalid):
            actions.parse_action(
                '{"action":"start_discussion","topic":"x",'
                '"participants":"marketing"}')


def make_company(d, mock_replies):
    agents = os.path.join(d, "agents")
    for div, name in [("marketing", "Nadia"), ("research", "Raka")]:
        os.makedirs(os.path.join(agents, div))
        open(os.path.join(agents, div, "IDENTITY.md"), "w").write(
            f"# {name}")
        open(os.path.join(agents, div, "SOUL.md"), "w").write("Faktual.")
        open(os.path.join(agents, div, "MEMORY.md"), "w").write("")
        json.dump({"name": name, "heartbeat_hours": 2},
                  open(os.path.join(agents, div, "agent.json"), "w"))
    conn = db.connect(os.path.join(d, "t.db"))
    db.init_schema(conn)
    cfg = db.load_config("/nonexistent")
    cfg["lane"] = {"url": "mock://", "model": "mock",
                   "mock_replies": mock_replies}
    q = llm.LLMQueue(cfg, conn, backoff=[0, 0, 0])
    q.start()
    sched = heartbeat.Scheduler(conn, cfg, q, agents, "POLICY TEST")
    return conn, q, sched


class TestDiscussionWake(unittest.TestCase):
    def test_turn_prompt_wakes_speaker_and_advances(self):
        with tempfile.TemporaryDirectory() as d:
            replies = [
                '{"action":"discuss_reply","discussion_id":1,'
                '"body":"pendapat marketing"}',
                '{"action":"sleep","reason":"sudah bicara"}']
            conn, q, sched = make_company(d, replies)
            try:
                did, _ = discussions.start(
                    conn, "Topik", ["marketing", "research"],
                    moderator="marketing", rounds=1, created_by="bos")
                speaker = sched.prompt_discussion_turn(did)
                self.assertEqual(speaker, "marketing")
                inbox = bus.inbox(conn, "marketing")
                self.assertEqual(len(inbox), 1)
                self.assertIn("DISKUSI #1", inbox[0]["body"])
                # prompt tidak ditumpuk saat bangunkan ulang
                sched.prompt_discussion_turn(did)
                self.assertEqual(len(bus.inbox(conn, "marketing")), 1)
                out = sched.run_wake("marketing", "giliran diskusi")
                self.assertEqual(out["stopped"], "sleep")
                disc = discussions.get(conn, did)
                self.assertEqual(
                    discussions.current_speaker(disc), "research")
                # pembicara berikut menerima prompt gilirannya
                self.assertEqual(len(bus.inbox(conn, "research")), 1)
            finally:
                q.stop()


def _cand(div, active=True, text=""):
    return {"division": div, "name": div, "active": active,
            "profile_text": text}


class TestPlanBrief(unittest.TestCase):
    CANDS = [
        _cand("research", text="riset tren teknologi dan ai"),
        _cand("engineering", text="kode program server aplikasi"),
        _cand("product", text="prioritas goal roadmap"),
        _cand("marketing", text="konten branding sosial media"),
        _cand("finance", text="saham emas investasi keuangan"),
        _cand("design", active=False, text="desain logo visual"),
        _cand("security", active=False, text="keamanan pentest"),
    ]

    def test_finance_brief_picks_finance_with_product_moderator(self):
        plan = discussions.plan_brief(
            "analisis saham emas idx dan dividen minggu ini", self.CANDS)
        self.assertEqual(plan["moderator"], "product")
        self.assertIn("finance", plan["participants"])
        self.assertNotIn("design", plan["participants"])
        self.assertLessEqual(len(plan["participants"]), 4)

    def test_tech_brief_picks_engineering(self):
        plan = discussions.plan_brief(
            "perbaiki bug api server lalu deploy aplikasi", self.CANDS)
        self.assertIn("engineering", plan["participants"])

    def test_generic_brief_falls_back_to_two_active(self):
        plan = discussions.plan_brief("kerjakan sesuatu", self.CANDS)
        self.assertEqual(len(plan["participants"]), 2)
        self.assertEqual(plan["moderator"], "product")

    def test_inactive_high_score_never_picked(self):
        plan = discussions.plan_brief(
            "desain logo visual tampilan baru", self.CANDS)
        self.assertNotIn("design", plan["participants"])
        self.assertGreaterEqual(len(plan["participants"]), 2)

    def test_adaptive_team_grows_with_relevant_divisions(self):
        plan = discussions.plan_brief(
            "riset tren ai, buat konten branding, lalu cek saham "
            "emas untuk investasi", self.CANDS)
        self.assertGreaterEqual(len(plan["participants"]), 3)
        for div in ("research", "marketing", "finance"):
            self.assertIn(div, plan["participants"])


class TestBriefReviewHook(unittest.TestCase):
    def test_completion_triggers_moderator_review_and_revision_link(self):
        with tempfile.TemporaryDirectory() as d:
            conn, q, sched = make_company(d, [])
            try:
                did, _ = discussions.start(
                    conn, "Brief Bos: riset tren",
                    ["marketing", "research"], moderator="marketing",
                    rounds=1, created_by="bos", brief_mode=True)
                discussions.reply(conn, did, "marketing", "usul")
                discussions.reply(conn, did, "research", "data")
                _, tid = discussions.conclude(
                    conn, did, "marketing", "Fokus X.",
                    task_owner="research", task_title="Riset X")
                done = tasks.update(conn, tid, "research",
                                    status="selesai", result="X naik")
                self.assertEqual(
                    sched._maybe_review_discussion_result(done), did)
                bodies = [m["body"] for m in bus.inbox(conn, "marketing")]
                self.assertTrue(any(
                    "Review hasil diskusi" in b for b in bodies))
                profile = sched._ensure_agent_row("marketing")
                act = actions.parse_action(
                    '{"action":"create_task","title":"Perbaiki X",'
                    '"description":"tambah sumber","owner":"research"}')
                outcome = sched._execute("marketing", profile, act)
                self.assertIn("dibuat untuk research", outcome)
                disc = discussions.get(conn, did)
                rev_id = disc["review_task_id"]
                self.assertIsNotNone(rev_id)
                self.assertEqual(
                    discussions.get_by_task(conn, rev_id)["id"], did)
                # revisi selesai: review kedua = final, tanpa task baru
                done2 = tasks.update(conn, rev_id, "research",
                                     status="selesai",
                                     result="sudah diperbaiki")
                sched._maybe_review_discussion_result(done2)
                bodies = [m["body"] for m in bus.inbox(conn, "marketing")]
                self.assertTrue(any(
                    "Jatah review diskusi ini habis" in b for b in bodies))
            finally:
                q.stop()


if __name__ == "__main__":
    unittest.main()
