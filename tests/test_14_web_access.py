"""Phase 2 S1: schema v3, remote_run, web roles, web_enqueue/web_cancel + audit."""
from helpers import DBTestCase, orch

CMD = {"command": "echo hi"}
OP, VIEW = "op@example.com", "someone@example.com"


class TestWebAccess(DBTestCase):
    def setUp(self):
        super().setUp()
        orch.set_web_user(self.con, OP, "operator")

    def audit(self):
        return [(a["email"], a["action"], a["target"], a["result"])
                for a in reversed(orch.list_web_audit(self.con))]

    def test_migrates_v2_schema_keeps_rows(self):
        path = f"{self.tmp}/v2.db"
        old = orch.sqlite3.connect(path)
        v2 = orch.SCHEMA.replace(",\n    remote_run      INTEGER NOT NULL DEFAULT 0", "")
        v2 = v2[:v2.index("CREATE TABLE IF NOT EXISTS web_user")]
        old.executescript(v2 + "PRAGMA user_version=2;")
        old.execute("INSERT INTO job_def(name, job_type, params) VALUES('a', 'command', '{\"command\": \"x\"}')")
        old.execute("INSERT INTO job_run(job_id, job_name, queue, status) VALUES(1, 'a', 'default', 'Succeeded')")
        old.commit()
        old.close()
        con = orch.connect(path)
        try:
            self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], orch.SCHEMA_VERSION)
            self.assertEqual(orch.get_job(con, "a")["remote_run"], 0)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM job_run").fetchone()[0], 1)
            self.assertEqual(orch.list_web_users(con), [])
            orch.init_db(con)  # idempotent
        finally:
            con.close()

    def test_remote_run_field(self):
        self.assertEqual(orch.create_job(self.con, "a", "command", CMD)["remote_run"], 0)
        self.assertEqual(orch.update_job(self.con, "a", remote_run=True)["remote_run"], 1)
        self.assertEqual(orch.update_job(self.con, "a", priority=3)["remote_run"], 1)  # untouched stays
        self.assertEqual(orch.create_job(self.con, "b", "command", CMD, remote_run=1)["remote_run"], 1)

    def test_roles(self):
        self.assertEqual(orch.web_role(self.con, "OP@Example.com "), "operator")
        self.assertEqual(orch.web_role(self.con, VIEW), "viewer")  # not listed = viewer
        orch.set_web_user(self.con, OP, "viewer")
        self.assertEqual(orch.web_role(self.con, OP), "viewer")
        orch.delete_web_user(self.con, OP)
        self.assertEqual(orch.list_web_users(self.con), [])
        for bad in (("x", "operator"), ("a@b.c", "admin")):
            with self.assertRaises(orch.OrchError):
                orch.set_web_user(self.con, *bad)
        with self.assertRaises(orch.OrchError):
            orch.delete_web_user(self.con, OP)

    def test_web_enqueue_rules_and_audit(self):
        orch.create_job(self.con, "allowed", "command", CMD, remote_run=1)
        orch.create_job(self.con, "local", "command", CMD)
        orch.create_job(self.con, "off", "command", CMD, remote_run=1, enabled=0)
        for email, name in ((VIEW, "allowed"), (OP, "local"), (OP, "off"), (OP, "nope")):
            with self.assertRaises(orch.OrchError):
                orch.web_enqueue(self.con, name, email)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM job_run").fetchone()[0], 0)
        rid, status = orch.web_enqueue(self.con, "allowed", OP)
        rid2, status2 = orch.web_enqueue(self.con, "allowed", OP)  # bypasses dedup like manual
        self.assertEqual((status, status2), ("Pending", "Pending"))
        self.assertEqual(self.run_row(rid)["trigger"], "web")
        # who queued it is in web_audit only: run data is shown to every viewer
        self.assertEqual(orch.get_logs(self.con, rid)[0]["message"], "queued from web")
        a = self.audit()
        self.assertEqual([x[1] for x in a], ["denied"] * 4 + ["run", "run"])
        self.assertIn("operator role required", a[0][3])
        self.assertEqual(a[4], (OP, "run", "allowed", f"#{rid} Pending"))

    def test_web_cancel(self):
        orch.create_job(self.con, "local", "command", CMD)  # remote_run not needed to cancel
        rid, _ = orch.enqueue(self.con, "local")
        with self.assertRaises(orch.OrchError):
            orch.web_cancel(self.con, rid, VIEW)
        self.assertEqual(self.status(rid), "Pending")
        self.assertEqual(orch.web_cancel(self.con, rid, OP), "Cancelled")
        self.assertEqual(self.run_row(rid)["error"], "cancelled by web")  # the email stays in web_audit
        with self.assertRaises(orch.OrchError):
            orch.web_cancel(self.con, rid, OP)  # already finished
        rid2, _ = orch.enqueue(self.con, "local")
        self.con.execute("UPDATE job_run SET status='Running' WHERE id=?", (rid2,))
        self.assertEqual(orch.web_cancel(self.con, rid2, OP), "cancel requested")
        self.assertEqual(self.run_row(rid2)["cancel_requested"], 1)
        self.assertEqual([x[1] for x in self.audit()], ["denied", "cancel", "denied", "cancel"])
        for r in (rid, rid2):  # viewers read run logs: no operator email in them
            self.assertFalse([l for l in orch.get_logs(self.con, r) if OP in l["message"]])

    def test_errors_are_typed(self):
        orch.create_job(self.con, "x not found", "command", CMD, remote_run=1, enabled=False)
        rid, _ = orch.enqueue(self.con, "x not found", trigger="manual")
        cases = ((lambda: orch.web_enqueue(self.con, "x not found", VIEW), orch.PermissionDenied),
                 (lambda: orch.web_enqueue(self.con, "missing", OP), orch.NotFound),
                 (lambda: orch.web_cancel(self.con, 999, OP), orch.NotFound),
                 (lambda: orch.web_cancel(self.con, rid, VIEW), orch.PermissionDenied),
                 (lambda: orch.get_run(self.con, 999), orch.NotFound))
        for call, cls in cases:
            with self.assertRaises(cls):
                call()
        with self.assertRaises(orch.OrchError) as cm:  # disabled: a plain rule error, whatever the name says
            orch.web_enqueue(self.con, "x not found", OP)
        self.assertNotIsInstance(cm.exception, (orch.NotFound, orch.PermissionDenied))
        self.assertTrue(issubclass(orch.NotFound, orch.OrchError) and issubclass(orch.PermissionDenied, orch.OrchError))

    def test_repeated_denials_are_audited_once_a_minute(self):
        orch.create_job(self.con, "allowed", "command", CMD, remote_run=1)
        for _ in range(20):  # a script hammering run-now as a viewer
            with self.assertRaises(orch.PermissionDenied):
                orch.web_enqueue(self.con, "allowed", VIEW)
        self.assertEqual([x[1] for x in self.audit()], ["denied"])
        with self.assertRaises(orch.PermissionDenied):
            orch.web_cancel(self.con, 1, VIEW)  # another target: its own row
        self.assertEqual(len(self.audit()), 2)
        self.con.execute("UPDATE web_audit SET ts='2000-01-01 00:00:00'")  # a minute later: recorded again
        with self.assertRaises(orch.PermissionDenied):
            orch.web_enqueue(self.con, "allowed", VIEW)
        self.assertEqual(len(self.audit()), 3)

    def test_denials_with_new_targets_are_capped_per_email(self):
        for i in range(50):  # a viewer script trying a new job name each time
            with self.assertRaises(orch.PermissionDenied):
                orch.web_enqueue(self.con, f"guess-{i}", VIEW)
        self.assertEqual(len(self.audit()), orch.DENIED_AUDIT_MAX)
        orch.set_web_user(self.con, "other@example.com", "viewer")
        with self.assertRaises(orch.PermissionDenied):  # the cap is per email
            orch.web_enqueue(self.con, "guess-0", "other@example.com")
        self.assertEqual(len(self.audit()), orch.DENIED_AUDIT_MAX + 1)

    def test_audit_target_is_cut_to_a_bounded_length(self):
        with self.assertRaises(orch.PermissionDenied):
            orch.web_enqueue(self.con, "x" * 60000, VIEW)
        self.assertEqual(len(self.audit()[0][2]), orch.AUDIT_TARGET_MAX)

    def test_log_reads_are_limited_in_sql(self):
        orch.create_job(self.con, "a", "command", CMD)
        rid, _ = orch.enqueue(self.con, "a")
        for i in range(10):
            orch.add_log(self.con, rid, "OUT" if i % 2 else "INFO", f"line {i}")
        lines = orch.get_logs(self.con, rid, 0, output=False, limit=3)
        self.assertEqual([l["message"] for l in lines], ["line 0", "line 2", "line 4"])
        self.assertEqual(len(orch.get_logs(self.con, rid)), 10)

    def test_run_status_counts_for_the_overview(self):
        def run(status, finished):
            self.con.execute("INSERT INTO job_run(job_id, job_name, queue, status, finished_at) VALUES(1,'a','q',?,?)",
                             (status, finished))
        today, yesterday = "2026-11-28 09:00:00", "2026-11-27 23:59:59"
        for status, finished in (("Dead", today), ("Dead", today), ("Dead", yesterday), ("Succeeded", today),
                                 ("Succeeded", yesterday), ("Failed", today), ("Running", None), ("Pending", None),
                                 ("Pending", None)):
            run(status, finished)
        counts = orch.run_status_counts(self.con, "2026-11-28 00:00:00")
        self.assertEqual(counts, {"Dead": 2, "Succeeded": 1, "Failed": 1, "Running": 1, "Pending": 2})

    def test_web_logs_hide_job_output_from_viewers(self):
        # the job's own output can hold customer data (e.g. sql result rows): operators only, like the videos
        orch.create_job(self.con, "a", "command", CMD)
        rid, _ = orch.enqueue(self.con, "a")
        for level, msg in (("INFO", "run #1 started"), ("OUT", "customer 4411 Somchai"), ("WARN", "finished: Dead (exit code 1)")):
            orch.add_log(self.con, rid, level, msg)
        lines, hidden = orch.web_logs(self.con, rid, "operator")
        self.assertFalse(hidden)
        self.assertIn("customer 4411 Somchai", [l["message"] for l in lines])
        lines, hidden = orch.web_logs(self.con, rid, "viewer")
        self.assertTrue(hidden)
        self.assertEqual([l["level"] for l in lines], ["INFO", "WARN"])  # Orch's own lines only
        self.assertNotIn("customer 4411 Somchai", [l["message"] for l in lines])
        self.assertEqual([l["level"] for l in orch.web_logs(self.con, rid, "viewer", lines[0]["id"])[0]], ["WARN"])

    def test_web_audit_retention(self):
        for ts in ("2025-01-01 10:00:00", "2026-11-01 10:00:00"):
            self.con.execute("INSERT INTO web_audit(ts, email, action, target, result) VALUES(?,?,?,?,?)",
                             (ts, OP, "run", "a", "#1 Pending"))
        self.assertEqual(orch.prune_web_audit(self.con, 365, now=orch.parse_ts("2026-11-28 12:00:00")), 1)
        self.assertEqual([a["ts"] for a in orch.list_web_audit(self.con)], ["2026-11-01 10:00:00"])
        with self.assertRaises(orch.OrchError):
            orch.prune_web_audit(self.con, 0)

    def test_audit_days_setting(self):
        self.addCleanup(orch.os.environ.pop, "ORCH_AUDIT_DAYS", None)
        orch.os.environ.pop("ORCH_AUDIT_DAYS", None)
        self.assertEqual(orch.audit_days(), 365)
        orch.os.environ["ORCH_AUDIT_DAYS"] = "730"
        self.assertEqual(orch.audit_days(), 730)
        for bad in ("0", "1y", "-5", "\u00b2", "9" * 5000):  # "\u00b2".isdigit() is True, int() refuses it
            orch.os.environ["ORCH_AUDIT_DAYS"] = bad
            with self.assertRaisesRegex(orch.OrchError, "ORCH_AUDIT_DAYS"):
                orch.audit_days()
        # only the web writes web_audit, so the web prunes it: a bad value stops the web, never an engine
        r = self.cli("web", "--no-auth", "--port", "0", check=False)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("ORCH_AUDIT_DAYS", r.stderr)

    def test_prune_verb_prunes_runs_and_audit(self):
        orch.create_job(self.con, "a", "command", CMD)
        self.con.execute("INSERT INTO job_run(job_id, job_name, queue, status, finished_at) VALUES(1,'a','default','Succeeded',"
                         "'2000-01-01 00:00:00')")
        self.con.execute("INSERT INTO web_audit(ts, email, action, target, result) VALUES('2000-01-01 00:00:00',?,?,?,?)",
                         (OP, "run", "a", "#1"))
        self.assertEqual((orch.prune(self.con, 30), orch.prune_web_audit(self.con, 365)), (1, 1))
        r = self.cli("prune", "--days", "30")
        self.assertIn("web audit", r.stdout)
        # the web's hourly housekeeping does the same for the audit
        import orch_web
        self.con.execute("INSERT INTO web_audit(ts, email, action, target, result) VALUES('2000-01-01 00:00:00',?,?,?,?)",
                         (OP, "run", "a", "#1"))
        self.assertEqual(orch_web.prune_audit_once(365), 1)

    def test_bad_audit_setting_does_not_stop_pruning_runs(self):
        orch.create_job(self.con, "a", "command", CMD)
        self.con.execute("INSERT INTO job_run(job_id, job_name, queue, status, finished_at) VALUES(1,'a','default','Succeeded',"
                         "'2000-01-01 00:00:00')")
        orch.os.environ["ORCH_AUDIT_DAYS"] = "1y"
        self.addCleanup(orch.os.environ.pop, "ORCH_AUDIT_DAYS", None)
        r = self.cli("prune", "--days", "30", check=False)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("ORCH_AUDIT_DAYS", r.stderr)
        self.assertIn("pruned 1 run(s)", r.stdout)
        self.assertEqual(len(orch.list_runs(self.con)), 0)

    def test_local_cancel_unchanged(self):
        orch.create_job(self.con, "a", "command", CMD)
        rid, _ = orch.enqueue(self.con, "a")
        self.assertEqual(orch.cancel_run(self.con, rid), "Cancelled")
        self.assertEqual(self.run_row(rid)["error"], "cancelled by user")
        self.assertEqual(orch.get_logs(self.con, rid)[-1]["message"], "cancelled while pending")

    def test_cli(self):
        self.cli("create", "a", "--type", "command", "--command", "echo hi", "--remote-run")
        self.assertIn("yes", self.cli("query").stdout.splitlines()[-1].split()[4:6])
        self.cli("change", "a", "--no-remote-run")
        self.assertEqual(orch.get_job(self.con, "a")["remote_run"], 0)
        self.cli("web-user", "operator", "Boss@Example.com")
        self.assertIn("boss@example.com  operator", self.cli("web-user", "list").stdout)
        self.cli("web-user", "remove", "boss@example.com")
        self.assertEqual(self.cli("web-user", "operator", check=False).returncode, 2)  # EMAIL missing
        orch.update_job(self.con, "a", remote_run=1)
        orch.web_enqueue(self.con, "a", OP)
        self.assertIn(OP, self.cli("web-user", "audit").stdout)
