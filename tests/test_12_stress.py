"""SPEC §11 risk: SQLite lock contention with several engines + GUI-like reader + CLI writers + the web
+ a screen helper.

Slow (~40 s): runs only with ORCH_STRESS=1 (Windows: the screen helper needs it). ORCH_STRESS_SECONDS changes
the load duration (default 30). The web side (Phase 2 S5) is a separate `orch.py web --no-auth` process polled
like a browser tab, plus an in-process access-mode server where an operator (test JWT) queues runs, cancels
them and watches the live view. Queue 'ui' (Phase 2B) has its own engine and `orch.py screen` with the fake
ffmpeg of test_17_screen: a job failing every 2 s (videos kept) and one succeeding every second (deleted).
"""
import glob
import json
import os
import socket
import subprocess
import threading
import time
import unittest
import urllib.error
import urllib.request

from helpers import DBTestCase, ORCH_PY, PY, orch, wait_until

QUEUES = ("q1", "q2", "q3")
UI = "ui"
NOISY_LINES = 3000
BAD_LOG_MARKERS = ("database is locked", "worker error", "scheduler tick failed", "engine error", "Traceback")
WEB_BAD_MARKERS = ("database is locked", "Traceback", " 500 ")
SCREEN_BAD_MARKERS = ("database is locked", "Traceback", "recording failed", "cannot ")
OP = "op@example.com"
PARKED = "parked"  # a queue without an engine: web runs queued there stay Pending until the web cancels them


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _http(url, method="GET", headers=None):
    r = urllib.request.Request(url, method=method, headers=headers or {}, data=b"" if method == "POST" else None)
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def _get_status(url, headers) -> int:
    r = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            resp.read()
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code


