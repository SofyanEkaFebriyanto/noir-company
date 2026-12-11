import json, os, threading, unittest, urllib.request, urllib.error
from tests.test_e2e import E2EBase, wait_until
from core import bus


class McpBase(E2EBase):
    def mcp(self, method, params=None, token="mgr-secret", req_id=1,
            raw=None):
        payload = raw if raw is not None else {
            "jsonrpc": "2.0", "id": req_id, "method": method,
            "params": params if params is not None else {}}
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/mcp", method="POST",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def call_tool(self, name, args=None, token="mgr-secret"):
        code, data = self.mcp("tools/call",
                              {"name": name, "arguments": args or {}},
                              token=token)
        return code, data

    def tool_result(self, name, args=None, token="mgr-secret"):
        code, data = self.call_tool(name, args, token)
        self.assertEqual(code, 200, data)
        result = data["result"]
        text = result["content"][0]["text"]
        return result.get("isError", False), json.loads(text)


class TestMcpProtocol(McpBase):
    def setUp(self):
        self.start(['{"action":"sleep"}'] * 20)

    def test_initialize(self):
        code, data = self.mcp("initialize", {
            "protocolVersion": "2025-03-26", "capabilities": {},
            "clientInfo": {"name": "uji", "version": "1"}})
        self.assertEqual(code, 200)
        self.assertIn("protocolVersion", data["result"])
        self.assertEqual(data["result"]["serverInfo"]["name"],
                         "noir-company")

    def test_tools_list_scope(self):
        _, mgr = self.mcp("tools/list", token="mgr-secret")
        mgr_names = [t["name"] for t in mgr["result"]["tools"]]
        self.assertIn("company_status", mgr_names)
        self.assertNotIn("decide_approval", mgr_names)
        _, bos = self.mcp("tools/list", token="bos-secret")
        bos_names = [t["name"] for t in bos["result"]["tools"]]
        self.assertIn("decide_approval", bos_names)

    def test_manager_cannot_decide(self):
        code, data = self.call_tool(
            "decide_approval",
            {"approval_id": 1, "decision": "approved"},
            token="mgr-secret")
        self.assertEqual(code, 200)
        self.assertTrue(data["result"]["isError"])

    def test_unknown_method_and_batch_and_no_token(self):
        _, data = self.mcp("method/asing")
        self.assertEqual(data["error"]["code"], -32601)
        _, data = self.mcp(None, raw=[{"jsonrpc": "2.0", "id": 1,
                                       "method": "tools/list"}])
        self.assertEqual(data["error"]["code"], -32600)
        code, _ = self.mcp("tools/list", token="salah")
        self.assertEqual(code, 401)

    def test_company_status_and_agents(self):
        is_err, status = self.tool_result("company_status",
                                          token="mgr-secret")
        self.assertFalse(is_err)
        self.assertIn("agents", status)
        self.assertIn("open_tasks", status)
        self.assertIn("pending_approvals", status)
        is_err, agents = self.tool_result("list_agents",
                                          token="mgr-secret")
        self.assertFalse(is_err)
        self.assertEqual(len(agents["agents"]), 2)


if __name__ == "__main__":
    unittest.main()


class TestMcpTools(McpBase):
    def setUp(self):
        self.start(['{"action":"sleep","reason":"beres"}'] * 20)

    def test_brief_agent_creates_task_and_wakes(self):
        is_err, out = self.tool_result("brief_agent", {
            "division": "research", "title": "Riset tren",
            "description": "3 tren minggu ini"}, token="mgr-secret")
        self.assertFalse(is_err)
        task_id = out["task_id"]
        is_err, report = self.tool_result(
            "task_report", {"task_id": task_id}, token="mgr-secret")
        self.assertFalse(is_err)
        self.assertEqual(report["task"]["owner"], "research")
        self.assertEqual(report["task"]["created_by"], "manajer")
        is_err, listing = self.tool_result(
            "list_tasks", {"owner": "research"}, token="mgr-secret")
        self.assertTrue(any(t["id"] == task_id
                            for t in listing["tasks"]))

    def test_brief_unknown_division_is_tool_error(self):
        is_err, out = self.tool_result("brief_agent", {
            "division": "tidak-ada", "title": "x"}, token="mgr-secret")
        self.assertTrue(is_err)

    def test_agent_profile_without_memory(self):
        is_err, profile = self.tool_result(
            "agent_profile", {"division": "marketing"},
            token="mgr-secret")
        self.assertFalse(is_err)
        self.assertNotIn("memory", profile)
        self.assertIn("Nadia", profile["identity"])

    def test_read_thread_and_approvals(self):
        code, data = self.call("POST", "/api/threads",
                               token="mgr-secret",
                               body={"to": "marketing",
                                     "title": "Brief",
                                     "body": "halo Nadia"})
        self.assertEqual(code, 200)
        is_err, thread = self.tool_result(
            "read_thread", {"thread_id": data["thread_id"]},
            token="mgr-secret")
        self.assertFalse(is_err)
        self.assertEqual(thread["messages"][0]["body"], "halo Nadia")
        is_err, approvals = self.tool_result("list_approvals",
                                             token="mgr-secret")
        self.assertFalse(is_err)
        self.assertEqual(approvals["approvals"], [])

    def test_bos_decide_via_mcp(self):
        from core import approvals as appr
        aid = appr.create(self.app.conn, "uang", "Beli domain",
                          "Rp150rb", "perlu", "marketing")
        is_err, out = self.tool_result("decide_approval", {
            "approval_id": aid, "decision": "approved"},
            token="bos-secret")
        self.assertFalse(is_err)
        self.assertEqual(out["approval"]["status"], "approved")

    def test_rest_profile_and_report(self):
        code, data = self.call("GET", "/api/agents/marketing/profile",
                               token="mgr-secret")
        self.assertEqual(code, 200)
        self.assertNotIn("memory", data)
        is_err, out = self.tool_result("brief_agent", {
            "division": "research", "title": "Uji REST"},
            token="mgr-secret")
        code, data = self.call(
            "GET", f"/api/tasks/{out['task_id']}/report",
            token="mgr-secret")
        self.assertEqual(code, 200)
        self.assertEqual(data["task"]["id"], out["task_id"])


