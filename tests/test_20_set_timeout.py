"""tools/set_timeout.py: change timeout_sec of many jobs at once."""
import os
import subprocess

from helpers import DBTestCase, PY, ROOT, orch

TOOL_PY = os.path.join(ROOT, "tools", "set_timeout.py")


class TestSetTimeout(DBTestCase):
    def _timeouts(self):
        return {j["name"]: j["timeout_sec"] for j in orch.list_jobs(self.con)}

    def _run(self, *args):
        env = dict(os.environ, ORCH_DB=self.db, PYTHONIOENCODING="utf-8")
        return subprocess.run([PY, TOOL_PY, *args], capture_output=True, text=True, encoding="utf-8",
                              env=env, timeout=60)

    def test_only_given_queue_and_schedule_kept(self):
        orch.create_job(self.con, name="งานไทย", job_type="command", queue="ui", params={"command": "echo 1"},
                        schedules=["cron: 0 1 * * *"])
        orch.create_job(self.con, name="b", job_type="command", queue="ui", params={"command": "echo 2"})
        orch.create_job(self.con, name="c", job_type="command", queue="default", params={"command": "echo 3"})
        next_before = orch.get_job(self.con, "งานไทย")["next_run_at"]
        r = self._run("18000", "--queue", "ui")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("งานไทย (queue ui): timeout 3600 -> 18000 s", r.stdout)
        self.assertEqual(self._timeouts(), {"งานไทย": 18000, "b": 18000, "c": 3600})
        self.assertEqual(orch.get_job(self.con, "งานไทย")["next_run_at"], next_before)

    def test_all(self):
        orch.create_job(self.con, name="a", job_type="command", queue="ui", params={"command": "echo 1"})
        orch.create_job(self.con, name="c", job_type="command", queue="default", params={"command": "echo 3"})
        r = self._run("0", "--all")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self._timeouts(), {"a": 0, "c": 0})

    def test_negative_refused(self):
        orch.create_job(self.con, name="a", job_type="command", queue="ui", params={"command": "echo 1"})
        r = self._run("-5", "--queue", "ui")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self._timeouts(), {"a": 3600})

    def test_missing_db_not_created(self):
        missing = os.path.join(self.tmp, "nope", "orch.db")
        r = self._run("18000", "--all", "--db", missing)
        self.assertEqual(r.returncode, 2)
        self.assertFalse(os.path.exists(missing))
