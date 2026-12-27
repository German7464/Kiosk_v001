import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zipfile import ZIP_DEFLATED, ZipFile

from kiosk.features.api.pages import BUNDLED_WEB_VERSION
from kiosk.updates.storage import UpdateError, canonical, write
from kiosk.windows_client.runtime import ClientRuntime
from kiosk.windows_client.installation import portable_preset
from kiosk.windows_client.runtime_launch import PORTABLE_ROOT, RESTART, TrialWatch, child_result, original_folder, run_client
from kiosk.windows_client.runtime_package import RELEASE, TRUST, archive_files
from kiosk.windows_client.site import LAB_VERSION
from tools import build_bundle
from tools.build_display_lab import LabSigner


VERSION = "1.0.0-light.20"
VERSIONS = {"pages": BUNDLED_WEB_VERSION, "server": LAB_VERSION}
DEVICE = "d" * 32
OPERATION = "b" * 32


def release(version):
    return {"build": "1" * 40, "version": LAB_VERSION, "windows": version}


def setup_runtime(root, issuer):
    (root / RELEASE).parent.mkdir(parents=True)
    write(root / RELEASE, release(LAB_VERSION))
    write(root / TRUST, issuer.keys)
    (root / "ScreenAxis.exe").write_bytes(b"fixture")
    return ClientRuntime(root)


def package(path, issuer, version=VERSION, *, extra=(), executable=b"new", identity=None, trust=None):
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("ScreenAxis.exe", executable)
        archive.writestr("_internal/display-lab/baseline.kiosk-update", b"fixture")
        archive.writestr(RELEASE, canonical(release(identity or version)))
        archive.writestr(TRUST, canonical(trust or issuer.keys))
        for item in extra:
            archive.writestr(item, "extra")
    spec = {"windows": {"path": path, "version": version, "requires": VERSIONS}}
    manifest = build_bundle.prepare(spec, issuer.key)
    return spec, manifest, issuer.sign(canonical(manifest))


