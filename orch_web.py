"""Orch web page: watch runs and engines, and (operators only) run or cancel jobs.

Like orch_gui.py it only calls functions in orch.py; the rules (remote_run, roles, audit) live there.
`python orch.py web [--port 8765] [--bind 127.0.0.1] [--no-auth]`. See docs/design.md sections 4-6.

Modes:
- access (default): every request needs a Cloudflare Access JWT that passes AccessVerifier; the
  email in it picks the role (orch.web_role). Needs ORCH_WEB_TEAM and ORCH_WEB_AUD.
- local (--no-auth): nobody signs in, everyone is a viewer, every POST is refused with 403.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import threading
import time
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

import orch

MAX_BODY = 4096
MAX_LOG_LINES = 500
RECENT_RUNS = 50
LIVE_FRESH_SEC = 10     # an older live image means the helper is not capturing: answer 204
FILE_CHUNK = 64 * 1024
# The page is served from this file only; 'self' blocks inline and third-party scripts alike. The live
# view shows its image through a blob: URL. CORP keeps other sites from embedding the video or image.
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; base-uri 'none';"
                               " form-action 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Cross-Origin-Resource-Policy": "same-origin",
}
VIEW_ONLY = "permission denied: operator role required (this web runs with --no-auth: view only)"


class HttpError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class LocalAuth:
    """--no-auth: nobody signs in, everyone is a viewer, and POST is refused before reaching orch.py."""
    mode = "local"

    def identify(self, handler) -> tuple[str, str]:
        return "local", "viewer"


# --- Cloudflare Access JWT (RS256, stdlib only; docs/design.md section 5.2) ---------------------

CLOCK_SKEW = 60          # seconds of clock difference allowed for exp / nbf
KEYS_TTL = 3600          # re-fetch the team's signing keys at least this often
KEYS_MIN_REFETCH = 60    # an unknown kid triggers a re-fetch, but not more often than this
MAX_TOKEN = 8192         # bytes; a real Access JWT is ~1 KB
# DER prefix of DigestInfo for SHA-256 (RFC 8017 section 9.2, note 1)
SHA256_DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")
TEAM_RE = re.compile(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")


def _b64url(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _b64url_int(s: str) -> int:
    return int.from_bytes(_b64url(s), "big")


def rsa_pkcs1_sha256_verify(n: int, e: int, message: bytes, signature: bytes) -> bool:
    """RSASSA-PKCS1-v1_5 verify with SHA-256: rebuild the whole encoded block and compare it at once."""
    k = (n.bit_length() + 7) // 8
    if len(signature) != k:
        return False
    s = int.from_bytes(signature, "big")
    if s >= n:
        return False
    em = pow(s, e, n).to_bytes(k, "big")
    t = SHA256_DIGEST_INFO + hashlib.sha256(message).digest()
    if k < len(t) + 11:
        return False
    expected = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return hmac.compare_digest(em, expected)


def fetch_team_keys(team: str) -> dict:
    """{kid: (n, e)} of the RS256 keys at https://<team>/cdn-cgi/access/certs."""
    import urllib.request
    with urllib.request.urlopen(f"https://{team}/cdn-cgi/access/certs", timeout=10) as r:
        data = json.loads(r.read(1 << 20))
    return {k["kid"]: (_b64url_int(k["n"]), _b64url_int(k["e"]))
            for k in data.get("keys", []) if k.get("kty") == "RSA" and k.get("kid")}


