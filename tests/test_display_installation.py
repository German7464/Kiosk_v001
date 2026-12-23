import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from kiosk.updates.storage import UpdateError, digest, load
from kiosk.windows_client.installation import REQUIRED, ROLES, install, package


class OfflineSetupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / "source"
        self.assets = self.root / "setup"
        for name in REQUIRED:
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
        package(self.source, self.assets)

    def test_all_roles_fresh_folder_and_no_overwrite(self):
        for role in ROLES:
            progress = []
            folder = self.root / role
            app = install(self.assets, folder, role, "de", progress=lambda *pair: progress.append(pair))
            self.assertEqual(app.read_bytes(), b"ScreenAxis.exe")
            self.assertEqual(progress[-1][0], progress[-1][1])
            self.assertEqual(load(folder / "first-run.json"), {"role": role, "language": "de"})
            with self.assertRaisesRegex(UpdateError, "fresh_folder_required"):
                install(self.assets, folder, "server", "en")
            self.assertEqual(load(folder / "first-run.json")["role"], role)

    def test_never_bundle_trial_data_or_install_an_altered_payload(self):
        (self.source / "ScreenAxisData").mkdir()
        with self.assertRaisesRegex(UpdateError, "unexpected_runtime_data"):
            package(self.source, self.root / "other")
        archive = self.assets / "runtime.zip"
        with ZipFile(archive, "a") as output:
            output.writestr("_internal/../outside", b"unexpected")
        target = self.root / "destination"
        with self.assertRaisesRegex(UpdateError, "damaged_runtime"):
            install(self.assets, target, "display", "en")
        (self.assets / "runtime.sha256").write_text(digest(archive), encoding="ascii")
        with self.assertRaisesRegex(UpdateError, "invalid_runtime_path"):
            install(self.assets, target, "display", "en")
        self.assertFalse(target.exists())
        self.assertFalse((self.root / "outside").exists())

    def test_interrupt_and_low_space_leave_no_installation(self):
        folder = self.root / "interrupted"
        with patch("kiosk.windows_client.installation.shutil.disk_usage") as usage:
            usage.return_value.free = 1
            with self.assertRaisesRegex(UpdateError, "insufficient_disk_space"):
                install(self.assets, folder, "combined", "ru")
        with self.assertRaises(InterruptedError):
            install(self.assets, folder, "combined", "ru", progress=self.interrupt)
        self.assertFalse(folder.exists())

    def interrupt(self, *_):
        raise InterruptedError

    @unittest.skipUnless(os.name == "nt", "Device identities require Windows DPAPI")
    def test_portable_uses_a_new_registration_for_a_different_machine(self):
        from kiosk.windows_client.desktop import Desktop
        from kiosk.updates.storage import write

        write(self.assets / "update-trust.json", {})
        desktop = Desktop(self.assets, self.root / "portable-data", lambda *_: None)
        with patch("kiosk.windows_client.desktop.machine_binding", return_value=b"first"):
            original = desktop.device().public_key
        with patch("kiosk.windows_client.desktop.machine_binding", return_value=b"second"):
            moved = desktop.device()
            self.assertIsNone(moved.profile)
            self.assertIsNone(moved.pending)
            self.assertNotEqual(original, moved.public_key)
        with patch("kiosk.windows_client.desktop.machine_binding", return_value=b"first"):
            self.assertEqual(desktop.device().public_key, original)
