"""Orch web page: watch runs and engines, and (operators only) run or cancel jobs.

Like orch_gui.py it only calls functions in orch.py; the rules (remote_run, roles, audit) live there.
`python orch.py web [--port 8765] [--bind 127.0.0.1] [--no-auth]`. See docs/design.md sections 4-6.

Slice S2: only the local (--no-auth) mode exists. It is view-only: every POST is refused with 403.
Cloudflare Access JWT checking (the `access` mode) comes in S3.
"""
from __future__ import annotations

import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import orch

MAX_BODY = 4096
MAX_LOG_LINES = 500
RECENT_RUNS = 50
# The page is served from this file only; 'self' blocks inline and third-party scripts alike.
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


class HttpError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class LocalAuth:
    """--no-auth: nobody signs in, everyone is a viewer, so the role check refuses every POST."""
    mode = "local"

    def identify(self, handler) -> tuple[str, str]:
        return "local", "viewer"


# --- data for the page (read-only; built only from orch.py functions) ---------------------------

def _job_info(job: dict) -> dict:
    # Never send params: they can hold connection strings or tokens.
    return {"name": job["name"], "queue": job["queue"], "enabled": bool(job["enabled"]),
            "description": job["description"]}


def state(con, email: str, role: str, mode: str) -> dict:
    active = orch.list_runs(con, status="Running", limit=200) + orch.list_runs(con, status="Pending", limit=200)
    return {
        "now": orch.now_str(),
        "mode": mode,
        "user": {"email": email, "role": role},
        "engines": orch.engine_states(con),
        "active": sorted(active, key=lambda r: r["id"]),
        "recent": orch.list_runs(con, limit=RECENT_RUNS),
        "jobs": [_job_info(j) for j in orch.list_jobs(con) if j["remote_run"]],
    }


def run_logs(con, run_id: int, after: int) -> dict:
    try:
        run = orch.get_run(con, run_id)
    except orch.OrchError as e:
        raise HttpError(404, str(e))
    lines = orch.get_logs(con, run_id, after)
    return {"run": run, "lines": lines[:MAX_LOG_LINES], "more": len(lines) > MAX_LOG_LINES}


# --- HTTP ---------------------------------------------------------------------------------------

LOGS_PATH = re.compile(r"/api/runs/(\d+)/logs")
RUN_PATH = re.compile(r"/api/jobs/([^/]+)/run")
CANCEL_PATH = re.compile(r"/api/runs/(\d+)/cancel")


