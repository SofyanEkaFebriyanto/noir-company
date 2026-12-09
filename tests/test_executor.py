import os, sys, tempfile, threading, time, unittest
from core import executor


class TestExecutor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_env_is_clean(self):
        os.environ["NC_LANE_TEST"] = "rahasia"
        try:
            out = executor.run(
                [sys.executable, "-c",
                 "import os; print(sorted(os.environ))"],
                cwd=self.tmp.name, division="engineering")
        finally:
            del os.environ["NC_LANE_TEST"]
        self.assertNotIn("NC_LANE_TEST", out["stdout"])
        self.assertIn("PATH", out["stdout"])

    def test_exit_code_and_output(self):
        out = executor.run(
            [sys.executable, "-c",
             "import sys; print('halo'); sys.exit(3)"],
            cwd=self.tmp.name, division="engineering")
        self.assertEqual(out["exit_code"], 3)
        self.assertIn("halo", out["stdout"])
        self.assertFalse(out["timed_out"])

    def test_timeout_kills_process_group(self):
        out = executor.run(
            [sys.executable, "-c",
             "import subprocess,sys,time;"
             "subprocess.Popen([sys.executable,'-c',"
             "'import time;time.sleep(30)']);"
             "time.sleep(30)"],
            cwd=self.tmp.name, timeout_s=2, division="engineering")
        self.assertTrue(out["timed_out"])
        self.assertLess(out["duration_s"], 10)
        self.assertEqual(executor.active("engineering"), [])

    def test_output_capped(self):
        out = executor.run(
            [sys.executable, "-c", "print('x' * 100000)"],
            cwd=self.tmp.name, division="engineering")
        self.assertLessEqual(
            len(out["stdout"]) + len(out["stderr"]), 8100)

    def test_kill_division(self):
        result = {}

        def run_sleep():
            result["out"] = executor.run(
                [sys.executable, "-c", "import time; time.sleep(30)"],
                cwd=self.tmp.name, timeout_s=30, division="engineering")

        t = threading.Thread(target=run_sleep)
        t.start()
        deadline = time.time() + 5
        while not executor.active("engineering") \
                and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(len(executor.active("engineering")), 1)
        killed = executor.kill_division("engineering")
        self.assertEqual(killed, 1)
        t.join(timeout=10)
        self.assertFalse(t.is_alive())
        self.assertEqual(executor.active("engineering"), [])


if __name__ == "__main__":
    unittest.main()


class TestKillSwitchStopsExec(unittest.TestCase):
    def test_scheduler_kill_stops_running_command(self):
        from tests.test_heartbeat import make_company
        with tempfile.TemporaryDirectory() as d:
            conn, q, sched = make_company(d, [])
            try:
                result = {}

                def run_sleep():
                    result["out"] = executor.run(
                        [sys.executable, "-c",
                         "import time; time.sleep(30)"],
                        cwd=d, timeout_s=30, division="marketing")

                t = threading.Thread(target=run_sleep)
                t.start()
                deadline = time.time() + 5
                while not executor.active("marketing") \
                        and time.time() < deadline:
                    time.sleep(0.05)
                self.assertEqual(len(executor.active("marketing")), 1)
                sched.kill("marketing")
                t.join(timeout=10)
                self.assertFalse(t.is_alive())
                self.assertEqual(executor.active("marketing"), [])
            finally:
                q.stop()
