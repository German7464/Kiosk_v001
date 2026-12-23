import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from kiosk.updates.storage import UpdateError, digest, load, write
from kiosk.windows_client.installation import REQUIRED, ROLES, install, package, portable_preset
from kiosk.windows_client.portable import profile_folder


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
            preset = load(folder / "first-run.json")
            if role == "portable":
                self.assertRegex(preset.pop("portable_id"), r"^[0-9a-f]{32}$")
            self.assertEqual(preset, {"role": role, "language": "de"})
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

    def test_portable_folder_keeps_all_state_local_across_a_move_and_return(self):
        from kiosk.windows_client.desktop import Desktop

        write(self.assets / "update-trust.json", {})
        kit = self.root / "kit"
        install(self.assets, kit, "portable", "en")
        original = {entry.relative_to(kit): digest(entry) for entry in kit.rglob("*") if entry.is_file()}
        first, second = self.root / "first", self.root / "second"
        for account in (first, second):
            account.mkdir()

        def desktop(folder):
            return Desktop(self.assets, folder / "ScreenAxisData", lambda *_: None)

        with patch.dict(os.environ, {"LOCALAPPDATA": str(first)}):
            source = desktop(kit)
            self.assertTrue(source.folder.is_relative_to(first))
            write(source.settings, {"role": "portable", "name": "First"})
            playback = source.profile("playback", "a" * 32) / "Default/Preferences"
            self.assertFalse(load(playback)["translate"]["enabled"])
            self.assertNotIn("translate", load(source.profile("editor", "a" * 32) / "Default/Preferences"))
            write(playback, {"custom": True})
            source.profile("playback", "a" * 32)
            self.assertEqual(load(playback), {"custom": True})
        moved = kit.rename(self.root / "different name")
        with patch.dict(os.environ, {"LOCALAPPDATA": str(second)}):
            target = desktop(moved)
            self.assertTrue(target.folder.is_relative_to(second))
            self.assertEqual(target.options, {})
            self.assertEqual(list(target.folder.iterdir()), [])
            write(target.settings, {"role": "portable", "name": "Second"})
        with patch.dict(os.environ, {"LOCALAPPDATA": str(first)}):
            self.assertEqual(desktop(moved).options["name"], "First")
        self.assertEqual(original, {p.relative_to(moved): digest(p) for p in moved.rglob("*") if p.is_file()})
        self.assertFalse((moved / "ScreenAxisData").exists())

    def test_legacy_portable_profiles_stay_in_place_and_unsafe_kit_ids_fail_closed(self):
        kit = self.root / "legacy"
        data = kit / "ScreenAxisData"
        data.mkdir(parents=True)
        preset = kit / "first-run.json"
        write(preset, {"role": "portable", "language": "en"})
        write(data / "screen.json", {"role": "portable", "name": "Original"})
        self.assertEqual(profile_folder(kit), data)
        write(preset, portable_preset("en"))
        with self.assertRaisesRegex(UpdateError, "invalid_profile_path"):
            profile_folder(kit)
        self.assertEqual(load(data / "screen.json")["name"], "Original")
        for identifier in ("../../secrets", "bad", None):
            write(self.root / "first-run.json", dict(portable_preset("de"), portable_id=identifier))
            with self.assertRaisesRegex(UpdateError, "invalid_profile_path"):
                profile_folder(self.root)

    def test_no_fallback_to_program_without_local_profile_storage(self):
        kit = self.root / "kit"
        install(self.assets, kit, "portable", "de")
        for location in ("", "relative", str(kit), str(self.root / "missing")):
            with patch.dict(os.environ, {"LOCALAPPDATA": location}):
                with self.assertRaisesRegex(UpdateError, "invalid_profile_path"):
                    profile_folder(kit)
        self.assertFalse((kit / "ScreenAxisData").exists())

    def test_selecting_portable_in_an_unconfigured_program_switches_before_pairing(self):
        from kiosk.windows_client.desktop import Desktop

        kit = self.root / "bare"
        kit.mkdir()
        write(self.assets / "update-trust.json", {})
        with patch.dict(os.environ, {"LOCALAPPDATA": str(self.root)}), \
                patch("kiosk.windows_client.desktop.available_browsers", return_value={"chrome": True}), \
                patch("kiosk.windows_client.desktop.open_device") as opened:
            opened.return_value.profile = opened.return_value.pending = None
            desktop = Desktop(self.assets, kit / "ScreenAxisData", lambda *_: None)
            desktop.configure("portable", "ru", "example.invalid", 5443, "chrome")
            opened.return_value.begin.assert_called_once_with("example.invalid", 5443)
            self.assertFalse(opened.call_args.args[0].is_relative_to(kit))
            self.assertFalse((kit / "ScreenAxisData" / "screen.json").exists())
            preset = load(kit / "first-run.json")
            self.assertEqual(preset.keys(), {"role", "language", "portable_id"})
            reopened = Desktop(self.assets, kit / "ScreenAxisData", lambda *_: None)
            self.assertEqual(reopened.options, desktop.options)
            with self.assertRaisesRegex(UpdateError, "invalid_mode"):
                reopened.configure("server", "en", "127.0.0.1", 5443, "chrome")

    @unittest.skipUnless(os.name == "nt", "Device identities require Windows DPAPI")
    def test_portable_uses_a_new_registration_for_a_different_machine(self):
        from kiosk.windows_client.desktop import Desktop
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
