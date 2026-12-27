import base64
import hashlib
import itertools
import os
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

from kiosk.app import create_app
from kiosk.launcher.update_panel import BUNDLE_NOTICE, UpdatePanel, describe_contents
from kiosk.updates.bundle import BRIDGE, COMPONENTS, inspect_update, server_delivery
from kiosk.updates.package import open_package
from kiosk.updates.storage import CLI, ENTRY, Installation, UpdateError, canonical, digest, write
from kiosk.windows_client.page_update import inspect_package
from tools import build_bundle, build_update
from tools.build_pages import build_pages


SIGNER = """
$ErrorActionPreference = 'Stop'
$rsa = [System.Security.Cryptography.RSACng]::new(3072)
try {
    [Console]::WriteLine([Convert]::ToBase64String($rsa.ExportParameters($false).Modulus))
    while ($null -ne ($line = [Console]::ReadLine())) {
        $signed = $rsa.SignData([Convert]::FromBase64String($line),
            [System.Security.Cryptography.HashAlgorithmName]::SHA256,
            [System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
        [Console]::WriteLine([Convert]::ToBase64String($signed))
    }
} finally { $rsa.Dispose() }
"""


@unittest.skipUnless(os.name == "nt", "Windows CNG verifies the managed Windows packages")
class BundleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.signer = subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", SIGNER],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      creationflags=subprocess.CREATE_NO_WINDOW)
        timeout = threading.Timer(90, cls.signer.kill)
        timeout.start()
        cls.addClassCleanup(timeout.cancel)
        cls.addClassCleanup(cls.signer.communicate, timeout=10)
        modulus = cls.signer.stdout.readline().strip()
        if not modulus:
            raise RuntimeError("The temporary Windows signing process did not start.")
        cls.key = hashlib.sha256(base64.b64decode(modulus)).hexdigest()
        cls.keys = {cls.key: {"modulus": modulus.decode("ascii"), "exponent": "AQAB"}}
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name).resolve()
        cls.site = Installation(cls.root)
        cls.site.initialize()
        write(cls.root / "update-trust.json", cls.keys)
        slot = "1" * 32
        cls.site.commit({"version": BRIDGE, "build": "a" * 40, "slot": slot, "schema": 1})
        program = cls.site.program(slot)
        data = cls.site.data(slot)
        cls.database = data / "instance/kiosk.sqlite"
        app = create_app({"TESTING": True, "DATA_SCHEMA": 1, "BASE_DIR": data, "INSTANCE_DIR": data / "instance",
                          "DATABASE_PATH": cls.database, "PRIVATE_UPLOAD_DIR": data / "instance/uploads",
                          "PUBLIC_UPLOAD_DIR": data / "kiosk/static/uploads", "STATIC_FOLDER": data / "kiosk/static"})
        cls.paths = {name: cls.root / name for name in COMPONENTS}
        for folder, version in ((program, BRIDGE), (cls.root / "candidate", "1.0.0-light.16")):
            (folder / "_internal").mkdir(parents=True)
            for name in (ENTRY, CLI):
                (folder / name).write_bytes(b"fixture")
            (folder / "_internal/build-id.txt").write_text("b" * 40, encoding="ascii")
            write(folder / "_internal/update-release.json", {"version": version, "build": "b" * 40, "schema": 1})
        manifest = build_update.prepare(cls.root / "candidate", cls.key, [{"version": BRIDGE, "schema": 1}])
        raw = canonical(manifest)
        with ZipFile(cls.paths["server"], "x") as archive:
            archive.writestr("manifest.json", raw)
            archive.writestr("manifest.sig", cls.sign(raw))
            for name in manifest["files"]:
                archive.write(cls.root / "candidate" / name, "program/" + name)
        build_pages(app, cls.paths["pages"], "1.0.0-light.20", b":root{--display-controls-ready:1}button{border-radius:8px}")
        for name in ("windows", "android"):
            cls.paths[name].write_bytes(name.encode("ascii"))

    @classmethod
    def sign(cls, data):
        cls.signer.stdin.write(base64.b64encode(data) + b"\n")
        cls.signer.stdin.flush()
        return base64.b64decode(cls.signer.stdout.readline().strip(), validate=True)

    def specification(self, names):
        versions = {"server": 16, "pages": 20, "windows": 18, "android": 19}
        return {name: {"path": self.paths[name], "version": f"1.0.0-light.{versions[name]}",
                       "requires": {} if name == "server" else {"server": BRIDGE}} for name in names}

    def bundle(self, specification):
        path = self.root / (self._testMethodName + "-" + "-".join(specification) + ".kiosk-update")
        manifest = build_bundle.prepare(specification, self.key)
        build_bundle.pack(specification, manifest, self.sign(canonical(manifest)), self.keys, path)
        return path

    def test_all_subsets_and_independent_versions_without_modifying_installation(self):
        before = digest(self.site.active_path), digest(self.database)
        for size in range(1, 5):
            for names in itertools.combinations(COMPONENTS, size):
                with self.subTest(parts=names):
                    specification = self.specification(names)
                    if "server" in names and "pages" in names:
                        specification["pages"]["requires"]["server"] = "1.0.0-light.16"
                    path = self.bundle(specification)
                    result = inspect_update(self.site, path)
                    self.assertFalse(result.server_package)
                    self.assertEqual(set(result.order), set(names))
                    if "server" in names and "pages" in names:
                        self.assertLess(result.order.index("server"), result.order.index("pages"))
                    self.assertGreaterEqual(result.required_bytes, sum(self.paths[n].stat().st_size for n in names))
                    text = describe_contents(result)
                    for part in specification.values():
                        self.assertIn(part["version"], text)
                    self.assertIn("МиБ", text)
                    if names == ("pages",):
                        self.assertTrue(result.pages_only)
                        self.assertIn("без остановки", text)
                    elif names == ("server",):
                        self.assertTrue(result.server_only)
                        self.assertNotIn(BUNDLE_NOTICE, text)
                    else:
                        self.assertIn(BUNDLE_NOTICE, text)
                    if names != ("server",):
                        self.assertIn("Требуется", text)
        self.assertEqual((digest(self.site.active_path), digest(self.database)), before)
        self.assertFalse(self.site.intent.exists())
        self.assertFalse(self.site.history.exists())

    def test_reviewed_server_envelope_and_worker_reject_replacement(self):
        path = self.bundle(self.specification(["server"]))
        review = inspect_update(self.site, path)
        self.assertTrue(review.server_only)
        with server_delivery(self.site, path, review.review_id, lambda: None) as package:
            self.assertEqual(package.manifest, review.nested_server)
            destination = self.root / "staged-server"
            package.transfer(destination)
            package.check_release(destination)
        with self.assertRaisesRegex(UpdateError, "page_selection_changed"):
            with server_delivery(self.site, self.paths["server"], review.review_id, lambda: None):
                self.fail("A different valid file must be reviewed again.")
        mixed = self.bundle(self.specification(["server", "android"]))
        with self.assertRaisesRegex(UpdateError, "invalid_bundle_parts"):
            with server_delivery(self.site, mixed, inspect_update(self.site, mixed).review_id, lambda: None):
                self.fail("The server worker must never discard part of a mixed update.")

    def test_screen_panel_identifies_server_files_before_checking_managed_slots(self):
        mixed = self.bundle(self.specification(["server", "android"]))
        server = self.bundle(self.specification(["server"]))
        with patch("kiosk.updates.bundle.server_space", side_effect=FileNotFoundError) as lookup:
            for path in (self.paths["server"], server, mixed):
                with self.subTest(path=path.name), self.assertRaisesRegex(UpdateError, "unsupported_component"):
                    inspect_package(self.site, path)
            lookup.assert_not_called()
        self.assertFalse(self.site.intent.exists())

    def test_incompatible_dependency_cycle_and_low_disk(self):
        spec = self.specification(["pages"])
        spec["pages"]["requires"]["server"] = "1.0.0-light.16"
        with self.assertRaisesRegex(UpdateError, "missing_bundle_dependency"):
            inspect_update(self.site, self.bundle(spec))
        spec.update(self.specification(["server"]))
        spec["server"]["requires"]["pages"] = "1.0.0-light.20"
        with self.assertRaisesRegex(UpdateError, "invalid_bundle_dependencies"):
            inspect_update(self.site, self.bundle(spec))
        path = self.bundle(self.specification(["android"]))
        with self.assertRaisesRegex(UpdateError, "downgrade_or_same_version"):
            inspect_update(self.site, path, installed={"android": "1.0.0-light.20"})
        with patch("kiosk.updates.package.shutil.disk_usage") as usage:
            usage.return_value.free = 1
            with self.assertRaisesRegex(UpdateError, "insufficient_disk_space"):
                inspect_update(self.site, path)
        self.assertFalse(self.site.intent.exists())

    def test_tampering_missing_signature_and_unexpected_member(self):
        spec = self.specification(["windows"])
        raw = canonical(build_bundle.prepare(spec, self.key))
        signature = self.sign(raw)
        for fault, reason in (("absent", "missing_or_large_signature_metadata"), ("signature", "invalid_signature"),
                              ("changed", "payload_hash_mismatch"), ("extra", "unexpected_archive_member")):
            with self.subTest(fault=fault):
                path = self.root / fault
                with ZipFile(path, "x") as archive:
                    archive.writestr("manifest.json", raw)
                    if fault != "absent":
                        archive.writestr("manifest.sig", signature[::-1] if fault == "signature" else signature)
                    archive.writestr("parts/windows", b"changed" if fault == "changed" else b"windows")
                    if fault == "extra":
                        archive.writestr("parts/../other", b"unexpected")
                with self.assertRaisesRegex(UpdateError, reason):
                    inspect_update(self.site, path)

    def test_nested_identity_and_damaged_page_archive(self):
        spec = self.specification(["server"])
        spec["server"]["version"] = "1.0.0-light.19"
        with self.assertRaisesRegex(UpdateError, "payload_identity_mismatch"):
            inspect_update(self.site, self.bundle(spec))
        spec = self.specification(["pages"])
        spec["pages"]["path"] = self.paths["windows"]
        with self.assertRaisesRegex(UpdateError, "damaged_package"):
            inspect_update(self.site, self.bundle(spec))

    def test_signed_envelope_cannot_replace_the_server_signature(self):
        broken = self.root / "unsigned-server"
        with ZipFile(self.paths["server"]) as source, ZipFile(broken, "x") as target:
            for name in source.namelist():
                if name != "manifest.sig":
                    target.writestr(name, source.read(name))
        with self.assertRaisesRegex(UpdateError, "page_check_failed"):
            inspect_package(self.site, broken)
        spec = self.specification(["server"])
        spec["server"]["path"] = broken
        with self.assertRaisesRegex(UpdateError, "missing_or_large_signature_metadata"):
            inspect_update(self.site, self.bundle(spec))
        self.assertFalse(self.site.intent.exists())

    def test_panel_rejects_bundle_install_and_preserves_legacy_package(self):
        path = self.bundle(self.specification(["pages", "windows"]))
        panel = Mock(busy=False, checking=False, installation=self.site)
        panel.app.background.side_effect = lambda work, success, failure: success(work())
        with patch("kiosk.launcher.update_panel.filedialog.askopenfilename", return_value=str(path)):
            UpdatePanel.select_package(panel)
        panel.show_contents.assert_called_once()
        panel.status.set.assert_called_with(BUNDLE_NOTICE)
        with patch("kiosk.launcher.update_panel.launcher_process") as launcher:
            UpdatePanel.install(panel)
            launcher.assert_not_called()
        panel.app.stop_server.assert_not_called()
        with self.assertRaisesRegex(UpdateError, "invalid_manifest"), open_package(path, self.keys):
            self.fail("A component bundle must never enter the legacy server worker.")
        result = inspect_update(self.site, self.paths["server"])
        self.assertTrue(result.server_package)
        self.assertIn("1.0.0-light.16", describe_contents(result))
