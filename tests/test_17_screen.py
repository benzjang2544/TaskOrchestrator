"""Phase 2B: B1 schema v4, screen helper lock/heartbeat, ffmpeg lookup, session 0, WinJob kill_on_close;
B2 recording of failed runs (F4) with a fake ffmpeg."""
import os
import subprocess
import time
import unittest

from helpers import DBTestCase, ORCH_PY, PY, ROOT, py_cmd, wait_until

import orch

WIN = os.name == "nt"


class TestScreenHelper(DBTestCase):

    def test_migrates_v4_schema_adds_watchers_and_audit_indexes(self):
        path = f"{self.tmp}/v4.db"
        old = orch.sqlite3.connect(path)
        v4 = orch.SCHEMA[:orch.SCHEMA.index("CREATE TABLE IF NOT EXISTS screen_watcher")]
        old.executescript(v4 + "PRAGMA user_version=4;")
        old.execute("INSERT INTO web_audit(ts, email, action, target, result) VALUES('2026-11-28 10:00:00','a','run','j','#1')")
        old.commit()
        old.close()
        con = orch.connect(path)
        try:
            self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], 5)
            names = {r[0] for r in con.execute("SELECT name FROM sqlite_master")}
            self.assertLessEqual({"screen_watcher", "ix_web_audit_who", "ix_web_audit_ts"}, names)
            self.assertEqual(len(orch.list_web_audit(con)), 1)
            plan = " ".join(r[3] for r in con.execute(
                "EXPLAIN QUERY PLAN SELECT 1 FROM web_audit WHERE email='a' AND action='denied' AND ts>='x'"))
            self.assertIn("ix_web_audit_who", plan)
        finally:
            con.close()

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
            self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], orch.SCHEMA_VERSION)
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
        with open(os.path.join(self.tmp, "logs", "screen-ui.log"), encoding="utf-8") as f:  # pythonw has no console
            self.assertIn("not started: ORCH_FFMPEG", f.read())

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


# Stands in for ffmpeg.exe: writes the output file (last argument), notes its pid and argv in
# $FAKE_FFMPEG_STATE, and ends on 'q' from stdin (like ffmpeg) or when -t runs out.
FAKE_FFMPEG = r"""
import os, sys, threading, time
args = sys.argv[1:]
out = args[-1]
state = os.path.join(os.environ["FAKE_FFMPEG_STATE"], os.path.basename(out))
with open(state + ".args", "w") as f:
    f.write("\n".join(args))
with open(out, "wb") as f:
    f.write(b"fake mp4")
with open(state + ".pid", "w") as f:
    f.write(str(os.getpid()))

def on_stdin():
    if sys.stdin.buffer.read(1) == b"q":
        open(state + ".quit", "w").close()
        os._exit(0)
threading.Thread(target=on_stdin, daemon=True).start()
time.sleep(float(args[args.index("-t") + 1]) if "-t" in args else 3600)
"""


