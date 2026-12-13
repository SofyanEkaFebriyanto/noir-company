import unittest, tempfile, os, json
from types import SimpleNamespace
from unittest import mock

from core import bus, db, discussions, llm, heartbeat, tasks, telegram


CHAT = 777
OWNER = 42


def upd(uid, text, chat=CHAT, user=OWNER):
    return {"update_id": uid, "message": {
        "chat": {"id": chat}, "from": {"id": user, "is_bot": False},
        "text": text}}


class FakeClient:
    def __init__(self):
        self.updates = []
        self.sent = []

    def get_updates(self, offset, timeout):
        return [u for u in self.updates if u["update_id"] >= offset]

    def send_message(self, chat_id, text):
        self.sent.append((chat_id, text))
        return {"ok": True}

    def texts(self):
        return [t for _, t in self.sent]


def make_gateway(d, plain=False):
    agents = os.path.join(d, "agents")
    for div, name in [("marketing", "Nadia"), ("research", "Sinta"),
                      ("product", "Laras")]:
        os.makedirs(os.path.join(agents, div))
        open(os.path.join(agents, div, "IDENTITY.md"), "w").write(
            f"# {name}\nKepala divisi {div}.")
        open(os.path.join(agents, div, "SOUL.md"), "w").write("Faktual.")
        open(os.path.join(agents, div, "MEMORY.md"), "w").write("")
        json.dump({"name": name, "heartbeat_hours": 99,
                   "active_v1": True},
                  open(os.path.join(agents, div, "agent.json"), "w"))
    conn = db.connect(os.path.join(d, "t.db"))
    db.init_schema(conn)
    cfg = db.load_config("/nonexistent")
    cfg["agents_dir"] = agents
    cfg["company_root"] = d
    cfg["auth"]["division_token_hashes"] = {
        "marketing": "h", "research": "h", "product": "h"}
    q = llm.LLMQueue(cfg, conn, backoff=[0, 0, 0])
    sched = heartbeat.Scheduler(conn, cfg, q, agents, "POLICY TEST")
    app = SimpleNamespace(conn=conn, cfg=cfg, scheduler=sched)
    fake = FakeClient()
    gw = telegram.TelegramGateway(app, fake, {
        "allowed_chat_ids": [CHAT], "owner_user_ids": [OWNER],
        "plain_discussion_chat_ids": [CHAT] if plain else [],
        "poll_timeout_s": 0})
    return conn, sched, fake, gw


class TestParseCommand(unittest.TestCase):
    TARGETS = {"research": "research", "sinta": "research",
               "marketing": "marketing"}

    def test_brief_and_suffix(self):
        self.assertEqual(
            telegram.parse_command("/brief riset tren", self.TARGETS),
            {"kind": "brief", "text": "riset tren"})
        self.assertEqual(
            telegram.parse_command("/brief@noirbot riset", self.TARGETS),
            {"kind": "brief", "text": "riset"})

    def test_task_by_id_and_name(self):
        by_id = telegram.parse_command("/task research cek", self.TARGETS)
        self.assertEqual(by_id["division"], "research")
        by_name = telegram.parse_command("/task @Sinta cek", self.TARGETS)
        self.assertEqual(by_name["division"], "research")
        unknown = telegram.parse_command("/task hantu cek", self.TARGETS)
        self.assertIsNone(unknown["division"])

    def test_plain_text_is_not_command(self):
        self.assertIsNone(
            telegram.parse_command("halo semua", self.TARGETS))


