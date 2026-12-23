import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from kiosk.updates.storage import load, write
from kiosk.windows_client.site import ScreenSite
from kiosk.windows_client.supervision import ServiceWatch
from tools.build_display_lab import prepare


@unittest.skipUnless(os.name == "nt", "Device identities require Windows DPAPI")
class DisplayDiscoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        resources = tempfile.TemporaryDirectory()
        cls.addClassCleanup(resources.cleanup)
        cls.assets = prepare(Path(resources.name), "d" * 40)

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "site"
        self.site = self.open()
        self.site.setup("Local", "owner", secrets.token_urlsafe(27), "en", "127.0.0.1", 0)
        self.address = self.site.address

    def open(self):
        site = ScreenSite(self.home, self.assets)
        self.addCleanup(site.stop)
        return site

    def restart(self):
        self.site.stop()
        self.site = self.open()
        self.site.start(*self.address)

    @patch("kiosk.windows_client.site.advertise")
    def test_explicit_consent_survives_restart_until_disabled(self, advertise):
        self.assertIsNone(self.site.broadcast)
        self.assertFalse(self.site.discovery_path.exists())
        self.site.announce()
        self.site.announce()
        advertise.assert_called_once_with(*self.address, self.site.server.server_id, "Local")
        previous = advertise.return_value
        advertise.return_value = Mock()
        self.restart()
        previous.close.assert_called_once()
        self.assertEqual(advertise.call_count, 2)
        self.assertIs(self.site.broadcast, advertise.return_value)
        self.site.disable_discovery()
        advertise.return_value.close.assert_called_once()
        self.restart()
        self.assertEqual(advertise.call_count, 2)
        self.assertFalse(self.site.discovery_allowed)
        self.assertIsNone(self.site.broadcast)

    @patch("kiosk.windows_client.site.advertise")
    def test_server_address_and_port_are_required_to_match(self, advertise):
        self.site.announce()
        saved = load(self.site.discovery_path)
        for change in ({"host": "127.0.0.2"}, {"port": 1}, {"server_id": "e" * 32}, {"other": True}):
            with self.subTest(change=change):
                write(self.site.discovery_path, {**saved, **change})
                self.restart()
                self.assertEqual(self.site.discovery_error, "discovery_changed")
                self.assertFalse(self.site.discovery_path.exists())
                self.assertFalse(self.site.discovery_allowed)
        advertise.assert_called_once()

    @patch("kiosk.windows_client.site.advertise")
    def test_unavailable_discovery_keeps_https_and_allows_retry_or_revocation(self, advertise):
        self.site.announce()
        watch = ServiceWatch(None)
        watch.site, watch.address = self.site, self.address
        advertise.side_effect = OSError("Unreachable")
        self.assertIsNone(watch.restart())
        advertise.return_value.close.assert_called_once()
        self.assertIsNone(self.site.broadcast)
        self.assertTrue(self.site.discovery_allowed)
        self.assertEqual(self.site.discovery_error, "discovery_unavailable")
        self.assertEqual(self.site.manager.status()["mode"], "management")
        advertise.side_effect = None
        self.site.announce()
        self.assertIsNone(self.site.discovery_error)
        advertise.side_effect = RuntimeError("Discovery disabled")
        self.restart()
        self.site.disable_discovery()
        self.restart()
        self.assertFalse(self.site.discovery_allowed)
        self.assertIsNone(self.site.discovery_error)

    @patch("kiosk.windows_client.site.advertise")
    def test_inactive_listener_is_never_announced_and_close_failure_can_be_retried(self, advertise):
        self.site.server.stop()
        self.site.announce()
        advertise.assert_not_called()
        self.assertFalse(self.site.discovery_path.exists())
        self.site.server.start(*self.address)
        self.site.announce()
        advertise.return_value.close.side_effect = OSError("Unreachable")
        self.site.disable_discovery()
        self.assertEqual(self.site.discovery_error, "discovery_stop_failed")
        self.assertFalse(self.site.discovery_path.exists())
        self.assertIsNotNone(self.site.broadcast)
        advertise.return_value.close.side_effect = None
        self.site.disable_discovery()
        self.assertIsNone(self.site.broadcast)
        self.assertIsNone(self.site.discovery_error)

    @patch("kiosk.windows_client.site.advertise")
    def test_invalid_or_unwritable_settings_never_authorize_broadcast(self, advertise):
        self.site.discovery_path.write_bytes(b"{")
        self.restart()
        self.assertEqual(self.site.discovery_error, "discovery_storage")
        self.assertEqual(self.site.local_manager().status()["mode"], "management")
        with patch("kiosk.windows_client.site.write", side_effect=PermissionError()):
            self.site.announce()
        self.assertFalse(self.site.discovery_allowed)
        advertise.assert_not_called()
        self.site.announce()
        self.assertTrue(self.site.discovery_allowed)
        with patch.object(Path, "unlink", side_effect=PermissionError()):
            self.site.disable_discovery()
        self.assertIsNone(self.site.broadcast)
        self.assertEqual(self.site.discovery_error, "discovery_revoke_failed")
        self.site.disable_discovery()
        self.assertFalse(self.site.discovery_allowed)
        self.assertIsNone(self.site.discovery_error)
