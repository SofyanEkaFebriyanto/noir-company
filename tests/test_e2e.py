import unittest, tempfile, os, json, time, threading
import urllib.request, urllib.error
from core import db, auth, bus, audit
import server


def make_cfg(tmp, replies):
    agents = os.path.join(tmp, "agents")
    for div, name in [("marketing", "Nadia"), ("research", "Sinta")]:
        os.makedirs(os.path.join(agents, div), exist_ok=True)
        open(os.path.join(agents, div, "IDENTITY.md"), "w").write(f"# {name}")
        open(os.path.join(agents, div, "SOUL.md"), "w").write("Faktual.")
        open(os.path.join(agents, div, "MEMORY.md"), "w").write("")
        json.dump({"name": name, "heartbeat_hours": 99},
                  open(os.path.join(agents, div, "agent.json"), "w"))
    cfg = db.load_config("/nonexistent")
    cfg["port"] = 0
    cfg["db_path"] = os.path.join(tmp, "t.db")
    cfg["agents_dir"] = agents
    cfg["lane"] = {"url": "mock://", "model": "mock",
                   "mock_replies": list(replies)}
    cfg["auth"]["bos_token_hash"] = auth.hash_token("bos-secret")
    cfg["auth"]["manager_token_hash"] = auth.hash_token("mgr-secret")
    return cfg