class Handler(BaseHTTPRequestHandler):
    server_version = "Orch"
    sys_version = ""
    auth = LocalAuth()  # replaced per server in make_server()

    # BaseHTTPRequestHandler logs every request to stderr; send ours to logs/web.log instead.
    def log_message(self, fmt, *args):
        pass

    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in SECURITY_HEADERS.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, data) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _handle(self, route) -> None:
        email, status = "-", 500
        try:
            email, role = self.auth.identify(self)
            status, ctype, body = route(email, role)
            if ctype is None:
                self._json(status, body)
            else:
                self._send(status, body, ctype)
        except HttpError as e:
            status = e.status
            self._json(status, {"error": str(e)})
        except orch.OrchError as e:
            status = 400
            self._json(status, {"error": str(e)})
        except Exception:
            orch.log.exception("web: %s %s failed", self.command, self.path)
            status = 500
            self._json(status, {"error": "internal error (see logs/web.log)"})
        finally:
            # The path carries no secrets (no tokens in URLs); headers and cookies are never logged.
            orch.log.info("%s %s %s %s %s", self.client_address[0], self.command, urlsplit(self.path).path,
                          status, email)

    def do_GET(self):
        self._handle(self._route_get)

    def do_HEAD(self):
        self._handle(self._route_get)

    def do_POST(self):
        self._handle(self._route_post)

    def _route_get(self, email, role):
        url = urlsplit(self.path)
        if url.path in PAGES:
            ctype, body = PAGES[url.path]
            return 200, ctype, body
        if url.path == "/api/state":
            con = orch.connect()
            try:
                return 200, None, state(con, email, role, self.auth.mode)
            finally:
                con.close()
        m = LOGS_PATH.fullmatch(url.path)
        if m:
            after = parse_qs(url.query).get("after", ["0"])[0]
            if not after.isdigit():
                raise HttpError(400, "after must be a log id (a number)")
            con = orch.connect()
            try:
                return 200, None, run_logs(con, int(m.group(1)), int(after))
            finally:
                con.close()
        raise HttpError(404, "not found")

    def _route_post(self, email, role):
        path = urlsplit(self.path).path
        run_m, cancel_m = RUN_PATH.fullmatch(path), CANCEL_PATH.fullmatch(path)
        if not (run_m or cancel_m):
            raise HttpError(404, "not found")
        length = self.headers.get("Content-Length", "0")
        if not length.isdigit() or int(length) > MAX_BODY:
            raise HttpError(413, f"request body must be at most {MAX_BODY} bytes")
        self.rfile.read(int(length))  # no body is used; read it so the connection stays clean
        # CSRF: a form on another site cannot set this header, and its Origin would not match our Host.
        origin = self.headers.get("Origin")
        if self.headers.get("X-Orch-Request") != "1" or (
                origin and urlsplit(origin).netloc != self.headers.get("Host")):
            raise HttpError(403, "cross-site request refused")
        if role != "operator":
            raise HttpError(403, "permission denied: operator role required"
                            + (" (this web runs with --no-auth: view only)" if self.auth.mode == "local" else ""))
        con = orch.connect()
        try:
            if run_m:
                rid, st = orch.web_enqueue(con, run_m.group(1), email)
                return 200, None, {"run_id": rid, "status": st}
            return 200, None, {"result": orch.web_cancel(con, int(cancel_m.group(1)), email)}
        finally:
            con.close()


def make_server(bind: str, port: int, auth=None) -> ThreadingHTTPServer:
    handler = type("OrchHandler", (Handler,), {"auth": auth or LocalAuth()})
    srv = ThreadingHTTPServer((bind, port), handler)
    srv.daemon_threads = True
    return srv


def serve(bind: str, port: int, no_auth: bool = False) -> int:
    import os
    if not no_auth:
        if not (os.environ.get("ORCH_WEB_TEAM") and os.environ.get("ORCH_WEB_AUD")):
            raise orch.OrchError(
                "web needs Cloudflare Access settings: set ORCH_WEB_TEAM (e.g. myteam.cloudflareaccess.com) and "
                "ORCH_WEB_AUD (the Access application's AUD tag) with setx /M, or start with --no-auth (view only)")
        raise orch.OrchError("Cloudflare Access login is not built yet (Phase 2 slice S3); use --no-auth for now")
    log_path = orch.setup_file_logging("web")
    orch.connect().close()  # create/migrate the DB before the first request
    srv = make_server(bind, port, LocalAuth())
    host, port = srv.server_address[:2]
    if bind not in ("127.0.0.1", "localhost", "::1"):
        orch.log.warning("web listens on %s: other machines can reach it, not only this one", bind)
    orch.log.info("web on http://%s:%s/ (mode local: view only, no login), log %s", host, port, log_path)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    orch.log.info("web stopped")
    return 0


# --- the page (HTML/CSS/JS kept here so nothing loads from a CDN) -------------------------------

INDEX_HTML = """<!doctype html>
<html lang="th">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Orch</title>
<link rel="stylesheet" href="/app.css">
<script src="/app.js" defer></script>
</head>
<body>
<header>
  <h1>Orch</h1>
  <div id="who"></div>
  <div id="clock"></div>
</header>
<p id="error" class="error" hidden></p>
<section>
  <h2>Engine</h2>
  <table><thead><tr><th>คิว</th><th>สถานะ</th><th>เครื่อง</th><th>heartbeat (เวลาเครื่อง)</th></tr></thead>
  <tbody id="engines"></tbody></table>
</section>
<section>
  <h2>กำลังรันและรอคิว</h2>
  <table><thead><tr><th>#</th><th>Job</th><th>คิว</th><th>สถานะ</th><th>เวลา (เวลาเครื่อง)</th><th></th></tr></thead>
  <tbody id="active"></tbody></table>
</section>
<section>
  <h2>สั่งรัน</h2>
  <p class="note">เฉพาะ Job ที่เปิด Remote run ไว้บนเครื่อง</p>
  <table><thead><tr><th>Job</th><th>คิว</th><th></th><th></th></tr></thead>
  <tbody id="jobs"></tbody></table>
</section>
<section>
  <h2>ล่าสุด</h2>
  <table><thead><tr><th>#</th><th>Job</th><th>คิว</th><th>สถานะ</th><th>เริ่ม (เวลาเครื่อง)</th><th>จบ (เวลาเครื่อง)</th><th>error</th></tr></thead>
  <tbody id="recent"></tbody></table>
</section>
<section id="logbox" hidden>
  <h2 id="logtitle"></h2>
  <pre id="log"></pre>
</section>
</body>
</html>
"""