class TestMcpE2E(McpBase):
    def test_manager_briefs_agent_works_bos_decides(self):
        self.start([], lanes={"research": [
            '{"action":"tool","name":"write_file","args":'
            '{"path":"work/research/tren.md",'
            '"content":"3 tren minggu ini"}}',
            '{"action":"request_approval","kind":"kirim_keluar",'
            '"title":"Kirim tren ke grup","detail":"ringkasan tren",'
            '"recommendation":"faktual"}',
            '{"action":"sleep","reason":"menunggu Bos"}',
            '{"action":"sleep","reason":"sudah diputuskan"}',
        ]}, cfg_extra=lambda cfg, tmp: (
            cfg.__setitem__("company_root", tmp),
            os.makedirs(os.path.join(tmp, "work", "research"),
                        exist_ok=True)))
        code, data = self.mcp("initialize", {}, token="mgr-secret")
        self.assertEqual(code, 200)
        is_err, out = self.tool_result("brief_agent", {
            "division": "research", "title": "Riset tren e2e",
            "description": "tulis tren lalu minta approval kirim"},
            token="mgr-secret")
        self.assertFalse(is_err)
        task_id = out["task_id"]
        ok = wait_until(lambda: self.tool_result(
            "list_approvals", token="mgr-secret")[1]["approvals"])
        self.assertTrue(ok, "approval tidak muncul")
        approval = self.tool_result(
            "list_approvals", token="mgr-secret")[1]["approvals"][0]
        is_err, _ = self.tool_result("decide_approval", {
            "approval_id": approval["id"], "decision": "approved"},
            token="mgr-secret")
        self.assertTrue(is_err)
        is_err, decided = self.tool_result("decide_approval", {
            "approval_id": approval["id"], "decision": "approved"},
            token="bos-secret")
        self.assertFalse(is_err)
        self.assertEqual(decided["approval"]["status"], "approved")
        is_err, report = self.tool_result(
            "task_report", {"task_id": task_id}, token="mgr-secret")
        self.assertFalse(is_err)
        self.assertEqual(report["task"]["created_by"], "manajer")


class TestBriefCompany(McpBase):
    def setUp(self):
        def activate(cfg, tmp):
            for div, name in [("marketing", "Nadia"),
                              ("research", "Sinta")]:
                json.dump({"name": name, "heartbeat_hours": 99,
                           "active_v1": True},
                          open(os.path.join(tmp, "agents", div,
                                            "agent.json"), "w"))
        self.start(['{"action":"sleep"}'] * 20, cfg_extra=activate)

    def test_mcp_brief_company_creates_adaptive_discussion(self):
        _, mgr = self.mcp("tools/list", token="mgr-secret")
        mgr_names = [t["name"] for t in mgr["result"]["tools"]]
        self.assertIn("brief_company", mgr_names)
        is_err, out = self.tool_result("brief_company", {
            "brief": "riset tren teknologi AI minggu ini"},
            token="mgr-secret")
        self.assertFalse(is_err)
        self.assertIn("discussion_id", out)
        self.assertIn("research", out["participants"])
        self.assertIn(out["moderator"], out["participants"])
        self.assertEqual(out["rounds"], 2)

    def test_rest_briefs_endpoint_and_validation(self):
        code, data = self.call("POST", "/api/briefs", token="mgr-secret",
                               body={"brief": "selesaikan tugas ini"})
        self.assertEqual(code, 201, data)
        self.assertIn("discussion_id", data)
        self.assertGreaterEqual(len(data["participants"]), 2)
        code, data = self.call("POST", "/api/briefs", token="mgr-secret",
                               body={"brief": "  "})
        self.assertEqual(code, 400)
