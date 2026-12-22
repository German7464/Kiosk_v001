import os
import secrets
import unittest
from unittest.mock import patch

from kiosk.device_transport import DeviceClient, TransportError
from kiosk.device_transport.management import pack
from kiosk.device_transport.protocol import encode
from kiosk.features.devices.registration import RegistrationError
from tests import test_device_transport


@unittest.skipUnless(os.name == "nt", "Device identities require Windows DPAPI")
class PermissionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_device_transport.TransportTests.setUpClass()
        cls.addClassCleanup(test_device_transport.TransportTests.doClassCleanups)

    def setUp(self):
        self.lab = test_device_transport.TransportTests()
        self.addCleanup(self.lab.doCleanups)
        self.lab.setUp()
        self.display = self.lab.client
        self.parent = self.lab.pair()
        self.manager = DeviceClient(self.lab.root / "manager", create=True)
        self.permissions = self.lab.server.management
        self.owner = self.lab.owner

    def grant(self):
        ticket = self.manager.request_management(self.display)
        row, = self.permissions.pending(**self.owner)
        self.assertEqual(len(row["words"].split()), 5)
        self.assertEqual((row["id"], row["words"], row["device_id"]),
                         (ticket["request_id"], ticket["words"], self.parent["device_id"]))
        with self.assertRaisesRegex(TransportError, "approval_pending"):
            self.manager.confirm_management(ticket["words"])
        manager_id = self.permissions.approve(row["id"], row["words"], **self.owner)
        self.manager = DeviceClient(self.lab.root / "manager")
        with self.assertRaisesRegex(TransportError, "verification_mismatch"):
            self.manager.confirm_management("no")
        profile = self.manager.confirm_management(ticket["words"])
        self.assertEqual((profile["mode"], profile["device_id"], profile["parent_device_id"]),
                         ("management", manager_id, self.parent["device_id"]))
        return manager_id

    def test_separate_keys_and_explicit_revoke_preserve_display(self):
        manager_id = self.grant()
        self.assertNotEqual(self.manager.public_key, self.display.public_key)
        self.assertNotEqual(manager_id, self.parent["device_id"])
        row, = self.permissions.review(**self.owner)[1]
        self.assertEqual(row["id"], manager_id)
        status, _, _ = self.manager.manage(secrets.token_hex(16), "GET", "/admin/posts")
        self.assertEqual(status, 302)
        envelope = {"session": secrets.token_hex(16), "method": "GET", "path": "/admin", "query": "", "headers": {}}
        with self.assertRaisesRegex(TransportError, "management_denied"):
            self.display._post("manage", pack(envelope, b""))
        with self.assertRaisesRegex(TransportError, "device_denied"):
            self.manager.heartbeat()
        before = self.display.heartbeat()
        self.assertTrue(self.display.profile["management_allowed"])
        self.permissions.deny(manager_id, **self.owner)
        with self.assertRaisesRegex(TransportError, "revoked_device"):
            self.manager.manage(secrets.token_hex(16), "GET", "/admin/posts")
        self.assertTrue(self.manager.revoked)
        self.assertTrue(self.display.heartbeat(before["generation"])["unchanged"])
        self.assertEqual(self.display.profile, self.parent)

    def test_parent_revocation_also_revokes_dependent_key(self):
        self.grant()
        self.lab.server.revoke(self.parent["device_id"], **self.owner)
        with self.assertRaisesRegex(TransportError, "revoked_device"):
            self.manager.status()
        self.assertTrue(DeviceClient(self.lab.root / "manager").revoked)

    def test_approval_racing_cancellation_cannot_orphan_the_manager(self):
        ticket = self.manager.request_management(self.display)
        key = self.permissions.approve(ticket["request_id"], ticket["words"], **self.owner)
        with self.assertRaisesRegex(TransportError, "already_approved"):
            self.manager.cancel_management(self.display)
        self.assertEqual(self.manager.confirm_management(ticket["words"])["device_id"], key)

    def test_cancellation_expiry_owner_credentials_and_possession(self):
        with self.assertRaisesRegex(TransportError, "invalid_proof"):
            self.display._post("request-management", {"public_key": encode(self.manager.public_key), "proof": ""})
        ticket = self.manager.request_management(self.display)
        with self.assertRaisesRegex(RegistrationError, "invalid_credentials"):
            self.permissions.approve(ticket["request_id"], ticket["words"], username="admin", password="no")
        self.manager.cancel_management(self.display)
        self.assertEqual(self.permissions.pending(**self.owner), [])
        ticket = self.manager.request_management(self.display)
        with self.assertRaisesRegex(RegistrationError, "verification_mismatch"):
            self.permissions.approve(ticket["request_id"], "different words", **self.owner)
        with self.assertRaisesRegex(TransportError, "permission_expired"):
            self.manager.confirm_management(ticket["words"])
        ticket = self.manager.request_management(self.display)
        with patch("kiosk.device_transport.permissions.time.time", return_value=ticket["expires_at"]):
            with self.assertRaisesRegex(RegistrationError, "permission_expired"):
                self.permissions.approve(ticket["request_id"], ticket["words"], **self.owner)
        with self.assertRaisesRegex(TransportError, "permission_expired"):
            self.manager.confirm_management(ticket["words"])
        self.assertIsNone(self.manager.profile)