class VideoCase(DBTestCase):
    """Fake ffmpeg (Windows: a .bat running FAKE_FFMPEG) + a job on queue 'ui'."""

    def setUp(self):
        super().setUp()
        self.state = os.path.join(self.tmp, "fake-state")
        os.makedirs(self.state)
        script = os.path.join(self.tmp, "fake_ffmpeg.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write(FAKE_FFMPEG)
        self.ffmpeg = os.path.join(self.tmp, "ffmpeg.bat")
        with open(self.ffmpeg, "w", encoding="ascii") as f:
            f.write(f'@"{PY}" "{script}" %*\r\n')
        self._old_state = os.environ.get("FAKE_FFMPEG_STATE")
        os.environ["FAKE_FFMPEG_STATE"] = self.state
        self.videos = orch.videos_dir()
        orch.create_job(self.con, "robot", "command", {"command": "x"}, queue="ui", max_retry=1, timeout_sec=600)

    def tearDown(self):
        for name in os.listdir(self.state):  # no fake ffmpeg may outlive a test
            if name.endswith(".pid"):
                with open(os.path.join(self.state, name)) as f:
                    pid = int(f.read())
                if orch.pid_alive(pid):
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
        if self._old_state is None:
            os.environ.pop("FAKE_FFMPEG_STATE", None)
        else:
            os.environ["FAKE_FFMPEG_STATE"] = self._old_state
        super().tearDown()

    def running_run(self) -> int:
        """A run of 'robot' claimed as Running (what an engine does), without an engine."""
        rid, _ = orch.enqueue(self.con, "robot")
        self.assertEqual(orch.claim_next(self.con, "ui")["id"], rid)
        return rid

    def fake(self, rid, n=1, ext=".pid"):
        return os.path.join(self.state, f"run-{rid}-{n}.rec.mp4{ext}")

    def fake_pid(self, rid, n=1) -> int:
        path = wait_until(lambda: os.path.exists(self.fake(rid, n)) and self.fake(rid, n), timeout=15)
        with open(path) as f:
            return int(f.read())

    @staticmethod
    def read(path) -> str:
        with open(path) as f:
            return f.read()

    def videos_of(self, rid) -> list[str]:
        return [os.path.basename(p) for r, _n, _rec, p in orch.video_files() if r == rid]

    def log_lines(self, rid) -> list[str]:
        return [l["message"] for l in orch.get_logs(self.con, rid)]


class TestVideoFiles(VideoCase):
    """settle/expire on files alone (no ffmpeg), any OS."""

    def _file(self, name, age_days=0.0):
        os.makedirs(self.videos, exist_ok=True)
        path = os.path.join(self.videos, name)
        with open(path, "wb") as f:
            f.write(b"x")
        t = time.time() - age_days * 86400
        os.utime(path, (t, t))
        return path

    def test_command_and_length(self):
        cmd = orch.video_command("ffmpeg.exe", r"C:\v\run-1-1.rec.mp4", orch.video_seconds(600))
        self.assertEqual(cmd[0], "ffmpeg.exe")
        self.assertEqual(cmd[-1], r"C:\v\run-1-1.rec.mp4")
        # the options that keep a killed recording playable (checked with a real ffmpeg 9.1, design 9.12)
        for a, b in (("-f", "gdigrab"), ("-i", "desktop"), ("-t", "660"), ("-framerate", "5"),
                     ("-tune", "zerolatency"), ("-g", "50"), ("-frag_duration", "1000000"), ("-flush_packets", "1"),
                     ("-movflags", "+empty_moov+default_base_moof"), ("-pix_fmt", "yuv420p")):
            self.assertEqual(cmd[cmd.index(a) + 1], b)
        self.assertEqual(orch.video_seconds(0), orch.VIDEO_NO_TIMEOUT_SEC + 60)  # timeout 0 = unlimited: capped
        self.assertEqual(orch.video_seconds(None), orch.VIDEO_NO_TIMEOUT_SEC + 60)

    def test_video_days(self):
        self.addCleanup(os.environ.pop, "ORCH_VIDEO_DAYS", None)
        os.environ.pop("ORCH_VIDEO_DAYS", None)
        self.assertEqual(orch.video_days(), 7)
        os.environ["ORCH_VIDEO_DAYS"] = "30"
        self.assertEqual(orch.video_days(), 30)
        for bad in ("0", "-1", "7d", "1.5"):
            os.environ["ORCH_VIDEO_DAYS"] = bad
            with self.assertRaisesRegex(orch.OrchError, "ORCH_VIDEO_DAYS"):
                orch.video_days()

    def test_settle_keeps_failed_and_dead_only(self):
        def run(queue, status):
            return self.con.execute("INSERT INTO job_run(job_id, job_name, queue, status) VALUES(1, 'robot', ?, ?)",
                                    (queue, status)).lastrowid
        rids = {}
        for status in ("Failed", "Dead", "Succeeded", "Cancelled", "Skipped", "Pending", "Running"):
            rids[status] = run("ui", status)
            self._file(f"run-{rids[status]}-1.rec.mp4")
        # another queue whose helper is gone (uninstalled, -Screen dropped): its files are decided too
        other_done, other_dead, other_running = run("q2", "Succeeded"), run("q2", "Dead"), run("q2", "Running")
        for rid in (other_done, other_dead, other_running):
            self._file(f"run-{rid}-1.rec.mp4")
        self._file("run-999-1.rec.mp4")  # run pruned
        self._file("notes.txt")
        orch.settle_videos(self.con)
        self.assertEqual(self.videos_of(rids["Failed"]), [f"run-{rids['Failed']}-1.mp4"])
        self.assertEqual(self.videos_of(rids["Dead"]), [f"run-{rids['Dead']}-1.mp4"])
        for status in ("Succeeded", "Cancelled", "Skipped", "Pending"):
            self.assertEqual(self.videos_of(rids[status]), [], status)
        self.assertEqual(self.videos_of(rids["Running"]), [f"run-{rids['Running']}-1.rec.mp4"])
        self.assertEqual(self.videos_of(other_done), [])
        self.assertEqual(self.videos_of(other_dead), [f"run-{other_dead}-1.mp4"])
        self.assertEqual(self.videos_of(other_running), [f"run-{other_running}-1.rec.mp4"])  # being recorded
        self.assertEqual(self.videos_of(999), [])
        self.assertTrue(os.path.exists(os.path.join(self.videos, "notes.txt")))
        self.assertIn(f"screen recording kept: run-{rids['Dead']}-1.mp4", self.log_lines(rids["Dead"]))
        orch.settle_videos(self.con)  # idempotent: kept files are not logged again
        self.assertEqual(sum("screen recording kept" in m for m in self.log_lines(rids["Dead"])), 1)

    def test_expire_by_age_and_pruned_run(self):
        rid = self.running_run()
        self.con.execute("UPDATE job_run SET status='Dead' WHERE id=?", (rid,))
        old = self._file(f"run-{rid}-1.mp4", age_days=8)
        fresh = self._file(f"run-{rid}-2.mp4", age_days=6)
        orphan = self._file("run-999-1.mp4")
        running = self.running_run()
        recording = self._file(f"run-{running}-1.rec.mp4", age_days=30)  # still being recorded: never expired
        stale_rec = self._file("run-998-1.rec.mp4", age_days=8)  # undecided and older than the retention
        self.assertEqual(orch.expire_videos(self.con, 7), 3)
        self.assertEqual([os.path.exists(p) for p in (old, fresh, orphan, recording, stale_rec)],
                         [False, True, False, True, False])
        self.assertEqual(orch.expire_videos(self.con, 7), 0)

    def test_parts_sort_numerically(self):
        for n in (10, 2, 1):
            self._file(f"run-5-{n}.mp4")
        self.assertEqual([n for _r, n, _rec, _p in orch.video_files()], [1, 2, 10])


@unittest.skipUnless(WIN, "screen recording is Windows only")
class TestScreenRecorder(VideoCase):
    """ScreenRecorder.tick() driven in-process; run statuses changed with the engine's own functions."""

    def recorder(self):
        rec = orch.ScreenRecorder(self.con, "ui", self.ffmpeg)
        self.addCleanup(rec.stop)
        return rec

    def test_keeps_only_failed_and_dead(self):
        rec = self.recorder()
        endings = {
            "Failed": lambda rid: orch.finalize(self.con, rid, "exited", 1),  # attempt 1 of max_retry 1: retried
            "Dead": lambda rid: orch.finalize(self.con, rid, "timeout", None, "timeout after 600s"),
            "Succeeded": lambda rid: orch.finalize(self.con, rid, "exited", 0),
            "Cancelled": lambda rid: orch.finalize(self.con, rid, "cancelled"),
            "Pending": lambda rid: orch.requeue(self.con, rid, "engine shut down while running"),
        }
        for expected, end in endings.items():
            with self.subTest(expected):
                if expected == "Dead":
                    self.con.execute("UPDATE job_def SET max_retry=0")
                rid = self.running_run()
                rec.tick()
                pid = self.fake_pid(rid)
                self.assertEqual(self.videos_of(rid), [f"run-{rid}-1.rec.mp4"])
                with open(self.fake(rid, ext=".args")) as f:
                    self.assertIn("660", f.read().split("\n"))  # -t = timeout 600 + 60
                end(rid)
                self.assertEqual(orch.get_run(self.con, rid)["status"], expected)
                rec.tick()
                self.assertTrue(os.path.exists(self.fake(rid, ext=".quit")), "stopped with 'q', not killed")
                wait_until(lambda: not orch.pid_alive(pid))
                kept = expected in ("Failed", "Dead")
                self.assertEqual(self.videos_of(rid), [f"run-{rid}-1.mp4"] if kept else [])
                self.assertEqual(any("screen recording kept" in m for m in self.log_lines(rid)), kept)
                for r in orch.list_runs(self.con, status="Pending"):  # the retry of 'Failed', requeued runs
                    orch.cancel_run(self.con, r["id"])

    def test_restarted_helper_records_a_new_part(self):
        rid = self.running_run()
        first = self.recorder()
        first.tick()
        self.fake_pid(rid, 1)
        first.stop()  # helper stopped while the run goes on: the part stays undecided
        self.assertEqual(self.videos_of(rid), [f"run-{rid}-1.rec.mp4"])
        second = self.recorder()
        second.tick()
        self.fake_pid(rid, 2)
        orch.finalize(self.con, rid, "exited", 1)
        second.tick()
        self.assertEqual(self.videos_of(rid), [f"run-{rid}-1.mp4", f"run-{rid}-2.mp4"])
        self.assertEqual(sum("screen recording kept" in m for m in self.log_lines(rid)), 2)

    def test_low_disk_skips_with_one_warning(self):
        self.addCleanup(setattr, orch, "VIDEO_MIN_FREE_MB", orch.VIDEO_MIN_FREE_MB)
        orch.VIDEO_MIN_FREE_MB = 10 ** 12
        rid = self.running_run()
        rec = self.recorder()
        rec.tick()
        rec.tick()
        self.assertIsNone(rec.ff)
        self.assertEqual(self.videos_of(rid), [])
        self.assertEqual(sum("screen recording skipped" in m for m in self.log_lines(rid)), 1)

    def test_ffmpeg_outside_a_job_object_is_killed(self):
        # without the kill-on-close Job Object ffmpeg would outlive a dead helper: refuse to run it at all
        from unittest import mock
        rid = self.running_run()
        rec = self.recorder()
        with mock.patch.object(orch, "WinJob", side_effect=OSError(5, "access denied")):
            rec.tick()
        self.assertIsNone(rec.ff)
        time.sleep(1)
        pid_file = self.fake(rid, ext=".pid")
        if os.path.exists(pid_file):  # it may not even have got that far
            self.assertFalse(orch.pid_alive(int(self.read(pid_file))))
        live = orch.LiveView(self.con, "ui", self.ffmpeg)
        orch.acquire_screen_helper(self.con, "ui", "host-a", os.getpid())
        self.con.execute("UPDATE screen_helper SET watch_until='2999-01-01 00:00:00'")
        with mock.patch.object(orch, "WinJob", side_effect=OSError(5, "access denied")):
            live.tick()
        self.assertIsNone(live.ff)

    def test_low_disk_while_recording_stops_and_keeps_what_was_recorded(self):
        rid = self.running_run()
        rec = self.recorder()
        rec.tick()
        pid = self.fake_pid(rid)
        self.addCleanup(setattr, orch, "VIDEO_MIN_FREE_MB", orch.VIDEO_MIN_FREE_MB)
        orch.VIDEO_MIN_FREE_MB = 10 ** 12  # the disk filled up during the job
        rec.tick()
        rec.tick()
        self.assertIsNone(rec.ff)
        wait_until(lambda: not orch.pid_alive(pid))
        self.assertTrue(os.path.exists(self.fake(rid, ext=".quit")), "stopped with 'q': the file is complete")
        self.assertEqual(sum("screen recording stopped" in m for m in self.log_lines(rid)), 1)
        orch.finalize(self.con, rid, "exited", 1)
        rec.tick()
        self.assertEqual(self.videos_of(rid), [f"run-{rid}-1.mp4"])  # the part before the stop is kept

    def test_failing_ffmpeg_is_not_restarted(self):
        starts = os.path.join(self.state, "starts.txt")
        self.ffmpeg = os.path.join(self.tmp, "broken_ffmpeg.bat")  # e.g. gdigrab cannot open the desktop
        with open(self.ffmpeg, "w", encoding="ascii") as f:
            f.write(f'@echo start>>"{starts}"\r\n@exit /b 1\r\n')
        rid = self.running_run()
        rec = self.recorder()
        rec.tick()
        wait_until(lambda: rec.ff.exited() is not None)
        for _ in range(3):
            rec.tick()
        self.assertIsNone(rec.ff)
        with open(starts) as f:
            self.assertEqual(f.read().split(), ["start"])  # once per run, not every tick
        orch.finalize(self.con, rid, "exited", 1)
        rec.tick()
        self.assertEqual(self.videos_of(rid), [])


class TestScreenWatch(DBTestCase):
    """F5 screen_watch: operator only, keeps watch_until 30 s ahead, one audit row per viewing."""

    def setUp(self):
        super().setUp()
        orch.set_web_user(self.con, "op@example.com", "operator")
        orch.acquire_screen_helper(self.con, "ui", "host-a", os.getpid())

    def watch_until(self):
        return self.con.execute("SELECT watch_until FROM screen_helper WHERE queue='ui'").fetchone()[0]

    def screen_audits(self):
        return [a for a in orch.list_web_audit(self.con) if a["action"] == "screen"]

    def test_operator_extends_and_audits_once_per_viewing(self):
        state = orch.screen_watch(self.con, "ui", "op@example.com")
        self.assertEqual(state, {"helper_running": True, "job_running": False})
        until = orch.parse_ts(self.watch_until())
        self.assertAlmostEqual((until - orch.now_dt()).total_seconds(), 30, delta=2)
        for _ in range(3):  # the page asks every 2 s: same viewing
            orch.screen_watch(self.con, "ui", "op@example.com")
        self.assertEqual(len(self.screen_audits()), 1)
        self.assertEqual(self.screen_audits()[0]["email"], "op@example.com")
        self.con.execute("UPDATE web_audit SET ts='2000-01-01 00:00:00'")  # watching on, minutes after its row
        orch.screen_watch(self.con, "ui", "op@example.com")
        self.assertEqual(len(self.screen_audits()), 1)  # still the same viewing: no row every 30 s
        self.con.execute("UPDATE screen_watcher SET until='2000-01-01 00:00:00'")  # the viewing ended
        orch.screen_watch(self.con, "ui", "op@example.com")
        self.assertEqual(len(self.screen_audits()), 2)
        self.assertTrue(orch.screen_helper_states(self.con)[0]["watching"])

    def test_each_operator_watching_is_audited(self):
        orch.set_web_user(self.con, "op2@example.com", "operator")
        orch.screen_watch(self.con, "ui", "op@example.com")
        orch.screen_watch(self.con, "ui", "op2@example.com")  # joins while the first watch is still on
        orch.screen_watch(self.con, "ui", "op@example.com")
        orch.screen_watch(self.con, "ui", "op2@example.com")
        self.assertEqual(sorted(a["email"] for a in self.screen_audits()), ["op2@example.com", "op@example.com"])
        self.con.execute("UPDATE screen_watcher SET until='2000-01-01 00:00:00' WHERE email='op@example.com'")
        orch.screen_watch(self.con, "ui", "op@example.com")  # came back after leaving: a new viewing
        self.assertEqual(len(self.screen_audits()), 3)

    def test_viewer_is_denied_and_audited(self):
        with self.assertRaisesRegex(orch.OrchError, "operator role required"):
            orch.screen_watch(self.con, "ui", "someone@example.com")
        self.assertIsNone(self.watch_until())
        denied = orch.list_web_audit(self.con)[0]
        self.assertEqual((denied["action"], denied["target"]), ("denied", "ui"))
        self.assertEqual(self.screen_audits(), [])

    def test_queue_without_helper(self):
        self.assertEqual(orch.screen_watch(self.con, "other", "op@example.com"),
                         {"helper_running": False, "job_running": False})
        self.assertEqual(self.screen_audits(), [])  # nothing to look at


@unittest.skipUnless(WIN, "screen capture is Windows only")
class TestLiveView(VideoCase):
    """LiveView.tick() in-process with the fake ffmpeg."""

    def setUp(self):
        super().setUp()
        orch.set_web_user(self.con, "op@example.com", "operator")
        orch.acquire_screen_helper(self.con, "ui", "host-a", os.getpid())
        self.image = orch.live_image_path("ui")
        self.live = orch.LiveView(self.con, "ui", self.ffmpeg)
        self.addCleanup(self.live.stop)

    def fake_live_pid(self):
        path = os.path.join(self.state, "ui.jpg.pid")
        wait_until(lambda: os.path.exists(path), timeout=15)
        with open(path) as f:
            return int(f.read())

    def test_on_only_while_watched_and_a_job_runs(self):
        orch.screen_watch(self.con, "ui", "op@example.com")
        self.live.tick()
        self.assertIsNone(self.live.ff, "no Running run: nothing to show")
        rid = self.running_run()
        self.live.tick()
        pid = self.fake_live_pid()
        self.assertTrue(os.path.exists(self.image))
        with open(os.path.join(self.state, "ui.jpg.args")) as f:
            args = f.read().split("\n")
        self.assertEqual(args[args.index("-update") + 1], "1")
        self.assertEqual(args[-1], self.image)
        orch.finalize(self.con, rid, "exited", 0)  # the job ends before the watch does: off at once
        self.live.tick()
        self.assertIsNone(self.live.ff)
        wait_until(lambda: not orch.pid_alive(pid))
        self.assertTrue(os.path.exists(os.path.join(self.state, "ui.jpg.quit")))
        self.assertFalse(os.path.exists(self.image))

    def test_off_when_nobody_watches_any_more(self):
        self.running_run()
        self.con.execute("UPDATE screen_helper SET watch_until=?", (orch.add_seconds(orch.now_str(), 2),))
        self.live.tick()
        pid = self.fake_live_pid()
        self.live.tick()
        self.assertIsNotNone(self.live.ff)  # still watched
        wait_until(lambda: (self.live.tick(), self.live.ff is None)[1], timeout=10)  # ~2 s, not the full 30 s
        wait_until(lambda: not orch.pid_alive(pid))
        self.assertFalse(os.path.exists(self.image))

    def test_no_watch_no_ffmpeg_and_leftover_image_removed(self):
        self.running_run()
        os.makedirs(orch.screen_dir(), exist_ok=True)
        with open(self.image, "wb") as f:
            f.write(b"old frame of a helper that died")
        self.live.tick()
        self.assertIsNone(self.live.ff)
        self.assertFalse(os.path.exists(self.image))

    def test_failing_ffmpeg_waits_before_retrying(self):
        starts = os.path.join(self.state, "starts.txt")
        broken = os.path.join(self.tmp, "broken_ffmpeg.bat")
        with open(broken, "w", encoding="ascii") as f:
            f.write(f'@echo start>>"{starts}"\r\n@exit /b 1\r\n')
        self.live.ffmpeg = broken
        self.running_run()
        orch.screen_watch(self.con, "ui", "op@example.com")
        self.live.tick()
        wait_until(lambda: self.live.ff.exited() is not None)
        for _ in range(3):
            self.live.tick()
        with open(starts) as f:
            self.assertEqual(f.read().split(), ["start"])
        self.live.retry_at = 0  # LIVE_RETRY_SEC later
        self.live.tick()
        wait_until(lambda: self.read(starts).split() == ["start", "start"])


@unittest.skipUnless(WIN, "screen recording is Windows only")
class TestScreenHelperProcess(VideoCase):
    """`orch.py screen` as a real process: ffmpeg dies with it; with a real engine a Dead run keeps its video."""

    def start_helper(self):
        env = dict(os.environ, ORCH_DB=self.db, ORCH_FFMPEG=self.ffmpeg, PYTHONIOENCODING="utf-8")
        p = subprocess.Popen([PY, ORCH_PY, "screen", "--queue", "ui", "--poll", "0.2"], env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        self._engines.append(p)
        return p

    def test_ffmpeg_dies_with_a_killed_helper_and_the_next_helper_decides(self):
        rid = self.running_run()
        helper = self.start_helper()
        pid = self.fake_pid(rid)
        helper.kill()  # TerminateProcess: no cleanup code runs in the helper
        helper.wait(10)
        wait_until(lambda: not orch.pid_alive(pid), timeout=10)
        self.assertFalse(os.path.exists(self.fake(rid, ext=".quit")))
        orch.finalize(self.con, rid, "exited", 1)
        helper = self.start_helper()
        wait_until(lambda: self.videos_of(rid) == [f"run-{rid}-1.mp4"], timeout=15)
        self.assertEqual(self.stop_engine(helper), 0)

    def test_engine_run_dead_keeps_video_succeeded_does_not(self):
        orch.update_job(self.con, "robot", params={"command": py_cmd("import time, sys; time.sleep(2); sys.exit(1)")},
                        max_retry=0, priority=9)
        orch.create_job(self.con, "ok", "command", {"command": py_cmd("import time; time.sleep(2)")}, queue="ui")
        bad, _ = orch.enqueue(self.con, "robot")
        good, _ = orch.enqueue(self.con, "ok")
        helper = self.start_helper()
        wait_until(lambda: orch.screen_helper_states(self.con), timeout=15)
        engine = self.start_engine("ui")
        wait_until(lambda: orch.get_run(self.con, good)["status"] == "Succeeded", timeout=30)
        self.assertEqual(orch.get_run(self.con, bad)["status"], "Dead")
        wait_until(lambda: self.videos_of(good) == [] and self.videos_of(bad) == [f"run-{bad}-1.mp4"], timeout=15)
        self.assertTrue(os.path.exists(self.fake(good, ext=".pid")), "the succeeded run was recorded, then deleted")
        self.assertIn(f"screen recording kept: run-{bad}-1.mp4", self.log_lines(bad))
        self.assertEqual(self.stop_engine(engine), 0)
        self.assertEqual(self.stop_engine(helper), 0)

    def test_helper_serves_the_live_view_and_cleans_up_on_stop(self):
        orch.set_web_user(self.con, "op@example.com", "operator")
        rid = self.running_run()
        helper = self.start_helper()
        wait_until(lambda: orch.screen_helper_states(self.con), timeout=15)
        orch.screen_watch(self.con, "ui", "op@example.com")
        image = orch.live_image_path("ui")
        wait_until(lambda: os.path.exists(image), timeout=15)
        pid_file = os.path.join(self.state, "ui.jpg.pid")
        live_pid = int(wait_until(lambda: os.path.exists(pid_file) and self.read(pid_file)))
        self.assertEqual(self.stop_engine(helper), 0)
        self.assertFalse(orch.pid_alive(live_pid))
        self.assertFalse(os.path.exists(image))
        self.assertEqual(self.videos_of(rid), [f"run-{rid}-1.rec.mp4"])  # run still Running: undecided


if __name__ == "__main__":
    unittest.main()
