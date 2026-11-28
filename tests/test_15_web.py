"""Phase 2 S2: orch_web.py in local (--no-auth) mode: GET page + API, every POST refused."""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from helpers import DBTestCase, orch

import orch_web

CMD = {"command": "echo hi"}


class TestWebLocal(DBTestCase):
    def setUp(self):
        super().setUp()
        self.srv = orch_web.make_server("127.0.0.1", 0)
        self.base = "http://127.0.0.1:%d" % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def req(self, path, method="GET", headers=None):
        r = urllib.request.Request(self.base + path, method=method, headers=headers or {},
                                   data=b"" if method == "POST" else None)
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def get_json(self, path):
        status, _, body = self.req(path)
        return status, json.loads(body)

    def test_host_must_be_this_machine(self):
        # --no-auth answers without a login, so a page on another site that re-points its name at 127.0.0.1
        # (DNS rebinding) must not read run logs: only Host values naming this machine's loopback are served
        port = self.srv.server_address[1]
        for host in (f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"):
            self.assertEqual(self.req("/api/state", headers={"Host": host})[0], 200, host)
        for host in (f"evil.example:{port}", "evil.example", f"127.0.0.1.evil.example:{port}"):
            status, _, body = self.req("/api/state", headers={"Host": host})
            self.assertEqual(status, 403, host)
            self.assertIn("Host", json.loads(body)["error"])

    def test_page_and_assets_with_security_headers(self):
        for path, ctype in (("/", "text/html"), ("/app.js", "text/javascript"), ("/app.css", "text/css")):
            status, headers, body = self.req(path)
            self.assertEqual(status, 200, path)
            self.assertTrue(headers["Content-Type"].startswith(ctype), path)
            self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(headers["Cache-Control"], "no-store")
        page = self.req("/")[2].decode("utf-8")
        self.assertNotIn("<script>", page)  # no inline script: CSP would block it
        self.assertNotIn("innerHTML", self.req("/app.js")[2].decode("utf-8"))

    def test_state(self):
        orch.create_job(self.con, "remote", "command", CMD, remote_run=1)
        orch.create_job(self.con, "local-only", "command", CMD)
        status, s = self.get_json("/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(s["mode"], "local")
        self.assertEqual(s["user"], {"email": "local", "role": "viewer"})
        self.assertEqual([j["name"] for j in s["jobs"]], ["remote"])  # only remote_run jobs
        self.assertNotIn("params", s["jobs"][0])  # params may hold secrets
        self.assertEqual(s["today"], {})  # run counts since midnight, by status (the overview's tiles)
        self.assertIn("default", [e["queue"] for e in s["engines"]])
        self.assertRegex(s["now"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")

    def test_active_runs_and_logs(self):
        orch.create_job(self.con, "a", "command", CMD, remote_run=1)
        orch.set_web_user(self.con, "op@example.com", "operator")
        rid, _ = orch.web_enqueue(self.con, "a", "op@example.com")
        s = self.get_json("/api/state")[1]
        self.assertEqual([(r["id"], r["status"]) for r in s["active"]], [(rid, "Pending")])
        self.assertEqual(s["recent"][0]["id"], rid)

        status, d = self.get_json(f"/api/runs/{rid}/logs")
        self.assertEqual(status, 200)
        self.assertEqual(d["run"]["id"], rid)
        self.assertIn("queued from web", [l["message"] for l in d["lines"]])
        self.assertNotIn("op@example.com", json.dumps(d))  # the operator's email is in web_audit only
        # --no-auth = everyone a viewer: Orch's own lines yes, the job's output (may hold customer data) no
        orch.add_log(self.con, rid, "OUT", "row 1: customer 4411")
        status, d2 = self.get_json(f"/api/runs/{rid}/logs")
        self.assertTrue(d2["output_hidden"])
        self.assertNotIn("OUT", [l["level"] for l in d2["lines"]])
        last = d["lines"][-1]["id"]
        self.assertEqual(self.get_json(f"/api/runs/{rid}/logs?after={last}")[1]["lines"], [])

    def test_log_limit(self):
        orch.create_job(self.con, "a", "command", CMD, remote_run=1)
        orch.set_web_user(self.con, "op@example.com", "operator")
        rid, _ = orch.web_enqueue(self.con, "a", "op@example.com")
        for i in range(orch_web.MAX_LOG_LINES + 5):
            orch.add_log(self.con, rid, "INFO", f"line {i}")
        d = self.get_json(f"/api/runs/{rid}/logs")[1]
        self.assertEqual(len(d["lines"]), orch_web.MAX_LOG_LINES)
        self.assertTrue(d["more"])

    def test_bad_input(self):
        self.assertEqual(self.get_json("/api/runs/999/logs")[0], 404)
        self.assertEqual(self.get_json("/api/runs/1/logs?after=x")[0], 400)
        self.assertEqual(self.get_json("/api/runs/1/logs?after=%C2%B2")[0], 400)  # "\u00b2".isdigit() is True
        self.assertEqual(self.get_json("/api/runs/1/logs?after=" + "9" * 30)[0], 400)  # past SQLite's integer
        self.assertEqual(self.get_json("/api/runs/abc/logs")[0], 404)
        self.assertEqual(self.get_json("/nope")[0], 404)
        self.assertEqual(self.get_json("/api/state/../app.js")[0], 404)

    def test_every_post_refused_in_local_mode(self):
        orch.create_job(self.con, "a", "command", CMD, remote_run=1)
        orch.set_web_user(self.con, "op@example.com", "operator")
        rid, _ = orch.web_enqueue(self.con, "a", "op@example.com")
        audit_before = len(orch.list_web_audit(self.con))
        ok = {"X-Orch-Request": "1"}
        for path in ("/api/jobs/a/run", f"/api/runs/{rid}/cancel"):
            status, _, body = self.req(path, "POST", ok)
            self.assertEqual(status, 403, path)
            self.assertIn("operator role required", json.loads(body)["error"])
            self.assertEqual(self.req(path, "POST")[0], 403)  # no CSRF header
            self.assertEqual(self.req(path, "POST", {**ok, "Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.req("/api/nope", "POST", ok)[0], 404)
        self.assertEqual(orch.get_run(self.con, rid)["status"], "Pending")  # nothing changed
        self.assertEqual(len(orch.list_runs(self.con)), 1)
        self.assertEqual(len(orch.list_web_audit(self.con)), audit_before)  # refused before reaching orch.py


class TestPageScript(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not installed (only used to check the page script)")
    def test_script_parses(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "app.js")
            with open(path, "w", encoding="utf-8") as f:
                f.write(orch_web.APP_JS)
            r = subprocess.run(["node", "--check", path], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_view_names_from_the_hash_are_own_keys_only(self):
        # "#__proto__" or "#constructor" would otherwise pass VIEWS[v] and break render()
        self.assertNotIn("VIEWS[v] ?", orch_web.APP_JS)
        self.assertIn("Object.prototype.hasOwnProperty.call(VIEWS, v)", orch_web.APP_JS)


class TestWebCli(DBTestCase):
    def test_refuses_to_start_without_auth_settings(self):
        env = {k: v for k, v in os.environ.items() if k not in ("ORCH_WEB_TEAM", "ORCH_WEB_AUD")}
        old = dict(os.environ)
        os.environ.clear()
        os.environ.update(env)
        try:
            r = self.cli("web", "--port", "0", check=False)
        finally:
            os.environ.clear()
            os.environ.update(old)
        self.assertEqual(r.returncode, 2)
        self.assertIn("ORCH_WEB_TEAM", r.stderr)
        self.assertIn("--no-auth", r.stderr)
