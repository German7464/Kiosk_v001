import os
import re
import unittest
from dataclasses import replace
from http.client import HTTPConnection
from io import BytesIO

from werkzeug.datastructures import FileStorage
from werkzeug.test import encode_multipart

from kiosk.core.credentials import change_local_admin
from kiosk.device_transport import DeviceClient, TransportError
from kiosk.features.devices.pairing_qr import image, read
from kiosk.features.devices.registration import RegistrationError
from tests import test_device_management


PAIR = "/admin/screens/pair"


@unittest.skipUnless(os.name == "nt", "Device identities require Windows DPAPI")
class EnrollmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_device_management.ManagementTests.setUpClass()
        cls.addClassCleanup(test_device_management.ManagementTests.doClassCleanups)

    def setUp(self):
        self.console = test_device_management.ManagementTests()
        self.addCleanup(self.console.doCleanups)
        self.console.setUp()
        self.lab = self.console.lab
        self.client = self.lab.client
        self.server = self.lab.server
        self.ticket = self.client.begin(self.lab.host, self.lab.port)
        self.db = self.lab.lab.db

    def test_reverse_invitation_and_separate_companion_on_same_display(self):
        from kiosk.features.devices import feeds

        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            feeds.initialize(self.db)
            self.db.execute("INSERT OR REPLACE INTO settings VALUES ('access_mode','restricted','now')")
        self.review()
        data = dict(action="invite", match="yes", csrf_token=self.csrf, ticket=self.ticket.request_id,
                    proof=self.ticket.verification, **self.lab.preferences)
        status, page = self.console.request(PAIR, form=data)
        self.assertEqual(status, 200)
        code = re.search(rb'class="screen-proof">([A-Z2-9-]+)<', page)[1].decode()
        screen = self.client.accept_invitation(code, self.ticket.verification)
        self.assertEqual(screen["mode"], "tv")
        with self.assertRaises(TransportError):
            self.client.manage("a" * 32, "GET", "/admin/posts")
        manager = DeviceClient(self.lab.root / "companion", create=True)
        ticket = manager.request_management(self.client)
        from types import SimpleNamespace

        self.lab.lab.app.extensions["screen_axis_site"] = SimpleNamespace(manager=self.console.client, server=self.server)
        status, panel = self.console.request("/admin/screens")
        self.assertEqual(status, 200)
        self.assertIn(ticket["words"].encode(), panel)
        for route in ("/admin/sessions/action", "/admin/sessions/pair", "/admin/screens/review",
                      "/admin/posts/1/recover", "/admin/posts/1/copy"):
            with self.subTest(route=route):
                self.assertEqual(self.console.request(route, form={"action":"logout"})[0], 403)
        path = "/admin/sessions/pair"
        form = dict(action="review", code=ticket["code"], csrf_token=self.csrf)
        self.assertEqual(self.console.request(PAIR, form=form)[0], 400)
        status, page = self.console.request(path, form=form)
        self.assertEqual(status, 200)
        self.assertIn(ticket["words"].encode(), page)
        review = re.search(rb'name="review" value="([a-f0-9]{32})"', page)[1].decode()
        data = dict(action="approve", match="yes", csrf_token=self.csrf, review=review, **self.lab.preferences)
        self.assertEqual(self.console.request(path, form=data)[0], 302)
        manager.confirm_management(ticket["words"])
        self.assertEqual(manager.profile["parent_device_id"], screen["device_id"])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM device_group_members").fetchone()[0], 1)
        data = dict(action="revoke_management", manager=manager.profile["device_id"], confirm="yes", csrf_token=self.csrf)
        self.assertEqual(self.console.request("/admin/screens", form=data)[0], 302)
        with self.assertRaises(TransportError):
            manager.status()
        self.assertEqual(self.client.heartbeat()["device_id"], screen["device_id"])

    def test_personal_binding_is_distinct_from_a_display(self):
        from kiosk.features.devices import feeds

        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            feeds.initialize(self.db)
            self.db.execute("INSERT OR REPLACE INTO settings VALUES ('access_mode','restricted','now')")
        path = "/admin/sessions/pair"
        form = self.review()
        status, page = self.console.request(path, form=form)
        self.assertEqual(status, 200)
        review = re.search(rb'name="review" value="([a-f0-9]{32})"', page)[1].decode()
        data = dict(action="approve", match="yes", csrf_token=self.csrf, review=review, **self.lab.preferences)
        self.assertEqual(self.console.request(PAIR, form=data)[0], 400)
        self.assertEqual(self.console.request(path, form=data)[0], 302)
        self.assertEqual(self.console.request(path, form=data)[0], 400)
        profile = self.client.confirm(self.ticket.verification)
        self.assertEqual(profile["mode"], "management")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM device_group_members").fetchone()[0], 0)
        self.assertEqual(self.client.manage("a" * 32, "GET", "/admin/posts")[0], 302)
        with self.assertRaises(TransportError):
            self.client.heartbeat()

    def invite(self, **options):
        settings = {**self.lab.owner, **self.lab.preferences, "verification": self.ticket.verification}
        return self.server.enrollment.issue(self.ticket.request_id, **{**settings, **options})

    def test_invitation_binds_target_and_owner_approval_before_synchronization(self):
        with self.assertRaisesRegex(RegistrationError, "invalid_credentials"):
            self.invite(password="no")
        with self.assertRaisesRegex(RegistrationError, "verification_mismatch"):
            self.invite(verification="wrong")
        with self.assertRaisesRegex(RegistrationError, "invalid_mode"):
            self.invite(mode="management")
        invitation = self.invite()
        self.assertNotIn(invitation.code, repr(invitation))
        self.assertEqual(invitation.expires_at, self.ticket.expires_at)
        other = DeviceClient(self.lab.root / "other", create=True)
        other.begin(self.lab.host, self.lab.port)
        data = {"request_id": self.ticket.request_id, "invitation": invitation.code}
        with self.assertRaisesRegex(TransportError, "request_closed"):
            other._post("invitation", data)
        with self.assertRaisesRegex(TransportError, "verification_mismatch"):
            self.client.accept_invitation(invitation.code, "wrong")
        self.assertIsNone(self.client.status())
        profile = self.client.accept_invitation(invitation.code.lower(), self.ticket.verification)
        self.assertEqual(profile["mode"], "tv")
        self.assertEqual(self.client.heartbeat()["device_id"], profile["device_id"])
        with self.assertRaisesRegex(TransportError, "request_closed"):
            self.client._post("invitation", data)
        with self.assertRaisesRegex(TransportError, "management_denied"):
            self.client.manage("a" * 32, "GET", "/admin/posts")
        remaining, = self.server.pending(**self.lab.owner)
        self.assertEqual(remaining["id"], other.pending.request_id)

    def test_cancel_replace_and_share_five_attempt_limit_with_display_code(self):
        first = self.invite()
        self.server.enrollment.cancel(first)
        with self.assertRaisesRegex(TransportError, "invalid_code"):
            self.client.accept_invitation(first.code, self.ticket.verification)
        active = self.invite()
        self.server.enrollment.cancel(first)
        for _ in range(3):
            with self.assertRaisesRegex(TransportError, "invalid_code"):
                self.client.accept_invitation("000-000", self.ticket.verification)
        for _ in range(2):
            with self.assertRaisesRegex(RegistrationError, "invalid_code"):
                self.lab.approve(replace(self.ticket, code="000-000"))
        row = self.db.execute("SELECT attempts, status FROM pairing_requests WHERE id=?", (active.request_id,)).fetchone()
        self.assertEqual(tuple(row), (5, "locked"))
        with self.assertRaisesRegex(TransportError, "request_closed"):
            self.client.accept_invitation(active.code, self.ticket.verification)
        self.assertIsNone(self.client.pending)

    def test_invitation_invalid_after_owner_change_or_expiry(self):
        invitation = self.invite()
        owner = self.lab.owner
        change_local_admin(self.lab.lab.app, owner["username"], owner["password"], "changed-only-for-lab",
                           "changed-only-for-lab")
        with self.assertRaisesRegex(TransportError, "invalid_code"):
            self.client.accept_invitation(invitation.code, self.ticket.verification)
        with self.db:
            self.db.execute("UPDATE pairing_requests SET created_at=1,expires_at=301")
        with self.assertRaisesRegex(TransportError, "request_closed"):
            self.client.accept_invitation(invitation.code, self.ticket.verification)

    def test_lost_invitation_reply_can_be_confirmed_without_a_second_approval(self):
        invitation = self.invite()
        self.client._post("invitation", {"request_id": self.ticket.request_id, "invitation": invitation.code})
        cold = DeviceClient(self.lab.root / "display")
        profile = cold.accept_invitation(invitation.code, self.ticket.verification)
        self.assertEqual(profile["name"], self.lab.preferences["name"])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM devices WHERE mode='tv'").fetchone()[0], 1)

    def review(self):
        self.console.login()
        status, page = self.console.request(PAIR)
        self.assertEqual(status, 200)
        self.csrf = re.search(rb'name="csrf_token" value="([a-f0-9]{64})"', page)[1].decode()
        return {"action": "review", "csrf_token": self.csrf, "code": self.ticket.code}

    def approve(self, page):
        token = re.search(rb'name="review" value="([a-f0-9]{32})"', page)[1].decode()
        data = {"action": "approve", "csrf_token": self.csrf, "review": token, **self.lab.preferences}
        self.assertEqual(self.console.request(PAIR, form=data)[0], 400)
        data["match"] = "yes"
        self.assertEqual(self.console.request(PAIR, form={**data, "mode": "management"})[0], 400)
        self.assertEqual(self.console.request(PAIR, form=data)[0], 302)
        self.assertEqual(self.console.request(PAIR, form=data)[0], 400)
        self.assertIsNone(self.client.profile)
        self.assertEqual(self.client.confirm(self.ticket.verification)["name"], self.lab.preferences["name"])

    def test_approved_manager_can_type_code_with_personal_login_and_csrf(self):
        self.assertEqual(self.lab.lab.app.test_client().get(PAIR).status_code, 404)
        data = self.review()
        self.assertEqual(self.console.request(PAIR, form={"action": "review", "code": self.ticket.code})[0], 403)
        code = self.ticket.code
        self.assertEqual(self.console.request(PAIR, form={**data, "code": "000-000"})[0], 400)
        status, page = self.console.request(PAIR, form={**data, "code": code.lower().replace("-", "")})
        self.assertEqual(status, 200)
        self.assertNotIn(code.encode(), page)
        groups = re.findall(r"<span>([0-9a-f]{4})</span>", page.decode())
        self.assertEqual(len(groups), 6)
        self.assertEqual("".join(groups), self.ticket.verification)
        self.approve(page)

    def photo(self, raw):
        photo = FileStorage(stream=BytesIO(raw), filename="photo.jpg", content_type="image/jpeg")
        boundary, data = encode_multipart({"action": "review", "csrf_token": self.csrf, "qr": photo})
        connection = HTTPConnection("127.0.0.1", self.console.entry.port, timeout=5)
        try:
            connection.request("POST", PAIR, data, {"Content-Type": "multipart/form-data; boundary=" + boundary,
                                                     "Host": self.console.entry.netloc, "Cookie": self.console.cookie,
                                                     "Origin": self.console.host.origin})
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def test_approved_manager_scans_qr_only_for_matching_site_request_and_proof(self):
        with self.db:
            self.db.execute("INSERT INTO settings VALUES ('access_mode','restricted','now')")
        self.review()
        self.assertEqual(self.photo(b"bad")[0], 400)
        for ticket in (replace(self.ticket, server_id="a" * 32), replace(self.ticket, request_id="b" * 32),
                       replace(self.ticket, verification="f" * 24), self.ticket):
            raw = BytesIO()
            image(ticket, 7).rotate(90).save(raw, "JPEG", quality=85)
            self.assertEqual(read(BytesIO(raw.getvalue()))["request_id"], ticket.request_id)
            status, page = self.photo(raw.getvalue())
            self.assertEqual(status, 200 if ticket == self.ticket else 400)
        self.approve(page)

    def test_lookup_budget_on_approved_management_device(self):
        data = self.review()
        for _ in range(5):
            self.assertEqual(self.console.request(PAIR, form={**data, "code": "000-000"})[0], 400)
        self.assertEqual(self.console.request(PAIR, form=data)[0], 429)
        self.assertIsNone(self.client.status())