class AccessVerifier:
    """Checks a Cloudflare Access JWT: RS256 signature by a team key, iss, aud, exp/nbf and email."""

    def __init__(self, team: str, aud: str, fetch_keys=None, clock=time.time):
        self.team, self.aud = team, aud
        self.issuer = f"https://{team}"
        self._fetch = fetch_keys or (lambda: fetch_team_keys(team))
        self._clock = clock
        self._keys: dict = {}
        self._fetched_at = None
        self._next_try = 0.0  # no refresh attempt before this, whoever asks (back-off after any attempt)
        self._lock = threading.Lock()

    def _key(self, kid: str):
        with self._lock:
            now = self._clock()
            if self._fetched_at is None:  # nothing cached: every request needs these keys, so wait for them
                try:
                    self._keys, self._fetched_at = self._fetch(), now
                    self._next_try = now + KEYS_MIN_REFETCH
                except Exception as e:
                    orch.log.warning("web: cannot fetch Access signing keys: %s", e)
                    raise HttpError(503, "cannot fetch Cloudflare Access signing keys") from None
                return self._keys.get(kid)
            due = now - self._fetched_at > KEYS_TTL or kid not in self._keys
            if not due or now < self._next_try:
                return self._keys.get(kid)
            self._next_try = now + KEYS_MIN_REFETCH  # one attempt per minute even while the fetch fails
        # Refresh outside the lock: other requests keep using the cached keys meanwhile, and a slow or
        # failing certs endpoint (10 s timeout) never stalls them.
        try:
            keys = self._fetch()
        except Exception as e:
            orch.log.warning("web: cannot refresh Access signing keys (using the cached ones): %s", e)
            return self._keys.get(kid)
        with self._lock:
            self._keys, self._fetched_at = keys, now
            return keys.get(kid)

    def verify(self, token: str) -> str:
        """Return the signed-in email, or raise HttpError(401)."""
        def deny(why: str):
            raise HttpError(401, f"not signed in: {why}")
        if not token:
            deny("no Cloudflare Access token")
        if len(token) > MAX_TOKEN or token.count(".") != 2:
            deny("malformed token")
        h64, p64, s64 = token.split(".")
        try:
            header, claims, sig = json.loads(_b64url(h64)), json.loads(_b64url(p64)), _b64url(s64)
        except (ValueError, TypeError):
            deny("malformed token")
        if not isinstance(header, dict) or not isinstance(claims, dict):
            deny("malformed token")
        if header.get("alg") != "RS256":
            deny("token must be RS256")
        key = self._key(str(header.get("kid")))
        if key is None:
            deny("unknown signing key")
        if not rsa_pkcs1_sha256_verify(key[0], key[1], f"{h64}.{p64}".encode("ascii"), sig):
            deny("bad signature")
        aud = claims.get("aud")
        if self.aud not in (aud if isinstance(aud, list) else [aud]):
            deny("token is for another application (aud)")
        if claims.get("iss") != self.issuer:
            deny("token is from another team (iss)")
        now = self._clock()
        exp, nbf = claims.get("exp"), claims.get("nbf", 0)
        if not isinstance(exp, (int, float)) or exp + CLOCK_SKEW < now:
            deny("token expired")
        if not isinstance(nbf, (int, float)) or nbf - CLOCK_SKEW > now:
            deny("token not valid yet")
        email = claims.get("email")
        if not isinstance(email, str) or "@" not in email:
            deny("token has no email")
        return email.strip().lower()


class AccessAuth:
    """Cloudflare Access: the JWT (never the plain email header) names the user; orch.web_role names the role."""
    mode = "access"

    def __init__(self, verifier: AccessVerifier):
        self.verifier = verifier

    def identify(self, handler) -> tuple[str, str]:
        token = handler.headers.get("Cf-Access-Jwt-Assertion")
        if not token:
            try:
                morsel = SimpleCookie(handler.headers.get("Cookie", "")).get("CF_Authorization")
            except CookieError:
                morsel = None
            token = morsel.value if morsel else None
        email = self.verifier.verify(token)
        con = orch.connect()
        try:
            return email, orch.web_role(con, email)
        finally:
            con.close()