def wait_until(fn, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if fn():
            return True
        time.sleep(0.1)
    return False


class E2EBase(unittest.TestCase):
    def start(self, replies, lanes=None, cfg_extra=None):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = make_cfg(self.tmp.name, replies)
        if cfg_extra:
            cfg_extra(self.cfg, self.tmp.name)
        if lanes:
            self.cfg["lanes"] = {
                div: {"url": "mock://", "model": f"mock-{div}",
                      "mock_replies": list(r)}
                for div, r in lanes.items()}
        self.app, self.httpd = server.build_app(self.cfg)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever,
                         daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.app.stop()
        self.tmp.cleanup()

    def call(self, method, path, token="bos-secret", body=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")


class TestE2E(E2EBase):
    def test_brief_delegates_and_replies(self):
        # lane per divisi: urutan konsumsi mock deterministik walau
        # wake pool paralel
        self.start([], lanes={
            "marketing": [
                '{"action":"send_message","to":"research",'
                '"thread_id":null,"title":"Tren minggu ini",'
                '"body":"Sinta, tren AI apa minggu ini?"}',
                '{"action":"sleep","reason":"sudah delegasi"}',
                '{"action":"sleep","reason":"balasan diterima"}'],
            "research": [
                '{"action":"send_message","to":"marketing",'
                '"thread_id":2,"body":"Trennya agent otonom, Nadia."}',
                '{"action":"sleep","reason":"sudah balas"}'],
        })
        code, data = self.call("POST", "/api/threads", body={
            "to": "marketing", "title": "Konten minggu ini",
            "body": "Nadia, siapkan ide konten. Minta data tren ke Sinta."})
        self.assertEqual(code, 200)
        ok = wait_until(lambda: len(bus.thread_messages(self.app.conn, 2)) >= 2)
        self.assertTrue(ok, "rantai delegasi tidak selesai")
        msgs = bus.thread_messages(self.app.conn, 2)
        self.assertEqual([m["sender"] for m in msgs],
                         ["marketing", "research"])
        actions = [r["action"] for r in audit.recent(self.app.conn, 50)]
        for expected in ("create_thread", "wake", "send_message",
                         "llm_call", "wake_done"):
            self.assertIn(expected, actions)
        # marketing bangun lagi saat balasan Sinta masuk, lalu tidur
        wait_until(lambda: sum(
            1 for r in audit.recent(self.app.conn, 50)
            if r["action"] == "wake_done" and r["actor"] == "marketing") >= 2)
        from core import budget
        left = budget.remaining(self.app.conn, "marketing",
                                self.cfg["budget"])
        self.assertEqual(left["llm_calls"], 37)  # 2 langkah + 1 bangun balasan

    def test_budget_stops_chain(self):
        self.start(['{"action":"report","title":"x","body":"y"}'] * 10)
        self.cfg["budget"]["llm_calls_per_agent_day"] = 1
        self.call("POST", "/api/threads", body={
            "to": "marketing", "title": "T", "body": "kerja"})
        ok = wait_until(lambda: self.app.scheduler.agent_status(
            "marketing") == "budget_out")
        self.assertTrue(ok, "agent tidak berhenti karena budget")
        calls = [r for r in audit.recent(self.app.conn, 50)
                 if r["action"] == "llm_call" and r["actor"] == "marketing"]
        self.assertEqual(len(calls), 1)

    def test_kill_switch_blocks_and_releases(self):
        self.start(['{"action":"sleep","reason":"ok"}'] * 10)
        self.call("POST", "/api/kill-switch", body={"on": True})
        self.call("POST", "/api/agents/marketing/wake", body={})
        time.sleep(1.0)
        calls = [r for r in audit.recent(self.app.conn, 50)
                 if r["action"] == "llm_call"]
        self.assertEqual(calls, [])
        self.call("POST", "/api/kill-switch", body={"on": False})
        self.call("POST", "/api/agents/marketing/wake", body={})
        ok = wait_until(lambda: any(
            r["action"] == "llm_call"
            for r in audit.recent(self.app.conn, 50)))
        self.assertTrue(ok, "agent tidak jalan lagi setelah kill switch mati")

    def test_restart_keeps_state(self):
        self.start(['{"action":"sleep","reason":"ok"}'] * 10)
        code, data = self.call("POST", "/api/threads", body={
            "to": "marketing", "title": "Tahan restart", "body": "halo"})
        thread_id = data["thread_id"]
        wait_until(lambda: any(r["action"] == "wake_done"
                               for r in audit.recent(self.app.conn, 50)))
        before = len(bus.thread_messages(self.app.conn, thread_id))
        # restart proses di DB yang sama
        self.httpd.shutdown()
        self.app.stop()
        self.app, self.httpd = server.build_app(self.cfg)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever,
                         daemon=True).start()
        code, data = self.call("GET", f"/api/threads/{thread_id}")
        self.assertEqual(code, 200)
        self.assertEqual(len(data["messages"]), before)


if __name__ == "__main__":
    unittest.main()


class TestTasksApi(E2EBase):
    def test_task_lifecycle_and_scopes(self):
        self.start(['{"action":"sleep"}'] * 10)
        code, out = self.call("POST", "/api/tasks", token="mgr-secret",
                              body={"title": "Cek tren",
                                    "description": "3 tren",
                                    "owner": "research"})
        self.assertEqual(code, 201)
        task_id = out["task_id"]
        code, _ = self.call("POST", "/api/tasks", token="salah",
                            body={"title": "x", "owner": "research"})
        self.assertEqual(code, 401)
        code, _ = self.call("POST", "/api/tasks", token="mgr-secret",
                            body={"title": "x", "owner": "ngawur"})
        self.assertEqual(code, 400)
        code, out = self.call("GET", "/api/tasks?owner=research",
                              token="mgr-secret")
        self.assertEqual(code, 200)
        self.assertEqual(out["tasks"][0]["id"], task_id)
        code, _ = self.call("POST", f"/api/tasks/{task_id}/update",
                            token="mgr-secret",
                            body={"status": "gagal", "result": "x"})
        self.assertEqual(code, 403)
        code, out = self.call("POST", f"/api/tasks/{task_id}/update",
                              token="bos-secret",
                              body={"status": "gagal",
                                    "result": "dibatalkan"})
        self.assertEqual(code, 200)
        self.assertEqual(out["task"]["status"], "gagal")


class TestFase1Flow(E2EBase):
    def test_task_delegate_tool_approval_report(self):
        replies = [
            '{"action":"create_task","title":"Cek catatan riset",'
            '"description":"baca catatan","owner":"research",'
            '"parent_id":1}',
            '{"action":"sleep"}',
            '{"action":"tool","name":"read_file",'
            '"args":{"path":"work/research/catatan.md"}}',
            '{"action":"update_task","task_id":2,"status":"selesai",'
            '"result":"catatan terbaca: tren AI"}',
            '{"action":"sleep"}',
            '{"action":"request_approval","kind":"kirim_keluar",'
            '"title":"Posting hasil riset","detail":"caption final",'
            '"recommendation":"faktual","task_id":1}',
            '{"action":"sleep"}',
            '{"action":"report","title":"Selesai",'
            '"body":"approval disetujui, siap posting"}',
            '{"action":"sleep"}',
        ]
        self.start(replies)
        os.makedirs(os.path.join(self.tmp.name, "work", "research"))
        open(os.path.join(self.tmp.name, "work", "research",
                          "catatan.md"), "w").write("tren AI minggu ini")
        self.app.cfg["company_root"] = self.tmp.name

        code, out = self.call("POST", "/api/tasks", token="bos-secret",
                              body={"title": "Siapkan konten tren",
                                    "description": "delegasi riset",
                                    "owner": "marketing"})
        self.assertEqual(code, 201)
        from core import tasks as tasks_mod, approvals as appr_mod
        self.assertTrue(wait_until(
            lambda: (tasks_mod.get(self.app.conn, 2) or {})
            .get("status") == "selesai"))
        code, _ = self.call("POST", "/api/threads", token="bos-secret",
                            body={"to": "marketing", "title": "Lanjut",
                                  "body": "minta approval posting"})
        self.assertEqual(code, 200)
        self.assertTrue(wait_until(
            lambda: len(appr_mod.list_pending(self.app.conn)) == 1))
        code, _ = self.call("POST", "/api/approvals/1/decide",
                            token="mgr-secret",
                            body={"decision": "approved"})
        self.assertEqual(code, 403)
        code, _ = self.call("POST", "/api/approvals/1/decide",
                            token="bos-secret",
                            body={"decision": "approved"})
        self.assertEqual(code, 200)
        self.assertTrue(wait_until(
            lambda: any(r["action"] == "agent_action"
                        and "report" in str(r["detail"])
                        for r in audit.recent(self.app.conn, 50))))
        actions = {r["action"] for r in audit.recent(self.app.conn, 50)}
        for expected in ("create_task", "tool_call",
                         "request_approval", "decide_approval"):
            self.assertIn(expected, actions)
        self.assertEqual(tasks_mod.get(self.app.conn, 1)["status"],
                         "jalan")


class TestE2EExec(E2EBase):
    def test_script_run_and_approved_command_once(self):
        def extra(cfg, tmp):
            cfg["company_root"] = tmp
            os.makedirs(os.path.join(tmp, "work", "research"))
            open(os.path.join(tmp, "work", "research", "sampah.txt"),
                 "w").write("x")
        self.start([], lanes={"research": [
            '{"action":"tool","name":"write_file","args":'
            '{"path":"work/research/hitung.py",'
            '"content":"print(6 * 7)\\n"}}',
            '{"action":"tool","name":"run_command","args":'
            '{"argv":["python3","work/research/hitung.py"]}}',
            '{"action":"tool","name":"run_command","args":'
            '{"argv":["rm","work/research/sampah.txt"]}}',
            '{"action":"request_approval","kind":"hapus",'
            '"title":"Hapus sampah.txt","detail":"file uji",'
            '"recommendation":"aman",'
            '"command":{"argv":["rm","work/research/sampah.txt"],'
            '"cwd":"work/research"}}',
            '{"action":"sleep","reason":"menunggu Bos"}',
        ]}, cfg_extra=extra)
        code, data = self.call("POST", "/api/tasks", body={
            "title": "Uji eksekusi", "owner": "research",
            "description": "tulis script, jalankan, bersihkan sampah"})
        self.assertIn(code, (200, 201))
        ok = wait_until(lambda: self.call(
            "GET", "/api/approvals")[1]["approvals"])
        self.assertTrue(ok, "approval tidak muncul")
        approval = self.call("GET", "/api/approvals")[1]["approvals"][0]
        self.assertIn("rm", approval["detail"])
        # siapkan aksi setelah Bos menyetujui, dengan id nyata
        replies = self.cfg["lanes"]["research"]["mock_replies"]
        replies += [
            json.dumps({"action": "tool", "name": "run_command",
                        "args": {"argv": ["rm",
                                          "work/research/sampah.txt"],
                                 "approval_id": approval["id"]}}),
            json.dumps({"action": "tool", "name": "run_command",
                        "args": {"argv": ["rm",
                                          "work/research/sampah.txt"],
                                 "approval_id": approval["id"]}}),
            '{"action":"sleep","reason":"beres"}',
        ]
        code, _ = self.call(
            "POST", f"/api/approvals/{approval['id']}/decide",
            body={"decision": "approved"})
        self.assertEqual(code, 200)
        target = os.path.join(self.tmp.name, "work", "research",
                              "sampah.txt")
        ok = wait_until(lambda: not os.path.exists(target))
        self.assertTrue(ok, "perintah approved tidak jalan")
        # pemakaian kedua ditolak: file dibuat lagi, tetap ada
        open(target, "w").write("x")
        time.sleep(1.5)
        self.assertTrue(os.path.exists(target))
        actions = [r for r in audit.recent(self.app.conn, 80)
                   if r["action"] == "tool_call"]
        tools_used = [r["detail"]["tool"] for r in actions]
        self.assertIn("run_command", tools_used)
