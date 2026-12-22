import json
import os
import socket
import ssl
import unittest
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
from unittest.mock import patch
from urllib.parse import urlsplit

from cryptography import x509

from kiosk.device_transport import DeviceServer, TransportError
from kiosk.device_transport.protocol import TLS_NAME, public_bytes
from kiosk.features.devices.registration import RegistrationError
from kiosk.windows_client.session import DisplaySession
from tests import test_device_management


@unittest.skipUnless(os.name == "nt", "Device identities require Windows DPAPI")
class RotationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_device_management.ManagementTests.setUpClass()
        cls.addClassCleanup(test_device_management.ManagementTests.doClassCleanups)

    def setUp(self):
        self.console = test_device_management.ManagementTests()
        self.addCleanup(self.console.doCleanups)
        self.console.setUp()
        self.lab = self.console.lab
        self.profile = self.lab.pair()
        self.server = self.lab.server
        self.trust = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.trust.load_verify_locations(cadata=self.server._ca)
        self.trust.verify_flags |= ssl.VERIFY_X509_STRICT

    def leaf(self):
        with socket.create_connection((self.lab.host, self.lab.port), timeout=5) as raw:
            with self.trust.wrap_socket(raw, server_hostname=TLS_NAME) as sock:
                certificate = x509.load_der_x509_certificate(sock.getpeercert(binary_form=True))
                certificate.verify_directly_issued_by(self.server._site.ca)
                return certificate.serial_number, public_bytes(certificate.public_key())

    def test_owner_and_automatic_renewal_change_actual_tls_keys_preserving_trust(self):
        self.console.login()
        first = self.leaf()
        with self.assertRaisesRegex(RegistrationError, "invalid_credentials"):
            self.server.rotate_tls(username="admin", password="no")
        self.assertFalse(self.server.renew())
        self.assertEqual(self.leaf(), first)
        expiry = self.server.rotate_tls(**self.lab.owner)
        self.assertGreater(expiry, datetime.now(timezone.utc) + timedelta(days=6))
        second = self.leaf()
        self.assertEqual(self.console.request("/admin/posts")[0], 200)
        self.assertEqual(self.lab.client.status(), self.profile)
        self.server._expires = datetime.now(timezone.utc) + timedelta(hours=12)
        with patch.object(self.server._site, "tls", side_effect=OSError):
            with self.assertRaisesRegex(TransportError, "certificate_renewal_failed"):
                self.server.renew()
        self.assertEqual(self.server.renewal_error, "certificate_renewal_failed")
        self.assertEqual(self.leaf(), second)
        self.assertTrue(self.server.renew())
        self.assertIsNone(self.server.renewal_error)
        third = self.leaf()
        for values in zip(first, second, third):
            self.assertEqual(len(set(values)), 3)
        self.assertEqual(self.console.request("/admin/posts")[0], 200)
        self.assertEqual(self.lab.client.heartbeat()["device_id"], self.profile["device_id"])

    def test_untrusted_certificate_pauses_management_and_updates_but_keeps_local_player(self):
        self.console.login()
        client = self.lab.client
        manifest = client.heartbeat()
        session = DisplaySession(client, self.lab.root / "cache", self.lab.lab.fixture.keys)
        self.addCleanup(session.stop)
        session.synchronize()
        player = session.player
        snapshot = session.snapshot
        original = self.leaf()
        stranger = DeviceServer(self.lab.lab.app, self.lab.lab.service, self.lab.root / "other", create=True)
        self.server._listener.ssl_adapter, _ = stranger._site.tls()
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.leaf()
        self.assertEqual(self.console.request("/admin/posts")[0], 503)
        with self.assertRaisesRegex(TransportError, "server_untrusted"):
            client.fetch(manifest["generation"], manifest["pages"]["sha256"], 0, 1)
        with self.assertRaisesRegex(TransportError, "server_untrusted"):
            session.synchronize()
        self.assertEqual(session.error, "wrong_server")
        self.assertEqual(client.profile, self.profile)
        self.assertIs(session.player, player)
        self.assertIs(session.snapshot, snapshot)
        entry = urlsplit(player.entry_url())
        browser = HTTPConnection(entry.hostname, entry.port, timeout=5)
        self.addCleanup(browser.close)
        browser.request("GET", entry.path)
        response = browser.getresponse()
        self.assertEqual(response.status, 303)
        headers = {"Cookie": response.getheader("Set-Cookie").partition(";")[0]}
        response.read()
        browser.request("GET", "/tv", headers=headers)
        response = browser.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.read(), snapshot.page("ru/tv.html"))
        browser.request("GET", "/api/saved-display", headers=headers)
        response = browser.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(json.loads(response.read())["events"], snapshot.display["events"])
        self.server.rotate_tls(**self.lab.owner)
        self.assertNotEqual(self.leaf()[1], original[1])
        self.assertEqual(self.console.request("/admin/posts")[0], 200)
        session.synchronize()
        self.assertIsNone(session.error)
        self.assertIs(session.player, player)
