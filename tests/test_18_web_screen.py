"""Phase 2B slice B4: the web's live view and video endpoints over real HTTP (access mode with a test JWT,
and --no-auth), Range requests, and what /api/state shows operators and viewers."""
import json
import os
import threading
import time
import urllib.error
import urllib.request

from helpers import DBTestCase, orch
from test_16_web_auth import AUD, FakeKeys, OP, TEAM, VIEW, make_jwt

import orch_web

VIDEO = bytes(range(256)) * 40  # 10240 bytes with a recognisable pattern


class WebScreenCase(DBTestCase):
    def setUp(self):
        super().setUp()
        orch.set_web_user(self.con, OP, "operator")
        orch.create_job(self.con, "robot", "command", {"command": "x"}, queue="ui")
        orch.acquire_screen_helper(self.con, "ui", "host-a", os.getpid())
        self.access = self.serve(orch_web.AccessAuth(orch_web.AccessVerifier(TEAM, AUD, fetch_keys=FakeKeys())))
        self.local = self.serve(orch_web.LocalAuth())

    def serve(self, auth) -> str:
        srv = orch_web.make_server("127.0.0.1", 0, auth)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return "127.0.0.1:%d" % srv.server_address[1]

    def req(self, path, email=OP, host=None, live_header=True, headers=None):
        """(status, headers, body bytes) of a GET."""
        h = dict(headers or {})
        if email:
            h["Cf-Access-Jwt-Assertion"] = make_jwt(email=email)
        if live_header:
            h["X-Orch-Request"] = "1"
        r = urllib.request.Request(f"http://{host or self.access}{path}", headers=h)
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                return resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def audit(self, action):
        return [a for a in orch.list_web_audit(self.con) if a["action"] == action]

    def running_run(self):
        rid, _ = orch.enqueue(self.con, "robot")
        orch.claim_next(self.con, "ui")
        return rid

    def write_image(self, age=0.0):
        os.makedirs(orch.screen_dir(), exist_ok=True)
        path = orch.live_image_path("ui")
        with open(path, "wb") as f:
            f.write(b"\xff\xd8 fake jpeg")
        t = time.time() - age
        os.utime(path, (t, t))

    def write_video(self, rid, n=1, recording=False):
        os.makedirs(orch.videos_dir(), exist_ok=True)
        with open(os.path.join(orch.videos_dir(), f"run-{rid}-{n}{'.rec' if recording else ''}.mp4"), "wb") as f:
            f.write(VIDEO)


class TestLiveEndpoint(WebScreenCase):

    def test_states_while_operator_watches(self):
        status, h, body = self.req("/api/screen/ui")
        self.assertEqual((status, h["X-Orch-Screen"], body), (204, "no-job", b""))
        self.running_run()
        self.assertEqual(self.req("/api/screen/ui")[1]["X-Orch-Screen"], "waiting")
        self.write_image(age=orch_web.LIVE_FRESH_SEC + 5)  # stale: the helper stopped capturing
        self.assertEqual(self.req("/api/screen/ui")[0], 204)
        self.write_image()
        status, h, body = self.req("/api/screen/ui")
        self.assertEqual((status, h["Content-Type"], body), (200, "image/jpeg", b"\xff\xd8 fake jpeg"))
        self.assertEqual(h["Cross-Origin-Resource-Policy"], "same-origin")
        self.assertTrue(orch.screen_helper_states(self.con)[0]["watching"])
        self.assertEqual(len(self.audit("screen")), 1)  # five requests, one viewing

    def test_helper_down(self):
        self.con.execute("UPDATE screen_helper SET heartbeat='2000-01-01 00:00:00'")
        self.assertEqual(self.req("/api/screen/ui")[1]["X-Orch-Screen"], "no-helper")

    def test_refusals(self):
        status, _, body = self.req("/api/screen/ui", email=VIEW)
        self.assertEqual(status, 403)
        self.assertIn("operator role required", json.loads(body)["error"])
        self.assertEqual(self.audit("denied")[0]["email"], VIEW)
        self.assertEqual(self.req("/api/screen/ui", live_header=False)[0], 403)  # <img src> from another site
        self.assertEqual(self.req("/api/screen/ui", email=None)[0], 401)
        self.assertEqual(self.req("/api/screen/nope")[0], 404)
        self.assertEqual(self.req("/api/screen/nope", email=VIEW)[0], 403)  # a viewer learns no queue names
        self.assertEqual(self.req("/api/screen/ui", email=None, host=self.local)[0], 403)  # --no-auth: view only
        self.assertFalse(orch.screen_helper_states(self.con)[0]["watching"])  # none of these turned capture on
        self.assertEqual(self.audit("screen"), [])


