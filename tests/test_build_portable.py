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

from kiosk.updates.storage import UpdateError, canonical, decode, digest, load, write
from kiosk.windows_client import installation, portable
from tools import build_checkpoint as checkpoint
from tools import build_portable, build_runner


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
