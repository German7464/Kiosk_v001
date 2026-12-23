import os
import threading
import unittest
from unittest.mock import patch

from kiosk.core.credentials import change_local_admin
from kiosk.device_transport import DeviceClient, TransportError
from kiosk.features.devices.registration import RegistrationError
from kiosk.updates.storage import UpdateError, load, write
from kiosk.windows_client.desktop import Desktop
from kiosk.windows_client.relocation import DisplayTransfer, change_address
from kiosk.windows_client.session import DisplaySession
from tests import test_device_transport


@unittest.skipUnless(os.name == "nt", "Device identities require Windows DPAPI")
class TransferTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_device_transport.TransportTests.setUpClass()
        cls.addClassCleanup(test_device_transport.TransportTests.doClassCleanups)

    def site(self):
        site = test_device_transport.TransportTests()
        self.addCleanup(site.doCleanups)
        site.setUp()
        return site

    def setUp(self):
        self.source = self.site()
        self.target = self.site()
        self.owner = self.source.owner
        self.transfers = self.source.server.transfers
        self.ready = threading.Event()
        desk = self.desktop = Desktop(self.source.root, self.source.root / "station", self.notify)
        self.addCleanup(desk.stop)
        desk.options = {"role": "display", "host": self.source.host, "port": self.source.port, "language": "en"}
        write(desk.settings, desk.options)
        desk.client = self.source.client = desk.device()
        self.initial = self.source.pair()
        desk.display = DisplaySession(desk.client, desk.folder / "screens", desk.keys)
        desk.display.synchronize()
        self.player = desk.display.player
        self.selection = load(desk.device_selection())

    def notify(self, kind, value):
        if kind == "ready":
            self.ready.set()

    def transfer(self):
        return DisplayTransfer(self.desktop).begin(self.target.host, self.target.port)

    def grant(self, move):
        self.transfers.review(move.switch_id, move.ticket.verification, approve=True, **self.owner)

    def unchanged(self):
        self.assertIs(self.desktop.client, self.source.client)
        self.assertEqual(self.desktop.client.profile, self.initial)
        self.assertEqual(self.desktop.device().profile, self.initial)
        self.assertEqual(load(self.desktop.device_selection()), self.selection)

    def test_requires_existing_site_owner_and_destination_approval_before_replacing_profile(self):
        move = self.transfer()
        row, = self.transfers.pending(**self.owner)
        self.assertEqual((row["display_name"], row["destination_id"], row["verification"]),
                         (self.initial["name"], self.target.site, move.ticket.verification))
        with self.assertRaisesRegex(RegistrationError, "invalid_credentials"):
            self.transfers.review(move.switch_id, row["verification"], approve=True, username="admin", password="no")
        with self.assertRaisesRegex(TransportError, "verification_mismatch"):
            self.transfers.review(move.switch_id, "wrong", approve=True, **self.owner)
        with self.assertRaisesRegex(TransportError, "switch_pending"):
            move.commit(move.ticket.verification)
        self.grant(move)
        with self.assertRaisesRegex(TransportError, "approval_pending"):
            move.commit(move.ticket.verification)
        self.unchanged()
        self.assertIs(self.desktop.display.player, self.player)
        old_cache = self.desktop.display.cache
        self.target.approve(move.ticket)
        with self.assertRaisesRegex(UpdateError, "verification_mismatch"):
            move.commit("wrong")
        move.commit(move.ticket.verification)
        self.assertTrue(self.ready.wait(5))
        self.assertIsNot(self.desktop.display.player, self.player)
        self.assertNotEqual(load(self.desktop.device_selection()), self.selection)
        self.assertNotEqual(self.source.client.public_key, self.desktop.client.public_key)
        self.assertEqual(self.desktop.device().status()["server_id"], self.target.site)
        self.assertEqual(load(self.desktop.settings)["port"], self.target.port)
        self.assertTrue(self.source.client.revoked)
        self.assertTrue(old_cache.revoked.exists())
        self.assertFalse(self.desktop.client.retirement_pending)
        self.assertIsNotNone(self.source.lab.db.execute(
            "SELECT revoked_at FROM devices WHERE id=?", (self.initial["device_id"],),
        ).fetchone()[0])

    def test_denial_address_mismatch_and_cancel_preserve_previous_server_and_player(self):
        with self.assertRaisesRegex(TransportError, "server_untrusted"):
            change_address(self.desktop, self.target.host, self.target.port)
        move = self.transfer()
        self.transfers.review(move.switch_id, "", approve=False, **self.owner)
        with self.assertRaisesRegex(TransportError, "switch_closed"):
            move.commit(move.ticket.verification)
        self.assertTrue(move.cancel())
        self.unchanged()
        self.assertIs(self.desktop.display.player, self.player)
        self.assertEqual(self.target.server.pending(**self.target.owner), [])
        self.assertEqual(self.source.client.status(), self.initial)
        self.source.server.stop()
        port = self.source.server.start(port=0)
        change_address(self.desktop, self.source.host, port)
        self.assertEqual(self.desktop.device().status(), {**self.initial, "port": port})
        self.assertIs(self.desktop.display.player, self.player)

    def test_destination_outage_keeps_original_playback_and_recovers_after_restart(self):
        move = self.transfer()
        self.grant(move)
        self.target.approve(move.ticket)
        self.target.server.stop()
        with self.assertRaisesRegex(TransportError, "offline"):
            move.commit(move.ticket.verification)
        self.unchanged()
        self.assertIs(self.desktop.display.player, self.player)
        self.target.server.start(port=self.target.port)
        with patch("kiosk.windows_client.relocation.write", side_effect=OSError):
            with self.assertRaises(OSError):
                move.commit(move.ticket.verification)
        self.assertTrue(self.ready.wait(5))
        self.unchanged()
        self.assertEqual(self.source.client.status(), self.initial)
        self.ready.clear()
        move.commit(move.ticket.verification)
        self.assertTrue(self.ready.wait(5))
        self.assertEqual(self.desktop.device().status()["server_id"], self.target.site)

    def test_switch_rejects_different_device_and_preserves_exit_guard(self):
        other = DeviceClient(self.source.root / "other", create=True)
        ticket = other.begin(self.source.host, self.source.port)
        self.source.approve(ticket)
        other.confirm(ticket.verification)
        move = self.transfer()
        self.grant(move)
        with self.assertRaisesRegex(TransportError, "switch_closed"):
            other.cancel_switch(move.switch_id)
        with self.assertRaisesRegex(TransportError, "switch_pending"):
            self.source.client.retire_switch(move.switch_id)
        with patch.object(self.desktop, "exit_locked", return_value=True):
            with self.assertRaisesRegex(UpdateError, "exit_required"):
                move.commit(move.ticket.verification)
            with self.assertRaisesRegex(UpdateError, "exit_required"):
                change_address(self.desktop, self.target.host, self.target.port)
        with patch.object(self.desktop, "window", return_value=True):
            with self.assertRaisesRegex(UpdateError, "close_editor"):
                move.commit(move.ticket.verification)
        self.assertTrue(move.cancel())
        self.unchanged()

    def test_lost_retirement_reply_is_visible_after_successful_switch_and_cold_start(self):
        move = self.transfer()
        self.grant(move)
        self.target.approve(move.ticket)
        with patch.object(self.source.client, "retire_switch", side_effect=TransportError("offline")):
            move.commit(move.ticket.verification)
        self.assertTrue(self.ready.wait(5))
        self.assertTrue(self.desktop.client.retirement_pending)
        self.assertTrue(self.desktop.device().retirement_pending)
        self.assertEqual(self.desktop.device().status()["server_id"], self.target.site)

    def test_owner_password_change_or_expiry_closes_approved_switch(self):
        move = self.transfer()
        self.grant(move)
        change_local_admin(self.source.lab.app, self.owner["username"], self.owner["password"],
                           "changed-only-for-lab", "changed-only-for-lab")
        with self.assertRaisesRegex(TransportError, "switch_closed"):
            move.commit(move.ticket.verification)
        self.assertTrue(move.cancel())
        self.owner["password"] = "changed-only-for-lab"
        move = self.transfer()
        self.grant(move)
        self.transfers._items[move.switch_id]["expires_at"] = 1
        with self.assertRaisesRegex(TransportError, "switch_closed"):
            move.commit(move.ticket.verification)
        self.unchanged()