APP_CSS = """
:root { --bg: #fff; --fg: #1d1d1f; --muted: #6e6e73; --line: #d2d2d7; --ok: #1a7f37; --bad: #cf222e;
        --warn: #9a6700; --accent: #0969da; }
@media (prefers-color-scheme: dark) {
  :root { --bg: #161618; --fg: #f2f2f2; --muted: #a1a1a6; --line: #3a3a3c; --ok: #3fb950; --bad: #f85149;
          --warn: #d29922; --accent: #58a6ff; }
}
* { box-sizing: border-box; }
body { margin: 0 auto; max-width: 1100px; padding: 12px 16px 40px; background: var(--bg); color: var(--fg);
       font: 14px/1.45 system-ui, "Segoe UI", "Leelawadee UI", sans-serif; }
header { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 16px; border-bottom: 1px solid var(--line); }
h1 { font-size: 20px; margin: 4px 0; }
h2 { font-size: 16px; margin: 20px 0 6px; }
#who, #clock, .note { color: var(--muted); }
section { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; }
th, td { text-align: left; padding: 4px 8px; border-bottom: 1px solid var(--line); white-space: nowrap; }
th { font-weight: 600; color: var(--muted); }
td.err { white-space: normal; color: var(--bad); }
.Succeeded, .on { color: var(--ok); } .Failed, .Dead, .off { color: var(--bad); }
.Running { color: var(--accent); font-weight: 600; } .Pending, .warn { color: var(--warn); }
button { font: inherit; padding: 2px 10px; }
.error { color: var(--bad); }
pre { background: color-mix(in srgb, var(--fg) 6%, transparent); padding: 8px; max-height: 60vh; overflow: auto;
      white-space: pre-wrap; word-break: break-word; }
"""

