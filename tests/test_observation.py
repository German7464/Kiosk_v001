import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from kiosk.updates.storage import UpdateError, load
from kiosk.windows_client.site import ScreenSite, open_device
from tools.build_display_lab import prepare
from tools.prepare_observation import SCREENS, backup, credentials, folder, inspect_installation, issue, seed, show


@unittest.skipUnless(os.name == "nt", "Windows observation needs DPAPI")
class ObservationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()

    def test_credentials_and_fresh_directory_names(self):
        with patch("builtins.print") as output:
            accounts = issue(self.directory)
            self.assertTrue(credentials(self.directory) == accounts)
            output.assert_not_called()
        encrypted = (self.directory / "access.dpapi").read_bytes()
        for account in accounts.values():
            self.assertTrue(account["password"].encode() not in encrypted)
        with self.assertRaises(FileExistsError):
            issue(self.directory)
        with self.assertRaisesRegex(UpdateError, "invalid_run_name"):
            folder(self.directory, "../outside")

    def test_only_requested_account_is_shown_locally(self):
        accounts = issue(self.directory)
        with patch("tools.prepare_observation.tk.Tk") as window, patch("tools.prepare_observation.ttk") as panel, \
                patch("builtins.print") as output:
            show(self.directory, "staff")
        window.return_value.after.assert_called_once_with(45000, window.return_value.destroy)
        output.assert_not_called()
        labels = {item.kwargs["text"] for item in panel.Label.call_args_list}
        self.assertTrue(set(accounts["staff"].values()) <= labels)
        for role in ("owner", "backup"):
            self.assertTrue(set(accounts[role].values()).isdisjoint(labels))

    def test_restricted_seed_and_recovery(self):
        directory = self.directory
        resources = prepare(directory, "b" * 40)
        photos = {}
        for task, color in (("computer", "teal"), ("phone", "purple")):
            photos[task] = directory / (task + ".webp")
            Image.new("RGB", (480, 270), color).save(photos[task])
        access = issue(directory)
        site = ScreenSite(directory / "site", resources)
        try:
            site.setup("Local", **access["owner"], language="ru", host="127.0.0.1", port=0)
            clients = {}
            for key, name in SCREENS.items():
                client = open_device(directory / key)
                request = client.begin(*site.address)
                site.server.approve(request.request_id, request.code, name=name, verification=request.verification,
                                    mode="tv", language="ru", volume=35, **access["owner"])
                client.confirm(request.verification)
                clients[key] = client
            seed(site, clients, access, photos)
            status = inspect_installation(site.installation)
            self.assertEqual((status["accounts"], status["grants"]), (2, 2))
            self.assertEqual(sorted(row["selected"] for row in status["posts"]), [1, 2])
            self.assertFalse(any(row["applied"] for row in status["posts"]))
            self.assertEqual(set(status["screens"]), set(SCREENS.values()))
            self.assertTrue(all(row["contact"] is None for row in status["screens"].values()))
        finally:
            site.stop()
        with patch("tools.prepare_observation.resources", return_value=resources):
            backup(directory, site, access)
        self.assertTrue((directory / "backup" / load(directory / "recovery.json")["name"]).is_file())
