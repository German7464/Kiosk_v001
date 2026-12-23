import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from android import build as android
from kiosk.updates.storage import UpdateError, canonical, digest, write
from tools.build_clean_lab import deliver
from tools.build_display_lab import LabSigner, web_resources
from tools.clean_inventory import check_android, check_content, check_runtime, dependency


class CleanDeliveryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name).resolve()

    def test_resources_are_individual_application_files(self):
        paths = {name.as_posix() for name in web_resources()}
        self.assertTrue({"kiosk/templates/tv.html", "kiosk/static/js/story_player.js",
                         "kiosk/static/css/display_controls.css", "kiosk/translations/ru.json"} <= paths)
        self.assertFalse(any("uploads" in name or ".gitkeep" in name for name in paths))
        self.assertEqual({name for name in paths if name.endswith(".json")},
                         {f"kiosk/translations/{locale}.json" for locale in ("en", "de", "ru")})

    def test_build_rejects_personal_paths_site_addresses_private_data_and_unexpected_dependencies(self):
        for value in (str(Path.home()).encode("utf-16le"), b"192.168.4.8", b".codex/config.toml",
                      b"-----BEGIN PRIVATE KEY-----"):
            with self.assertRaises(UpdateError):
                check_content(value)
        for name in ("kiosk/static/uploads/item.jpg", "profile/client.dpapi", "site/kiosk.sqlite", "session.log",
                     "pinned.apk", "seed.json", "screen.json", "extra.py", "ScreenAxisData/cache.zip"):
            with self.assertRaisesRegex(UpdateError, "unexpected_runtime_data"):
                dependency(Path(name), b"payload")
        with self.assertRaisesRegex(UpdateError, "unexpected_native_library"):
            dependency(Path("unlisted.dll"), b"MZfixture")

    def test_runtime_rejects_unknown_release_fields_and_modified_trust(self):
        release = {"build": "a" * 40, "version": "1.0.0-light.16"}
        resources = self.work / "_internal/display-lab"
        resources.mkdir(parents=True)
        write(resources / "lab.json", release)
        write(resources / "update-trust.json", {"foreign": {}})
        with self.assertRaisesRegex(UpdateError, "wrong_release"):
            check_runtime(self.work, {}, dict(release, server="unexpected"))
        with self.assertRaisesRegex(UpdateError, "wrong_windows_trust"):
            check_runtime(self.work, {}, release)

    def test_apk_rejects_unexpected_members_and_foreign_update_keys(self):
        keys = LabSigner().keys
        path = self.work / "app.apk"
        with ZipFile(path, "x") as archive:
            for name in ("AndroidManifest.xml", "classes.dex", "resources.arsc", "res/drawable-xhdpi-v4/banner.png",
                         "res/drawable-nodpi-v4/axis.png", "META-INF/LAB.SF", "META-INF/LAB.RSA", "META-INF/MANIFEST.MF"):
                archive.writestr(name, b"fixture")
            for name in android.LAYOUTS:
                archive.writestr("res/" + name, b"fixture")
            for name in ("assets/management.js", "assets/LICENSE-ZXing.txt"):
                archive.write(android.ROOT / name, name)
            archive.writestr("assets/pages.json", canonical(keys))
        self.assertEqual(check_android(path, keys), 15)
        with self.assertRaisesRegex(UpdateError, "wrong_android_trust"):
            check_android(path, {})
        with ZipFile(path, "a") as archive:
            archive.writestr("assets/connection.json", b"fixture")
        with self.assertRaisesRegex(UpdateError, "unexpected_android_data"):
            check_android(path, keys)

    def test_distribution_never_includes_work_files_or_reuses_a_destination(self):
        path = self.work / "ScreenAxisSetup.exe"
        path.write_bytes(b"fixture")
        apk = self.work / "ScreenAxis-lab.apk"
        apk.write_bytes(b"fixture")
        profile = self.work / "profile.dpapi"
        profile.write_bytes(b"private")
        output = self.work / "dist/trial"
        with self.assertRaisesRegex(UpdateError, "unexpected_delivery"):
            deliver(self.work, output, {}, [path, apk, profile])
        with patch("tools.build_clean_lab.shutil.copyfile", side_effect=OSError("interrupted")):
            with self.assertRaisesRegex(OSError, "interrupted"):
                deliver(self.work, output, {}, [path, apk])
        self.assertEqual(list(output.parent.iterdir()), [])
        with patch("builtins.print"):
            deliver(self.work, output, {}, [path, apk])
        self.assertEqual(set(output.iterdir()), {output / path.name, output / apk.name})
        self.assertEqual(digest(output / path.name), digest(path))
        with self.assertRaisesRegex(UpdateError, "fresh_destination_required"):
            deliver(self.work, output, {}, [path, apk])
