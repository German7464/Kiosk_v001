import base64
import hashlib
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from uuid import UUID
from zipfile import ZipFile

from kiosk.updates.platform import private_directory
from kiosk.updates.storage import UpdateError, canonical, decode, digest, load, write
from kiosk.windows_client import installation, portable
from tools import build_checkpoint as checkpoint
from tools import build_portable, build_runner
from tools.android_key import private_acl


@unittest.skipUnless(os.name == "nt", "Windows runtime archive rules")
class PortableBuildTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "Тест LAB"
        self.root = root
        self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(patch.object(build_runner, "DIST", root / "dist"))
        self.enterContext(patch.object(build_runner, "WORK", root / "build/runs"))
        self.enterContext(patch.object(checkpoint, "protect", side_effect=lambda data, role, **kwargs: data))
        (root / "build/requests").mkdir(parents=True)
        self.create_lab("20261226-145403-12ab89cd")

    def create_lab(self, identifier, variant="lab"):
        self.identifier = identifier
        self.lab = build_runner.DIST / "lab" / self.identifier
        self.destination = build_runner.DIST / "portable" / self.identifier
        work = build_runner.WORK / self.identifier
        work.mkdir(parents=True)
        modulus = b"b" * 384
        key = hashlib.sha256(modulus).hexdigest()
        trust = {key: {"modulus": base64.b64encode(modulus).decode("ascii"), "exponent": "AQAB"}}
        write(work / "update-trust.json", trust)
        prepared = {"id": self.identifier, "phase": "prepared",
                    "trust_file": checkpoint.evidence(work / "update-trust.json")}
        sample = work / "sample.bin"
        sample.write_bytes(b"input")
        checkpoint.prepare(work, prepared, [sample])
        self.stage = checkpoint.fresh(work)
        self.program = self.stage / "ScreenAxis"
        data = self.program / "_internal/display-lab"
        data.mkdir(parents=True)
        version = "1.0.0-light.17"
        revision = "a" * 40
        write(data / "lab.json", {"version": version, "build": revision})
        write(data / "update-trust.json", trust)
        (data / "baseline.kiosk-update").write_bytes(b"baseline")
        (self.program / "ScreenAxis.exe").write_bytes(b"application")
        installation.package(self.program, self.stage / "setup-assets")
        (self.stage / "setup-assets/WindowsSetup.exe").write_bytes(b"registration")
        setup = self.stage / "ScreenAxisSetup.exe"
        setup.write_bytes(b"installer")
        apk = self.stage / f"ScreenAxis-{variant}.apk"
        apk.write_bytes(b"android")
        report = {
            "id": self.identifier, "task": "lab", "mode": "lab", "phase": "ready", "result": "lab_verified",
            "verification": "passed", "windows_setup_and_pairing": "passed", "windows_files": 4,
            "android_variant": variant,
            "versions": {"components": {"windows": version, "server": version}}, "base": revision,
            "application": digest(self.program / "ScreenAxis.exe"), "update_key_id": key,
            "request": hashlib.sha256(canonical(prepared)).hexdigest(),
        }
        checkpoint.describe(self.stage, report, [setup, apk])
        checkpoint.freeze(work, "ready", self.stage)
        checkpoint.deliver(work, self.stage, report, self.lab)

    def test_only_verified_runtime_and_fresh_portable_profile(self):
        before = checkpoint.inventory(self.lab)
        source = checkpoint.inventory(self.stage)
        with patch("subprocess.Popen", side_effect=AssertionError):
            self.assertEqual(build_portable.main([self.identifier, "--language", "de"]), 0)
        report = load(self.destination / checkpoint.REPORT)
        checkpoint.verify(self.destination, report, exact=True)
        path = self.destination / "ScreenAxisPortable.zip"
        self.assertEqual(report["artifacts"], {path.name: checkpoint.evidence(path)})
        self.assertEqual(report["setup_sha256"], before["ScreenAxisSetup.exe"]["sha256"])
        self.assertEqual(report["runtime_sha256"], source["setup-assets/runtime.zip"]["sha256"])
        with ZipFile(path) as archive:
            names = checkpoint.inventory(self.program)
            self.assertCountEqual(archive.namelist(), [*names, "first-run.json", "START.txt"])
            for name in names:
                self.assertEqual(archive.read(name), (self.program / name).read_bytes())
            preset = decode(archive.read("first-run.json"))
            identifier = preset["portable_id"]
            self.assertEqual(UUID(hex=identifier).version, 4)
            self.assertEqual(preset, {"role": "portable", "language": "de", "portable_id": report["portable_id"]})
            guide = archive.read("START.txt").decode("utf-8-sig")
            profile = Path("ScreenAxis/Portable") / identifier / "ScreenAxisData"
            self.assertEqual(guide.count("%LOCALAPPDATA%\\" + str(profile).replace("/", "\\")), 3)
            program = self.root / "kit"
            archive.extract("first-run.json", program)
            with patch.dict(os.environ, {"LOCALAPPDATA": str(self.root)}), \
                    patch.object(portable, "private_folder", side_effect=lambda folder: folder):
                self.assertEqual(portable.profile_folder(program), self.root / profile)
        self.assertEqual(before, checkpoint.inventory(self.lab))
        self.assertEqual(source, checkpoint.inventory(self.stage))

    def test_new_lab_with_trial_android_gets_a_distinct_profile(self):
        first = build_portable.build(self.identifier)
        original = load(first.parent / checkpoint.REPORT)
        self.assertEqual(original["language"], "ru")
        self.create_lab("20261226-155405-91ab00be", "trial")
        second = build_portable.build(self.identifier, "en")
        updated = load(second.parent / checkpoint.REPORT)
        self.assertEqual(updated["language"], "en")
        self.assertNotEqual(updated["portable_id"], original["portable_id"])
        self.assertEqual(updated["application"], original["application"])
        with ZipFile(second) as archive:
            self.assertFalse(any(name.endswith(".apk") for name in archive.namelist()))

    def test_delivery_inherits_portable_directory_access_without_changing_lab_or_work(self):
        private_directory(self.destination.parent)
        sibling = checkpoint.fresh(self.destination.parent)
        sample = sibling / "ordinary.txt"
        sample.write_bytes(b"ordinary")
        original = {path: private_acl(path) for path in (self.stage, self.lab, self.destination.parent)}
        archive = build_portable.build(self.identifier)
        self.assertTrue(private_acl(self.destination) == private_acl(sibling), "unexpected directory permissions")
        for path in (archive, self.destination / checkpoint.REPORT, self.destination / checkpoint.SUMS):
            with self.subTest(path=path.name):
                self.assertTrue(private_acl(path) == private_acl(sample), "unexpected file permissions")
                self.assertTrue(path.read_bytes())
        self.assertTrue(all(private_acl(path) == acl for path, acl in original.items()), "original permissions changed")
        checkpoint.verify(self.destination, load(self.destination / checkpoint.REPORT), exact=True)

    def test_rejects_modified_setup_or_checksum_or_changed_ready_stage(self):
        for path in (self.lab / "ScreenAxisSetup.exe", self.lab / checkpoint.SUMS,
                     self.stage / "setup-assets/runtime.zip", self.program / "ScreenAxis.exe"):
            with self.subTest(path=path):
                saved = path.read_bytes()
                path.write_bytes(saved + b"changed")
                with self.assertRaisesRegex(UpdateError, "changed_request"):
                    build_portable.build(self.identifier)
                self.assertFalse(self.destination.exists())
                path.write_bytes(saved)

    def test_refuses_unverified_or_legacy_report(self):
        report = load(self.lab / checkpoint.REPORT)
        for changes in ({"phase": "prepared"}, {"verification": "failed"}, {"windows_setup_and_pairing": "failed"}):
            with self.subTest(changes=changes):
                write(self.lab / checkpoint.REPORT, {**report, **changes})
                with self.assertRaisesRegex(UpdateError, "verified_lab_required"):
                    build_portable.build(self.identifier)
                self.assertFalse(self.destination.exists())

    def test_rejects_runtime_corruption_during_copy(self):
        copy = build_portable.shutil.copyfile

        def damaged_copy(source, target):
            copy(source, target)
            with target.open("ab") as stream:
                stream.write(b"changed")

        with patch.object(build_portable.shutil, "copyfile", side_effect=damaged_copy):
            with self.assertRaisesRegex(UpdateError, "payload_hash_mismatch"):
                build_portable.build(self.identifier)
        self.assertFalse(self.destination.exists())
        self.assertEqual(list(self.destination.parent.iterdir()), [])

    def test_rejects_extra_file_or_changed_bytes_even_with_matching_runtime_checksum(self):
        runtime = self.stage / "setup-assets/runtime.zip"
        stage, record = build_portable.verified_lab(self.identifier)
        with patch.object(build_portable, "verified_lab", return_value=(stage, record)):
            with ZipFile(runtime, "a") as archive:
                archive.writestr("ScreenAxisData/screen.json", b"unwanted")
            runtime.with_suffix(".sha256").write_text(digest(runtime), encoding="ascii")
            with self.assertRaisesRegex(UpdateError, "invalid_runtime_path"):
                build_portable.build(self.identifier)
            with ZipFile(runtime, "w") as archive:
                for name in checkpoint.inventory(self.program):
                    data = (self.program / name).read_bytes()
                    archive.writestr(name, b"Application" if name == "ScreenAxis.exe" else data)
            runtime.with_suffix(".sha256").write_text(digest(runtime), encoding="ascii")
            with self.assertRaisesRegex(UpdateError, "changed_runtime"):
                build_portable.build(self.identifier)
        self.assertFalse(self.destination.exists())
        self.assertEqual(list(self.destination.parent.iterdir()), [])

    def test_rejects_unsafe_identifier_invalid_language_and_existing_output(self):
        with self.assertRaisesRegex(UpdateError, "invalid_lab_id"):
            build_portable.build("../" + self.identifier)
        with self.assertRaisesRegex(UpdateError, "invalid_language"):
            build_portable.build(self.identifier, "fr")
        path = build_portable.build(self.identifier)
        before = checkpoint.inventory(path.parent)
        self.assertEqual(build_portable.main([self.identifier]), 1)
        self.assertEqual(before, checkpoint.inventory(path.parent))

    def test_interruption_never_publishes_an_incomplete_archive(self):
        with patch.object(build_portable, "verify_portable", side_effect=KeyboardInterrupt):
            self.assertEqual(build_portable.main([self.identifier]), 130)
        self.assertFalse(self.destination.exists())
        self.assertEqual(list(self.destination.parent.iterdir()), [])
        self.assertTrue(build_portable.build(self.identifier).is_file())

    def test_delivery_write_error_or_cancellation_leaves_no_partial_files(self):
        copy = build_portable.shutil.copyfileobj
        for error, code in ((OSError, 1), (KeyboardInterrupt, 130)):
            with self.subTest(error=error):
                def interrupt(source, target):
                    if Path(target.name).name == checkpoint.SUMS:
                        self.assertFalse(self.destination.exists())
                        target.write(b"incomplete")
                        raise error
                    copy(source, target)

                with patch.object(build_portable.shutil, "copyfileobj", side_effect=interrupt):
                    self.assertEqual(build_portable.main([self.identifier]), code)
                self.assertEqual(list(self.destination.parent.iterdir()), [])
        self.assertTrue(build_portable.build(self.identifier).is_file())

    def test_delivery_rechecks_space_and_final_copy_integrity(self):
        with patch.object(build_portable, "ensure_space", side_effect=[None, UpdateError("insufficient_disk_space")]):
            with self.assertRaisesRegex(UpdateError, "insufficient_disk_space"):
                build_portable.build(self.identifier)
        self.assertEqual(list(self.destination.parent.iterdir()), [])
        copy = build_portable.shutil.copyfileobj

        def damaged_copy(source, target):
            copy(source, target)
            if Path(target.name).name == build_portable.ARCHIVE:
                target.write(b"changed")

        with patch.object(build_portable.shutil, "copyfileobj", side_effect=damaged_copy):
            with self.assertRaisesRegex(UpdateError, "changed_request"):
                build_portable.build(self.identifier)
        self.assertEqual(list(self.destination.parent.iterdir()), [])

    def test_delivery_does_not_overwrite_a_destination_created_during_copy(self):
        copy = build_portable.shutil.copyfileobj
        existing = self.destination / build_portable.ARCHIVE

        def concurrent_output(source, target):
            copy(source, target)
            if Path(target.name).name == checkpoint.REPORT:
                self.destination.mkdir()
                existing.write_bytes(b"keep")

        with patch.object(build_portable.shutil, "copyfileobj", side_effect=concurrent_output):
            with self.assertRaisesRegex(UpdateError, "fresh_destination_required"):
                build_portable.build(self.identifier)
        self.assertEqual(list(self.destination.parent.iterdir()), [self.destination])
        self.assertEqual(list(self.destination.iterdir()), [existing])
        self.assertEqual(existing.read_bytes(), b"keep")

    def test_delivery_never_writes_through_links_or_removes_foreign_files(self):
        copy = build_portable.shutil.copyfileobj
        original = self.root / "private.txt"
        original.write_bytes(b"untouched")

        def add_link(source, target):
            copy(source, target)
            path = Path(target.name)
            if path.name == build_portable.ARCHIVE:
                os.link(original, path.with_name(checkpoint.SUMS))
                path.with_name("notes.txt").write_bytes(b"keep")

        with patch.object(build_portable.shutil, "copyfileobj", side_effect=add_link):
            with self.assertRaises(FileExistsError):
                build_portable.build(self.identifier)
        self.assertFalse(self.destination.exists())
        pending, = self.destination.parent.iterdir()
        self.assertCountEqual([path.name for path in pending.iterdir()], [checkpoint.SUMS, "notes.txt"])
        self.assertEqual((pending / "notes.txt").read_bytes(), b"keep")
        self.assertTrue((pending / checkpoint.SUMS).samefile(original))
        self.assertEqual(original.read_bytes(), b"untouched")

    def test_delivery_refuses_redirected_portable_parent(self):
        import _winapi

        other = self.root / "unrelated"
        other.mkdir()
        parent = self.destination.parent
        _winapi.CreateJunction(str(other), str(parent))
        self.addCleanup(parent.rmdir)
        with self.assertRaisesRegex(UpdateError, "fresh_destination_required"):
            build_portable.build(self.identifier)
        self.assertEqual(list(other.iterdir()), [])

    def test_cancel_does_not_remove_a_replacement_with_the_same_name(self):
        copy = build_portable.shutil.copyfileobj

        def replace_and_cancel(source, target):
            path = Path(target.name)
            if path.name == checkpoint.SUMS:
                archive = path.with_name(build_portable.ARCHIVE)
                archive.rename(self.root / "moved.zip")
                archive.write_bytes(b"keep")
                raise KeyboardInterrupt
            copy(source, target)

        with patch.object(build_portable.shutil, "copyfileobj", side_effect=replace_and_cancel):
            self.assertEqual(build_portable.main([self.identifier]), 130)
        self.assertFalse(self.destination.exists())
        pending, = self.destination.parent.iterdir()
        replacement, = pending.iterdir()
        self.assertEqual(replacement.name, build_portable.ARCHIVE)
        self.assertEqual(replacement.read_bytes(), b"keep")
