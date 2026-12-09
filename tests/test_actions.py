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

    def test_rejects_unknown_and_garbage(self):
        for bad in ['{"action":"exec","cmd":"rm -rf /"}', 'halo bos',
                    '{"action":"send_message","to":"research"}']:
            with self.assertRaises(actions.ActionInvalid):
                actions.parse_action(bad)

if __name__ == "__main__":
    unittest.main()
