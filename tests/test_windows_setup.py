import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from kiosk.updates.storage import UpdateError, digest, write
from kiosk.windows_client import setup_review as review
from kiosk.windows_client import setup_windows as setup
from kiosk.windows_client.desktop_settings import save_settings
from kiosk.windows_client.installation import install, package
from tools.build_shell import entries


class SetupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name).resolve()
        self.root = self.directory / "Application"
        self.data = self.root / setup.DATA
        self.payload = self.directory / "checked"
        self.fixture(self.payload)
        self.registry = self.enterContext(patch.object(setup, "registered", return_value=None))
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.directory)))

    def fixture(self, path, *, key="a"):
        (path / setup.RELEASE).parent.mkdir(parents=True)
        write(path / setup.RELEASE, {"version": "1.0.0-light.16"})
        write(path / setup.TRUST, {"example": key})
        write(path / setup.PRESET, {"language": "de", "role": "display"})
        (path / setup.PROGRAM).write_bytes(b"fixture")

    def test_confirmation_returns_focus_only_to_the_calling_uninstaller(self):
        with patch.object(review.ctypes, "windll", create=True) as system:
            allow = system.user32.AllowSetForegroundWindow
            with patch.object(os, "getppid", side_effect=[0, -1, 0xffffffff, 1456, OSError()]):
                for _ in range(5):
                    review.return_to_uninstaller()
            allow.assert_called_once_with(1456)

    def record(self):
        record = setup.prepare_record(self.root, self.payload, False, "new")
        self.data.mkdir(parents=True)
        for parent in (self.root, self.data):
            write(parent / setup.OWNER, record)
        self.registry.return_value = self.root
        return record

    def test_registered_folder_is_bound_to_product_and_actual_directory(self):
        self.assertEqual(setup.installation_type(self.root, False), "new")
        initial = self.record()
        self.assertEqual(setup.installation_type(self.root, False), "repair")
        self.assertEqual(setup.check_record(self.root, False), initial)
        self.assertNotEqual(setup.maintenance_name(True), setup.maintenance_name(False))
        with self.assertRaisesRegex(UpdateError, "invalid_installation"):
            setup.check_record(self.root, True)
        with self.assertRaisesRegex(UpdateError, "other_installation"):
            setup.installation_type(self.directory / "another", False)
        write(self.root / setup.OWNER, dict(initial, id="f" * 32))
        with self.assertRaisesRegex(UpdateError, "invalid_installation"):
            review.data_sources(self.root, False)

    def test_same_kit_preserves_configuration_and_rejects_another_trust(self):
        record = self.record()
        self.registry.return_value = None
        (self.root / setup.OWNER).unlink()
        write(self.data / "screen.json", {"name": "Дом"})
        before = digest(self.data / "screen.json")
        self.assertEqual(setup.installation_type(self.root, False), "restore")
        write(self.payload / setup.PRESET, {"role": "server", "language": "ru"})
        self.assertEqual(setup.prepare_record(self.root, self.payload, False, "restore"), record)
        (self.payload / setup.PROGRAM).write_bytes(b"other version")
        with self.assertRaisesRegex(UpdateError, "different_kit"):
            setup.prepare_record(self.root, self.payload, False, "restore")
        (self.payload / setup.PROGRAM).write_bytes(b"fixture")
        write(self.payload / setup.TRUST, {"example": "b"})
        with self.assertRaisesRegex(UpdateError, "different_kit"):
            setup.prepare_record(self.root, self.payload, False, "restore")
        self.assertEqual(before, digest(self.data / "screen.json"))

    def test_legacy_requires_same_files_and_explicit_installed_role(self):
        self.fixture(self.root)
        self.assertEqual(setup.installation_type(self.root, False), "legacy")
        record = setup.prepare_record(self.root, self.payload, False, "legacy")
        self.assertEqual(record["role"], "display")
        (self.root / setup.PROGRAM).write_bytes(b"foreign")
        with self.assertRaisesRegex(UpdateError, "different_kit"):
            setup.prepare_record(self.root, self.payload, False, "legacy")
        write(self.root / setup.PRESET, {"language": "ru", "role": "portable", "portable_id": "f" * 32})
        with self.assertRaisesRegex(UpdateError, "fresh_folder_required"):
            setup.installation_type(self.root, False)

    def test_legacy_does_not_claim_foreign_data_or_nested_installs(self):
        self.fixture(self.root)
        self.data.mkdir()
        write(self.data / "screen.json", {"role": "display", "language": "en"})
        for name in ("logs/notes.txt", "site/backup.pfx", "site/store/other/first-run.json",
                     "runtime/other/unins001.exe", "screens/other/ScreenAxisData/screen.json"):
            with self.subTest(name=name):
                extra = self.data / name
                extra.parent.mkdir(parents=True, exist_ok=True)
                extra.write_bytes(b"keep")
                with self.assertRaisesRegex(UpdateError, "foreign_data"):
                    setup.prepare_record(self.root, self.payload, False, "legacy")
                self.assertEqual(extra.read_bytes(), b"keep")
                self.assertFalse((self.data / setup.OWNER).exists())
                extra.unlink()

    def test_existing_extraction_keeps_the_saved_settings_and_role_during_registration(self):
        source = self.directory / "runtime"
        self.fixture(source)
        (source / setup.PRESET).unlink()
        (source / "_internal/display-lab/baseline.kiosk-update").touch()
        assets = self.directory / "setup-assets"
        package(source, assets)
        install(assets, self.root, "display", "de")
        incoming = self.directory / "incoming"
        install(assets, incoming, "combined", "ru")
        self.data.mkdir()
        settings = self.data / "screen.json"
        save_settings(settings, {"role": "display", "host": "127.0.0.1", "port": 5443, "language": "de"})
        before = digest(settings)
        kind = setup.installation_type(self.root, False)
        self.assertEqual(kind, "legacy")
        record = setup.prepare_record(self.root, incoming, False, kind)
        self.assertEqual((record["role"], record["language"]), ("display", "de"))
        self.assertEqual(digest(settings), before)
        self.assertFalse((self.data / setup.OWNER).exists())
        (self.root / "_internal/backup.axis-backup").touch()
        with self.assertRaisesRegex(UpdateError, "foreign_data"):
            setup.prepare_record(self.root, incoming, False, kind)

    def test_installed_server_and_manager_profiles_are_recognized_without_starting_services(self):
        from kiosk.windows_client.site import ScreenSite
        from tools.build_display_lab import prepare

        self.record()
        resources = prepare(self.directory, "a" * 40)
        site = ScreenSite(self.data / "site", resources)
        try:
            site.local_manager()
            save_settings(self.data / "screen.json", {"role": "server", "host": "127.0.0.1", "port": 5443})
        finally:
            site.stop()
        self.assertEqual(review.data_sources(self.root, False), [self.data])

    def test_windows_owns_only_manifest_files_and_never_uses_wildcards(self):
        (self.payload / setup.PRESET).unlink()
        listing = list(entries(self.payload))
        self.assertEqual(len(listing), 3)
        for line in listing:
            self.assertNotIn("*", line)
            self.assertIn("Hash:", line)
        (self.payload / "user.jpg").touch()
        with self.assertRaisesRegex(UpdateError, "unexpected_runtime_data"):
            list(entries(self.payload))

    def test_data_deletion_preserves_unrelated_files_and_another_profile(self):
        record = self.record()
        free = self.root / "user.jpg"
        free.write_bytes(b"other")
        other = self.directory / "other" / setup.DATA
        other.mkdir(parents=True)
        write(other / setup.OWNER, record)
        (self.data / "site").mkdir()
        (self.data / "site/kiosk.sqlite").write_bytes(b"fixture")
        device = "1" * 32
        cache = review.editor_cache(self.data, device)
        cache.mkdir(parents=True)
        index = self.data / "editor-profiles"
        index.mkdir()
        write(index / device, {"owner": record["id"]})
        write(cache / setup.OWNER, {"owner": "2" * 32})
        with self.assertRaisesRegex(UpdateError, "foreign_data"):
            review.data_sources(self.root, False)
        write(cache / setup.OWNER, {"owner": record["id"]})
        storage = cache / "storage"
        storage.mkdir()
        write(storage / "user_prefs.json", {})
        extra = storage / "personal.json"
        write(extra, {})
        with self.assertRaisesRegex(UpdateError, "foreign_data"):
            review.data_sources(self.root, False)
        extra.unlink()
        self.assertEqual(review.data_sources(self.root, False), [cache, self.data])
        with patch.object(review, "previous", return_value=None):
            review.remove_data(self.root, False)
        self.assertTrue(other.is_dir())
        self.assertTrue(free.is_file())
        self.assertFalse(self.data.exists())
        self.assertFalse(cache.exists())

    def test_data_scope_rejects_unexpected_or_linked_content(self):
        self.record()
        odd = self.data / "backup.pfx"
        odd.touch()
        with self.assertRaisesRegex(UpdateError, "foreign_data"):
            review.data_sources(self.root, False)
        odd.unlink()
        (self.root / "outside.txt").touch()
        os.link(self.root / "outside.txt", self.data / "screen.json")
        with self.assertRaisesRegex(UpdateError, "linked_file"):
            review.data_sources(self.root, False)

    def test_foreign_content_inside_known_folders_blocks_all_deletion(self):
        self.record()
        settings = self.data / "screen.json"
        settings.write_bytes(b"keep")
        for name in ("site/backup.pfx", "logs/copy.axis-backup", "runtime/receipt.pdf", "site/store/family.jpg",
                     "screens/notes.txt", "engine-launcher/storage/report.docx", "site/store/copy/unins002.dat"):
            with self.subTest(name=name), patch.object(review, "remove_startup") as startup:
                extra = self.data / name
                extra.parent.mkdir(parents=True, exist_ok=True)
                extra.write_bytes(b"mine")
                with self.assertRaisesRegex(UpdateError, "foreign_data"):
                    review.remove_data(self.root, False)
                startup.assert_not_called()
                self.assertEqual(extra.read_bytes(), b"mine")
                self.assertEqual(settings.read_bytes(), b"keep")
                extra.unlink()

    def test_installed_files_include_updates_media_qt_and_diagnostics(self):
        self.record()
        key = "a" * 32
        slot = f"site/store/slots/{key}/data"
        files = (
            "logs/launcher.lock", "logs/launcher.log.1", "engine-launcher/window.json", "runtime/supervisor.lock",
            f"engine-editor-{key}/storage/IndexedDB/file/000001.ldb", f"engine-editor-{key}/storage/LOG.old",
            f"editor-{key}/Default/Preferences", f"engine-playback-{key}/window.json",
            f"{key}/selected.json", f"{key}/{key}/client.dpapi", f"{key}/{key}/exit.lock",
            f"management-{key}/{key}/client.lock", f"screens/{key}/tv/{key * 2}.blob",
            "site/store/identity/server.dpapi", "site/store/backup.dpapi", "site/store/backup-report.json",
            f"site/store/training/{key}/progress.sqlite", f"site/store/training/{key}/example/instance/session.key",
            f"{slot}/instance/logs/reports.sqlite-wal", f"{slot}/instance/uploads/original/events/{key}.jpeg",
            f"{slot}/instance/uploads/post-drafts/1/0/{key}", f"{slot}/kiosk/static/uploads/events/kiosk/{key}.jpg",
            f"{slot}/kiosk/static/uploads/events/audio/{key}.mp3", f"site/store/software/{key}/windows",
            f"site/store/pages/{key * 2}.kiosk-update", f"runtime/{key}/plan.json",
        )
        for name in files:
            path = self.data / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        runtime = self.data / "runtime" / key
        with ZipFile(runtime / "runtime.zip", "w") as archive:
            for name in (setup.PROGRAM, "_internal/display-lab/lab.json", "_internal/kiosk/static/img/icon.png"):
                archive.writestr(name, b"fixture")
                for entry in ("program", "damaged-" + key):
                    target = runtime / entry / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(b"fixture")
        personal = runtime / "program/_internal/personal.png"
        personal.touch()
        with self.assertRaisesRegex(UpdateError, "foreign_data"):
            review.data_sources(self.root, False)
        personal.unlink()
        with patch.object(review, "previous", return_value=None), patch.object(review, "remove_startup"):
            review.remove_data(self.root, False)
        self.assertFalse(self.data.exists())

    def test_registry_failure_and_interrupted_removal_keep_a_retryable_marker(self):
        record = self.record()
        settings = self.data / "screen.json"
        settings.write_bytes(b"keep")
        logs = self.data / "logs"
        logs.mkdir()
        journal = logs / "launcher.log"
        journal.touch()
        with patch.object(review, "remove_startup", side_effect=PermissionError), self.assertRaises(PermissionError):
            review.remove_data(self.root, False)
        self.assertEqual(settings.read_bytes(), b"keep")
        self.assertEqual(setup.check_record(self.root, False), record)
        remove = review.remove_checked

        def interrupted(item, info):
            if item == journal:
                raise PermissionError()
            remove(item, info)

        with patch.object(review, "previous", return_value=None), patch.object(review, "remove_startup"):
            with patch.object(review, "remove_checked", interrupted), self.assertRaises(PermissionError):
                review.remove_data(self.root, False)
            self.assertTrue(journal.exists())
            self.assertEqual(setup.check_record(self.root, False), record)
            review.remove_data(self.root, False)
        self.assertFalse(self.data.exists())

    def test_files_added_after_preflight_are_never_removed(self):
        self.record()
        logs = self.data / "logs"
        logs.mkdir()
        (logs / "launcher.log").touch()
        personal = logs / "late.txt"
        with patch.object(review, "remove_startup", side_effect=lambda _: personal.write_text("keep")), \
                self.assertRaises((OSError, UpdateError)):
            review.remove_data(self.root, False)
        self.assertEqual(personal.read_text(), "keep")
        self.assertTrue((self.data / setup.OWNER).exists())

    def test_file_replaced_after_preflight_is_not_deleted(self):
        self.record()
        settings = self.data / "screen.json"
        settings.touch()
        with patch.object(review, "remove_startup", side_effect=lambda _: settings.write_bytes(b"changed")), \
                self.assertRaisesRegex(UpdateError, "foreign_data"):
            review.remove_data(self.root, False)
        self.assertEqual(settings.read_bytes(), b"changed")
        self.assertTrue((self.data / setup.OWNER).exists())

    def test_uninstaller_refuses_a_foreign_path_and_command_parameters(self):
        self.record()
        program = self.root / "unins000.exe"
        program.touch()
        with patch.object(setup, "registry_value", return_value=f'"{program}"'):
            self.assertEqual(setup.uninstaller(self.root, False), program)
        for value in (str(self.directory / program.name), f'"{program}" /silent', "cmd.exe"):
            with patch.object(setup, "registry_value", return_value=value), self.assertRaises(UpdateError):
                setup.uninstaller(self.root, False)

    def test_nested_transplants_are_not_treated_as_our_data(self):
        self.record()
        nested = self.data / "site" / "copy"
        nested.mkdir(parents=True)
        with self.assertRaisesRegex(UpdateError, "fresh_folder_required"):
            setup.checked_root(nested)
        (nested / setup.PRESET).touch()
        with self.assertRaisesRegex(UpdateError, "foreign_data"):
            review.data_sources(self.root, False)
        self.assertTrue((nested / setup.PRESET).exists())

    def test_locked_file_is_detected_before_any_data_changes(self):
        self.record()
        first = self.data / "screen.json"
        second = self.data / "onboarding.json"
        first.touch()
        second.touch()
        with second.open("rb"):
            with self.assertRaisesRegex(UpdateError, "in_use"):
                review.remove_data(self.root, False)
        self.assertTrue(first.exists())
        self.assertTrue(second.exists())
        self.assertEqual(setup.installation_type(self.root, False), "repair")

    def test_stop_signals_only_the_selected_installation_and_refuses_a_busy_editor(self):
        self.record()
        slot = self.data / "runtime" / ("b" * 32) / "program"
        slot.mkdir(parents=True)
        paths = list(setup.programs(self.root))
        self.assertEqual(len(paths), 4)
        self.assertIn(slot / setup.PROGRAM, paths)
        self.assertTrue(all(path.is_relative_to(self.root) for path in paths))
        with patch.object(setup, "running_programs", return_value={os.getpid(), 0}), \
                patch("kiosk.launcher.windows.find_window", return_value=51), \
                patch("kiosk.launcher.windows.post_message") as post:
            with self.assertRaisesRegex(UpdateError, "in_use"):
                setup.stop_installation(self.root, timeout=0)
            post.assert_called_once()
            self.assertEqual(post.call_args.args[0], 51)
