import unittest, tempfile, os, json
from core import profiles

class TestProfiles(unittest.TestCase):
    def test_divisions_locked(self):
        self.assertEqual(len(profiles.DIVISIONS), 18)
        self.assertEqual(set(profiles.ACTIVE_V1),
            {"marketing","finance","engineering","research","product"})

    def test_load_and_validate(self):
        with tempfile.TemporaryDirectory() as d:
            div = os.path.join(d, "marketing"); os.makedirs(div)
            open(os.path.join(div,"IDENTITY.md"),"w").write("# Nadia\nKepala Marketing")
            open(os.path.join(div,"SOUL.md"),"w").write("Tegas soal fakta.")
            open(os.path.join(div,"MEMORY.md"),"w").write("")
            json.dump({"name":"Nadia","heartbeat_hours":2},
                      open(os.path.join(div,"agent.json"),"w"))
            p = profiles.load_profile(d, "marketing")
            self.assertEqual(p.name, "Nadia")
            self.assertIn("Kepala Marketing", p.identity)
            self.assertEqual(profiles.validate_profile(d, "marketing"), [])

    def test_validate_catches_missing(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "finance"))
            errs = profiles.validate_profile(d, "finance")
            self.assertTrue(any("IDENTITY" in e for e in errs))

if __name__ == "__main__":
    unittest.main()