@unittest.skipUnless(os.environ.get("ORCH_STRESS") == "1", "set ORCH_STRESS=1 to run the stress test")
@unittest.skipUnless(os.name == "nt", "the screen helper (Phase 2B) is Windows only")
class TestStress(DBTestCase):
    def start_screen_helper(self):
        """`orch.py screen --queue ui` with test_17's fake ffmpeg (a .bat running a Python script)."""
        from test_17_screen import FAKE_FFMPEG
        self.fake_state = os.path.join(self.tmp, "fake-state")
        os.makedirs(self.fake_state)
        script = os.path.join(self.tmp, "fake_ffmpeg.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write(FAKE_FFMPEG)
        bat = os.path.join(self.tmp, "ffmpeg.bat")
        with open(bat, "w", encoding="ascii") as f:
            f.write(f'@"{PY}" "{script}" %*\r\n')
        env = dict(os.environ, ORCH_DB=self.db, ORCH_FFMPEG=bat, FAKE_FFMPEG_STATE=self.fake_state,
                   PYTHONIOENCODING="utf-8")
        p = subprocess.Popen([PY, ORCH_PY, "screen", "--queue", UI, "--poll", "0.2"], env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        self._engines.append(p)
        wait_until(lambda: any(s["queue"] == UI and s["running"] for s in orch.screen_helper_states(self.con)),
                   timeout=20)
        return p

    def test_multi_engine_gui_cli_contention(self):
        seconds = float(os.environ.get("ORCH_STRESS_SECONDS", "30"))
        for q in QUEUES:
            orch.create_job(self.con, f"noisy-{q}", "python",
                            {"file": "-c", "args": [f"for i in range({NOISY_LINES}): print('line', i, 'ข้อความ')"]},
                            ["every: 1s"], queue=q, priority=5)
            orch.create_job(self.con, f"short-{q}", "python", {"file": "-c", "args": ["pass"]},
                            ["every: 1s"], queue=q, dedup_policy="allow", priority=3, remote_run=1)
            orch.create_job(self.con, f"chain-{q}", "python", {"file": "-c", "args": ["print('after')"]},
                            queue=q, after_job=f"noisy-{q}", priority=9)
        orch.create_job(self.con, "parked-job", "python", {"file": "-c", "args": ["pass"]}, queue=PARKED,
                        remote_run=1)
        orch.create_job(self.con, "fail-ui", "python",
                        {"file": "-c", "args": ["import sys, time; time.sleep(1); sys.exit(1)"]}, ["every: 2s"], queue=UI)
        orch.create_job(self.con, "ok-ui", "python", {"file": "-c", "args": ["import time; time.sleep(0.5)"]},
                        ["every: 1s"], queue=UI, dedup_policy="allow")
        orch.set_web_user(self.con, OP, "operator")
        engines = [self.start_engine(q) for q in QUEUES + (UI,)]
        helper = self.start_screen_helper()

        # The web as its own process, view-only, like the installed 'Orch Web' task but without login
        port = _free_port()
        out = open(os.path.join(self.tmp, "web-out.txt"), "wb")
        kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {}
        web_proc = subprocess.Popen([PY, ORCH_PY, "web", "--no-auth", "--port", str(port)], stdout=out,
                                    stderr=subprocess.STDOUT, env=dict(os.environ, ORCH_DB=self.db,
                                                                       PYTHONIOENCODING="utf-8"), **kw)
        out.close()
        self._engines.append(web_proc)  # tearDown kills it if the test fails early
        web_url = f"http://127.0.0.1:{port}"
        wait_until(lambda: _poll_ok(web_url), timeout=20)

        # An access-mode server in this process: an operator with a valid (test) JWT runs and cancels
        import orch_web
        from test_16_web_auth import AUD, TEAM, FakeKeys, make_jwt
        access = orch_web.make_server("127.0.0.1", 0, orch_web.AccessAuth(
            orch_web.AccessVerifier(TEAM, AUD, fetch_keys=FakeKeys())))
        threading.Thread(target=access.serve_forever, daemon=True).start()
        op_url = "http://127.0.0.1:%d" % access.server_address[1]
        op_headers = {"Cf-Access-Jwt-Assertion": make_jwt(email=OP, exp=int(time.time()) + 3600 + int(seconds) * 4),
                      "X-Orch-Request": "1"}

        stop = threading.Event()
        errors = []
        web_commands = {"run": 0, "cancel": 0}
        web_polls = [0]

        def gui_like_poller():  # what the GUI does every refresh, but 10x as often
            con = orch.connect()
            try:
                while not stop.is_set():
                    try:
                        runs = orch.list_runs(con, limit=200)
                        orch.engine_states(con)
                        orch.list_jobs(con)
                        if runs:
                            orch.get_logs(con, runs[0]["id"])
                    except Exception as e:
                        errors.append(f"poller: {e!r}")
                    stop.wait(0.2)
            finally:
                con.close()

        def cli_writer():
            env = dict(os.environ, ORCH_DB=self.db)
            i = 0
            while not stop.is_set():
                q = QUEUES[i % len(QUEUES)]
                for args in (["run", f"short-{q}"], ["pause", "--queue", q], ["resume", "--queue", q]):
                    r = subprocess.run([PY, ORCH_PY, *args], capture_output=True, text=True, env=env, timeout=60)
                    if r.returncode != 0:
                        errors.append(f"cli {args}: {r.stderr.strip()}")
                i += 1
                stop.wait(0.5)

        def web_tab():  # a browser tab on the web: /api/state every 3 s in real life, here every 0.2 s
            after = {}
            while not stop.is_set():
                try:
                    status, s = _http(f"{web_url}/api/state")
                    if status != 200:
                        errors.append(f"web state: {status} {s}")
                    else:
                        web_polls[0] += 1
                        for r in s["active"][:1] + s["recent"][:1]:
                            st, d = _http(f"{web_url}/api/runs/{r['id']}/logs?after={after.get(r['id'], 0)}")
                            if st != 200:
                                errors.append(f"web logs: {st} {d}")
                            elif d["lines"]:
                                after[r["id"]] = d["lines"][-1]["id"]
                except Exception as e:
                    errors.append(f"web tab: {e!r}")
                stop.wait(0.2)

        def web_operator():  # an operator: run now on the busy queues, then queue + cancel on the parked one
            i = 0
            while not stop.is_set():
                try:
                    q = QUEUES[i % len(QUEUES)]
                    status, d = _http(f"{op_url}/api/jobs/short-{q}/run", "POST", op_headers)
                    if status != 200:
                        errors.append(f"web run {q}: {status} {d}")
                    else:
                        web_commands["run"] += 1
                    status, d = _http(f"{op_url}/api/jobs/parked-job/run", "POST", op_headers)
                    if status != 200:
                        errors.append(f"web run parked: {status} {d}")
                        continue
                    web_commands["run"] += 1
                    status, c = _http(f"{op_url}/api/runs/{d['run_id']}/cancel", "POST", op_headers)
                    if status != 200:
                        errors.append(f"web cancel: {status} {c}")
                    else:
                        web_commands["cancel"] += 1
                except Exception as e:
                    errors.append(f"web operator: {e!r}")
                i += 1
                stop.wait(0.5)

        live = {}

        def live_watcher():  # an operator watching the live view of 'ui' (the page asks every 2 s; here 0.5 s)
            while not stop.is_set():
                try:
                    status = _get_status(f"{op_url}/api/screen/{UI}", op_headers)
                    live[status] = live.get(status, 0) + 1
                    if status not in (200, 204):
                        errors.append(f"live view: {status}")
                except Exception as e:
                    errors.append(f"live view: {e!r}")
                stop.wait(0.5)

        threads = [threading.Thread(target=f) for f in (gui_like_poller, cli_writer, web_tab, web_operator, live_watcher)]
        for t in threads:
            t.start()
        time.sleep(seconds)
        stop.set()
        for t in threads:
            t.join(60)
        access.shutdown()
        access.server_close()
        web_proc.kill()
        web_proc.wait(30)
        for q in QUEUES:
            orch.set_paused(self.con, q, False)
        for e in engines:
            self.assertEqual(self.stop_engine(e, timeout=60), 0, self.engine_output(e))
        # the helper decides the last recordings (the requeued 'ui' run's file is deleted), then stops
        wait_until(lambda: not any(rec for _r, _n, rec, _p in orch.video_files()), timeout=20)
        self.assertEqual(self.stop_engine(helper, timeout=60), 0)

        self.assertEqual(errors, [])
        # the screen helper: videos only for Dead runs, nothing undecided or left running, a quiet log
        kept = orch.kept_videos()
        ui_runs = {r["id"]: r for r in orch.list_runs(self.con, queue=UI, limit=100000)}
        self.assertEqual({ui_runs[rid]["status"] for rid in kept}, {"Dead"}, kept)
        self.assertGreater(len(kept), 3)
        for rid in kept:
            self.assertIn(f"screen recording kept: run-{rid}-1.mp4",
                          [l["message"] for l in orch.get_logs(self.con, rid)])
        self.assertGreater(len([r for r in ui_runs.values() if r["status"] == "Succeeded"]), 5)
        self.assertGreater(live.get(200, 0), 0, live)  # some frames reached the operator
        self.assertGreater(sum(a["action"] == "screen" for a in orch.list_web_audit(self.con, limit=100000)), 0)
        self.assertFalse(os.path.exists(orch.live_image_path(UI)))
        for name in os.listdir(self.fake_state):
            if name.endswith(".pid"):
                with open(os.path.join(self.fake_state, name)) as f:
                    self.assertFalse(orch.pid_alive(int(f.read())), f"fake ffmpeg {name} still running")
        with open(os.path.join(self.tmp, "logs", f"screen-{UI}.log"), encoding="utf-8", errors="replace") as f:
            text = f.read()
        for marker in SCREEN_BAD_MARKERS:
            self.assertNotIn(marker, text, f"{marker!r} in screen-{UI}.log")
        # the web: busy, consistent with the audit log, and quiet in its own log
        self.assertGreater(web_polls[0], 20)
        self.assertGreater(web_commands["run"], 10)
        audit = orch.list_web_audit(self.con, limit=100000)
        self.assertEqual(sum(a["action"] == "run" for a in audit), web_commands["run"])
        self.assertEqual(sum(a["action"] == "cancel" for a in audit), web_commands["cancel"])
        self.assertEqual(sum(a["action"] == "denied" for a in audit), 0)
        parked = orch.list_runs(self.con, queue=PARKED, limit=100000)
        self.assertEqual({r["status"] for r in parked}, {"Cancelled"})
        self.assertEqual(len(parked), web_commands["cancel"])
        # web runs on the busy queues: done, or still waiting when the engines were stopped (graceful stop requeues)
        web_runs = dict(self.con.execute("SELECT status, COUNT(*) FROM job_run WHERE trigger='web' AND queue<>?"
                                         " GROUP BY status", (PARKED,)).fetchall())
        self.assertLessEqual(set(web_runs), {"Succeeded", "Pending"}, web_runs)
        self.assertGreater(web_runs.get("Succeeded", 0), 5, web_runs)
        with open(os.path.join(self.tmp, "logs", "web.log"), encoding="utf-8", errors="replace") as f:
            text = f.read()
        for marker in WEB_BAD_MARKERS:
            self.assertNotIn(marker, text, f"{marker!r} in web.log")
        for path in glob.glob(os.path.join(self.tmp, "logs", "engine-*.log")):
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
            for marker in BAD_LOG_MARKERS:
                self.assertNotIn(marker, text, f"{marker!r} in {os.path.basename(path)}")
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM job_run WHERE status='Running'").fetchone()[0], 0)

        for q in QUEUES + (UI,):
            done = self.con.execute(
                "SELECT * FROM job_run WHERE queue=? AND started_at IS NOT NULL AND finished_at IS NOT NULL"
                " ORDER BY started_at, id", (q,)).fetchall()
            self.assertGreater(len([r for r in done if r["status"] == "Succeeded"]), 5 if q == UI else 10, q)
            self.assertEqual({r["status"] for r in done} - {"Succeeded", "Dead" if q == UI else "Succeeded"}, set(), q)
            # serial: never two runs of one queue at once. Timestamps have 1 s resolution, so order
            # exactly by run_log ids (a single autoincrement sequence shared by all writers). A span runs from
            # run_job's "run #N of ..." line to finalize's "finished: ..." line: lines logged while still Pending
            # ("queued from web by ...") or after the end ("screen recording kept", by the helper) don't count.
            span = {}
            for r in done:
                logs = [l for l in orch.get_logs(self.con, r["id"]) if l["level"] != "OUT"]
                start = next(i for i, l in enumerate(logs) if l["message"].startswith(f"run #{r['id']} of "))
                end = next(i for i, l in enumerate(logs) if l["message"].startswith("finished: "))
                ids = [l["id"] for l in logs[start:end + 1]]
                span[r["id"]] = (min(ids), max(ids))
            done = sorted(done, key=lambda r: span[r["id"]][0])
            for prev, cur in zip(done, done[1:]):
                if span[cur["id"]][0] < span[prev["id"]][1]:
                    detail = []
                    for r in (prev, cur):
                        logs = orch.get_logs(self.con, r["id"])
                        detail.append(f"{dict(r)}\n  logs: {[(l['ts'], l['level'], l['message'][:60]) for l in logs if l['level'] != 'OUT']}")
                    self.fail(f"{q}: runs overlap\n" + "\n".join(detail))
            if q == UI:
                continue
            self.assertTrue(any(r["job_name"] == f"chain-{q}" for r in done), q)
            for r in done:
                if r["job_name"] == f"noisy-{q}":
                    n = self.con.execute("SELECT COUNT(*) FROM run_log WHERE run_id=? AND level='OUT'",
                                         (r["id"],)).fetchone()[0]
                    self.assertEqual(n, NOISY_LINES, f"run #{r['id']} lost output")


def _poll_ok(base) -> bool:
    try:
        return _http(f"{base}/api/state")[0] == 200
    except OSError:
        return False


if __name__ == "__main__":
    unittest.main()