# Every value from the server is shown with textContent, never innerHTML, so a log line that
# contains HTML cannot inject a script.
APP_JS = r"""
"use strict";
const $ = (id) => document.getElementById(id);
let timer = null, logRun = null, logAfter = 0, state = null;

function cell(row, text, cls) {
  const td = row.insertCell();
  td.textContent = text == null ? "" : String(text);
  if (cls) td.className = cls;
  return td;
}
function button(row, label, enabled, title, onclick) {
  const b = document.createElement("button");
  b.textContent = label; b.disabled = !enabled; if (title) b.title = title;
  b.addEventListener("click", onclick);
  row.insertCell().appendChild(b);
}
function fill(id, items, draw, empty) {
  const body = $(id); body.replaceChildren();
  if (!items.length) { cell(body.insertRow(), empty, "note").colSpan = 9; return; }
  for (const it of items) draw(body.insertRow(), it);
}
function showError(msg) { const e = $("error"); e.textContent = msg || ""; e.hidden = !msg; }

async function api(path, opts) {
  const r = await fetch(path, Object.assign({ cache: "no-store", credentials: "same-origin" }, opts));
  const data = await r.json().catch(() => ({ error: r.status + " " + r.statusText }));
  if (!r.ok) throw new Error(data.error || (r.status + " " + r.statusText));
  return data;
}
async function post(path) {
  try {
    const res = await api(path, { method: "POST", headers: { "X-Orch-Request": "1" } });
    showError(""); refresh(); return res;
  } catch (e) { showError(e.message); }
}

function render(s) {
  state = s;
  const operator = s.user.role === "operator";
  $("who").textContent = s.mode === "local" ? "โหมดดูอย่างเดียว (ไม่มีการล็อกอิน)" : s.user.email + " · " + s.user.role;
  $("clock").textContent = "เวลาเครื่อง " + s.now;
  const engineUp = {};
  for (const e of s.engines) engineUp[e.queue] = e.running && !e.stopping;
  fill("engines", s.engines, (row, e) => {
    cell(row, e.queue);
    cell(row, e.running ? (e.stopping ? "กำลังหยุด" : "ทำงาน") + (e.paused ? " (pause)" : "") : "ไม่ทำงาน",
         e.running ? (e.paused ? "warn" : "on") : "off");
    cell(row, e.host ? e.host + " pid " + e.pid : "");
    cell(row, e.heartbeat);
  }, "ยังไม่มีคิว");
  fill("active", s.active, (row, r) => {
    cell(row, r.id); cell(row, r.job_name); cell(row, r.queue); cell(row, r.status, r.status);
    cell(row, r.status === "Running" ? "เริ่ม " + r.started_at : "รอ ตั้งแต่ " + r.scheduled_at);
    button(row, "ยกเลิก", operator, operator ? "" : "ต้องเป็น operator",
           () => { if (confirm("ยกเลิก run #" + r.id + " (" + r.job_name + ")?")) post("/api/runs/" + r.id + "/cancel"); });
    row.addEventListener("dblclick", () => openLog(r.id));
  }, "ไม่มีงานที่กำลังรันหรือรอคิว");
  fill("jobs", s.jobs, (row, j) => {
    cell(row, j.name); cell(row, j.queue);
    button(row, "รันเดี๋ยวนี้", operator && j.enabled, !j.enabled ? "Job ถูกปิดอยู่" : (operator ? "" : "ต้องเป็น operator"),
           () => post("/api/jobs/" + encodeURIComponent(j.name) + "/run"));
    cell(row, !j.enabled ? "Job ถูกปิดอยู่" : (engineUp[j.queue] ? "" : "engine ของคิวนี้ไม่ทำงาน งานจะค้าง Pending จนกว่า engine จะทำงาน"),
         "warn");
  }, "ไม่มี Job ที่เปิด Remote run");
  fill("recent", s.recent, (row, r) => {
    cell(row, r.id); cell(row, r.job_name); cell(row, r.queue); cell(row, r.status, r.status);
    cell(row, r.started_at); cell(row, r.finished_at); cell(row, r.error, "err");
    row.style.cursor = "pointer";
    row.addEventListener("click", () => openLog(r.id));
  }, "ยังไม่มี run");
}

async function openLog(id) {
  logRun = id; logAfter = 0;
  $("log").textContent = ""; $("logbox").hidden = false;
  await pollLog();
  $("logbox").scrollIntoView({ behavior: "smooth" });
}
async function pollLog() {
  if (logRun == null) return;
  const d = await api("/api/runs/" + logRun + "/logs?after=" + logAfter);
  $("logtitle").textContent = "Log ของ run #" + d.run.id + " " + d.run.job_name + " · " + d.run.status + " (เวลาเครื่อง)";
  const out = $("log");
  for (const l of d.lines) { out.append(l.ts + " " + l.level + " " + l.message + "\n"); logAfter = l.id; }
  if (d.more) setTimeout(pollLog, 0);
}

async function refresh() {
  try { render(await api("/api/state")); await pollLog(); showError(""); }
  catch (e) { showError("ดึงข้อมูลไม่ได้: " + e.message); }
}
function schedule() {
  clearInterval(timer); timer = null;
  if (document.visibilityState === "visible") { refresh(); timer = setInterval(refresh, 3000); }
}
document.addEventListener("visibilitychange", schedule);
document.addEventListener("DOMContentLoaded", schedule);
"""

PAGES = {
    "/": ("text/html; charset=utf-8", INDEX_HTML.encode("utf-8")),
    "/app.css": ("text/css; charset=utf-8", APP_CSS.encode("utf-8")),
    "/app.js": ("text/javascript; charset=utf-8", APP_JS.encode("utf-8")),
}
