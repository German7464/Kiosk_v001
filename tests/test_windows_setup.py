import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kiosk.updates.storage import UpdateError, digest, write
from kiosk.windows_client import setup_review as review
from kiosk.windows_client import setup_windows as setup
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
