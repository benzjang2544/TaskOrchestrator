"""F6 (req section 10, design section 12): ORCH_WEB_SITES machine switcher."""
import json
import os
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

from helpers import DBTestCase, orch

import orch_web
from test_16_web_auth import AUD, OP, TEAM, VIEW, FakeKeys, make_jwt

TWO = "SRV-1=https://orch1.example.com;SRV-2=https://orch2.example.com"
SITES = [{"name": "SRV-1", "url": "https://orch1.example.com"},
         {"name": "SRV-2", "url": "https://orch2.example.com"}]


def sites_from(raw):
    with mock.patch.dict(os.environ, {"ORCH_WEB_SITES": raw}):
        return orch.web_sites()


class TestWebSitesSetting(unittest.TestCase):
    def test_unset_or_blank_means_no_menu(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ORCH_WEB_SITES", None)
            self.assertEqual(orch.web_sites(), [])
        self.assertEqual(sites_from("   "), [])

    def test_good_values(self):
        self.assertEqual(sites_from(TWO), SITES)
        # spaces around parts, a trailing ';', a trailing '/', upper-case scheme and host, a port, Thai names
        self.assertEqual(sites_from(" SRV-1 = HTTPS://Orch1.Example.com/ ; เครื่องบัญชี=https://orch2.example.com:8443;"),
                         [{"name": "SRV-1", "url": "https://orch1.example.com"},
                          {"name": "เครื่องบัญชี", "url": "https://orch2.example.com:8443"}])

    def test_bad_values_are_refused_with_the_reason(self):
        bad = {
            "SRV-1": "Name=https://",                                  # no '='
            "SRV-1=http://orch1.example.com": "https://",              # plain http
            "SRV-1=javascript:alert(1)": "https://",
            "SRV-1=https://orch1.example.com/x": "https://",           # a path
            "SRV-1=https://orch1.example.com/?a=1": "https://",        # a query
            "SRV-1=https://orch1.example.com/#x": "https://",          # a fragment
            "SRV-1=https://u:p@orch1.example.com": "https://",         # user:password
            "SRV-1=https://orch1.example.com:99999": "https://",       # port out of range
            "SRV-1=https://-bad-.example.com": "https://",
            "=https://orch1.example.com": "name",
            "SRV\x07=https://orch1.example.com": "name",               # control character
            ("x" * 41) + "=https://orch1.example.com": "name",
            "A=https://orch1.example.com;A=https://orch2.example.com": "twice",
            "A=https://orch1.example.com;B=https://ORCH1.example.com/": "twice",
            ";".join(f"S{i}=https://s{i}.example.com" for i in range(orch.WEB_SITES_MAX + 1)): "at most",
        }
        for raw, why in bad.items():
            with self.subTest(raw=raw[:60]):
                with self.assertRaisesRegex(orch.OrchError, "ORCH_WEB_SITES") as cm:
                    sites_from(raw)
                self.assertIn(why, str(cm.exception))


class WebServer:
    def start(self, auth=None, sites=()):
        self.srv = orch_web.make_server("127.0.0.1", 0, auth, sites)
        self.host = "127.0.0.1:%d" % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def state(self, token=None):
        headers = {"Cf-Access-Jwt-Assertion": token} if token else {}
        r = urllib.request.Request(f"http://{self.host}/api/state", headers=headers)
        with urllib.request.urlopen(r, timeout=10) as resp:
            return json.loads(resp.read())


class TestSitesInState(WebServer, DBTestCase):
    def test_no_setting_sends_an_empty_list(self):
        self.start()
        self.assertEqual(self.state()["sites"], [])

    def test_local_mode_sends_the_list(self):
        self.start(sites=SITES)
        self.assertEqual(self.state()["sites"], SITES)

    def test_viewer_and_operator_both_get_the_list(self):
        orch.set_web_user(self.con, OP, "operator")
        self.start(orch_web.AccessAuth(orch_web.AccessVerifier(TEAM, AUD, fetch_keys=FakeKeys())), SITES)
        for email, role in ((OP, "operator"), (VIEW, "viewer")):
            s = self.state(make_jwt(email=email))
            self.assertEqual(s["user"]["role"], role)
            self.assertEqual(s["sites"], SITES)
        with self.assertRaises(urllib.error.HTTPError) as cm:  # still no token, no data
            self.state()
        self.assertEqual(cm.exception.code, 401)


class TestPage(unittest.TestCase):
    def test_switcher_markup_and_script(self):
        self.assertIn('id="site"', orch_web.INDEX_HTML)
        js = orch_web.APP_JS
        self.assertIn("location.assign", js)
        self.assertIn('startsWith("https://")', js)  # the page checks the scheme again before leaving
        self.assertNotIn("innerHTML", js)


class TestWebCliRefusesBadSites(DBTestCase):
    def test_exit_2(self):
        with mock.patch.dict(os.environ, {"ORCH_WEB_SITES": "SRV-1=http://orch1.example.com"}):
            r = self.cli("web", "--no-auth", "--port", "0", check=False)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("ORCH_WEB_SITES", r.stderr)


if __name__ == "__main__":
    unittest.main()
