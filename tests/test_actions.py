import unittest
from core import actions

class TestActions(unittest.TestCase):
    def test_parse_fenced(self):
        a = actions.parse_action('```json\n{"action":"sleep","reason":"beres"}\n```')
        self.assertEqual(a.type, "sleep")

    def test_parse_send_message(self):
        a = actions.parse_action(
            '{"action":"send_message","to":"research","thread_id":null,'
            '"title":"Tren","body":"Ada apa?"}')
        self.assertEqual(a.params["to"], "research")

    def test_parse_dsml_tool(self):
        a = actions.parse_action(
            '<｜DSML｜ calls>\n<｜DSML｜ invoke name="tool">\n'
            '<｜DSML｜ parameter name="name" string="true">read_file'
            '</｜DSML｜ parameter>\n'
            '<｜DSML｜ parameter name="args" string="false">'
            '{"path": "work/research/x.md"}</｜DSML｜ parameter>\n'
            '</｜DSML｜ invoke>\n</｜DSML｜ calls>')
        self.assertEqual(a.type, "tool")
        self.assertEqual(a.params["name"], "read_file")
        self.assertEqual(a.params["args"]["path"],
                         "work/research/x.md")

    def test_parse_dsml_named_tool_and_action(self):
        a = actions.parse_action(
            '<｜DSML｜ invoke name="search_text">'
            '<｜DSML｜ parameter name="path" string="true">work/x.md'
            '</｜DSML｜ parameter>'
            '<｜DSML｜ parameter name="query" string="true">Bisnis'
            '</｜DSML｜ parameter></｜DSML｜ invoke>')
        self.assertEqual(a.type, "tool")
        self.assertEqual(a.params["args"]["query"], "Bisnis")
        b = actions.parse_action(
            '<｜DSML｜ invoke name="update_task">'
            '<｜DSML｜ parameter name="task_id" string="false">11'
            '</｜DSML｜ parameter>'
            '<｜DSML｜ parameter name="status" string="true">selesai'
            '</｜DSML｜ parameter></｜DSML｜ invoke>')
        self.assertEqual(b.type, "update_task")
        self.assertEqual(b.params["task_id"], 11)

    def test_rejects_unknown_and_garbage(self):
        for bad in ['{"action":"exec","cmd":"rm -rf /"}', 'halo bos',
                    '{"action":"send_message","to":"research"}']:
            with self.assertRaises(actions.ActionInvalid):
                actions.parse_action(bad)

if __name__ == "__main__":
    unittest.main()
