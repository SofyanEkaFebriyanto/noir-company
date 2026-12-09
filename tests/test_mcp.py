import json, os, threading, unittest, urllib.request, urllib.error
from tests.test_e2e import E2EBase, wait_until
from core import bus


class McpBase(E2EBase):
    def mcp(self, method, params=None, token="mgr-secret", req_id=1,
            raw=None):
        payload = raw if raw is not None else {
            "jsonrpc": "2.0", "id": req_id, "method": method,
            "params": params or {}}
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
