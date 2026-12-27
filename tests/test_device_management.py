import os
import re
import secrets
import unittest
from http.client import HTTPConnection
from urllib.parse import urlencode, urlsplit

from kiosk.device_transport import DeviceClient, TransportError
from kiosk.device_transport.management import pack
from kiosk.device_transport.management_host import ManagementHost
from tests import test_device_transport


@unittest.skipUnless(os.name == "nt", "Device identities require Windows DPAPI")
class ManagementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_device_transport.TransportTests.setUpClass()
        cls.addClassCleanup(test_device_transport.TransportTests.doClassCleanups)

    def setUp(self):
        self.lab = test_device_transport.TransportTests()
        self.addCleanup(self.lab.doCleanups)
        self.lab.setUp()
        self.client = DeviceClient(self.lab.root / "console", create=True)
        self.device = self.lab.server.approve_local(self.client, **self.lab.owner, name="Console", language="ru")
        self.host = ManagementHost(self.client)
        self.entry = urlsplit(self.host.start())
        self.addCleanup(self.host.stop)
        self.cookie = ""

    def request(self, path, *, headers=None, form=None):
        connection = HTTPConnection("127.0.0.1", self.entry.port, timeout=5)
        outgoing = {"Host": self.entry.netloc, "Cookie": self.cookie}
        if form is not None:
            outgoing.update({"Content-Type": "application/x-www-form-urlencoded", "Origin": self.host.origin})
        try:
            connection.request("POST" if form is not None else "GET", path, urlencode(form) if form else None,
                               {**outgoing, **(headers or {})})
            response = connection.getresponse()
            cookie = response.getheader("Set-Cookie")
            if cookie:
                self.assertTrue(cookie.startswith("axis_"))
                self.cookie = cookie.partition(";")[0]
            return response.status, response.read()
        finally:
            connection.close()

    def login(self):
        self.assertEqual(self.request(self.entry.path)[0], 303)
        self.assertEqual(self.request("/admin/posts")[0], 302)
        status, page = self.request("/admin/login")
        self.assertEqual(status, 200)
        token = re.search(rb'name="csrf_token" value="([a-f0-9]{64})"', page)[1].decode()
        self.assertEqual(self.request("/admin/login", form=self.lab.owner)[0], 403)
        self.assertEqual(self.request("/admin/login", form={**self.lab.owner, "csrf_token": token})[0], 302)
        self.assertEqual(self.request("/admin/posts")[0], 200)

    def test_reopen_requires_fresh_browser_entry_and_rechecks_personal_session(self):
        self.login()
        login = self.host.login
        self.assertTrue(login.authenticated)
        self.host.stop()
        self.host = ManagementHost(self.client, login)
        self.entry = urlsplit(self.host.start())
        self.addCleanup(self.host.stop)
        self.assertEqual(self.request("/admin/posts")[0], 403)
        self.assertEqual(self.request(self.entry.path)[0], 303)
        self.assertEqual(self.request("/admin/posts")[0], 200)
        with self.lab.lab.db as database:
            database.execute("UPDATE admin_sessions SET seen_at=seen_at-600,issued_at=issued_at-600")
        self.assertEqual(self.request("/admin/update/status", headers={"Accept": "application/json"})[0], 401)
        self.assertFalse(login.authenticated)
        self.assertEqual(self.request("/admin/posts")[0], 302)

    def test_isolated_browser_session_csrf_origin_and_stable_profile(self):
        self.assertEqual(self.request("/admin/login")[0], 403)
        self.assertEqual(self.request(self.entry.path, headers={"Host": "other.localhost"})[0], 403)
        self.login()
        self.assertEqual(self.request(self.entry.path)[0], 403)
        self.assertEqual(self.request("/admin/posts", headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.request("/admin/logout", headers={"Origin": "null"}, form={})[0], 403)
        self.assertEqual(self.request("/admin/settings")[0], 200)
        self.assertEqual(self.request("/admin/posts/create")[0], 200)
        self.assertEqual(self.request("/admin/kiosk/auth-status")[0], 404)
        self.assertEqual(self.request("/v1/identity")[0], 404)
        self.host.stop()
        cold = DeviceClient(self.lab.root / "console")
        self.host = ManagementHost(cold)
        entry = urlsplit(self.host.start())
        self.addCleanup(self.host.stop)
        self.assertEqual(entry.netloc, self.entry.netloc)
        self.assertEqual(self.request("/admin/posts")[0], 403)
        self.assertEqual(self.request(entry.path)[0], 303)
        self.assertEqual(self.request("/admin/posts")[0], 302)

    def test_foreign_cookie_session_public_route_and_immediate_revocation(self):
        with self.lab.lab.db as database:
            database.execute("INSERT INTO settings VALUES ('access_mode', 'restricted', 'now')")
        self.login()
        cookie = self.host._site_cookie
        self.assertNotIn(cookie, self.cookie)
        status, _, _ = self.client.manage(secrets.token_hex(16), "GET", "/admin/posts", headers={"Cookie": cookie})
        self.assertEqual(status, 403)
        stranger = DeviceClient(self.lab.root / "other", create=True)
        self.lab.server.approve_local(stranger, **self.lab.owner, name="Another", language="ru")
        status, _, _ = stranger.manage(self.host._session, "GET", "/admin/posts", headers={"Cookie": cookie})
        self.assertEqual(status, 403)
        public = self.lab.lab.app.test_client(use_cookies=False)
        self.assertNotEqual(public.get("/admin/posts", headers={"Cookie": cookie}).status_code, 200)
        self.lab.server.revoke(self.device, **self.lab.owner)
        self.assertEqual(self.request("/admin/posts")[0], 403)
        self.assertIsNone(self.client.profile)
        self.assertIsNone(self.host._site_cookie)

    def test_display_credentials_and_untrusted_headers_cannot_enter_management(self):
        self.lab.pair()
        with self.assertRaisesRegex(TransportError, "management_denied"):
            ManagementHost(self.lab.client)
        envelope = {"session": secrets.token_hex(16), "method": "GET", "path": "/admin", "query": "", "headers": {}}
        with self.assertRaisesRegex(TransportError, "management_denied"):
            self.lab.client._post("manage", pack(envelope, b""))
        for headers in ({"Host": "other"}, {"X-Forwarded-For": "127.0.0.1"}, {"Range": "bad\r\nvalue"}):
            with self.assertRaisesRegex(TransportError, "invalid_request"):
                self.client.manage(envelope["session"], "GET", "/admin/posts", headers=headers)
