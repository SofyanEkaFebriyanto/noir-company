import unittest, tempfile, os
from core import db, bus

class TestBus(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = db.connect(os.path.join(self.tmp.name,"t.db"))
        db.init_schema(self.conn)
    def tearDown(self): self.tmp.cleanup()

    def test_send_inbox_read(self):
        t = bus.create_thread(self.conn, "bos", "Riset tren",
                              ["marketing","research"])
        bus.send_message(self.conn, t, "marketing", "research",
                         "chat", "Ada tren apa minggu ini?", max_turns=12)
        inbox = bus.inbox(self.conn, "research")
        self.assertEqual(len(inbox), 1)
        bus.mark_read(self.conn, "research", [inbox[0]["id"]])
        self.assertEqual(bus.inbox(self.conn, "research"), [])

    def test_turn_cap_closes_thread(self):
        t = bus.create_thread(self.conn, "marketing", "Loop",
                              ["marketing","finance"])
        for i in range(12):
            a, b = ("marketing","finance") if i % 2 == 0 else ("finance","marketing")
            bus.send_message(self.conn, t, a, b, "chat", f"pesan {i}", max_turns=12)
        with self.assertRaises(bus.ThreadClosed):
            bus.send_message(self.conn, t, "marketing", "finance",
                             "chat", "satu lagi", max_turns=12)

    def test_bos_message_free(self):
        t = bus.create_thread(self.conn, "bos", "Arahan", ["marketing"])
        for _ in range(15):
            bus.send_message(self.conn, t, "bos", "marketing",
                             "chat", "lanjut", max_turns=12)  # tidak melempar

if __name__ == "__main__":
    unittest.main()