def access_auth_from_env() -> AccessAuth:
    team = os.environ.get("ORCH_WEB_TEAM", "").strip().removeprefix("https://").rstrip("/")
    aud = os.environ.get("ORCH_WEB_AUD", "").strip()
    if not (team and aud):
        raise orch.OrchError(
            "web needs Cloudflare Access settings: set ORCH_WEB_TEAM (e.g. myteam.cloudflareaccess.com) and "
            "ORCH_WEB_AUD (the Access application's AUD tag) with setx /M, or start with --no-auth (view only)")
    if not TEAM_RE.fullmatch(team):
        raise orch.OrchError(f"ORCH_WEB_TEAM {team!r} is not a host name like myteam.cloudflareaccess.com")
    return AccessAuth(AccessVerifier(team, aud))


# --- data for the page (read-only; built only from orch.py functions) ---------------------------

def _job_info(job: dict) -> dict:
    # Never send params: they can hold connection strings or tokens.
    return {"name": job["name"], "queue": job["queue"], "enabled": bool(job["enabled"]),
            "description": job["description"]}


def state(con, email: str, role: str, mode: str) -> dict:
    active = orch.list_runs(con, status="Running", limit=200) + orch.list_runs(con, status="Pending", limit=200)
    s = {
        "now": orch.now_str(),
        "mode": mode,
        "user": {"email": email, "role": role},
        "engines": orch.engine_states(con),
        "active": sorted(active, key=lambda r: r["id"]),
        "recent": orch.list_runs(con, limit=RECENT_RUNS),
        "jobs": [_job_info(j) for j in orch.list_jobs(con) if j["remote_run"]],
    }
    if role == "operator":  # the screen may show customer data: viewers do not even learn what exists
        s["screen"] = [{"queue": h["queue"], "helper_running": h["running"], "live": h["watching"]}
                       for h in orch.screen_helper_states(con)]
        kept = orch.kept_videos()
        for r in s["active"] + s["recent"]:
            r["videos"] = kept.get(r["id"], [])
    return s


def byte_range(header: str | None, size: int) -> tuple[int, int] | None:
    """(first, last) byte of a single `bytes=` Range, None for the whole file (no header, or one we do not
    parse such as several ranges, which RFC 9110 lets a server ignore). HttpError 416 if past the end."""
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", (header or "").strip())
    if not m or not (m[1] or m[2]):
        return None
    if not m[1]:  # suffix: the last N bytes
        if int(m[2]) == 0 or size == 0:
            raise HttpError(416, "range not satisfiable")
        return max(0, size - int(m[2])), size - 1
    first = int(m[1])
    if m[2] and int(m[2]) < first:
        return None
    if first >= size:
        raise HttpError(416, "range not satisfiable")
    return first, min(int(m[2]), size - 1) if m[2] else size - 1


class FileBody:
    """A response body streamed from an already open file: bytes `first`..`last` (inclusive). The file is
    opened before any header is sent, so a file deleted meanwhile is a clean 404, not a broken response."""

    def __init__(self, f, first: int, last: int):
        self.f, self.first, self.last = f, first, last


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
SCREEN_PATH = re.compile(r"/api/screen/([^/]+)")
VIDEO_PATH = re.compile(r"/api/runs/(\d+)/video")


def _http_error(e: orch.OrchError) -> HttpError:
    status = 403 if isinstance(e, orch.PermissionDenied) else 404 if isinstance(e, orch.NotFound) else 400
    return HttpError(status, str(e))


LOOPBACK_BINDS = ("127.0.0.1", "::1", "localhost")
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "[::1]")