class TestVideoEndpoint(WebScreenCase):

    def setUp(self):
        super().setUp()
        self.rid = self.running_run()
        orch.finalize(self.con, self.rid, "exited", 1)
        self.write_video(self.rid)
        self.url = f"/api/runs/{self.rid}/video?n=1"

    def test_whole_file_and_ranges(self):
        status, h, body = self.req(self.url, live_header=False)  # a <video> element cannot send headers
        self.assertEqual((status, h["Content-Type"], h["Accept-Ranges"], body), (200, "video/mp4", "bytes", VIDEO))
        size = len(VIDEO)
        for rng, first, last in (("bytes=2-5", 2, 5), ("bytes=10000-", 10000, size - 1), ("bytes=-4", size - 4, size - 1),
                                 ("bytes=10000-99999", 10000, size - 1), ("bytes=0-0", 0, 0)):
            status, h, body = self.req(self.url, headers={"Range": rng})
            self.assertEqual(status, 206, rng)
            self.assertEqual(h["Content-Range"], f"bytes {first}-{last}/{size}", rng)
            self.assertEqual(body, VIDEO[first:last + 1], rng)
        status, h, _ = self.req(self.url, headers={"Range": f"bytes={size}-"})
        self.assertEqual((status, h["Content-Range"]), (416, f"bytes */{size}"))
        self.assertEqual(self.req(self.url, headers={"Range": "bytes=0-1,4-5"})[0], 200)  # several ranges: whole file
        self.assertEqual(len(self.audit("video")), 1)  # many requests while playing, one audit row

    def test_file_gone_before_it_is_opened_gives_a_clean_404(self):
        from unittest import mock
        gone = os.path.join(orch.videos_dir(), "run-999-1.mp4")  # expire_videos deleted it after web_video
        with mock.patch.object(orch, "web_video", return_value=gone):
            status, h, body = self.req(self.url, headers={"Range": "bytes=0-9"})
        self.assertEqual(status, 404)
        self.assertEqual(h["Content-Type"], "application/json; charset=utf-8")
        self.assertIn("not found", json.loads(body)["error"])

    def test_empty_file(self):
        with open(os.path.join(orch.videos_dir(), f"run-{self.rid}-1.mp4"), "wb"):
            pass  # ffmpeg killed before its first fragment
        self.assertEqual(self.req(self.url)[:3:2], (200, b""))
        for rng in ("bytes=-4", "bytes=0-"):
            status, h, _ = self.req(self.url, headers={"Range": rng})
            self.assertEqual((status, h["Content-Range"]), (416, "bytes */0"), rng)

    def test_refusals_and_missing(self):
        self.assertEqual(self.req(self.url, email=VIEW)[0], 403)
        self.assertEqual(self.audit("denied")[0]["target"], f"run-{self.rid}-1.mp4")
        self.assertEqual(self.req(self.url, email=None, host=self.local)[0], 403)
        self.assertEqual(self.req(self.url, email=None)[0], 401)
        self.assertEqual(self.req(f"/api/runs/{self.rid}/video?n=2")[0], 404)
        self.assertEqual(self.req(f"/api/runs/{self.rid}/video?n=../x")[0], 400)
        self.assertEqual(self.req("/api/runs/x/video")[0], 404)
        rec = self.running_run()
        self.write_video(rec, recording=True)  # still being recorded / undecided: not served
        self.assertEqual(self.req(f"/api/runs/{rec}/video?n=1")[0], 404)
        self.assertEqual(self.audit("video"), [])


class TestStateForRoles(WebScreenCase):

    def state(self, email, host=None):
        status, _, body = self.req("/api/state", email=email, host=host, live_header=False)
        self.assertEqual(status, 200)
        return json.loads(body)

    def test_operator_sees_screen_and_videos_viewer_does_not(self):
        rid = self.running_run()
        orch.finalize(self.con, rid, "exited", 1)
        self.write_video(rid, 1)
        self.write_video(rid, 2)
        s = self.state(OP)
        self.assertEqual(s["screen"], [{"queue": "ui", "helper_running": True, "live": False}])
        self.assertEqual(next(r for r in s["recent"] if r["id"] == rid)["videos"], [1, 2])
        for viewer_state in (self.state(VIEW), self.state(None, host=self.local)):
            self.assertNotIn("screen", viewer_state)
            self.assertTrue(all("videos" not in r for r in viewer_state["recent"]))

    def test_page_allows_blob_images_only_from_itself(self):
        status, h, body = self.req("/", live_header=False)
        self.assertEqual(status, 200)
        csp = h["Content-Security-Policy"]
        self.assertIn("default-src 'self'", csp)
        self.assertIn("img-src 'self' blob:", csp)
        page = body.decode("utf-8")
        for part in ('id="view"', 'id="drawer-root"', 'id="tabbar"', 'src="/app.js"'):
            self.assertIn(part, page)
        js = self.req("/app.js", live_header=False)[2].decode("utf-8")
        self.assertIn('"/api/screen/"', js)
        self.assertIn('"X-Orch-Request": "1"', js)  # the live view sends the header its endpoint requires
        css = self.req("/app.css", live_header=False)[2].decode("utf-8")
        for asset in (page, js):  # CSP default-src 'self' blocks inline styles
            self.assertNotIn("style=", asset)
        self.assertNotIn("@import", css)  # no fonts or stylesheets from elsewhere
        self.assertNotIn("url(http", css)


class TestByteRange(DBTestCase):
    def test_parse(self):
        br = orch_web.byte_range
        self.assertIsNone(br(None, 10))
        self.assertIsNone(br("items=0-1", 10))
        self.assertIsNone(br("bytes=5-2", 10))
        self.assertIsNone(br("bytes=-", 10))
        self.assertEqual(br("bytes=0-", 10), (0, 9))
        self.assertEqual(br("bytes=-20", 10), (0, 9))
        for bad in ("bytes=10-", "bytes=-0"):
            with self.assertRaises(orch_web.HttpError):
                br(bad, 10)
        with self.assertRaises(orch_web.HttpError):
            br("bytes=-4", 0)  # nothing to send: not "bytes 0--1/0"