class TestTelegramGateway(unittest.TestCase):
    def test_disabled_or_no_token_builds_nothing(self):
        app = SimpleNamespace(cfg={"telegram": {"enabled": False}})
        self.assertIsNone(telegram.build_gateway(app))
        app2 = SimpleNamespace(cfg={"telegram": {
            "enabled": True, "bot_token_env": "NC_TEST_TOKEN_XYZ"}})
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NC_TEST_TOKEN_XYZ", None)
            self.assertIsNone(telegram.build_gateway(app2))

    def test_unauthorized_and_plain_messages_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            conn, sched, fake, gw = make_gateway(d)
            fake.updates = [
                upd(1, "/brief riset tren", chat=999),
                upd(2, "/brief riset tren", user=999),
                upd(3, "halo, apa kabar semua?"),
            ]
            gw.poll_once()
            self.assertEqual(discussions.list_discussions(conn), [])
            self.assertEqual(fake.sent, [])
            self.assertEqual(gw.offset, 4)

    def test_brief_opens_discussion_and_posts_turns(self):
        with tempfile.TemporaryDirectory() as d:
            conn, sched, fake, gw = make_gateway(d)
            fake.updates = [upd(1, "/brief riset tren teknologi AI")]
            gw.poll_once()
            discs = discussions.list_discussions(conn)
            self.assertEqual(len(discs), 1)
            disc = discs[0]
            self.assertTrue(disc["brief_mode"])
            self.assertEqual(disc["moderator"], "product")
            self.assertIn("research", disc["participants"])
            self.assertTrue(any(
                "Diskusi #1 dibuka" in t for t in fake.texts()))
            # jalankan diskusi sampai kesimpulan jadi task
            for _ in range(8):
                cur = discussions.get(conn, disc["id"])
                speaker = discussions.current_speaker(cur)
                if cur["status"] == "kesimpulan":
                    break
                discussions.reply(conn, disc["id"], speaker,
                                  f"pendapat {speaker}")
            _, tid = discussions.conclude(
                conn, disc["id"], "product", "Fokus agent otonom.",
                task_owner="research", task_title="Riset tren AI")
            gw.poll_once()
            texts = fake.texts()
            self.assertTrue(any("pendapat product" in t for t in texts))
            self.assertTrue(any(
                "kesimpulan diskusi #1" in t for t in texts))
            tasks.update(conn, tid, "research", status="selesai",
                         result="3 tren ditemukan")
            gw.poll_once()
            self.assertTrue(any(
                "Task #1 selesai" in t and "3 tren ditemukan" in t
                for t in fake.texts()))

    def test_task_command_and_unknown_target(self):
        with tempfile.TemporaryDirectory() as d:
            conn, sched, fake, gw = make_gateway(d)
            fake.updates = [
                upd(1, "/task Sinta riset tren AI minggu ini"),
                upd(2, "/task hantu kerjakan sesuatu"),
            ]
            gw.poll_once()
            all_tasks = tasks.list_tasks(conn)
            self.assertEqual(len(all_tasks), 1)
            self.assertEqual(all_tasks[0]["owner"], "research")
            self.assertEqual(all_tasks[0]["created_by"], "bos")
            self.assertIn("research", sched._queued)
            texts = fake.texts()
            self.assertTrue(any(
                "Task #1 untuk Sinta (research)" in t for t in texts))
            self.assertTrue(any("tidak dikenal" in t for t in texts))

    def test_status_and_help(self):
        with tempfile.TemporaryDirectory() as d:
            conn, sched, fake, gw = make_gateway(d)
            fake.updates = [upd(1, "/status"), upd(2, "/help")]
            gw.poll_once()
            texts = fake.texts()
            self.assertTrue(any("Kill switch" in t for t in texts))
            self.assertTrue(any("/brief <teks>" in t for t in texts))


    def test_plain_chat_opens_external_discussion(self):
        with tempfile.TemporaryDirectory() as d:
            conn, sched, fake, gw = make_gateway(d, plain=True)
            fake.updates = [upd(1, "hari ini rencana update apa di instagram")]
            gw.poll_once()
            discs = discussions.list_discussions(conn)
            self.assertEqual(len(discs), 1)
            self.assertEqual(discs[0]["external_mode"], 1)
            msgs = bus.thread_messages(conn, discs[0]["thread_id"])
            self.assertFalse(any(m["kind"] == "system" for m in msgs))
            self.assertTrue(any(
                "Diskusi eksternal #1 dibuka" in t for t in fake.texts()))

    def test_final_report_posted_to_group(self):
        with tempfile.TemporaryDirectory() as d:
            conn, sched, fake, gw = make_gateway(d, plain=True)
            fake.updates = [upd(1, "riset tren AI")]
            gw.poll_once()
            disc = discussions.list_discussions(conn)[0]
            thread_id = sched._report_thread(disc["moderator"])
            bus.send_message(
                conn, thread_id, disc["moderator"], "bos", "report",
                f"[diskusi#{disc['id']} final]\nfinal beres",
                max_turns=12)
            gw.poll_once()
            self.assertTrue(any(
                "final beres" in t for t in fake.texts()))
            n = len(fake.sent)
            gw.poll_once()
            self.assertEqual(len(fake.sent), n)


if __name__ == "__main__":
    unittest.main()
