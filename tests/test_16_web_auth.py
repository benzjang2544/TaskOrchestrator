"""Phase 2 S3: Cloudflare Access JWT checks, roles and operator run/cancel through orch_web."""
import base64
import hashlib
import json
import random
import threading
import time
import urllib.error
import urllib.request
import unittest

from helpers import DBTestCase, orch

import orch_web

TEAM, AUD = "myteam.cloudflareaccess.com", "aud-tag-123"
OP, VIEW = "op@example.com", "viewer@example.com"
CMD = {"command": "echo hi"}


def _probable_prime(bits, rng):
    while True:
        n = rng.getrandbits(bits) | (1 << (bits - 1)) | 1
        if all(n % p for p in (3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37)) and _miller_rabin(n, rng):
            return n


def _miller_rabin(n, rng, rounds=24):
    d, r = n - 1, 0
    while d % 2 == 0:
        d //= 2
        r += 1
    for _ in range(rounds):
        x = pow(rng.randrange(2, n - 2), d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def make_rsa_key(bits=1024, seed=1):
    """Test-only RSA key (deterministic, pure Python): (n, e, d)."""
    rng, e = random.Random(seed), 65537
    while True:
        p, q = _probable_prime(bits // 2, rng), _probable_prime(bits // 2, rng)
        phi = (p - 1) * (q - 1)
        if p != q and phi % e:
            return p * q, e, pow(e, -1, phi)


KEY = make_rsa_key(seed=1)
OTHER_KEY = make_rsa_key(seed=2)


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def sign(n, d, message: bytes) -> bytes:
    k = (n.bit_length() + 7) // 8
    t = orch_web.SHA256_DIGEST_INFO + hashlib.sha256(message).digest()
    em = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return pow(int.from_bytes(em, "big"), d, n).to_bytes(k, "big")


def make_jwt(email=OP, key=KEY, kid="k1", alg="RS256", **claims):
    now = int(time.time())
    body = {"aud": [AUD], "iss": f"https://{TEAM}", "email": email, "iat": now, "nbf": now, "exp": now + 3600}
    body.update(claims)
    h = b64url(json.dumps({"alg": alg, "kid": kid, "typ": "JWT"}).encode())
    p = b64url(json.dumps(body).encode())
    sig = sign(key[0], key[2], f"{h}.{p}".encode())
    return f"{h}.{p}.{b64url(sig)}"


class FakeKeys:
    def __init__(self):
        self.keys = {"k1": (KEY[0], KEY[1])}
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return dict(self.keys)


class TestVerifier(unittest.TestCase):
    def setUp(self):
        self.now = time.time()
        self.keys = FakeKeys()
        self.v = orch_web.AccessVerifier(TEAM, AUD, fetch_keys=self.keys, clock=lambda: self.now)

    def deny(self, token, why):
        with self.assertRaises(orch_web.HttpError) as cm:
            self.v.verify(token)
        self.assertEqual(cm.exception.status, 401)
        self.assertIn(why, str(cm.exception))

    def test_valid_token_gives_lowercase_email(self):
        self.assertEqual(self.v.verify(make_jwt(email="Op@Example.com")), "op@example.com")
        self.assertEqual(self.v.verify(make_jwt(aud=AUD)), OP)  # aud as a plain string

    def test_rejections(self):
        good = make_jwt()
        self.deny(None, "no Cloudflare Access token")
        self.deny("", "no Cloudflare Access token")
        self.deny("abc", "malformed")
        self.deny("a.b.c", "malformed")
        self.deny("x" * (orch_web.MAX_TOKEN + 1), "malformed")
        h, p, s = good.split(".")
        self.deny(f"{h}.{p}.{s[:-4]}AAAA", "bad signature")
        tampered = b64url(json.dumps({**json.loads(orch_web._b64url(p)), "email": "boss@example.com"}).encode())
        self.deny(f"{h}.{tampered}.{s}", "bad signature")
        self.deny(make_jwt(key=OTHER_KEY), "bad signature")
        self.deny(make_jwt(alg="HS256"), "RS256")
        self.deny(make_jwt(alg="none"), "RS256")
        self.deny(make_jwt(aud=["other-app"]), "aud")
        self.deny(make_jwt(iss="https://evil.cloudflareaccess.com"), "iss")
        self.deny(make_jwt(exp=int(self.now) - 61), "expired")
        self.deny(make_jwt(nbf=int(self.now) + 61), "not valid yet")
        self.deny(make_jwt(email=None), "no email")
        self.deny(make_jwt(kid="nope"), "unknown signing key")

    def test_clock_skew_allowed(self):
        self.assertEqual(self.v.verify(make_jwt(exp=int(self.now) - 30, nbf=int(self.now) + 30)), OP)

    def test_key_cache_and_refetch_limits(self):
        far = int(self.now) + 10 * orch_web.KEYS_TTL  # the test clock moves past an hour
        self.v.verify(make_jwt(exp=far))
        self.v.verify(make_jwt(exp=far))
        self.assertEqual(self.keys.calls, 1)  # cached
        self.deny(make_jwt(kid="k2", exp=far), "unknown signing key")
        self.assertEqual(self.keys.calls, 1)  # unknown kid within 60 s: no re-fetch storm
        self.keys.keys["k2"] = (KEY[0], KEY[1])
        self.now += orch_web.KEYS_MIN_REFETCH + 1
        self.assertEqual(self.v.verify(make_jwt(kid="k2", exp=far)), OP)  # rotated key picked up
        self.assertEqual(self.keys.calls, 2)
        self.now += orch_web.KEYS_TTL + 1
        self.v.verify(make_jwt(kid="k2", exp=far))
        self.assertEqual(self.keys.calls, 3)  # refreshed after the TTL

    def test_failed_refresh_keeps_cached_keys_and_backs_off(self):
        self.v.verify(make_jwt(exp=int(self.now) + 10 * orch_web.KEYS_TTL))
        down = [0]

        def broken():
            down[0] += 1
            raise OSError("certs endpoint down")
        self.v._fetch = broken
        self.now += orch_web.KEYS_TTL + 1  # the cache is stale: a refresh is due
        far = int(self.now) + 3600
        for _ in range(5):  # every request: cached key still verifies, one fetch attempt only
            self.assertEqual(self.v.verify(make_jwt(exp=far)), OP)
        self.assertEqual(down[0], 1)
        self.now += orch_web.KEYS_MIN_REFETCH + 1
        self.v.verify(make_jwt(exp=far))
        self.assertEqual(down[0], 2)  # retried after the back-off, not on every request

    def test_refresh_does_not_hold_the_lock_during_the_fetch(self):
        self.v.verify(make_jwt(exp=int(self.now) + 10 * orch_web.KEYS_TTL))
        started, release = threading.Event(), threading.Event()

        def slow():
            started.set()
            release.wait(10)
            return {"k1": (KEY[0], KEY[1])}
        self.v._fetch = slow
        self.now += orch_web.KEYS_TTL + 1
        far = int(self.now) + 3600
        t = threading.Thread(target=self.v.verify, args=(make_jwt(exp=far),))
        t.start()
        self.assertTrue(started.wait(10))
        done = threading.Event()
        threading.Thread(target=lambda: (self.v.verify(make_jwt(exp=far)), done.set())).start()
        self.assertTrue(done.wait(5), "a second request waited for the slow key fetch")
        release.set()
        t.join(10)

    def test_key_server_down(self):
        def broken():
            raise OSError("down")
        v = orch_web.AccessVerifier(TEAM, AUD, fetch_keys=broken, clock=lambda: self.now)
        with self.assertRaises(orch_web.HttpError) as cm:
            v.verify(make_jwt())
        self.assertEqual(cm.exception.status, 503)

    def test_key_server_down_at_start_backs_off(self):
        calls = [0]

        def broken():
            calls[0] += 1
            raise OSError("down")
        v = orch_web.AccessVerifier(TEAM, AUD, fetch_keys=broken, clock=lambda: self.now)
        for _ in range(5):  # nothing cached: 503 each time, but one fetch attempt per minute
            with self.assertRaises(orch_web.HttpError) as cm:
                v.verify(make_jwt())
            self.assertEqual(cm.exception.status, 503)
        self.assertEqual(calls[0], 1)
        v._fetch = self.keys
        self.now += orch_web.KEYS_MIN_REFETCH + 1
        self.assertEqual(v.verify(make_jwt(exp=int(self.now) + 3600)), OP)

    def test_first_fetch_does_not_hold_the_lock(self):
        started, release = threading.Event(), threading.Event()

        def slow():
            started.set()
            release.wait(10)
            return {"k1": (KEY[0], KEY[1])}
        v = orch_web.AccessVerifier(TEAM, AUD, fetch_keys=slow, clock=lambda: self.now)
        t = threading.Thread(target=v.verify, args=(make_jwt(),))
        t.start()
        self.assertTrue(started.wait(10))
        err = []
        done = threading.Event()

        def second():
            try:
                v.verify(make_jwt())
            except orch_web.HttpError as e:
                err.append(e.status)
            done.set()
        threading.Thread(target=second).start()
        self.assertTrue(done.wait(5), "a second request waited for the first key fetch")
        self.assertEqual(err, [503])  # no keys yet: fails fast instead of queueing
        release.set()
        t.join(10)
        self.assertEqual(v.verify(make_jwt()), OP)

    def test_rsa_verify_rejects_wrong_length_and_large_signature(self):
        n, e = KEY[0], KEY[1]
        self.assertFalse(orch_web.rsa_pkcs1_sha256_verify(n, e, b"m", b"\x01"))
        k = (n.bit_length() + 7) // 8
        self.assertFalse(orch_web.rsa_pkcs1_sha256_verify(n, e, b"m", (n + 1).to_bytes(k + 1, "big")[-k:]))
        self.assertTrue(orch_web.rsa_pkcs1_sha256_verify(n, e, b"m", sign(n, KEY[2], b"m")))


class TestAccessFromEnv(unittest.TestCase):
    def test_settings(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"ORCH_WEB_TEAM": "", "ORCH_WEB_AUD": ""}):
            with self.assertRaises(orch.OrchError):
                orch_web.access_auth_from_env()
        with mock.patch.dict(os.environ, {"ORCH_WEB_TEAM": "https://myteam.cloudflareaccess.com/", "ORCH_WEB_AUD": AUD}):
            self.assertEqual(orch_web.access_auth_from_env().verifier.issuer, f"https://{TEAM}")
        with mock.patch.dict(os.environ, {"ORCH_WEB_TEAM": "evil.com/x?", "ORCH_WEB_AUD": AUD}):
            with self.assertRaises(orch.OrchError):
                orch_web.access_auth_from_env()


class TestWebAccessMode(DBTestCase):
    def setUp(self):
        super().setUp()
        orch.set_web_user(self.con, OP, "operator")
        orch.create_job(self.con, "a", "command", CMD, remote_run=1)
        orch.create_job(self.con, "local-only", "command", CMD)
        auth = orch_web.AccessAuth(orch_web.AccessVerifier(TEAM, AUD, fetch_keys=FakeKeys()))
        self.srv = orch_web.make_server("127.0.0.1", 0, auth)
        self.host = "127.0.0.1:%d" % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def req(self, path, method="GET", token=None, headers=None, cookie=False):
        h = dict(headers or {})
        if token and cookie:
            h["Cookie"] = f"CF_Authorization={token}"
        elif token:
            h["Cf-Access-Jwt-Assertion"] = token
        r = urllib.request.Request(f"http://{self.host}{path}", method=method, headers=h,
                                   data=b"" if method == "POST" else None)
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                return resp.status, json.loads(resp.read() or b"null") if path.startswith("/api") else None
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def post(self, path, token, **kw):
        return self.req(path, "POST", token, {"X-Orch-Request": "1", **kw.pop("headers", {})}, **kw)

    def audit(self):
        return [(a["email"], a["action"], a["result"]) for a in reversed(orch.list_web_audit(self.con))]

    def test_every_request_needs_a_valid_token(self):
        for path in ("/", "/api/state", "/app.js"):
            self.assertEqual(self.req(path)[0], 401, path)
        self.assertEqual(self.req("/api/state", token=make_jwt(key=OTHER_KEY))[0], 401)
        self.assertEqual(self.req("/api/state", token=make_jwt(exp=int(time.time()) - 120))[0], 401)
        # The plain email header Access also sends is never trusted on its own.
        status, _ = self.req("/api/state", headers={"Cf-Access-Authenticated-User-Email": OP})
        self.assertEqual(status, 401)
        self.assertEqual(self.post("/api/jobs/a/run", None, headers={"Cf-Access-Authenticated-User-Email": OP})[0], 401)
        self.assertEqual(len(orch.list_runs(self.con)), 0)

    def test_state_shows_identity_from_header_or_cookie(self):
        status, s = self.req("/api/state", token=make_jwt(email=OP))
        self.assertEqual((status, s["mode"], s["user"]), (200, "access", {"email": OP, "role": "operator"}))
        status, s = self.req("/api/state", token=make_jwt(email=VIEW), cookie=True)
        self.assertEqual((status, s["user"]), (200, {"email": VIEW, "role": "viewer"}))

    def test_operator_runs_and_cancels(self):
        status, d = self.post("/api/jobs/a/run", make_jwt())
        self.assertEqual(status, 200)
        run = orch.get_run(self.con, d["run_id"])
        self.assertEqual((run["trigger"], run["status"]), ("web", "Pending"))
        status, d2 = self.post(f"/api/runs/{d['run_id']}/cancel", make_jwt())
        self.assertEqual(status, 200)
        self.assertEqual(orch.get_run(self.con, d["run_id"])["status"], "Cancelled")
        self.assertEqual([a[:2] for a in self.audit()], [(OP, "run"), (OP, "cancel")])

    def test_job_names_with_spaces_and_thai(self):
        import urllib.parse
        for name in ("backup db", "รายงาน ประจำวัน"):
            orch.create_job(self.con, name, "command", CMD, remote_run=1)
            status, d = self.post(f"/api/jobs/{urllib.parse.quote(name)}/run", make_jwt())  # as the page encodes it
            self.assertEqual(status, 200, d)
            self.assertEqual(orch.get_run(self.con, d["run_id"])["job_name"], name)
        self.assertEqual([a[2] for a in self.audit()], ["#1 Pending", "#2 Pending"])
        self.assertEqual([a["target"] for a in reversed(orch.list_web_audit(self.con))], ["backup db", "รายงาน ประจำวัน"])

    def test_job_output_only_for_operators(self):
        rid, _ = orch.web_enqueue(self.con, "a", OP)
        orch.add_log(self.con, rid, "OUT", "row 1: customer 4411")
        status, d = self.req(f"/api/runs/{rid}/logs", token=make_jwt(email=OP))
        self.assertEqual((status, d["output_hidden"]), (200, False))
        self.assertIn("row 1: customer 4411", [l["message"] for l in d["lines"]])
        status, d = self.req(f"/api/runs/{rid}/logs", token=make_jwt(email=VIEW))
        self.assertEqual((status, d["output_hidden"]), (200, True))
        self.assertEqual([l["message"] for l in d["lines"]], ["queued from web"])

    def test_viewer_is_refused_and_audited(self):
        rid, _ = orch.web_enqueue(self.con, "a", OP)
        for path in ("/api/jobs/a/run", f"/api/runs/{rid}/cancel"):
            status, d = self.post(path, make_jwt(email=VIEW))
            self.assertEqual(status, 403, path)
            self.assertIn("operator role required", d["error"])
        self.assertEqual(len(orch.list_runs(self.con)), 1)
        self.assertEqual(orch.get_run(self.con, rid)["status"], "Pending")
        self.assertEqual([a[:2] for a in self.audit()][-2:], [(VIEW, "denied"), (VIEW, "denied")])

    def test_operator_rules_still_apply(self):
        self.assertEqual(self.post("/api/jobs/local-only/run", make_jwt())[0], 400)  # remote_run off
        orch.create_job(self.con, "not found", "command", CMD, remote_run=1, enabled=False)
        self.assertEqual(self.post("/api/jobs/not%20found/run", make_jwt())[0], 400)  # disabled, not 404
        self.assertEqual(self.post("/api/jobs/missing/run", make_jwt())[0], 404)
        self.assertEqual(self.post("/api/runs/999/cancel", make_jwt())[0], 404)
        self.assertEqual(len(orch.list_runs(self.con)), 0)

    def test_csrf_protection(self):
        token = make_jwt()
        self.assertEqual(self.req("/api/jobs/a/run", "POST", token)[0], 403)  # no X-Orch-Request
        self.assertEqual(self.post("/api/jobs/a/run", token, headers={"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.post("/api/jobs/a/run", token, headers={"Origin": f"http://{self.host}"})[0], 200)
        self.assertEqual(len(orch.list_runs(self.con)), 1)
