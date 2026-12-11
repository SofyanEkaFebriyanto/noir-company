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


if __name__ == "__main__":
    unittest.main()
