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
        no_keys = HttpError(503, "cannot fetch Cloudflare Access signing keys")
        with self._lock:
            now = self._clock()
            have = self._fetched_at is not None
            due = not have or now - self._fetched_at > KEYS_TTL or kid not in self._keys
            if not due or now < self._next_try:
                if not have:  # the first fetch is running or failed less than a minute ago
                    raise no_keys
                return self._keys.get(kid)
            self._next_try = now + KEYS_MIN_REFETCH  # one attempt per minute even while the fetch fails
        # Fetch outside the lock: other requests keep using the cached keys meanwhile (or get 503 at once
        # while none are cached), so a slow or failing certs endpoint (10 s timeout) never queues them up.
        try:
            keys = self._fetch()
        except Exception as e:
            orch.log.warning("web: cannot fetch Access signing keys%s: %s", " (using the cached ones)" if have else "", e)
            if not have:
                raise no_keys from None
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


def state(con, email: str, role: str, mode: str, sites) -> dict:
    active = orch.list_runs(con, status="Running", limit=200) + orch.list_runs(con, status="Pending", limit=200)
    s = {
        "now": orch.now_str(),
        "mode": mode,
        "user": {"email": email, "role": role},
        "engines": orch.engine_states(con),
        "active": sorted(active, key=lambda r: r["id"]),
        "recent": orch.list_runs(con, limit=RECENT_RUNS),
        "jobs": [_job_info(j) for j in orch.list_jobs(con) if j["remote_run"]],
        "today": orch.run_status_counts(con, orch.now_str()[:10] + " 00:00:00"),
        "sites": list(sites),  # the machine switcher (F6): links only, the same for every role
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


def run_logs(con, run_id: int, after: int, role: str) -> dict:
    try:
        run = orch.get_run(con, run_id)
    except orch.OrchError as e:
        raise HttpError(404, str(e))
    lines, hidden = orch.web_logs(con, run_id, role, after, MAX_LOG_LINES + 1)  # orch.py decides what a role may read
    return {"run": run, "lines": lines[:MAX_LOG_LINES], "more": len(lines) > MAX_LOG_LINES, "output_hidden": hidden}


# --- HTTP ---------------------------------------------------------------------------------------

LOGS_PATH = re.compile(r"/api/runs/(\d+)/logs")
RUN_PATH = re.compile(r"/api/jobs/([^/]+)/run")
CANCEL_PATH = re.compile(r"/api/runs/(\d+)/cancel")
SCREEN_PATH = re.compile(r"/api/screen/([^/]+)")
VIDEO_PATH = re.compile(r"/api/runs/(\d+)/video")


def _number(raw: str, what: str) -> int:
    """A non-negative integer from the request. ASCII digits only ("\u00b2".isdigit() is True but int() refuses
    it), and short enough for SQLite's 64-bit integers."""
    if not re.fullmatch(r"[0-9]{1,15}", raw):
        raise HttpError(400, f"{what} must be a number")
    return int(raw)


def _http_error(e: orch.OrchError) -> HttpError:
    status = 403 if isinstance(e, orch.PermissionDenied) else 404 if isinstance(e, orch.NotFound) else 400
    return HttpError(status, str(e))


LOOPBACK_BINDS = ("127.0.0.1", "::1", "localhost")
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "[::1]")


class Handler(BaseHTTPRequestHandler):
    server_version = "Orch"
    sys_version = ""
    auth = LocalAuth()  # replaced per server in make_server()
    sites = ()  # orch.web_sites(), set per server in make_server()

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
                return 200, None, state(con, email, role, self.auth.mode, self.sites)
            finally:
                con.close()
        m = LOGS_PATH.fullmatch(url.path)
        if m:
            after = _number(parse_qs(url.query).get("after", ["0"])[0], "after (a log id)")
            con = orch.connect()
            try:
                return 200, None, run_logs(con, _number(m.group(1), "run id"), after, role)
            finally:
                con.close()
        m = SCREEN_PATH.fullmatch(url.path)
        if m:
            return self._screen(unquote(m.group(1)), email)
        m = VIDEO_PATH.fullmatch(url.path)
        if m:
            n = _number(parse_qs(url.query).get("n", ["1"])[0], "n (a video part)")
            return self._video(_number(m.group(1), "run id"), n, email)
        raise HttpError(404, "not found")

    def _screen(self, queue: str, email: str):
        """Live image of a queue. The request itself turns capture on, so it needs our header like a POST."""
        if self.headers.get("X-Orch-Request") != "1":
            raise HttpError(403, "cross-site request refused")
        if self.auth.mode == "local":
            raise HttpError(403, VIEW_ONLY)
        con = orch.connect()
        try:
            try:  # the role first: a viewer gets 403 for every name, so it cannot tell which queues exist
                st = orch.screen_watch(con, queue, email)
            except orch.OrchError as e:
                raise _http_error(e) from None
            known = {j["queue"] for j in orch.list_jobs(con)} | {h["queue"] for h in orch.screen_helper_states(con)}
            if queue not in known:
                raise HttpError(404, f"queue {queue!r} not found")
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
        if not re.fullmatch(r"[0-9]{1,15}", length) or int(length) > MAX_BODY:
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
            return 200, None, {"result": orch.web_cancel(con, _number(cancel_m.group(1), "run id"), email)}
        except orch.OrchError as e:
            raise _http_error(e) from None
        finally:
            con.close()


def make_server(bind: str, port: int, auth=None, sites=()) -> ThreadingHTTPServer:
    handler = type("OrchHandler", (Handler,), {"auth": auth or LocalAuth(), "sites": tuple(sites)})
    srv = ThreadingHTTPServer((bind, port), handler)
    srv.daemon_threads = True
    return srv


AUDIT_PRUNE_EVERY = 3600.0


def prune_audit_once(keep_days: int) -> int:
    """Delete web_audit rows older than `keep_days` (own connection). Returns rows deleted."""
    con = orch.connect()
    try:
        return orch.prune_web_audit(con, keep_days)
    finally:
        con.close()


def _audit_pruner(keep_days: int, stop: threading.Event) -> None:
    # Only the web writes web_audit, so the web keeps it to ORCH_AUDIT_DAYS; the engines stay untouched.
    while not stop.is_set():
        try:
            n = prune_audit_once(keep_days)
            if n:
                orch.log.info("web: pruned %d web audit row(s) older than %d day(s)", n, keep_days)
        except Exception:
            orch.log.exception("web: pruning web_audit failed (retried in an hour)")
        stop.wait(AUDIT_PRUNE_EVERY)