@unittest.skipUnless(os.name == "nt", "Windows CNG verifies signed display packages")
class RuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.issuer = LabSigner()

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.runtime = setup_runtime(self.home, self.issuer)
        self.zip = self.home / "candidate.zip"
        self.options = dict(installed=VERSIONS, device=DEVICE, operation=OPERATION)

    def stage(self, version=VERSION, **kwargs):
        _, manifest, signature = package(self.zip, self.issuer, version, **kwargs)
        self.runtime.stage(self.zip, canonical(manifest), signature, **self.options)
        return self.runtime.state()["pending"]["slot"]

    def trial(self, version=VERSION):
        slot = self.stage(version)
        self.runtime.approve(slot, installed=VERSIONS, device=DEVICE)
        return self.runtime.launch()

    def test_signature_dependencies_hash_space_and_interruption(self):
        _, manifest, signature = package(self.zip, self.issuer)
        raw = canonical(manifest)
        with self.assertRaisesRegex(UpdateError, "invalid_signature"):
            self.runtime.stage(self.zip, raw, bytes(len(signature)), **self.options)
        with self.assertRaisesRegex(UpdateError, "unsatisfied_dependency"):
            self.runtime.stage(self.zip, raw, signature, device=DEVICE, installed={"server": LAB_VERSION})
        with patch("kiosk.windows_client.runtime.ensure_space", side_effect=UpdateError("insufficient_disk_space")):
            with self.assertRaisesRegex(UpdateError, "insufficient_disk_space"):
                self.runtime.stage(self.zip, raw, signature, **self.options)
        with self.assertRaisesRegex(UpdateError, "transfer_cancelled"):
            self.runtime.stage(self.zip, raw, signature, cancelled=lambda: True, **self.options)
        self.zip.write_bytes(bytes(self.zip.stat().st_size))
        with self.assertRaisesRegex(UpdateError, "payload_hash_mismatch"):
            self.runtime.stage(self.zip, raw, signature, **self.options)
        self.assertEqual(self.runtime.launch(), self.runtime.original)
        self.assertFalse(any(path.is_dir() for path in self.runtime.home.iterdir()))

    def test_archive_shape_release_and_trust(self):
        for member in ("ScreenAxisData/profile", "_internal/../outside", "_internal/CON", "_internal/file:stream",
                       "_internal/display-lab/Lab.json", "_internal/display-lab/lab.json/child"):
            with self.subTest(member=member), self.assertRaises(UpdateError):
                self.stage(extra=(member,))
        with self.assertRaisesRegex(UpdateError, "payload_identity_mismatch"):
            self.stage(identity=LAB_VERSION)
        with self.assertRaisesRegex(UpdateError, "untrusted_signing_key"):
            self.stage(trust=LabSigner().keys)
        self.assertIsNone(self.runtime.state()["pending"])

    def test_final_slot_path_is_checked_before_extracting_and_committing(self):
        destination = self.runtime.home / ("0" * 32) / "program" / "_internal"
        used = len(str(destination).encode("utf-16-le")) // 2 + 1
        for prefix in ("", "🎵"):
            remaining = 260 - used - len(prefix.encode("utf-16-le")) // 2
            member = "_internal/" + prefix + "x" * remaining
            with self.subTest(prefix=prefix), self.assertRaisesRegex(UpdateError, "software_path"):
                self.stage(extra=(member,))
            self.assertIsNone(self.runtime.state()["pending"])
            self.assertFalse(any(path.is_dir() for path in self.runtime.home.iterdir()))
        slot = self.stage(extra=("_internal/" + "x" * (259 - used),))
        self.assertEqual(self.runtime.state()["pending"]["slot"], slot)

    def test_old_archive_inspection_still_accepts_previously_allowed_unicode_names(self):
        destination = self.runtime.home / ("0" * 32) / "program"
        count = 259 - len(str(destination / "_internal" / "🎵"))
        member = "_internal/🎵" + "x" * count
        package(self.zip, self.issuer, extra=(member,))
        with ZipFile(self.zip) as archive:
            entries, _ = archive_files(archive, destination, self.issuer.keys, VERSION)
        self.assertIn(member, [item.filename for item in entries])

    def test_pending_needs_local_approval_for_this_device(self):
        slot = self.stage()
        runtime = ClientRuntime(self.home)
        self.assertEqual(runtime.launch(), runtime.original)
        self.assertEqual(runtime.state()["report"]["body"]["state"], "approval")
        with self.assertRaisesRegex(UpdateError, "wrong_device"):
            runtime.approve(slot, installed=VERSIONS, device="e" * 32)
        with self.assertRaisesRegex(UpdateError, "unsatisfied_dependency"):
            runtime.approve(slot, installed={}, device=DEVICE)
        runtime.cancel(slot)
        self.assertEqual(runtime.launch(), runtime.original)
        self.assertEqual(runtime.state()["report"]["body"]["reason"], "update_cancelled")

    def test_reverify_the_signed_files_before_restart_and_launch(self):
        slot = self.stage()
        program = self.runtime.home / slot / "program"
        extra = program / "unexpected.dll"
        extra.write_bytes(b"")
        with self.assertRaisesRegex(UpdateError, "damaged_runtime"):
            self.runtime.approve(slot, installed=VERSIONS, device=DEVICE)
        extra.unlink()
        self.runtime.approve(slot, installed=VERSIONS, device=DEVICE)
        (program / "ScreenAxis.exe").write_bytes(b"bad")
        self.assertEqual(self.runtime.launch(), self.runtime.original)
        self.assertEqual(self.runtime.state()["error"], "damaged_runtime")

    def test_failed_or_interrupted_candidate_and_corrupt_active_restore_previous(self):
        first = self.trial()
        self.assertEqual(original_folder(first.path.parent), self.home)
        self.runtime.acknowledge(first, DEVICE)
        self.assertEqual(self.runtime.launch().slot, first.slot)
        with self.assertRaisesRegex(UpdateError, "downgrade_or_same_version"):
            self.stage()
        second = self.trial("1.0.0-light.21")
        with self.assertRaisesRegex(UpdateError, "wrong_trial"):
            self.runtime.acknowledge(first, DEVICE)
        self.assertTrue(self.runtime.failed_launch(second))
        self.assertEqual(self.runtime.launch().slot, first.slot)
        self.trial("1.0.0-light.21")
        self.assertEqual(ClientRuntime(self.home).launch().slot, first.slot)
        self.assertEqual(self.runtime.state()["error"], "launch_interrupted")
        current = self.trial("1.0.0-light.21")
        self.runtime.acknowledge(current, DEVICE)
        current.path.write_bytes(b"bad")
        self.assertEqual(self.runtime.launch().slot, first.slot)
        self.assertEqual(self.runtime.state()["highest"], current.version)

    def test_trial_acknowledged_only_after_the_trusted_page_reports_render(self):
        selection = self.trial()
        display = SimpleNamespace(profile={"device_id": DEVICE}, player=Mock(), software=Mock())
        desktop = SimpleNamespace(folder=self.home / "ScreenAxisData", resources=(selection.path.parent / RELEASE).parent,
                                  display=display)
        window = SimpleNamespace(root=Mock(), closing=False, working=False, desktop=desktop)
        with patch("sys.executable", str(selection.path)):
            watch = TrialWatch(window, selection.challenge)
        display.player.displayed.return_value = (None, None)
        watch.poll()
        display.software.check.assert_not_called()
        self.assertIsNone(self.runtime.state()["active"])
        display.player.displayed.return_value = (1, 23)
        watch.poll()
        display.software.check.assert_called_once_with(display)
        self.assertEqual(self.runtime.state()["active"], selection.slot)
        self.assertEqual(self.runtime.state()["report"]["body"]["state"], "launched")

    def test_trial_timeout_closes_candidate_and_recovers_the_starter(self):
        trial = self.trial()
        child = Mock()
        child.wait.side_effect = [subprocess.TimeoutExpired("trial", 1), 1]
        clock = iter((0, 76))
        self.assertEqual(child_result(child, trial, self.runtime, clock=lambda: next(clock)), 1)
        child.terminate.assert_called_once_with()
        self.assertTrue(self.runtime.failed_launch(trial))
        self.assertEqual(self.runtime.launch(), self.runtime.original)

    def test_portable_slot_and_launch_receipt_stay_with_the_local_account(self):
        local = self.home / "local"
        local.mkdir()
        program = self.home / "portable"
        program.mkdir()
        write(program / "first-run.json", portable_preset("en"))
        with patch.dict(os.environ, {"LOCALAPPDATA": str(local)}):
            self.runtime = setup_runtime(program, self.issuer)
            trial = self.trial()
            self.assertTrue(trial.path.is_relative_to(local))
            self.assertFalse((program / "ScreenAxisData").exists())
            with patch.dict(os.environ, {PORTABLE_ROOT: str(self.home)}):
                with self.assertRaisesRegex(UpdateError, "invalid_profile_path"):
                    original_folder(trial.path.parent)
            with patch.dict(os.environ, {PORTABLE_ROOT: str(program)}):
                self.assertEqual(original_folder(trial.path.parent), program)
            self.runtime.acknowledge(trial, DEVICE)
            returned = program.rename(self.home / "returned")
            self.assertEqual(ClientRuntime(returned).launch().slot, trial.slot)
            other = self.home / "other"
            other.mkdir()
            with patch.dict(os.environ, {"LOCALAPPDATA": str(other)}):
                separate = ClientRuntime(returned)
                self.assertIsNone(separate.state()["report"])
                self.assertEqual(separate.launch(), separate.original)

    def test_first_start_switches_to_the_local_portable_runtime_before_restarting(self):
        wait_results = []

        def finish(_child, selection, runtime):
            wait_results.append(selection)
            if selection.slot:
                runtime.acknowledge(selection, DEVICE)
                return 0
            write(self.home / "first-run.json", portable_preset("de"))
            self.runtime = ClientRuntime(self.home)
            slot = self.stage()
            self.runtime.approve(slot, installed=VERSIONS, device=DEVICE)
            return RESTART

        local = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        with patch.dict(os.environ, {"LOCALAPPDATA": str(local)}), \
                patch("kiosk.windows_client.runtime_launch.launcher_process") as child, \
                patch("kiosk.windows_client.runtime_launch.child_result", side_effect=finish):
            self.assertEqual(run_client(self.runtime, "--session"), 0)
            self.assertEqual(child.call_count, 2)
            self.assertEqual(child.call_args.kwargs["env"][PORTABLE_ROOT], str(self.home))
            self.assertTrue(wait_results[-1].path.is_relative_to(local))
            self.assertEqual(self.runtime.state()["version"], VERSION)

    def test_first_start_delegates_newly_configured_server_to_its_supervisor(self):
        write(self.home / "ScreenAxisData/screen.json", {"role": "combined", "language": "en"})
        with patch("kiosk.windows_client.runtime_launch.launcher_process") as child, \
                patch("kiosk.windows_client.runtime_launch.child_result", return_value=RESTART):
            self.assertEqual(run_client(self.runtime, "--session"), RESTART)
            self.assertEqual(child.call_count, 1)

    def test_corrupt_state_keeps_original_playable_and_preserves_evidence(self):
        self.stage()
        state = self.runtime.state()
        state["pending"]["slot"] = "../invalid"
        write(self.runtime.path, state)
        with self.assertRaisesRegex(UpdateError, "invalid_selection"):
            self.runtime.state()
        self.assertEqual(self.runtime.launch(), self.runtime.original)
        self.runtime.path.write_bytes(b"{")
        self.assertEqual(self.runtime.launch(), self.runtime.original)
        self.assertEqual(self.runtime.path.read_bytes(), b"{")

    def test_approval_against_local_metadata_must_match_signed_part(self):
        slot = self.stage()
        state = self.runtime.state()
        state["pending"]["requires"] = {"server": "1.0.0-light.16"}
        write(self.runtime.path, state)
        with self.assertRaisesRegex(UpdateError, "wrong_release"):
            self.runtime.approve(slot, installed=VERSIONS, device=DEVICE)
        self.assertEqual(self.runtime.launch(), self.runtime.original)
