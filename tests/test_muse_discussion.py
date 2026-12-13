import unittest, tempfile, os, json
from core import auth, bus, db, discussions, tasks


class TestDivisionAuth(unittest.TestCase):
    CFG = {"auth": {
        "bos_token_hash": auth.hash_token("bos-tok"),
        "manager_token_hash": auth.hash_token("mgr-tok"),
        "division_token_hashes": {
            "research": auth.hash_token("tok-research"),
            "marketing": auth.hash_token("tok-marketing")}}}

    def test_division_token_scope(self):
        self.assertEqual(
            auth.check(self.CFG, "Bearer tok-research"),
            "divisi:research")
        self.assertEqual(
            auth.check(self.CFG, "Bearer tok-marketing"),
            "divisi:marketing")

    def test_unknown_token_none(self):
        self.assertIsNone(auth.check(self.CFG, "Bearer salah"))
        self.assertIsNone(auth.check(self.CFG, ""))
        self.assertIsNone(auth.check(self.CFG, None))

    def test_bos_and_manager_scopes_unchanged(self):
        self.assertEqual(auth.check(self.CFG, "Bearer bos-tok"), "bos")
        self.assertEqual(auth.check(self.CFG, "Bearer mgr-tok"),
                         "manajer")


if __name__ == "__main__":
    unittest.main()