class Handler(BaseHTTPRequestHandler):
    server_version = "Orch"
    sys_version = ""
    auth = LocalAuth()  # replaced per server in make_server()

    # BaseHTTPRequestHandler logs every request to stderr; send ours to logs/web.log instead.
    def log_message(self, fmt, *args):
        pass

    def _send(self, status: int, body: bytes, ctype: str, headers: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in {**SECURITY_HEADERS, **(headers or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_file(self, status: int, body: FileBody, ctype: str, headers: dict) -> None:
        with body.f as f:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(body.last - body.first + 1))
            for k, v in {**SECURITY_HEADERS, **headers}.items():
                self.send_header(k, v)
            self.end_headers()
            if self.command == "HEAD":
                return
            left = body.last - body.first + 1
            try:
                f.seek(body.first)
                while left > 0 and (chunk := f.read(min(FILE_CHUNK, left))):
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except ConnectionError:
                pass  # players drop connections when they seek or have buffered enough

    def _json(self, status: int, data, headers: dict | None = None) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8",
                   headers)

    def _check_host(self) -> None:
        """--no-auth on loopback answers without a login, so the Host must name this machine: otherwise a page on
        another site that re-points its own name at 127.0.0.1 (DNS rebinding) could read the run logs.
        The access mode needs no check (every request carries a verified JWT), nor does a deliberate LAN bind."""
        if self.auth.mode != "local" or self.server.server_address[0] not in LOOPBACK_BINDS:
            return
        port = self.server.server_address[1]
        if self.headers.get("Host", "") not in {f"{h}:{port}" for h in LOOPBACK_HOSTS} | (
                set(LOOPBACK_HOSTS) if port == 80 else set()):
            raise HttpError(403, "unexpected Host: open the page as http://127.0.0.1:%d/" % port)

    def _handle(self, route) -> None:
        email, status = "-", 500
        try:
            self._check_host()
            email, role = self.auth.identify(self)
            status, ctype, body, *extra = route(email, role)
            headers = extra[0] if extra else {}
            if isinstance(body, FileBody):
                self._send_file(status, body, ctype, headers)
            elif ctype is None:
                self._json(status, body, headers)
            else:
                self._send(status, body, ctype, headers)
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
        m = SCREEN_PATH.fullmatch(url.path)
        if m:
            return self._screen(unquote(m.group(1)), email)
        m = VIDEO_PATH.fullmatch(url.path)
        if m:
            n = parse_qs(url.query).get("n", ["1"])[0]
            if not n.isdigit():
                raise HttpError(400, "n must be a video part number")
            return self._video(int(m.group(1)), int(n), email)
        raise HttpError(404, "not found")

    def _screen(self, queue: str, email: str):
        """Live image of a queue. The request itself turns capture on, so it needs our header like a POST."""
        if self.headers.get("X-Orch-Request") != "1":
            raise HttpError(403, "cross-site request refused")
        if self.auth.mode == "local":
            raise HttpError(403, VIEW_ONLY)
        con = orch.connect()
        try:
            known = {j["queue"] for j in orch.list_jobs(con)} | {h["queue"] for h in orch.screen_helper_states(con)}
            if queue not in known:
                raise HttpError(404, f"queue {queue!r} not found")
            try:
                st = orch.screen_watch(con, queue, email)
            except orch.OrchError as e:
                raise _http_error(e) from None
        finally:
            con.close()
        path = orch.live_image_path(queue)
        try:
            if time.time() - os.path.getmtime(path) <= LIVE_FRESH_SEC:
                with open(path, "rb") as f:
                    return 200, "image/jpeg", f.read()
        except OSError:
            pass  # no image yet, or replaced between the two calls
        why = "no-helper" if not st["helper_running"] else "no-job" if not st["job_running"] else "waiting"
        return 204, "text/plain", b"", {"X-Orch-Screen": why}

    def _video(self, run_id: int, n: int, email: str):
        if self.auth.mode == "local":
            raise HttpError(403, VIEW_ONLY)
        con = orch.connect()
        try:
            path = orch.web_video(con, run_id, n, email)
        except orch.OrchError as e:
            raise _http_error(e) from None
        finally:
            con.close()
        try:
            f = open(path, "rb")  # before any header: expire_videos may have deleted it since web_video
        except FileNotFoundError:
            raise HttpError(404, f"video {os.path.basename(path)} not found") from None
        size = os.fstat(f.fileno()).st_size  # the size of what we send, not of a path that may change
        headers = {"Accept-Ranges": "bytes"}
        try:
            rng = byte_range(self.headers.get("Range"), size)
        except HttpError:
            f.close()
            return 416, None, {"error": "range not satisfiable"}, {**headers, "Content-Range": f"bytes */{size}"}
        if rng is None:
            return 200, "video/mp4", FileBody(f, 0, size - 1), headers
        headers["Content-Range"] = f"bytes {rng[0]}-{rng[1]}/{size}"
        return 206, "video/mp4", FileBody(f, *rng), headers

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
        if self.auth.mode == "local":
            raise HttpError(403, VIEW_ONLY)
        # Signed-in users go through orch.py, which checks the role itself and audits refusals too.
        con = orch.connect()
        try:
            if run_m:
                rid, st = orch.web_enqueue(con, unquote(run_m.group(1)), email)  # the page sends encodeURIComponent
                return 200, None, {"run_id": rid, "status": st}
            return 200, None, {"result": orch.web_cancel(con, int(cancel_m.group(1)), email)}
        except orch.OrchError as e:
            raise _http_error(e) from None
        finally:
            con.close()


def make_server(bind: str, port: int, auth=None) -> ThreadingHTTPServer:
    handler = type("OrchHandler", (Handler,), {"auth": auth or LocalAuth()})
    srv = ThreadingHTTPServer((bind, port), handler)
    srv.daemon_threads = True
    return srv


def serve(bind: str, port: int, no_auth: bool = False) -> int:
    # Refuse to start without Access settings: a forgotten setting behind a Tunnel would open the
    # web to everyone, while --no-auth stays view-only even if exposed by mistake.
    auth = LocalAuth() if no_auth else access_auth_from_env()
    log_path = orch.setup_file_logging("web")
    orch.connect().close()  # create/migrate the DB before the first request
    try:
        srv = make_server(bind, port, auth)
    except OSError as e:  # e.g. the port is taken (another 'Orch Web' already runs)
        raise orch.OrchError(f"cannot listen on {bind}:{port}: {e}") from None
    host, port = srv.server_address[:2]
    if bind not in ("127.0.0.1", "localhost", "::1"):
        orch.log.warning("web listens on %s: other machines can reach it, not only this one", bind)
    orch.log.info("web on http://%s:%s/ (mode %s%s), log %s", host, port, auth.mode,
                  ": view only, no login" if no_auth else f", team {auth.verifier.team}", log_path)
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
<section id="screenbox" hidden>
  <h2>หน้าจอสด</h2>
  <p class="note">ดูอย่างเดียว ภาพอัปเดตทุก 2 วินาทีขณะคิวมีงานรัน และหยุดจับภาพเองเมื่อปิดหรือซ่อนหน้านี้ ทุกการดูมีบันทึก</p>
  <table><thead><tr><th>คิว</th><th>ตัวจับภาพ</th><th></th></tr></thead>
  <tbody id="screens"></tbody></table>
  <div id="liveview" hidden><p id="livestatus" class="note"></p><img id="live" alt="หน้าจอสด" hidden></div>
</section>
<section>
  <h2>ล่าสุด</h2>
  <table><thead><tr><th>#</th><th>Job</th><th>คิว</th><th>สถานะ</th><th></th><th>เริ่ม (เวลาเครื่อง)</th><th>จบ (เวลาเครื่อง)</th><th>error</th></tr></thead>
  <tbody id="recent"></tbody></table>
</section>
<section id="videobox" hidden>
  <h2 id="videotitle"></h2>
  <video id="video" controls playsinline preload="metadata"></video>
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
#live, video { display: block; max-width: 100%; height: auto; border: 1px solid var(--line); }
td button + button { margin-left: 4px; }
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
    const vc = row.insertCell();  // before the times so a phone shows it without scrolling sideways
    for (const n of r.videos || []) {
      const b = document.createElement("button");
      b.textContent = "วิดีโอ " + n;
      b.addEventListener("click", (ev) => { ev.stopPropagation(); openVideo(r, n); });
      vc.appendChild(b);
    }
    cell(row, r.started_at); cell(row, r.finished_at); cell(row, r.error, "err");
    row.style.cursor = "pointer";
    row.addEventListener("click", () => openLog(r.id));
  }, "ยังไม่มี run");
  const screens = s.screen || [];
  $("screenbox").hidden = !screens.length;
  if (liveQueue != null && !screens.some((h) => h.queue === liveQueue)) toggleLive(liveQueue);
  fill("screens", screens, (row, h) => {
    cell(row, h.queue);
    cell(row, h.helper_running ? "ทำงาน" : "ไม่ทำงาน", h.helper_running ? "on" : "off");
    button(row, liveQueue === h.queue ? "ปิดภาพ" : "ดูหน้าจอสด", true, "", () => toggleLive(h.queue));
  }, "");
}

