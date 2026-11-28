"""Phase 2B slice B1: schema v4, screen helper lock/heartbeat, ffmpeg lookup, session 0, WinJob kill_on_close."""
import os
import subprocess
import time
import unittest

from helpers import DBTestCase, ORCH_PY, PY, ROOT, wait_until

import orch

WIN = os.name == "nt"


class TestScreenHelper(DBTestCase):

    def test_migrates_v3_schema_keeps_rows(self):
        path = f"{self.tmp}/v3.db"
        old = orch.sqlite3.connect(path)
        v3 = orch.SCHEMA[:orch.SCHEMA.index("CREATE TABLE IF NOT EXISTS screen_helper")]
        old.executescript(v3 + "PRAGMA user_version=3;")
        old.execute("INSERT INTO job_def(name, job_type, params, remote_run) VALUES('a', 'command', '{\"command\": \"x\"}', 1)")
        old.execute("INSERT INTO job_run(job_id, job_name, queue, status) VALUES(1, 'a', 'ui', 'Succeeded')")
        old.execute("INSERT INTO web_user(email, role) VALUES('op@example.com', 'operator')")
        old.commit()
        old.close()
        con = orch.connect(path)
        try:
            self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], 4)
            self.assertEqual(orch.get_job(con, "a")["remote_run"], 1)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM job_run").fetchone()[0], 1)
            self.assertEqual(len(orch.list_web_users(con)), 1)
            self.assertEqual(orch.screen_helper_states(con), [])
            orch.init_db(con)  # idempotent
        finally:
            con.close()

    def _env(self, **kv):
        """Temporarily set (value) or unset (None) environment variables."""
        old = {k: os.environ.get(k) for k in kv}
        for k, v in kv.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

        def restore():
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.addCleanup(restore)

    def test_find_ffmpeg(self):
        self._env(ORCH_FFMPEG=os.path.join(self.tmp, "nope", "ffmpeg.exe"))
        with self.assertRaisesRegex(orch.OrchError, "ORCH_FFMPEG"):
            orch.find_ffmpeg()
        self._env(ORCH_FFMPEG=PY)
        self.assertEqual(orch.find_ffmpeg(), os.path.abspath(PY))
        self._env(ORCH_FFMPEG=None, PATH=self.tmp)  # an empty folder: no ffmpeg on PATH
        with self.assertRaisesRegex(orch.OrchError, "winget install Gyan.FFmpeg"):
            orch.find_ffmpeg()

    @unittest.skipUnless(WIN, "Windows only")
    def test_session_zero_refused(self):
        with self.assertRaisesRegex(orch.OrchError, "session 0"):
            orch.check_screen_session(0)
        orch.check_screen_session(1)
        orch.check_screen_session(None)  # unknown: let ffmpeg try
        self.assertIsInstance(orch.session_id(), int)

    def test_one_helper_per_queue(self):
        me = os.getpid()  # alive, so its row counts as a running helper
        orch.acquire_screen_helper(self.con, "ui", "host-a", me)
        with self.assertRaisesRegex(orch.OrchError, "already running"):
            orch.acquire_screen_helper(self.con, "ui", "host-b", 12345)
        orch.acquire_screen_helper(self.con, "other", "host-b", 12345)  # another queue is fine
        self.assertTrue(orch.heartbeat_screen_helper(self.con, "ui", "host-a", me))
        self.assertFalse(orch.heartbeat_screen_helper(self.con, "ui", "host-b", 12345))
        states = {s["queue"]: s for s in orch.screen_helper_states(self.con)}
        self.assertTrue(states["ui"]["running"])
        self.assertFalse(states["ui"]["watching"])
        # a stale heartbeat is taken over, and the newcomer keeps watch_until
        self.con.execute("UPDATE screen_helper SET heartbeat='2000-01-01 00:00:00', watch_until='2999-01-01 00:00:00'"
                         " WHERE queue='ui'")
        self.assertFalse({s["queue"]: s for s in orch.screen_helper_states(self.con)}["ui"]["running"])
        orch.acquire_screen_helper(self.con, "ui", "host-b", 12345)
        row = self.con.execute("SELECT * FROM screen_helper WHERE queue='ui'").fetchone()
        self.assertEqual((row["host"], row["pid"], row["watch_until"]), ("host-b", 12345, "2999-01-01 00:00:00"))
        orch.release_screen_helper(self.con, "ui", "host-a", me)  # not ours any more: nothing happens
        self.assertEqual(len(orch.screen_helper_states(self.con)), 2)
        orch.release_screen_helper(self.con, "ui", "host-b", 12345)
        self.assertEqual([s["queue"] for s in orch.screen_helper_states(self.con)], ["other"])

    def test_dead_helper_of_this_host_is_taken_over(self):
        dead = subprocess.Popen([PY, "-c", "pass"])
        dead.wait(30)
        orch.acquire_screen_helper(self.con, "ui", "host-a", dead.pid)
        orch.acquire_screen_helper(self.con, "ui", "host-a", os.getpid())
        self.assertEqual(self.con.execute("SELECT pid FROM screen_helper").fetchone()[0], os.getpid())

    def test_cli_refuses_without_ffmpeg(self):
        self._env(ORCH_FFMPEG=os.path.join(self.tmp, "missing.exe"))
        r = self.cli("screen", "--queue", "ui", check=False)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("ORCH_FFMPEG", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(orch.screen_helper_states(self.con), [])

    @unittest.skipUnless(WIN, "Windows only")
    def test_helper_runs_heartbeats_and_stops(self):
        env = dict(os.environ, ORCH_DB=self.db, ORCH_FFMPEG=PY, PYTHONIOENCODING="utf-8")
        p = subprocess.Popen([PY, ORCH_PY, "screen", "--queue", "ui", "--poll", "0.2"], env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        self._engines.append(p)  # killed in tearDown if a check fails
        first = wait_until(lambda: self.con.execute("SELECT heartbeat FROM screen_helper WHERE queue='ui'").fetchone())
        self.assertTrue(orch.screen_helper_states(self.con)[0]["running"])
        self._env(ORCH_FFMPEG=PY)  # self.cli passes os.environ on
        r = self.cli("screen", "--queue", "ui", check=False)
        self.assertEqual(r.returncode, orch.EXIT_LOCKED, r.stdout + r.stderr)
        wait_until(lambda: self.con.execute("SELECT heartbeat FROM screen_helper WHERE queue='ui'").fetchone()[0]
                   > first[0], timeout=15)
        self.assertEqual(self.stop_engine(p), 0)
        self.assertEqual(orch.screen_helper_states(self.con), [])
        with open(os.path.join(self.tmp, "logs", "screen-ui.log"), encoding="utf-8") as f:
            self.assertIn("screen helper for queue 'ui' started", f.read())


OWNER = r"""
import subprocess, sys, time
sys.path.insert(0, sys.argv[1])
import orch
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
job = orch.WinJob(child, kill_on_close=sys.argv[2] == "1")
print(child.pid, flush=True)
time.sleep(120)
"""


@unittest.skipUnless(WIN, "Job Objects are Windows only")
class TestWinJobKillOnClose(unittest.TestCase):

    def _owner_and_child(self, kill_on_close: bool):
        owner = subprocess.Popen([PY, "-c", OWNER, ROOT, "1" if kill_on_close else "0"],
                                 stdout=subprocess.PIPE, text=True)
        self.addCleanup(owner.stdout.close)
        self.addCleanup(lambda: owner.poll() is None and owner.kill())
        child = int(owner.stdout.readline())
        self.addCleanup(lambda: orch.pid_alive(child) and subprocess.run(
            ["taskkill", "/F", "/PID", str(child)], capture_output=True))
        self.assertTrue(orch.pid_alive(child))
        owner.kill()
        owner.wait(10)
        return child

    def test_child_dies_with_its_owner(self):
        child = self._owner_and_child(True)
        wait_until(lambda: not orch.pid_alive(child), timeout=10)

    def test_default_keeps_child_alive(self):
        child = self._owner_and_child(False)
        time.sleep(1)
        self.assertTrue(orch.pid_alive(child))


if __name__ == "__main__":
    unittest.main()
