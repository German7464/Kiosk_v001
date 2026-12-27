import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from android import build, variants
from kiosk.updates.storage import UpdateError
from tools.build_policy import RELEASE_TRUST
from tools.build_display_lab import LabSigner


class AndroidBuildTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(StringIO()))
        work = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(work).resolve() / "Проект с пробелами"
        self.root.mkdir()

    def test_setup_viewport_clips_scrolled_content_at_system_insets(self):
        layout = Path(build.__file__).parent / "res" / "layout" / "setup.xml"
        viewport = ElementTree.parse(layout).getroot()
        self.assertEqual(viewport.attrib[variants.ANDROID + "id"], "@+id/viewport")
        self.assertEqual(viewport.get(variants.ANDROID + "clipToPadding", "true"), "true")

    def test_components_and_java_match_both_launchers_and_receiver_names(self):
        for mode, package in variants.PACKAGES.items():
            with self.subTest(mode=mode):
                work = self.root / mode
                work.mkdir()
                path, code, name = variants.manifest(work, mode, 18)
                self.assertEqual(code, 18)
                self.assertEqual(name, "1.0.0-light.18" + ("" if mode == "release" else "-" + mode))
                manifest = ElementTree.parse(path).getroot()
                self.assertEqual(manifest.attrib["package"], package)
                app = manifest.find("application")
                self.assertEqual(app.attrib[variants.ANDROID + "allowBackup"], "false")
                components = {component.attrib[variants.ANDROID + "name"]: component for component in app}
                self.assertEqual(set(components), {"." + name for name in variants.COMPONENTS})
                for key, component in components.items():
                    self.assertEqual(component.attrib[variants.ANDROID + "exported"], "true" if key == ".SetupActivity" else "false")
                launchers = components[".SetupActivity"].findall("./intent-filter/category")
                self.assertEqual({element.attrib[variants.ANDROID + "name"] for element in launchers},
                                 {"android.intent.category.LAUNCHER", "android.intent.category.LEANBACK_LAUNCHER"})
                sources = variants.sources(work, "src", mode)
                self.assertTrue(variants.COMPONENTS <= {source.stem for source in sources})
                for source in sources + variants.sources(work, "tests", mode):
                    self.assertTrue(source.read_text(encoding="utf-8").startswith(f"package {package};"))

    def test_unknown_mode_legacy_build_and_version_gates(self):
        for mode, value in (("production", 17), ("release", False), ("lab", 0), ("release", "17"),
                            ("lab", 1000000), ("release", None)):
            with self.assertRaises(ValueError):
                build.version_name(mode, value)
        _, code, name = variants.manifest(self.root, "lab", 17, legacy=True)
        self.assertEqual((code, name), (17, "0.6.0-lab"))
        with self.assertRaises(ValueError):
            variants.manifest(self.root, "release", 17, legacy=True)

    def test_no_trust_fallback_or_other_signer_for_release(self):
        lab = self.root / "lab.json"
        lab.write_text(json.dumps(LabSigner().keys), encoding="utf-8")
        with patch.object(build, "sign") as sign, patch.object(variants, "preflight") as tools:
            for mode in ("lab", "trial", "training"):
                with self.assertRaisesRegex(UpdateError, "release_key_in_lab"):
                    build.build(self.root, RELEASE_TRUST, mode=mode, version_code=17, output_dir=self.root)
            for trust, error in ((None, ValueError), (lab, UpdateError)):
                with self.assertRaises(error):
                    build.build(self.root, trust, mode="release", version_code=17, output_dir=self.root)
            tools.assert_not_called()
            sign.assert_not_called()

    def test_lab_signer_rejects_production_identity_before_accessing_keystore(self):
        package = "package: name='org.screenaxis.client' versionCode='17'"
        with patch.object(variants, "output", return_value=package), patch.object(build, "run") as run:
            for mode in ("lab", "release", "trial", "training"):
                with self.assertRaises(ValueError):
                    build.sign(self.root, self.root / "input.apk", self.root / "output.apk", mode)
            run.assert_not_called()

    def test_release_build_never_invokes_signer_or_generates_keys(self):
        def fake_sdk(*arguments, cwd=None):
            self.assertNotIn("sign", arguments)
            self.assertNotIn("keytool", arguments)
            if "com.android.tools.r8.D8" in arguments:
                work = arguments[arguments.index("--output") + 1]
                (work / "classes.dex").write_bytes(b"fixture")
            elif Path(arguments[0]).name == "zipalign.exe":
                shutil.copyfile(cwd / arguments[-2], cwd / arguments[-1])

        with patch.object(build, "sign") as sign, patch.object(variants, "lab_identity") as identity, \
                patch.object(variants, "preflight"), patch.object(build, "run", side_effect=fake_sdk), \
                patch.object(build, "inspect_apk") as inspect, patch.object(build, "qr_dependency", return_value="fixture"):
            sdk = self.root.parent
            platform = sdk / variants.PLATFORM
            platform.parent.mkdir(parents=True)
            platform.touch()
            apk = build.build(sdk, RELEASE_TRUST, mode="release", version_code=17, output_dir=self.root)
            self.assertEqual(apk.name, "ScreenAxis-unsigned.apk")
            with ZipFile(apk) as archive:
                self.assertEqual(json.loads(archive.read("assets/pages.json")), json.loads(RELEASE_TRUST.read_bytes()))
            with self.assertRaisesRegex(ValueError, "fresh output"):
                build.build(sdk, RELEASE_TRUST, mode="release", version_code=17, output_dir=self.root)
            inspect.assert_called_once()
            sign.assert_not_called()
            identity.assert_not_called()

    def test_checks_missing_and_foreign_apk_signatures(self):
        apk = self.root / "app.apk"
        with ZipFile(apk, "w") as archive:
            archive.writestr("classes.dex", b"fixture")
        with patch.object(variants, "output", return_value=""), patch.object(variants, "check_manifest"), \
                patch.object(variants, "lab_certificate", return_value="a" * 64):
            self.assertIsNone(variants.inspect_apk(self.root, apk, "release", 18)["certificate_sha256"])
            with self.assertRaisesRegex(ValueError, "certificate"):
                variants.inspect_apk(self.root, apk, "lab", 18)
            with ZipFile(apk, "a") as archive:
                archive.writestr("META-INF/LAB.RSA", b"fixture")
            with self.assertRaisesRegex(ValueError, "unsigned APK"):
                variants.inspect_apk(self.root, apk, "release", 18)
        with patch.object(variants, "output", return_value="Signer #1 certificate SHA-256 digest: " + "b" * 64):
            with self.assertRaisesRegex(ValueError, "certificate"):
                variants.verify_signature(self.root, apk, "a" * 64)

    def test_release_preflight_does_not_depend_on_lab_keytool(self):
        with patch.object(variants.shutil, "which", side_effect=lambda name: name != "keytool"):
            with self.assertRaisesRegex(RuntimeError, "keytool"):
                variants.preflight(self.root, "lab")
            with self.assertRaisesRegex(RuntimeError, "android.jar"):
                variants.preflight(self.root, "release")
