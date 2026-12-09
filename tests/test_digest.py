import unittest, tempfile, os
from datetime import datetime, timezone, timedelta
from core import db, digest, tasks, approvals, bus
from tests.test_heartbeat import make_company

WIB = timezone(timedelta(hours=7))


class TestDigest(unittest.TestCase):
    def test_build_contains_done_task_and_pending_approval(self):
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(os.path.join(d, "t.db")); db.init_schema(conn)
            tid = tasks.create(conn, "Riset tren", "", "research", "bos")
            tasks.update(conn, tid, "research", status="selesai",
                         result="3 tren")
            approvals.create(conn, "kirim_keluar", "Posting IG", "caption",
                             "layak", "marketing")
            text = digest.build(conn, {})
            self.assertIn("Riset tren", text)
            self.assertIn("Posting IG", text)
            self.assertIn("kirim_keluar", text)

    def test_maybe_send_once_after_0705(self):
        with tempfile.TemporaryDirectory() as d:
            conn, q, sched = make_company(d, ['{"action":"sleep"}'] * 5)
            try:
                before = datetime(2026, 12, 10, 6, 0, tzinfo=WIB)
                self.assertFalse(digest.maybe_send(sched, now=before))
                after = datetime(2026, 12, 10, 7, 10, tzinfo=WIB)
                self.assertTrue(digest.maybe_send(sched, now=after))
                self.assertFalse(digest.maybe_send(sched, now=after))
                threads = bus.list_threads(conn)
                self.assertTrue(any("Digest" in t["title"]
                                    for t in threads))
            finally:
                q.stop()


if __name__ == "__main__":
    unittest.main()
