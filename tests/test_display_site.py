import os
import secrets
import tempfile
import unittest
from pathlib import Path

from kiosk.device_transport import DeviceClient, TransportError
from kiosk.features.devices.registration import RegistrationError
from kiosk.updates.storage import UpdateError, load
from kiosk.windows_client.session import DisplaySession
from kiosk.windows_client.site import ScreenSite, open_device
from tools.build_display_lab import prepare


@unittest.skipUnless(os.name == "nt", "Device identities require Windows DPAPI")
class DisplaySiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name).resolve()
        cls.resources = prepare(cls.root, "1" * 40)

    def test_server_display_setup_controls_and_cold_start(self):
        folder = self.root / "combined"
        site = ScreenSite(folder, self.resources)
        self.addCleanup(site.stop)
        credentials = "admin", secrets.token_urlsafe(24)
        site.setup("Local", *credentials, "de", "127.0.0.1", 0)
        self.assertEqual(site.manager.status()["mode"], "management")
        device = open_device(folder / "display")
        profile = site.pair_local(device, *credentials, "kiosk", "de", 25)
        self.assertEqual((profile["mode"], profile["language"], profile["volume"]), ("kiosk", "de", 25))
        keys = load(self.resources / "update-trust.json")
        display = DisplaySession(device, folder, keys)
        self.addCleanup(display.stop)
        display.synchronize()
        self.assertEqual(display.snapshot.version["web_version"], "1.0.0-light.15")
        self.assertEqual(display.snapshot.display["events"], [])
        path = self.root / "controls.kiosk-update"
        with self.assertRaisesRegex(UpdateError, "invalid_credentials"):
            site.update_pages(path, "admin", "wrong")
        self.assertEqual(site.update_pages(path, *credentials), "1.0.0-light.16")
        display.synchronize()
        display.stop()
        site.stop()
        cold = DisplaySession(DeviceClient(folder / "display"), folder, keys)
        self.addCleanup(cold.stop)
        cold.restore()
        self.assertEqual(cold.snapshot.version["web_version"], "1.0.0-light.16")
        with self.assertRaisesRegex(TransportError, "offline"):
            cold.synchronize()
        reopened = ScreenSite(folder, self.resources)
        self.addCleanup(reopened.stop)
        with self.assertRaisesRegex(RegistrationError, "invalid_credentials"):
            reopened.setup("Local", "admin", "wrong", "de", "127.0.0.1", 0)
        reopened.setup("Local", *credentials, "de", "127.0.0.1", profile["port"])
        cold.synchronize()
        self.assertEqual(cold.snapshot.generation, 2)

    def test_refuse_existing_installation(self):
        folder = self.root / "other"
        (folder / "store").mkdir(parents=True)
        with self.assertRaisesRegex(UpdateError, "existing_installation"):
            ScreenSite(folder, self.resources)