function openVideo(r, n) {
  $("videotitle").textContent = "วิดีโอ run #" + r.id + " " + r.job_name + " ส่วนที่ " + n + " (" + r.status + ")";
  $("video").src = "/api/runs/" + r.id + "/video?n=" + n;
  $("videobox").hidden = false;
  $("videobox").scrollIntoView({ behavior: "smooth" });
}

// Live view: each image request keeps capture on for 30 s, so stopping the requests (closing the view,
// hiding or closing the tab) is what turns capture off on the machine.
let liveQueue = null, liveTimer = null, liveUrl = null;
const LIVE_STATUS = { "no-helper": "ตัวจับภาพของคิวนี้ไม่ทำงาน", "no-job": "ไม่มีงานรันอยู่ในคิวนี้",
                      "waiting": "รอภาพ..." };
function toggleLive(q) {
  liveQueue = liveQueue === q ? null : q;
  $("liveview").hidden = liveQueue == null;
  $("livestatus").textContent = liveQueue == null ? "" : "คิว " + liveQueue + ": กำลังขอภาพ...";
  startLive();
  if (state) render(state);
}
function startLive() {
  clearInterval(liveTimer); liveTimer = null;
  if (liveQueue != null && document.visibilityState === "visible") {
    pollLive(); liveTimer = setInterval(pollLive, 2000);
  } else if (liveQueue == null && liveUrl) {
    URL.revokeObjectURL(liveUrl); liveUrl = null; $("live").removeAttribute("src"); $("live").hidden = true;
  }
}
async function pollLive() {
  const q = liveQueue;
  if (q == null) return;
  try {
    const r = await fetch("/api/screen/" + encodeURIComponent(q),
                          { cache: "no-store", credentials: "same-origin", headers: { "X-Orch-Request": "1" } });
    if (q !== liveQueue) return;
    if (r.status === 200) {
      const url = URL.createObjectURL(await r.blob());
      if (liveUrl) URL.revokeObjectURL(liveUrl);
      liveUrl = url; $("live").src = url; $("live").hidden = false;
      $("livestatus").textContent = "คิว " + q + " · ภาพเมื่อ " + new Date().toLocaleTimeString();
    } else if (r.status === 204) {
      $("live").hidden = true;
      $("livestatus").textContent = "คิว " + q + ": " + (LIVE_STATUS[r.headers.get("X-Orch-Screen")] || "ยังไม่มีภาพ");
    } else {
      const d = await r.json().catch(() => ({}));
      $("livestatus").textContent = "คิว " + q + ": " + (d.error || (r.status + " " + r.statusText));
    }
  } catch (e) { $("livestatus").textContent = "ดึงภาพไม่ได้: " + e.message; }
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
document.addEventListener("visibilitychange", startLive);
document.addEventListener("DOMContentLoaded", schedule);
"""

PAGES = {
    "/": ("text/html; charset=utf-8", INDEX_HTML.encode("utf-8")),
    "/app.css": ("text/css; charset=utf-8", APP_CSS.encode("utf-8")),
    "/app.js": ("text/javascript; charset=utf-8", APP_JS.encode("utf-8")),
}