def serve(bind: str, port: int, no_auth: bool = False) -> int:
    # Refuse to start without Access settings: a forgotten setting behind a Tunnel would open the
    # web to everyone, while --no-auth stays view-only even if exposed by mistake.
    auth = LocalAuth() if no_auth else access_auth_from_env()
    keep_days = orch.audit_days()  # a bad ORCH_AUDIT_DAYS stops the web (exit 2), never an engine
    sites = orch.web_sites()  # likewise a bad ORCH_WEB_SITES
    log_path = orch.setup_file_logging("web")
    orch.connect().close()  # create/migrate the DB before the first request
    try:
        srv = make_server(bind, port, auth, sites)
    except OSError as e:  # e.g. the port is taken (another 'Orch Web' already runs)
        raise orch.OrchError(f"cannot listen on {bind}:{port}: {e}") from None
    host, port = srv.server_address[:2]
    if bind not in ("127.0.0.1", "localhost", "::1"):
        orch.log.warning("web listens on %s: other machines can reach it, not only this one", bind)
    orch.log.info("web on http://%s:%s/ (mode %s%s), log %s, web audit kept %d days", host, port, auth.mode,
                  ": view only, no login" if no_auth else f", team {auth.verifier.team}", log_path, keep_days)
    stop = threading.Event()
    threading.Thread(target=_audit_pruner, args=(keep_days, stop), name="audit-pruner", daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        srv.server_close()
    orch.log.info("web stopped")
    return 0


# --- the page (HTML/CSS/JS kept here so nothing loads from a CDN) -------------------------------

INDEX_HTML = """<!doctype html>
<html lang="th">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Orch</title>
<link rel="stylesheet" href="/app.css">
<script src="/app.js" defer></script>
</head>
<body>
<div class="app">
  <nav class="rail" aria-label="เมนูหลัก">
    <div class="brand"><span class="brand-mark" aria-hidden="true">O</span>Orch</div>
    <div id="rail-nav"></div>
    <div class="rail-foot"><span id="rail-clock" class="num"></span><span id="rail-host"></span></div>
  </nav>
  <main class="main">
    <div class="topbar">
      <div class="title-block"><h1 id="page-title">Orch</h1><div class="sub" id="page-sub"></div></div>
      <div class="spacer"></div>
      <label class="site" hidden><span>เครื่อง</span><select id="site" class="field"></select></label>
      <span class="fresh" id="fresh" role="status" aria-live="polite"></span>
      <span class="who" id="who"></span>
    </div>
    <div id="view"></div>
  </main>
</div>
<nav class="tabbar" id="tabbar" aria-label="เมนูหลัก"></nav>
<div id="drawer-root"></div>
<div id="dialog-root"></div>
<div id="toast-root"></div>
</body>
</html>
"""

# Layout: operator console. Desktop = left rail + list + run drawer; phone = bottom tabs, cards, full-screen
# drawer. Light/dark from the OS. System fonts only (CSP default-src 'self': no font files are served).
APP_CSS = """
:root {
  --bg: #f3f5f6; --surface: #ffffff; --sunken: #e9edef; --line: #d5dce0; --fg: #172227; --muted: #5d6c73;
  --accent: #0f6e72; --accent-fg: #ffffff; --accent-soft: #dcefee;
  --run: #1f5fbf; --run-soft: #e1ebfa; --ok: #1d7a3f; --ok-soft: #dff1e5; --fail: #a35a00; --fail-soft: #fbecd6;
  --dead: #b3261e; --dead-soft: #fbe2df; --wait: #5d6c73; --wait-soft: #e7ecee;
  --shadow: 0 10px 30px rgba(15, 35, 45, .16); --scrim: rgba(10, 20, 25, .4);
  --font: "Leelawadee UI", "Segoe UI", "Noto Sans Thai", Thonburi, system-ui, sans-serif;
  --mono: Consolas, "Cascadia Mono", ui-monospace, monospace;
  --tap: 44px;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #101719; --surface: #172124; --sunken: #1d292d; --line: #2c3a3f; --fg: #e6eef0; --muted: #98a9b0;
    --accent: #4fbdb8; --accent-fg: #062426; --accent-soft: #163a3b;
    --run: #7fb0ff; --run-soft: #19294a; --ok: #6fd08f; --ok-soft: #15301f; --fail: #f0b25a; --fail-soft: #3a2a12;
    --dead: #ff8a80; --dead-soft: #3d1b19; --wait: #98a9b0; --wait-soft: #243034;
    --shadow: 0 10px 30px rgba(0, 0, 0, .5); --scrim: rgba(0, 0, 0, .55); color-scheme: dark;
  }
}
* { box-sizing: border-box; }
html, body { margin: 0; }
body { background: var(--bg); color: var(--fg); font: 15px/1.5 var(--font); }
button, select, input { font: inherit; color: inherit; }
button { cursor: pointer; }
[hidden] { display: none !important; }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.num { font-variant-numeric: tabular-nums; }
svg { flex: none; }

.app { display: grid; grid-template-columns: 232px minmax(0, 1fr); min-height: 100vh; }
.rail { background: var(--surface); border-right: 1px solid var(--line); padding: 18px 12px; display: flex; flex-direction: column; gap: 4px;
        position: sticky; top: 0; height: 100vh; }
.brand { display: flex; align-items: center; gap: 10px; padding: 4px 10px 18px; font-weight: 700; font-size: 18px; }
.brand-mark { width: 28px; height: 28px; border-radius: 8px; background: var(--accent); color: var(--accent-fg); display: grid; place-items: center; font-size: 15px; }
.nav-btn { display: flex; align-items: center; gap: 10px; width: 100%; border: 0; background: none; padding: 10px 12px; border-radius: 8px; text-align: left; color: var(--muted); font-weight: 600; }
.nav-btn:hover { background: var(--sunken); color: var(--fg); }
.nav-btn[aria-current="page"] { background: var(--accent-soft); color: var(--accent); }
.nav-btn svg { width: 18px; height: 18px; }
.nav-count { margin-left: auto; background: var(--dead); color: #fff; border-radius: 999px; font-size: 12px; padding: 0 7px; font-weight: 600; }
.rail-foot { margin-top: auto; font-size: 13px; color: var(--muted); padding: 10px; display: grid; gap: 4px; }

.main { min-width: 0; padding: 20px max(24px, env(safe-area-inset-right, 0px)) 40px max(24px, env(safe-area-inset-left, 0px)); }
.topbar { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 18px; }
.title-block { min-width: 0; }
.topbar h1 { font-size: 22px; margin: 0; }
.topbar .sub { color: var(--muted); font-size: 13px; }
.spacer { flex: 1; }
.site { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; color: var(--muted); }
.site select { border: 1px solid var(--line); border-radius: 8px; background: var(--surface); padding: 4px 8px; max-width: 220px; }
.who { font-size: 13px; color: var(--muted); overflow-wrap: anywhere; }
.fresh { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; color: var(--muted); border: 1px solid var(--line); border-radius: 999px; padding: 3px 10px; background: var(--surface); }
.fresh .dot { background: var(--ok); }
.fresh.stale { color: var(--fail); border-color: var(--fail); background: var(--fail-soft); }
.fresh.stale .dot { background: var(--fail); }
.link-btn { border: 0; background: none; padding: 0 0 0 4px; color: inherit; text-decoration: underline; font-size: 13px; }
.banner { display: flex; gap: 10px; align-items: center; border-radius: 10px; padding: 10px 14px; margin-bottom: 16px; font-size: 14px; }
.banner.info { background: var(--accent-soft); }
.banner.warn { background: var(--fail-soft); }
.banner svg { width: 18px; height: 18px; color: var(--accent); }
.banner.warn svg { color: var(--fail); }

/* overview */
.tiles { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 22px; }
.tile { background: var(--surface); border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px; text-align: left; display: grid; gap: 2px; }
.tile:hover { border-color: var(--accent); }
.tile .label { font-size: 13px; color: var(--muted); }
.tile .value { font-size: 30px; font-weight: 700; line-height: 1.15; }
.tile .hint { font-size: 12px; color: var(--muted); }
.tile.dead .value { color: var(--dead); } .tile.run .value { color: var(--run); } .tile.ok .value { color: var(--ok); }
h2 { font-size: 16px; margin: 0 0 10px; }
.section { margin-bottom: 26px; }
.queues { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 12px; }
.queue-card { background: var(--surface); border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px; display: grid; gap: 10px; align-content: start; }
.queue-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.queue-name { font-weight: 700; font-size: 16px; }
.facts { display: grid; grid-template-columns: auto 1fr; gap: 4px 12px; font-size: 13px; margin: 0; }
.facts dt { color: var(--muted); } .facts dd { margin: 0; min-width: 0; overflow-wrap: anywhere; }
.warn-text { color: var(--fail); }
.dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; background: var(--wait); flex: none; }
.dot.on { background: var(--ok); } .dot.off { background: var(--dead); }
.state-line { display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.text-link { border: 0; background: none; padding: 0; color: var(--accent); text-decoration: underline; font-size: inherit; text-align: left; }

.pill { display: inline-flex; align-items: center; gap: 6px; border-radius: 999px; padding: 2px 10px; font-size: 13px; font-weight: 600; white-space: nowrap; }
.pill::before { content: ""; width: 7px; height: 7px; border-radius: 50%; background: currentColor; }
.s-Running { color: var(--run); background: var(--run-soft); }
.s-Running::before { animation: pulse 1.4s ease-in-out infinite; }
.s-Succeeded, .s-on { color: var(--ok); background: var(--ok-soft); }
.s-Failed, .s-paused { color: var(--fail); background: var(--fail-soft); }
.s-Dead, .s-off { color: var(--dead); background: var(--dead-soft); }
.s-Pending, .s-Cancelled, .s-Skipped { color: var(--wait); background: var(--wait-soft); }
@keyframes pulse { 50% { opacity: .25; } }
@media (prefers-reduced-motion: reduce) { .s-Running::before, .live-dot { animation: none; } }

/* runs */
.toolbar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 12px; }
.chips { display: flex; gap: 6px; flex-wrap: wrap; }
.chip { border: 1px solid var(--line); background: var(--surface); border-radius: 999px; padding: 4px 12px; font-size: 13px; color: var(--muted); }
.chip[aria-pressed="true"] { background: var(--fg); color: var(--bg); border-color: var(--fg); }
.chip .c { margin-left: 4px; font-weight: 600; }
.field { border: 1px solid var(--line); background: var(--surface); border-radius: 8px; padding: 6px 10px; font-size: 14px; min-width: 0; }
.search { flex: 1 1 200px; }
.table-wrap { background: var(--surface); border: 1px solid var(--line); border-radius: 10px; overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: 14px; }
th { text-align: left; font-size: 12px; font-weight: 600; color: var(--muted); padding: 10px 14px; border-bottom: 1px solid var(--line); white-space: nowrap; }
td { padding: 11px 14px; border-bottom: 1px solid var(--line); vertical-align: middle; white-space: nowrap; }
tbody tr { cursor: pointer; }
tbody tr:hover { background: var(--sunken); }
tbody tr[aria-selected="true"] { background: var(--accent-soft); }
tr:last-child td { border-bottom: 0; }
.job-cell { font-weight: 600; }
.job-cell small { display: block; font-weight: 400; color: var(--muted); }
.err-cell { color: var(--muted); max-width: 280px; overflow: hidden; text-overflow: ellipsis; }
.icons { display: inline-flex; gap: 6px; color: var(--muted); }
.icons svg { width: 16px; height: 16px; }
.run-cards { display: none; }
.empty { padding: 32px; text-align: center; color: var(--muted); }

/* start: one list per queue, the engine state said once in its header */
.start-tools { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-bottom: 16px; }
.start-tools .search { max-width: 420px; }
.note { font-size: 13px; color: var(--muted); margin: 0; }
.group { background: var(--surface); border: 1px solid var(--line); border-radius: 10px; margin-bottom: 16px; overflow: hidden; }
.group-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 10px 16px; background: var(--sunken); border-bottom: 1px solid var(--line); }
.group-head .qname { font-weight: 700; }
.group-warn { padding: 10px 16px; font-size: 14px; background: var(--fail-soft); border-bottom: 1px solid var(--line); display: flex; gap: 8px; align-items: center; }
.group-warn svg { width: 18px; height: 18px; color: var(--fail); }
.job-row { display: grid; grid-template-columns: minmax(0, 1fr) auto auto; gap: 16px; align-items: center; padding: 14px 16px; border-bottom: 1px solid var(--line); }
.job-row:last-child { border-bottom: 0; }
.job-name { font-weight: 600; font-size: 16px; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; overflow-wrap: anywhere; }
.job-desc { margin: 2px 0 0; color: var(--muted); font-size: 14px; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.job-last { font-size: 13px; color: var(--muted); display: grid; justify-items: end; gap: 2px; text-align: right; white-space: nowrap; }
.busy { border: 0; font-size: 12px; font-weight: 600; color: var(--run); background: var(--run-soft); border-radius: 6px; padding: 1px 8px; }
.off-tag { font-size: 12px; font-weight: 600; color: var(--wait); background: var(--wait-soft); border-radius: 6px; padding: 1px 8px; }
.job-row .btn { min-width: 104px; }

.btn { border: 1px solid var(--line); background: var(--surface); border-radius: 8px; padding: 8px 14px; font-weight: 600; font-size: 14px; display: inline-flex; align-items: center; justify-content: center; gap: 6px; min-height: 40px; }
.btn:hover { border-color: var(--fg); }
.btn.primary { background: var(--accent); border-color: var(--accent); color: var(--accent-fg); }
.btn.danger { color: var(--dead); border-color: var(--dead); }
.btn:disabled { opacity: .45; cursor: not-allowed; }
.btn svg { width: 16px; height: 16px; }

/* run drawer */
.scrim { position: fixed; inset: 0; background: var(--scrim); z-index: 20; }
.drawer { position: fixed; top: 0; right: 0; bottom: 0; width: min(580px, 100%); background: var(--surface); z-index: 21; box-shadow: var(--shadow);
          display: flex; flex-direction: column; padding: env(safe-area-inset-top, 0px) env(safe-area-inset-right, 0px) env(safe-area-inset-bottom, 0px) 0; }
.drawer-head { padding: 16px 20px 12px; border-bottom: 1px solid var(--line); display: grid; gap: 8px; }
.drawer-title { display: flex; align-items: flex-start; gap: 10px; }
.drawer-title h2 { margin: 0; font-size: 19px; flex: 1; min-width: 0; overflow-wrap: anywhere; }
.rid { color: var(--muted); font-weight: 500; }
.icon-btn { border: 0; background: none; padding: 6px; border-radius: 8px; color: var(--muted); }
.icon-btn:hover { background: var(--sunken); color: var(--fg); }
.icon-btn svg { width: 20px; height: 20px; }
.drawer-actions { display: flex; gap: 8px; flex-wrap: wrap; }
.drawer-body { overflow-y: auto; padding: 16px 20px 24px; display: grid; gap: 16px; align-content: start; flex: 1; }
.error-box { background: var(--dead-soft); color: var(--dead); border-radius: 8px; padding: 10px 12px; font-size: 14px; overflow-wrap: anywhere; }
.tabs { display: flex; gap: 4px; border-bottom: 1px solid var(--line); }
.tab { border: 0; background: none; padding: 8px 12px; font-weight: 600; font-size: 14px; color: var(--muted); border-bottom: 2px solid transparent; margin-bottom: -1px; display: inline-flex; gap: 6px; align-items: center; }
.tab[aria-selected="true"] { color: var(--accent); border-color: var(--accent); }
.tab .badge { background: var(--sunken); border-radius: 999px; padding: 0 7px; font-size: 12px; color: var(--muted); }
.log { background: #0f1a1d; color: #d7e3e6; border-radius: 8px; padding: 10px 12px; font: 12.5px/1.55 var(--mono); max-height: 55vh; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; }
.log .t { color: #7d9399; } .log .WARN { color: #f0b25a; } .log .INFO { color: #8fd3cf; } .log .ERROR { color: #ff8a80; }
.screen { border-radius: 8px; overflow: hidden; border: 1px solid var(--line); background: #0f1a1d; min-height: 120px; display: grid; place-items: center; }
.screen img, .screen video { display: block; width: 100%; height: auto; }
.viewer:fullscreen { background: #000; display: flex; flex-direction: column; padding: 8px; color: #d7e3e6; }
.viewer:fullscreen .screen { flex: 1; min-height: 0; border: 0; border-radius: 0; background: #000; }
.viewer:fullscreen .screen img, .viewer:fullscreen .screen video { width: 100%; height: 100%; object-fit: contain; }
.viewer:fullscreen .screen-bar { color: #d7e3e6; }
.screen .waiting { color: #98a9b0; padding: 24px; font-size: 14px; text-align: center; }
.screen-bar { display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--muted); padding-top: 8px; flex-wrap: wrap; }
.live-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--dead); animation: pulse 1.2s infinite; }
.stack { display: grid; gap: 10px; }
.parts { display: flex; gap: 6px; flex-wrap: wrap; }

.dialog-scrim { position: fixed; inset: 0; background: var(--scrim); z-index: 30; }
.dialog { position: fixed; left: 50%; top: 50%; transform: translate(-50%, -50%); width: min(420px, calc(100% - 32px)); background: var(--surface); border-radius: 12px;
          box-shadow: var(--shadow); z-index: 31; padding: 20px; display: grid; gap: 12px; }
.dialog h3 { margin: 0; font-size: 17px; overflow-wrap: anywhere; }
.dialog p { margin: 0; color: var(--muted); font-size: 14px; }
.dialog .row { display: flex; gap: 8px; justify-content: flex-end; flex-wrap: wrap; }
.toast { position: fixed; left: 50%; transform: translateX(-50%); bottom: calc(20px + env(safe-area-inset-bottom, 0px)); background: var(--fg); color: var(--bg);
         padding: 10px 16px; border-radius: 10px; z-index: 40; font-size: 14px; box-shadow: var(--shadow); max-width: calc(100% - 32px); }
.toast.bad { background: var(--dead); color: #fff; }

.tabbar { display: none; }

@media (max-width: 760px) {
  .app { grid-template-columns: minmax(0, 1fr); }
  .rail { display: none; }
  .main { padding: 12px max(16px, env(safe-area-inset-right, 0px)) calc(96px + env(safe-area-inset-bottom, 0px)) max(16px, env(safe-area-inset-left, 0px)); }
  .topbar h1 { font-size: 20px; }
  .tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .table-wrap.runs-table { display: none; }
  .run-cards { display: grid; gap: 8px; }
  .run-card { background: var(--surface); border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; display: grid; gap: 6px; text-align: left; width: 100%; }
  .run-card .top { display: flex; align-items: center; gap: 8px; }
  .run-card .name { font-weight: 600; flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .run-card .meta { font-size: 13px; color: var(--muted); display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }
  .run-card .err { font-size: 13px; color: var(--dead); overflow-wrap: anywhere; }
  .drawer { width: 100%; }
  .tabbar { display: grid; grid-template-columns: repeat(3, 1fr); position: fixed; left: 0; right: 0; bottom: 0; z-index: 15; background: var(--surface);
            border-top: 1px solid var(--line); padding: 0 env(safe-area-inset-right, 0px) env(safe-area-inset-bottom, 0px) env(safe-area-inset-left, 0px); }
  .tabbar button { border: 0; background: none; padding: 8px 4px 10px; display: grid; justify-items: center; gap: 2px; font-size: 12px; color: var(--muted); position: relative; }
  .tabbar button[aria-current="page"] { color: var(--accent); }
  .tabbar svg { width: 22px; height: 22px; }
  .tabbar .nav-count { position: absolute; top: 4px; left: calc(50% + 8px); margin: 0; font-size: 11px; }
  /* touch: every control at least 44 px tall, 8 px apart */
  .chip, .tab, .field, .btn { min-height: var(--tap); }
  .chip { padding: 0 14px; }
  .chips, .toolbar { gap: 8px; }
  .icon-btn { min-width: var(--tap); min-height: var(--tap); display: grid; place-items: center; }
  .toolbar .field { flex: 1 1 140px; }
  .job-row { grid-template-columns: minmax(0, 1fr) auto; gap: 10px 12px; }
  .job-info { grid-column: 1 / -1; }
  .job-last { justify-items: start; text-align: left; grid-auto-flow: column; gap: 8px; align-items: center; }
  .start-tools .search { max-width: none; }
}
"""

# Every value from the server is shown with textContent (h() and append), never parsed as HTML, so a log line
# or job name that contains markup cannot inject a script. Icons are built with createElementNS.
APP_JS = r"""
"use strict";
const SVGNS = "http://www.w3.org/2000/svg";
const ICONS = {
  overview: [["rect", { x: 3, y: 3, width: 7, height: 9, rx: 1.5 }], ["rect", { x: 14, y: 3, width: 7, height: 5, rx: 1.5 }],
             ["rect", { x: 14, y: 12, width: 7, height: 9, rx: 1.5 }], ["rect", { x: 3, y: 16, width: 7, height: 5, rx: 1.5 }]],
  runs: [["path", { d: "M8 6h13M8 12h13M8 18h13" }], ["circle", { cx: 3.5, cy: 6, r: 1 }], ["circle", { cx: 3.5, cy: 12, r: 1 }], ["circle", { cx: 3.5, cy: 18, r: 1 }]],
  start: [["circle", { cx: 12, cy: 12, r: 9 }], ["path", { d: "M10 8.5v7l6-3.5z", fill: "currentColor" }]],
  close: [["path", { d: "M6 6l12 12M18 6L6 18" }]],
  video: [["rect", { x: 3, y: 6, width: 13, height: 12, rx: 2 }], ["path", { d: "M16 10l5-3v10l-5-3z" }]],
  eye: [["path", { d: "M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z" }], ["circle", { cx: 12, cy: 12, r: 3 }]],
  stop: [["rect", { x: 6, y: 6, width: 12, height: 12, rx: 2 }]],
  play: [["path", { d: "M8 5v14l11-7z", fill: "currentColor", stroke: "none" }]],
  pause: [["rect", { x: 6, y: 5, width: 4, height: 14, rx: 1, fill: "currentColor", stroke: "none" }],
          ["rect", { x: 14, y: 5, width: 4, height: 14, rx: 1, fill: "currentColor", stroke: "none" }]],
  info: [["circle", { cx: 12, cy: 12, r: 9 }], ["path", { d: "M12 11v6M12 7.5v.5" }]],
  expand: [["path", { d: "M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" }]],
};
function icon(name, label) {
  const s = document.createElementNS(SVGNS, "svg");
  for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": 2,
                                        "stroke-linecap": "round", "stroke-linejoin": "round" })) s.setAttribute(k, v);
  if (label) { s.setAttribute("role", "img"); s.setAttribute("aria-label", label); }
  else { s.setAttribute("aria-hidden", "true"); s.setAttribute("focusable", "false"); }
  for (const [tag, attrs] of ICONS[name]) {
    const el = document.createElementNS(SVGNS, tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    s.append(el);
  }
  return s;
}
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid instanceof Node ? kid : String(kid));
  return el;
}
const $ = (id) => document.getElementById(id);
// like h(): null/false dropped, arrays flattened (replaceChildren would print them as text)
function fill(el, ...kids) { el.replaceChildren(...kids.flat(Infinity).filter((k) => k != null && k !== false)); return el; }

const STATUS_TH = { Running: "กำลังรัน", Pending: "รอคิว", Succeeded: "สำเร็จ", Failed: "ล้มเหลว (retry)", Dead: "ล้มเหลว",
                    Cancelled: "ยกเลิก", Skipped: "ข้าม" };
const VIEWS = { overview: "ภาพรวม", runs: "งาน", start: "สั่งรัน" };
const LIVE_STATUS = { "no-helper": "ตัวจับภาพของคิวนี้ไม่ทำงาน", "no-job": "งานนี้ไม่ได้รันอยู่แล้ว", "waiting": "รอภาพ..." };
const POLL_MS = 3000, LIVE_MS = 2000, STALE_SEC = 10;

const S = { data: null, sig: "", updatedAt: 0, error: null, view: "overview", filter: "all", queue: "all", q: "", jobQ: "",
            sel: null, selRun: null, tab: "log", logAfter: 0, logLines: 0, livePaused: false };

// ---- time: the server's local "YYYY-MM-DD HH:MM:SS" strings ----
function parseTs(s) { if (!s) return null; const m = /^(\d+)-(\d+)-(\d+) (\d+):(\d+):(\d+)$/.exec(s); return m ? new Date(+m[1], m[2] - 1, +m[3], +m[4], +m[5], +m[6]) : null; }
function serverNow() { return S.data ? new Date(parseTs(S.data.now).getTime() + (Date.now() - S.updatedAt)) : new Date(); }
function showTs(s) { if (!s) return "–"; return S.data && s.slice(0, 10) !== S.data.now.slice(0, 10) ? s.slice(5, 16) : s.slice(11); }
function dur(r) {
  const a = parseTs(r.started_at), b = r.finished_at ? parseTs(r.finished_at) : (r.status === "Running" ? serverNow() : null);
  if (!a || !b) return "–";
  const s = Math.max(0, Math.round((b - a) / 1000));
  return s >= 3600 ? `${Math.floor(s / 3600)} ชม. ${Math.floor(s % 3600 / 60)} นาที` : s >= 60 ? `${Math.floor(s / 60)} นาที ${s % 60} วินาที` : `${s} วินาที`;
}

// ---- data helpers ----
const operator = () => S.data && S.data.user.role === "operator";
function allRuns() {
  const seen = new Map();
  for (const r of [...S.data.active, ...S.data.recent]) seen.set(r.id, r);
  return [...seen.values()].sort((a, b) => b.id - a.id);
}
const screenOf = (q) => (S.data.screen || []).find((s) => s.queue === q);
const engineOf = (q) => S.data.engines.find((e) => e.queue === q) || { queue: q, running: false };
const pill = (status) => h("span", { class: `pill s-${status}` }, STATUS_TH[status] || status);
function enginePill(e) {
  if (!e.running) return h("span", { class: "pill s-off" }, "engine หยุด");
  if (e.stopping) return h("span", { class: "pill s-paused" }, "engine กำลังหยุด");
  if (e.paused) return h("span", { class: "pill s-paused" }, "คิว pause อยู่");
  return h("span", { class: "pill s-on" }, "engine ทำงาน");
}
const hostLine = (e) => (e.host ? `${e.host} · heartbeat ${showTs(e.heartbeat)}` : "–");
const failedCount = () => (S.data && ((S.data.today.Dead || 0))) || 0;

// ---- server ----
async function api(path, opts) {
  const r = await fetch(path, Object.assign({ cache: "no-store", credentials: "same-origin" }, opts));
  const data = await r.json().catch(() => ({ error: r.status + " " + r.statusText }));
  if (!r.ok) throw new Error(data.error || (r.status + " " + r.statusText));
  return data;
}
async function post(path) { return api(path, { method: "POST", headers: { "X-Orch-Request": "1" } }); }
let pollTimer = null;
async function refresh() {
  try {
    const d = await api("/api/state");
    S.data = d; S.updatedAt = Date.now(); S.error = null;
    // Heartbeats change every few seconds: they are updated in place (renderChrome), not by a re-render
    // that would close an open <select> and drop the keyboard focus.
    const sig = JSON.stringify(d, (k, v) => (k === "now" || k === "heartbeat" ? undefined : v));
    if (sig !== S.sig) { S.sig = sig; render(); } else { renderChrome(); }
    if (S.sel != null) { await pollLog(); updateDrawer(); }
  } catch (e) { S.error = e.message; renderChrome(); }
}
function schedule() {
  clearInterval(pollTimer); pollTimer = null;
  if (document.visibilityState === "visible") { refresh(); pollTimer = setInterval(refresh, POLL_MS); }
  syncLive();
}

// ---- navigation (a history entry per view: the back button works) ----
function go(view) { closeRun(true); if (location.hash !== "#" + view) location.hash = view; else { S.view = view; render(); } }
function fromHash() { const v = (location.hash || "").slice(1); S.view = Object.prototype.hasOwnProperty.call(VIEWS, v) ? v : "overview"; }
function renderNav() {
  const items = Object.entries(VIEWS).map(([k, label]) => ({ k, label, count: k === "runs" ? failedCount() : 0 }));
  const mk = (cls, it) => h("button", { class: cls, type: "button", "aria-current": S.view === it.k ? "page" : null, onclick: () => go(it.k) },
    icon(it.k), cls ? it.label : h("span", {}, it.label), it.count ? h("span", { class: "nav-count num", title: "ล้มเหลววันนี้" }, it.count) : null);
  fill($("rail-nav"), ...items.map((it) => mk("nav-btn", it)));
  fill($("tabbar"), ...items.map((it) => mk("", it)));
}

// ---- overview ----
function viewOverview() {
  const t = S.data.today, runs = allRuns();
  const tile = (cls, label, value, hint, filter) => h("button", { class: `tile ${cls}`, type: "button", onclick: () => { S.filter = filter; go("runs"); } },
    h("span", { class: "label" }, label), h("span", { class: "value num" }, value), h("span", { class: "hint" }, hint));
  const done = (t.Succeeded || 0) + (t.Dead || 0) + (t.Failed || 0) + (t.Cancelled || 0) + (t.Skipped || 0);
  const stoppedWaiting = runs.filter((r) => r.status === "Pending" && !engineOf(r.queue).running).length;
  const fails = runs.filter((r) => r.status === "Dead" || r.status === "Failed").slice(0, 5);
  return [
    h("div", { class: "tiles" },
      tile("dead", "ล้มเหลววันนี้", t.Dead || 0, (t.Failed || 0) + " ครั้งที่ retry ต่อ", "Dead"),
      tile("run", "กำลังรัน", t.Running || 0, "ทุกคิว", "Running"),
      tile("", "รอคิว", t.Pending || 0, stoppedWaiting ? stoppedWaiting + " งานรอ engine ที่หยุดอยู่" : "พร้อมรันเมื่อ engine ว่าง", "Pending"),
      tile("ok", "สำเร็จวันนี้", t.Succeeded || 0, "จาก " + done + " งานที่จบวันนี้", "Succeeded")),
    h("section", { class: "section" }, h("h2", {}, "คิวและ engine"),
      h("div", { class: "queues" }, S.data.engines.map((e) => {
        const cur = runs.find((r) => r.queue === e.queue && r.status === "Running");
        const waiting = runs.filter((r) => r.queue === e.queue && r.status === "Pending").length;
        const sc = screenOf(e.queue);
        return h("div", { class: "queue-card" },
          h("div", { class: "queue-head" }, h("span", { class: "queue-name" }, "คิว " + e.queue), h("span", { class: "spacer" }), enginePill(e)),
          h("dl", { class: "facts" },
            h("dt", {}, "กำลังรัน"), h("dd", {}, cur ? h("button", { class: "text-link", type: "button", onclick: () => openRun(cur) }, `#${cur.id} ${cur.job_name}`) : "–"),
            h("dt", {}, "รอคิว"), h("dd", { class: "num" }, waiting ? waiting + " งาน" : "–"),
            operator() ? [h("dt", {}, "ตัวจับภาพ"), h("dd", {}, !sc ? "ไม่ได้ติดตั้ง"
              : h("span", { class: "state-line" }, h("span", { class: `dot ${sc.helper_running ? "on" : "off"}` }), sc.helper_running ? "ทำงาน" : "ไม่ทำงาน"))] : null,
            h("dt", {}, "เครื่อง"), h("dd", { "data-hb": e.queue }, hostLine(e))),
          cur && sc && sc.helper_running && operator() ? h("button", { class: "btn", type: "button", onclick: () => openRun(cur, "screen") }, icon("eye"), "ดูหน้าจอสด") : null);
      }))),
    h("section", { class: "section" }, h("h2", {}, "ล้มเหลวล่าสุด"), runList(fails, "ยังไม่มีงานที่ล้มเหลว")),
  ];
}

// ---- runs ----
const FILTERS = [["all", "ทั้งหมด"], ["Running", "กำลังรัน"], ["Pending", "รอคิว"], ["Dead", "ล้มเหลว"], ["Succeeded", "สำเร็จ"], ["Cancelled", "ยกเลิก"]];
const matches = (r, f) => f === "all" || r.status === f || (f === "Dead" && r.status === "Failed");
function filteredRuns() {
  const q = S.q.trim().toLowerCase();
  return allRuns().filter((r) => matches(r, S.filter) && (S.queue === "all" || r.queue === S.queue)
    && (!q || r.job_name.toLowerCase().includes(q) || String(r.id) === q.replace("#", "")));
}
function viewRuns() {
  const runs = allRuns();
  return [
    h("div", { class: "toolbar" },
      h("div", { class: "chips", role: "group", "aria-label": "กรองตามสถานะ" }, FILTERS.map(([k, label]) =>
        h("button", { class: "chip", type: "button", "aria-pressed": String(S.filter === k), onclick: () => { S.filter = k; render(); } },
          label, h("span", { class: "c num" }, runs.filter((r) => matches(r, k)).length)))),
      h("select", { class: "field", id: "queue-filter", "aria-label": "คิว", onchange: (e) => { S.queue = e.target.value; render(); } },
        [["all", "ทุกคิว"], ...S.data.engines.map((e) => [e.queue, "คิว " + e.queue])].map(([v, l]) => h("option", { value: v, selected: S.queue === v }, l))),
      h("input", { class: "field search", id: "run-search", type: "search", placeholder: "ค้นหาชื่องานหรือเลข run", "aria-label": "ค้นหางาน",
        value: S.q, oninput: (e) => { S.q = e.target.value; fill($("run-list"), runList(filteredRuns(), "ไม่มีงานตามตัวกรองนี้")); } })),
    h("div", { id: "run-list" }, runList(filteredRuns(), "ไม่มีงานตามตัวกรองนี้")),
    h("p", { class: "note" }, "แสดงงานที่กำลังรัน รอคิว และ 50 run ล่าสุด · เวลาทั้งหมดเป็นเวลาของเครื่อง Orch"),
  ];
}
function runList(list, emptyText) {
  if (!list.length) return h("div", { class: "table-wrap" }, h("div", { class: "empty" }, emptyText));
  const media = (r) => h("span", { class: "icons" },
    r.videos && r.videos.length ? icon("video", "มีวิดีโอ") : null,
    operator() && r.status === "Running" && screenOf(r.queue) ? icon("eye", "ดูหน้าจอสดได้") : null);
  const when = (r) => r.started_at ? showTs(r.started_at) : "รอตั้งแต่ " + showTs(r.scheduled_at);
  const errText = (r) => r.status === "Cancelled" ? "" : (r.error || "");
  const table = h("div", { class: "table-wrap runs-table" }, h("table", {},
    h("thead", {}, h("tr", {}, ["#", "งาน", "สถานะ", "คิว", "เริ่ม", "ใช้เวลา", "สาเหตุ", ""].map((t) => h("th", { scope: "col" }, t)))),
    h("tbody", {}, list.map((r) => h("tr", { "aria-selected": String(S.sel === r.id), tabindex: "0", onclick: () => openRun(r),
      onkeydown: (e) => { if (e.key === "Enter") openRun(r); } },
      h("td", { class: "num" }, r.id),
      h("td", { class: "job-cell" }, r.job_name, r.attempt > 1 ? h("small", {}, `ครั้งที่ ${r.attempt}`) : null),
      h("td", {}, pill(r.status)), h("td", {}, r.queue), h("td", { class: "num" }, when(r)), h("td", { class: "num" }, dur(r)),
      h("td", { class: "err-cell", title: errText(r) }, errText(r)), h("td", {}, media(r)))))));
  const cards = h("div", { class: "run-cards" }, list.map((r) => h("button", { class: "run-card", type: "button", onclick: () => openRun(r) },
    h("div", { class: "top" }, h("span", { class: "name" }, r.job_name), pill(r.status)),
    h("div", { class: "meta" }, h("span", { class: "num" }, "#" + r.id), h("span", {}, "คิว " + r.queue), h("span", { class: "num" }, when(r)),
      r.started_at ? h("span", { class: "num" }, dur(r)) : null, media(r)),
    errText(r) ? h("div", { class: "err" }, errText(r)) : null)));
  return h("div", {}, table, cards);
}

// ---- start ----
function viewStart() {
  return [
    h("div", { class: "start-tools" },
      h("input", { class: "field search", id: "job-search", type: "search", placeholder: "ค้นหางาน", "aria-label": "ค้นหางาน", value: S.jobQ,
        oninput: (e) => { S.jobQ = e.target.value; fill($("job-groups"), ...jobGroups()); } }),
      h("span", { class: "note" }, "เฉพาะงานที่เปิด Remote run · สร้างหรือแก้งานจาก GUI หรือ CLI บนเครื่อง")),
    h("div", { id: "job-groups" }, jobGroups()),
  ];
}
function jobGroups() {
  const q = S.jobQ.trim().toLowerCase();
  const names = [...new Set(S.data.jobs.map((j) => j.queue))].sort();
  const groups = names.map((qn) => ({ e: engineOf(qn), list: S.data.jobs.filter((j) => j.queue === qn
    && (!q || j.name.toLowerCase().includes(q) || (j.description || "").toLowerCase().includes(q))) })).filter((g) => g.list.length);
  if (!S.data.jobs.length) return [h("div", { class: "group" }, h("div", { class: "empty" }, "ยังไม่มีงานที่เปิด Remote run: เปิดได้จาก GUI หรือ orch.py change <งาน> --remote-run บนเครื่อง"))];
  if (!groups.length) return [h("div", { class: "group" }, h("div", { class: "empty" }, "ไม่พบงานที่ตรงกับคำค้น"))];
  return groups.map(({ e, list }) => h("section", { class: "group", "aria-label": "คิว " + e.queue },
    h("div", { class: "group-head" }, h("span", { class: "qname" }, "คิว " + e.queue), enginePill(e)),
    e.running ? null : h("div", { class: "group-warn" }, icon("info"), h("span", {}, "สั่งรันได้ แต่งานจะรอคิวจนกว่า engine ของคิวนี้จะกลับมาทำงาน")),
    list.map((j) => jobRow(j, e))));
}
function jobRow(j, e) {
  const runs = allRuns();
  const last = runs.find((r) => r.job_name === j.name && r.finished_at);
  const active = runs.find((r) => r.job_name === j.name && (r.status === "Running" || r.status === "Pending"));
  const can = operator() && j.enabled;
  return h("div", { class: "job-row" },
    h("div", { class: "job-info" },
      h("div", { class: "job-name" }, j.name,
        j.enabled ? null : h("span", { class: "off-tag" }, "ปิดอยู่"),
        active ? h("button", { class: "busy", type: "button", onclick: () => openRun(active) }, (active.status === "Running" ? "กำลังรัน" : "รอคิว") + " #" + active.id) : null),
      j.description ? h("p", { class: "job-desc" }, j.description) : null),
    h("div", { class: "job-last" }, last ? [h("span", {}, "ครั้งล่าสุด"), pill(last.status), h("span", { class: "num" }, showTs(last.finished_at))] : h("span", {}, "ไม่มีใน 50 run ล่าสุด")),
    h("button", { class: "btn primary", type: "button", disabled: !can,
      title: !operator() ? "ต้องเป็น operator" : !j.enabled ? "งานนี้ถูกปิดอยู่บนเครื่อง" : null,
      onclick: () => ask(`รัน ${j.name} เดี๋ยวนี้?`,
        (active ? `งานนี้${active.status === "Running" ? "กำลังรัน" : "รอคิว"}อยู่แล้ว (#${active.id}) ถ้ารันจะได้อีกรอบหนึ่งต่อคิว ` : "")
        + `งานจะเข้าคิว ${j.queue}` + (e.running ? " และเริ่มเมื่อ engine ว่าง" : " แต่ engine ของคิวนี้หยุดอยู่"),
        "รันเดี๋ยวนี้", "ไม่รัน", () => startJob(j)) }, icon("play"), "รัน"));
}
async function startJob(j) {
  try {
    const d = await post("/api/jobs/" + encodeURIComponent(j.name) + "/run");
    toast(`สั่งรัน ${j.name} แล้ว (#${d.run_id})`);
    refresh();
  } catch (e) { toast("สั่งรันไม่ได้: " + e.message, true); }
}

// ---- run drawer: built once per run; refresh() updates its head, the log is appended to ----
function openRun(r, tab) {
  S.sel = r.id; S.selRun = r; S.tab = tab || "log"; S.logAfter = 0; S.logLines = 0; S.livePaused = false;
  buildDrawer();  // builds the Log panel, which starts reading the log
}
function closeRun(quiet) {
  if (S.sel == null) return;
  S.sel = null; S.selRun = null; stopLive();
  fill($("drawer-root"));
  if (!quiet) render();
}
function liveAvailable(r) { const sc = operator() && screenOf(r.queue); return !!(sc && r.status === "Running"); }
function drawerTabs(r) {
  return [["log", "Log"], liveAvailable(r) ? ["screen", "หน้าจอสด"] : null,
          r.videos && r.videos.length ? ["video", "วิดีโอ", r.videos.length] : null].filter(Boolean);
}
function buildDrawer() {
  const r = S.selRun;
  fill($("drawer-root"), 
    h("div", { class: "scrim", onclick: () => closeRun() }),
    h("aside", { class: "drawer", role: "dialog", "aria-modal": "true", "aria-label": `run #${r.id} ${r.job_name}` },
      h("div", { class: "drawer-head", id: "drawer-head" }),
      h("div", { class: "drawer-body" },
        h("dl", { class: "facts", id: "drawer-facts" }), h("div", { id: "drawer-error" }),
        h("div", { class: "tabs", role: "tablist", id: "drawer-tabs" }), h("div", { id: "drawer-panel" }))));
  updateDrawer(true);
}
function updateDrawer(rebuildPanel) {
  if (S.sel == null) return;
  const fresh = allRuns().find((x) => x.id === S.sel);
  if (fresh) S.selRun = Object.assign({}, S.selRun, fresh);
  const r = S.selRun;
  const tabs = drawerTabs(r);
  if (!tabs.some(([k]) => k === S.tab)) { S.tab = "log"; rebuildPanel = true; }
  const actions = [];
  if (r.status === "Running" || r.status === "Pending")
    actions.push(h("button", { class: "btn danger", type: "button", disabled: !operator(), title: operator() ? null : "ต้องเป็น operator",
      onclick: () => ask(`ยกเลิก #${r.id} ${r.job_name}?`, r.status === "Running" ? "engine จะหยุดโปรเซสของงานนี้ภายในประมาณ 2 วินาที ย้อนกลับไม่ได้" : "งานจะไม่ถูกรัน",
        "ยกเลิกงาน", "ไม่ยกเลิก", () => cancelRun(r)) }, icon("stop"), "ยกเลิกงาน"));
  if (liveAvailable(r) && S.tab !== "screen") actions.push(h("button", { class: "btn", type: "button", onclick: () => setTab("screen") }, icon("eye"), "ดูหน้าจอสด"));
  if (r.videos && r.videos.length && S.tab !== "video") actions.push(h("button", { class: "btn", type: "button", onclick: () => setTab("video") }, icon("video"), "ดูวิดีโอ"));
  fill($("drawer-head"), 
    h("div", { class: "drawer-title" }, h("h2", {}, r.job_name, h("span", { class: "rid num" }, "  #" + r.id)),
      h("button", { class: "icon-btn", type: "button", "aria-label": "ปิด", onclick: () => closeRun() }, icon("close"))),
    h("div", { class: "state-line" }, pill(r.status), h("span", { class: "note" }, `คิว ${r.queue} · ครั้งที่ ${r.attempt} · trigger ${r.trigger}`)),
    actions.length ? h("div", { class: "drawer-actions" }, actions) : null);
  const e = engineOf(r.queue);
  fill($("drawer-facts"), 
    h("dt", {}, "เข้าคิว"), h("dd", { class: "num" }, showTs(r.scheduled_at)),
    h("dt", {}, "เริ่ม"), h("dd", { class: "num" }, r.started_at ? showTs(r.started_at) : "ยังไม่เริ่ม"),
    h("dt", {}, "จบ"), h("dd", { class: "num" }, showTs(r.finished_at)),
    h("dt", {}, "ใช้เวลา"), h("dd", { class: "num" }, dur(r)),
    r.exit_code != null ? [h("dt", {}, "exit code"), h("dd", { class: "num" }, r.exit_code)] : null,
    r.status === "Pending" && !e.running ? [h("dt", {}, "หมายเหตุ"), h("dd", { class: "warn-text" }, "engine ของคิวนี้หยุดอยู่")] : null);
  fill($("drawer-error"), r.error && r.status !== "Cancelled" ? h("div", { class: "error-box" }, r.error) : "");
  fill($("drawer-tabs"), ...tabs.map(([k, label, n]) => h("button", { class: "tab", type: "button", role: "tab", "aria-selected": String(S.tab === k),
    onclick: () => setTab(k) }, label, n ? h("span", { class: "badge num" }, n) : null)));
  if (rebuildPanel) buildPanel();
}
// Full screen of the viewer (the image or video together with its bar, so this button, the pause button and the
// "ภาพเมื่อ" time stay on screen). Esc or this button leaves it. Hidden where the browser has no Fullscreen API (iPhone).
function fullBtn() {
  return h("button", { class: "btn", type: "button", id: "full-toggle", hidden: !document.fullscreenEnabled, onclick: () => {
    if (document.fullscreenElement) document.exitFullscreen();
    else { const v = $("viewer"); if (v) v.requestFullscreen().catch(() => toast("เปิดเต็มจอไม่ได้ในเบราว์เซอร์นี้", true)); } } },
    icon("expand"), document.fullscreenElement ? "ออกจากเต็มจอ" : "เต็มจอ");
}
document.addEventListener("fullscreenchange", () => {
  const b = $("full-toggle");
  if (b) fill(b, icon("expand"), document.fullscreenElement ? "ออกจากเต็มจอ" : "เต็มจอ");
});
function setTab(k) { S.tab = k; S.livePaused = false; stopLive(); updateDrawer(true); }
function buildPanel() {
  const r = S.selRun;
  let panel;
  if (S.tab === "log") panel = h("div", { class: "stack" },
    h("p", { class: "note", id: "log-note", hidden: true }, "ซ่อน output ของงาน (สิ่งที่งานพิมพ์ออกมา อาจมีข้อมูลลูกค้า) ดูได้เฉพาะ operator · บรรทัดของ Orch เช่นเริ่ม จบ และสาเหตุยังแสดงครบ"),
    h("div", { class: "log", id: "log", role: "log", "aria-label": "log ของ run" }));
  else if (S.tab === "screen") panel = h("div", {},
    h("div", { class: "viewer", id: "viewer" },
    h("div", { class: "screen", id: "live-box" }, h("div", { class: "waiting", id: "live-wait" }, "กำลังขอภาพ...")),
    h("div", { class: "screen-bar" }, h("span", { class: "live-dot", id: "live-dot" }), h("span", { id: "live-status" }), h("span", { class: "spacer" }),
      h("button", { class: "btn", type: "button", id: "live-toggle", onclick: () => { S.livePaused = !S.livePaused; syncLive(); } }), fullBtn())),
    h("p", { class: "note" }, "ภาพอัปเดตทุก 2 วินาที และหยุดเองเมื่อซ่อนแท็บหรือปิดแผงนี้ (เครื่องหยุดจับภาพภายใน 30 วินาที) · การดูถูกบันทึก"));
  else panel = h("div", { class: "stack" },
    h("div", { class: "parts", role: "group", "aria-label": "ส่วนของวิดีโอ" }, r.videos.map((n, i) => h("button", { class: "chip", type: "button", "aria-pressed": String(i === 0),
      onclick: (ev) => { for (const b of ev.currentTarget.parentNode.children) b.setAttribute("aria-pressed", String(b === ev.currentTarget));
                        $("video").src = `/api/runs/${r.id}/video?n=${n}`; } }, "ส่วนที่ " + n))),
    h("div", { class: "viewer", id: "viewer" },
    h("div", { class: "screen" }, h("video", { id: "video", controls: true, playsinline: true, preload: "none", src: `/api/runs/${r.id}/video?n=${r.videos[0]}` })),
    h("div", { class: "screen-bar", hidden: !document.fullscreenEnabled }, h("span", { class: "spacer" }), fullBtn())),
    h("p", { class: "note" }, "วิดีโอหน้าจอของ run นี้ เก็บไว้เฉพาะงานที่ล้มเหลว และลบเองเมื่อครบอายุ"));
  fill($("drawer-panel"), panel);
  if (S.tab === "log") { S.logAfter = 0; S.logLines = 0; pollLog(); }
  syncLive();
}
// One read at a time per Log panel: two reads from the same `after` would append the same lines twice.
let logBox = null, logBusy = false;
async function pollLog() {
  const box = $("log");
  if (S.sel == null || S.tab !== "log" || !box || (logBusy && logBox === box)) return;
  const id = S.sel;
  logBusy = true; logBox = box;
  try {
    const d = await api(`/api/runs/${id}/logs?after=${S.logAfter}`);
    if (S.sel !== id || $("log") !== box) return;
    S.selRun = Object.assign({}, S.selRun, d.run);
    const atEnd = box.scrollTop + box.clientHeight >= box.scrollHeight - 4;
    if ($("log-note")) $("log-note").hidden = !d.output_hidden;
    if (d.lines.length && !S.logLines) fill(box);  // drop the "no log yet" note
    for (const l of d.lines) {
      box.append(h("div", {}, h("span", { class: "t" }, showTs(l.ts) + " "), h("span", { class: l.level }, l.level.padEnd(4) + " "), l.message));
      S.logAfter = l.id; S.logLines++;
    }
    if (!S.logLines && !box.childNodes.length) box.append(h("div", { class: "t" }, "ยังไม่มี log"));
    if (atEnd) box.scrollTop = box.scrollHeight;
    if (d.more) setTimeout(pollLog, 0);
  } catch (e) { toast("อ่าน log ไม่ได้: " + e.message, true); }
  finally { if (logBox === box) logBusy = false; }
}
async function cancelRun(r) {
  try { await post(`/api/runs/${r.id}/cancel`); toast(`ยกเลิก #${r.id} แล้ว`); refresh(); }
  catch (e) { toast("ยกเลิกไม่ได้: " + e.message, true); }
}

// ---- live view: each image request keeps capture on for 30 s, so stopping the requests (pause, hidden tab,
// closed drawer) is what turns capture off on the machine ----
let liveTimer = null, liveUrl = null, liveBusy = false;
function dropLiveImage() { if (liveUrl) URL.revokeObjectURL(liveUrl); liveUrl = null; }
function stopLive() { clearInterval(liveTimer); liveTimer = null; if (!$("live-img")) dropLiveImage(); }
function syncLive() {
  stopLive();
  if (S.sel == null || S.tab !== "screen" || !$("live-box")) return;
  const on = !S.livePaused && document.visibilityState === "visible";
  $("live-dot").hidden = !on;
  fill($("live-toggle"), icon(on ? "pause" : "play"), on ? "หยุดดู" : "ดูต่อ");
  if (!on) { $("live-status").textContent = "หยุดดูอยู่"; return; }
  pollLive(); liveTimer = setInterval(pollLive, LIVE_MS);
}
async function pollLive() {
  const r = S.selRun, box = $("live-box");
  if (!r || !box) return stopLive();
  if (liveBusy) return;  // one request at a time: a slow answer must not be overtaken by an older frame
  liveBusy = true;
  // An answer is used only by the panel that asked: the drawer may have closed or moved to another run.
  const mine = () => $("live-box") === box && S.tab === "screen" && S.selRun && S.selRun.id === r.id;
  try {
    const res = await fetch("/api/screen/" + encodeURIComponent(r.queue), { cache: "no-store", credentials: "same-origin", headers: { "X-Orch-Request": "1" } });
    if (!mine()) return;
    if (res.status === 200) {
      const blob = await res.blob();
      if (!mine()) return;
      const url = URL.createObjectURL(blob);
      let img = $("live-img");
      if (!img) { img = h("img", { id: "live-img", alt: "หน้าจอของเครื่อง คิว " + r.queue }); fill($("live-box"), img); }
      img.src = url;
      if (liveUrl) URL.revokeObjectURL(liveUrl);
      liveUrl = url;
      $("live-status").textContent = "ภาพเมื่อ " + new Date().toLocaleTimeString("th-TH");
    } else if (res.status === 204) {
      fill(box, h("div", { class: "waiting" }, LIVE_STATUS[res.headers.get("X-Orch-Screen")] || "ยังไม่มีภาพ"));
      dropLiveImage();
      $("live-status").textContent = "";
    } else {
      const d = await res.json().catch(() => ({}));
      if (mine()) $("live-status").textContent = d.error || (res.status + " " + res.statusText);
    }
  } catch (e) { if (mine()) $("live-status").textContent = "ดึงภาพไม่ได้: " + e.message; }
  finally { liveBusy = false; }
}

// ---- dialog + toast (the page's own: native ask() blocks the poll and looks foreign on phones) ----
function ask(title, text, okLabel, cancelLabel, onOk) {
  const close = () => { fill($("dialog-root")); document.removeEventListener("keydown", esc, true); };
  const esc = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
  const cancel = h("button", { class: "btn", type: "button", onclick: close }, cancelLabel);
  fill($("dialog-root"), h("div", { class: "dialog-scrim", onclick: close }),
    h("div", { class: "dialog", role: "alertdialog", "aria-modal": "true", "aria-label": title }, h("h3", {}, title), h("p", {}, text),
      h("div", { class: "row" }, cancel, h("button", { class: "btn primary", type: "button", onclick: () => { close(); onOk(); } }, okLabel))));
  document.addEventListener("keydown", esc, true);
  cancel.focus();
}
let toastTimer = null;
function toast(msg, bad) {
  fill($("toast-root"), h("div", { class: "toast" + (bad ? " bad" : ""), role: "status" }, msg));
  clearTimeout(toastTimer); toastTimer = setTimeout(() => fill($("toast-root")), bad ? 6000 : 2600);
}

// ---- machine switcher (F6): links to the other Orch machines of the company, from ORCH_WEB_SITES ----
let sitesSig = null, siteHere = "";
const hostOf = (url) => { try { return new URL(url).host; } catch (e) { return null; } };
function renderSites() {
  const sites = (S.data.sites || []).filter((s) => s.url.startsWith("https://") && hostOf(s.url)), sig = JSON.stringify(sites);
  if (sig === sitesSig) return;  // rebuilt only when the list changes, so an open dropdown survives a refresh
  sitesSig = sig;
  const sel = $("site");
  sel.closest(".site").hidden = !sites.length;
  const here = sites.find((s) => hostOf(s.url) === location.host);
  siteHere = here ? here.url : "";
  fill(sel, here ? null : h("option", { value: "" }, "เครื่องนี้ (" + location.host + ")"),
    sites.map((s) => h("option", { value: s.url }, s.name)));
  sel.value = siteHere;
}
function goSite(e) {
  const url = e.target.value;
  e.target.value = siteHere;  // the menu keeps naming this machine until the other page has loaded
  if (!url.startsWith("https://") || hostOf(url) === location.host) return;
  location.assign(url + "/" + location.hash);
}
// Back from the bfcache restores the page as it was when it left: show this machine in the menu again.
window.addEventListener("pageshow", (e) => { if (e.persisted && S.data) { sitesSig = null; renderSites(); } });

// ---- render ----
function renderChrome() {
  if (S.data) {
    renderSites();
    const local = S.data.mode === "local";
    $("who").textContent = local ? "ดูอย่างเดียว (ไม่มีการล็อกอิน)" : `${S.data.user.email} · ${S.data.user.role}`;
    $("rail-clock").textContent = "เวลาเครื่อง " + showTs(S.data.now);
    for (const e of S.data.engines) { const dd = document.querySelector(`[data-hb="${CSS.escape(e.queue)}"]`); if (dd) dd.textContent = hostLine(e); }
    const host = S.data.engines.find((e) => e.host);
    $("rail-host").textContent = host ? "เครื่อง " + host.host : "";
    if (S.view === "overview") $("page-sub").textContent = "สถานะของทุกคิว · เวลาเครื่อง " + showTs(S.data.now);
  }
  const age = S.updatedAt ? Math.round((Date.now() - S.updatedAt) / 1000) : null;
  const stale = S.error || age == null || age > STALE_SEC;
  const el = $("fresh");
  el.className = "fresh" + (stale ? " stale" : "");
  fill(el, h("span", { class: "dot" }),
    age == null ? (S.error ? "ดึงข้อมูลไม่ได้" : "กำลังโหลด...") : stale ? `ข้อมูลเก่า ${age} วินาที` : age <= 1 ? "อัปเดตแล้ว" : `อัปเดตเมื่อ ${age} วินาทีที่แล้ว`,
    stale && age != null ? h("button", { class: "link-btn", type: "button", onclick: refresh }, "ลองใหม่") : null);
  const banner = $("error-banner");
  if (banner) banner.hidden = !S.error;
  if (banner && S.error) banner.lastChild.textContent = "ติดต่อเครื่อง Orch ไม่ได้ (" + S.error + ") ข้อมูลด้านล่างอาจไม่ล่าสุด กำลังลองใหม่ทุก 3 วินาที";
}
function render() {
  renderNav();
  $("page-title").textContent = VIEWS[S.view];
  $("page-sub").textContent = { overview: "", runs: "กดงานเพื่อดู log หน้าจอสด และวิดีโอ", start: "สั่งรันงานที่เปิด Remote run ไว้" }[S.view];
  if (!S.data) { fill($("view"), h("div", { class: "empty" }, S.error ? "ดึงข้อมูลไม่ได้: " + S.error : "กำลังโหลด...")); renderChrome(); return; }
  const active = document.activeElement && document.activeElement.id;
  const banners = [h("div", { class: "banner warn", id: "error-banner", role: "alert", hidden: true }, icon("info"), h("span", {}))];
  if (S.data.mode === "local") banners.push(h("div", { class: "banner info" }, icon("info"),
    h("span", {}, "หน้าเว็บนี้เปิดแบบดูอย่างเดียวโดยไม่มีการล็อกอิน (--no-auth) จึงสั่งรัน ยกเลิก ดูหน้าจอสด และวิดีโอไม่ได้")));
  else if (!operator()) banners.push(h("div", { class: "banner info" }, icon("info"),
    h("span", {}, "คุณเป็น viewer: ดูสถานะและ log ได้ แต่สั่งรัน ยกเลิก ดูหน้าจอสด และวิดีโอไม่ได้ ติดต่อเจ้าของระบบถ้าต้องการสิทธิ์ operator")));
  fill($("view"), ...banners, ...[].concat({ overview: viewOverview, runs: viewRuns, start: viewStart }[S.view]()));
  if (active && $(active) && ["run-search", "job-search", "queue-filter"].includes(active)) {
    const el = $(active); el.focus();
    if (el.setSelectionRange && el.value) el.setSelectionRange(el.value.length, el.value.length);
  }
  renderChrome();
  if (S.sel != null) updateDrawer();
}

document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !document.fullscreenElement && S.sel != null && !$("dialog-root").childNodes.length) closeRun(); });
document.addEventListener("visibilitychange", schedule);
window.addEventListener("hashchange", () => { fromHash(); closeRun(true); render(); });
document.addEventListener("DOMContentLoaded", () => { $("site").addEventListener("change", goSite); fromHash(); render(); schedule(); setInterval(renderChrome, 1000); });
"""

PAGES = {
    "/": ("text/html; charset=utf-8", INDEX_HTML.encode("utf-8")),
    "/app.css": ("text/css; charset=utf-8", APP_CSS.encode("utf-8")),
    "/app.js": ("text/javascript; charset=utf-8", APP_JS.encode("utf-8")),
}
