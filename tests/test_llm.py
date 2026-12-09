import unittest, tempfile, os
from core import db, llm

class TestLLM(unittest.TestCase):
    def test_mock_lane(self):
        cfg = {"url":"mock://","model":"mock","mock_replies":["halo"]}
        r = llm.call_lane(cfg, [{"role":"user","content":"hai"}])
        self.assertEqual(r.content, "halo")

    def test_queue_priority(self):
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(os.path.join(d,"t.db")); db.init_schema(conn)
            lane = {"url":"mock://","model":"mock","mock_replies":["A","B"]}
            q = llm.LLMQueue({"lane":lane}, conn, backoff=[0,0,0])
            # submit sebelum start supaya urutan prioritas yang menentukan
            f_low  = q.submit(llm.PRIO_HEARTBEAT, "finance",
                              [{"role":"user","content":"x"}], lane)
            f_high = q.submit(llm.PRIO_BOS, "marketing",
                              [{"role":"user","content":"x"}], lane)
            q.start()
            try:
                self.assertEqual(f_high.result(timeout=5).content, "A")
                self.assertEqual(f_low.result(timeout=5).content, "B")
            finally:
                q.stop()

    def test_retry_exhaustion_raises(self):
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(os.path.join(d,"t.db")); db.init_schema(conn)
            # port 9 (discard) di localhost: koneksi ditolak, lane gagal
            lane = {"url":"http://127.0.0.1:9/v1","model":"x",
                    "api_key_env":"","fallback_urls":[]}
            q = llm.LLMQueue({"lane":lane}, conn, backoff=[0,0,0]); q.start()
            try:
                f = q.submit(llm.PRIO_TASK, "marketing",
                             [{"role":"user","content":"x"}], lane)
                with self.assertRaises(llm.LaneError):
                    f.result(timeout=10)
            finally:
                q.stop()

if __name__ == "__main__":
    unittest.main()


class TestLaneBodyParsing(unittest.TestCase):
    def test_trailing_sse_done_ignored(self):
        body = ('{"choices":[{"message":{"content":"halo"}}],'
                '"usage":{"prompt_tokens":3,"completion_tokens":1}}'
                'data: [DONE]\n\n')
        result = llm._parse_lane_body(body, "http://lane")
        self.assertEqual(result.content, "halo")
        self.assertEqual(result.tokens_in, 3)
