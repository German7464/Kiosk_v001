import os
import secrets
import socket
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from kiosk.device_transport import DeviceClient, DeviceServer, TransportError
from kiosk.device_transport.client import proposed_ca
from kiosk.device_transport.protocol import SIGNATURE, encode, request_bytes
from kiosk.display_cache import DisplayCache, signed_pages
from kiosk.features.devices.registration import RegistrationError
from tests import test_device_sync


@unittest.skipUnless(os.name == "nt", "Device identities require Windows DPAPI")
class TransportTests(unittest.TestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        test_device_sync.DeviceSyncTests.setUpClass()
        cls.addClassCleanup(test_device_sync.DeviceSyncTests.doClassCleanups)

    def setUp(self):
        self.lab = test_device_sync.DeviceSyncTests()
        self.addCleanup(self.lab.doCleanups)
        self.lab.setUp()
        with self.lab.db as database:
            database.execute("DELETE FROM devices")
            database.execute("DELETE FROM users")
            database.execute("UPDATE site_identity SET name=NULL, public_key=NULL")
        self.root = self.lab.root
        self.server = DeviceServer(self.lab.app, self.lab.service, self.root / "site", create=True)
        self.owner = {"username": "admin", "password": secrets.token_urlsafe()}
        self.preferences = {"name": "Entrance", "language": "ru", "mode": "tv", "volume": 45}
        self.site = self.server.configure(name="Выставка", **self.owner)
        self.port = self.server.start(port=0)
        self.addCleanup(self.server.stop)
        self.client = DeviceClient(self.root / "display", create=True)

    def approve(self, ticket):
        return self.server.approve(ticket.request_id, ticket.code, verification=ticket.verification,
                                   **self.owner, **self.preferences)

    def pair(self):
        ticket = self.client.begin(self.host, self.port)
        self.approve(ticket)
        return self.client.confirm(ticket.verification)

    def test_registered_https_download_and_revocation(self):
        ticket = self.client.begin(self.host, self.port)
        self.assertEqual((ticket.name, ticket.server_id), ("Выставка", self.site))
        self.assertIsNone(self.client.status())
        self.assertIsNone(self.client.profile)
        row, = self.server.pending(**self.owner)
        self.assertEqual((row["id"], row["verification"]), (ticket.request_id, ticket.verification))
        with self.assertRaisesRegex(RegistrationError, "verification_mismatch"):
            self.server.approve(ticket.request_id, ticket.code, verification="no", **self.owner, **self.preferences)
        with self.assertRaisesRegex(TransportError, "approval_pending"):
            self.client.confirm(ticket.verification)
        device = self.approve(ticket)
        with self.assertRaisesRegex(TransportError, "verification_required"):
            self.client.status()
        with self.assertRaisesRegex(TransportError, "verification_mismatch"):
            self.client.confirm("different")
        with self.assertRaisesRegex(TransportError, "not_registered"):
            self.client.heartbeat()
        self.client = DeviceClient(self.root / "display")
        self.assertEqual(self.client.pending, ticket)
        profile = self.client.confirm(ticket.verification)
        self.assertEqual(profile, {**self.preferences, "server_id": self.site, "device_id": device, "host": self.host,
                                   "port": self.port, "server_version": self.lab.site.active()["version"]})
        manifest = self.client.heartbeat()
        cache = DisplayCache(self.root / "cache", server_id=self.site, device_id=device, screen="tv",
                             verify_pages=signed_pages(self.lab.fixture.keys, {"server": profile["server_version"]}))
        snapshot = cache.apply(manifest, lambda *args: self.client.fetch(manifest["generation"], *args))
        self.assertEqual(snapshot.display, manifest["display"])
        report = {"applied": None, "post": None, "free": 4096, "received": 0, "total": 0, "error": None}
        self.assertTrue(self.client.heartbeat(snapshot.generation, report=report)["unchanged"])
        self.assertTrue(self.lab.db.execute("SELECT 1 FROM settings WHERE key=?", ("device_status." + device,)).fetchone())
        with self.assertRaisesRegex(TransportError, "invalid_report"):
            self.client.heartbeat(snapshot.generation, report={"device_id": self.lab.tv})
        self.server.revoke(device, **self.owner)
        with self.assertRaisesRegex(TransportError, "revoked_device") as error:
            self.client.fetch(snapshot.generation, manifest["pages"]["sha256"], 0, 1)
        self.assertEqual(error.exception.status, 403)
        self.assertIsNone(self.client.profile)
        cold = DeviceClient(self.root / "display")
        self.assertIsNone(cold.profile)
        with self.assertRaisesRegex(TransportError, "revoked_device"):
            cold.begin(self.host, self.port)

    def test_owner_only_local_management_and_pairing_cancellation(self):
        manager = DeviceClient(self.root / "console", create=True)
        with self.assertRaisesRegex(RegistrationError, "invalid_credentials"):
            self.server.approve_local(manager, username="admin", password="no", name="PC", language="de")
        self.assertIsNone(manager.profile)
        identifier = self.server.approve_local(manager, **self.owner, name="PC", language="de")
        self.assertEqual((manager.status()["mode"], manager.profile["device_id"]), ("management", identifier))
        with self.assertRaisesRegex(TransportError, "device_denied"):
            manager.heartbeat()
        ticket = self.client.begin(self.host, self.port)
        self.client.cancel()
        self.assertIsNone(self.client.pending)
        self.assertEqual(self.server.pending(**self.owner), [])
        with self.assertRaisesRegex(RegistrationError, "request_closed"):
            self.approve(ticket)
        ticket = self.client.begin(self.host, self.port)
        with self.assertRaisesRegex(RegistrationError, "invalid_mode"):
            self.server.approve(ticket.request_id, ticket.code, verification=ticket.verification,
                                **self.owner, **{**self.preferences, "mode": "management"})
        with self.lab.db as database:
            database.execute("UPDATE pairing_requests SET created_at=1, expires_at=301 WHERE id=?", (ticket.request_id,))
        with self.assertRaisesRegex(TransportError, "request_closed"):
            self.client.status()
        self.assertIsNone(self.client.pending)

    def test_heartbeat_updates_preferences_and_selection_without_secondary_poll(self):
        profile = self.pair()
        generation = self.client.heartbeat()["generation"]
        with self.lab.db as database:
            database.execute("UPDATE devices SET name='West', language='de', volume=20 WHERE id=?",
                             (profile["device_id"],))
        self.assertTrue(self.client.heartbeat(generation)["unchanged"])
        self.assertEqual(self.client.profile, {**profile, "name": "West", "language": "de", "volume": 20})
        with self.lab.db as database:
            database.execute("UPDATE devices SET mode='kiosk' WHERE id=?", (profile["device_id"],))
        manifest = self.client.heartbeat(generation)
        self.assertEqual(manifest["screen"], "kiosk")
        self.assertGreater(manifest["generation"], generation)
        self.assertEqual(DeviceClient(self.root / "display").profile["mode"], "kiosk")

    def test_expired_cancellation_checks_the_server_before_releasing_the_request(self):
        ticket = self.client.begin(self.host, self.port)
        with self.lab.db as database:
            database.execute("UPDATE pairing_requests SET created_at=1, expires_at=301 WHERE id=?", (ticket.request_id,))
        with patch.object(self.client, "_post", side_effect=TransportError("request_closed", 503)):
            with self.assertRaisesRegex(TransportError, "request_closed"):
                self.client.confirm(ticket.verification)
        self.assertEqual(self.client.pending, ticket)
        with self.assertRaisesRegex(TransportError, "request_closed"):
            self.client.cancel()
        cold = DeviceClient(self.root / "display")
        self.assertIsNone(cold.pending)
        self.assertIsNone(cold.profile)
        self.assertNotEqual(cold.begin(self.host, self.port).request_id, ticket.request_id)

    def test_cancel_after_approval_keeps_the_request_and_key_for_explicit_confirmation(self):
        ticket = self.client.begin(self.host, self.port)
        device = self.approve(ticket)
        with patch.object(self.client, "_status", side_effect=TransportError("offline")):
            with self.assertRaisesRegex(TransportError, "offline"):
                self.client.cancel()
        cold = DeviceClient(self.root / "display")
        self.assertEqual(cold.public_key, self.client.public_key)
        self.assertEqual(cold.pending, ticket)
        with self.assertRaisesRegex(TransportError, "already_approved"):
            cold.cancel()
        self.assertEqual(cold.pending, ticket)
        self.assertIsNone(cold.profile)
        with self.assertRaisesRegex(TransportError, "verification_mismatch"):
            cold.confirm("different")
        self.assertEqual(cold.confirm(ticket.verification)["device_id"], device)

    def test_revocation_before_display_confirmation_retires_the_pending_key(self):
        ticket = self.client.begin(self.host, self.port)
        device = self.approve(ticket)
        self.server.revoke(device, **self.owner)
        with self.assertRaisesRegex(TransportError, "revoked_device"):
            self.client.cancel()
        cold = DeviceClient(self.root / "display")
        self.assertIsNone(cold.pending)
        self.assertIsNone(cold.profile)
        self.assertTrue(cold.revoked)
        with self.assertRaisesRegex(TransportError, "revoked_device"):
            cold.begin(self.host, self.port)

    def test_identity_survives_restart_address_change_and_tls_rotation(self):
        profile = self.pair()
        previous = proposed_ca(self.host, self.port, 3)
        old_context = self.server._listener.ssl_adapter.context
        self.assertFalse(self.server.renew())
        self.server._expires = datetime.now(timezone.utc) + timedelta(hours=12)
        self.assertTrue(self.server.renew())
        self.assertIsNot(old_context, self.server._listener.ssl_adapter.context)
        self.assertEqual(self.client.status(), profile)
        self.server.stop()
        with self.assertRaises(OSError):
            with socket.create_connection((self.host, self.port), timeout=1):
                self.fail("TLS listener survived shutdown")
        cold = DeviceClient(self.root / "display")
        self.assertEqual(cold.profile, profile)
        self.server = DeviceServer(self.lab.app, self.lab.service, self.root / "site")
        self.addCleanup(self.server.stop)
        port = self.server.start(port=0)
        self.assertEqual(proposed_ca(self.host, port, 3), previous)
        self.assertEqual(cold.relocate(self.host, port), {**profile, "port": port})
        self.assertEqual(cold.heartbeat()["device_id"], profile["device_id"])

    def test_foreign_machine_missing_identity_and_unknown_ca_do_not_replace_profile(self):
        profile = self.pair()
        with patch("kiosk.device_transport.identity.machine_binding", return_value=b"other-computer"):
            with self.assertRaisesRegex(TransportError, "profile_unavailable"):
                DeviceClient(self.root / "display")
        with self.assertRaisesRegex(TransportError, "profile_exists"):
            DeviceClient(self.root / "display", create=True)
        with self.assertRaisesRegex(TransportError, "profile_unavailable"):
            DeviceClient(self.root / "missing")
        stranger = DeviceServer(self.lab.app, self.lab.service, self.root / "other", create=True)
        with self.assertRaisesRegex(RegistrationError, "site_identity_mismatch"):
            stranger.start(port=0)
        self.server._listener.ssl_adapter, _ = stranger._site.tls()
        with self.assertRaisesRegex(TransportError, "server_untrusted"):
            self.client.status()
        self.assertEqual(DeviceClient(self.root / "display").profile, profile)

    def test_one_time_proof_rejects_reuse_substitution_and_duplicate_fields(self):
        self.pair()

        def signed(action, body, nonce, client):
            return {"Content-Type": "application/json", "X-Axis-Key": encode(client.public_key),
                    "X-Axis-Nonce": nonce,
                    "X-Axis-Signature": encode(client._identity.key.sign(
                        request_bytes(self.site, action, nonce, body), SIGNATURE,
                    ))}

        send = self.client._request
        nonce = self.client._nonce
        headers = signed("status", b"{}", nonce, self.client)
        self.assertEqual(send("status", b"{}", headers)["device_id"], self.client.profile["device_id"])
        with self.assertRaisesRegex(TransportError, "invalid_nonce"):
            send("status", b"{}", headers)
        second = DeviceClient(self.root / "second", create=True)
        with self.assertRaisesRegex(TransportError, "invalid_proof"):
            send("status", b"{}", signed("status", b"{}", self.client._nonce, second))
        with self.assertRaisesRegex(TransportError, "invalid_proof"):
            send("heartbeat", b"{}", signed("status", b"{}", self.client._identify()["nonce"], self.client))
        data = b'{"generation":null,"generation":1}'
        with self.assertRaisesRegex(TransportError, "invalid_request"):
            send("heartbeat", data, signed("heartbeat", data, self.client._identify()["nonce"], self.client))
        self.assertEqual(self.client.status(), self.client.profile)
        with self.assertRaisesRegex(TransportError, "invalid_request"):
            self.client._post("heartbeat", {"device_id": self.lab.tv, "generation": None})
        with self.assertRaisesRegex(TransportError, "unknown_route"):
            self.client._post("approve", {})
        self.assertEqual(self.client.status(), self.client.profile)
