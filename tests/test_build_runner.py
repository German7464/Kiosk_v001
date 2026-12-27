import itertools
import os
import subprocess
import tempfile
import unittest
from contextlib import nullcontext, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from kiosk.updates.bundle import COMPONENTS, Delivery, dependency_order
from kiosk.updates.package import open_package
from kiosk.updates.storage import UpdateError, digest, load, write
from tools import build_runner as runner
from tools.build_components import Components, baseline_part, input_archive, original_pages, render, sign_lab
from tools.build_display_lab import CONTROLS_WEB_VERSION, LabSigner
from tools.build_policy import RELEASE_TRUST, ROOT, require_trust
from tools.build_versions import NEXT, START, describe, update_plan


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.area = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "Тест сборки с пробелами"
        self.area.mkdir()
        self.enterContext(patch.object(runner, "WORK", self.area / "work"))
        self.enterContext(patch.object(runner, "DIST", self.area / "dist"))
        self.enterContext(redirect_stdout(StringIO()))

    def original(self):
        from tools.build_policy import APPROVED_KEY

        render(self.area, "baseline", baseline_part(), APPROVED_KEY)
        record = {"versions": describe("release", START),
                  "artifacts": {"baseline.zip": {"sha256": digest(self.area / "baseline.zip")}}}
        self.enterContext(patch.object(runner, "original", return_value=(self.area, record)))

    def test_incompatible_web_fails_before_signing(self):
        from kiosk.features.api.pages import metadata
        from kiosk.updates.storage import canonical, decode
        from tools.build_policy import APPROVED_KEY

        self.original()
        with ZipFile(self.area / "baseline.zip") as original:
            entries = {name: original.read(name) for name in original.namelist()}
        script = "static/js/story_player.js"
        entries[script] += b" "
        manifest = decode(entries["web.json"])
        manifest["files"][script] = metadata(entries[script])
        entries["web.json"] = canonical(manifest)
        previous = self.area / "old.zip"
        with ZipFile(previous, "x") as archive:
            for name, data in entries.items():
                archive.writestr(name, data)
        _, plan, _ = update_plan(["pages"])
        with self.assertRaisesRegex(UpdateError, "incompatible_display_pages"):
            render(self.area, "pages", plan["pages"], APPROVED_KEY, baseline=previous.read_bytes())
        self.assertFalse((self.area / "pages.manifest.json").exists())

    def test_missing_python_pin_is_explained(self):
        message = StringIO()
        with patch.object(runner, "version", side_effect=runner.PackageNotFoundError), redirect_stdout(message):
            with self.assertRaisesRegex(UpdateError, "dependency_altgraph=="):
                runner.pinned_dependencies()
            with patch.object(runner, "environment", side_effect=UpdateError("dependency_Pillow==13.0.2")):
                self.assertEqual(runner.main(["probe"]), 10)
        self.assertIn("Pillow==13.0.2", message.getvalue())

    def test_production_setup_marker_is_explicit_and_requires_release_trust(self):
        import hashlib
        from tools.clean_inventory import check_windows

        folder = self.area / "setup-assets"
        folder.mkdir()
        (folder / "runtime.zip").write_bytes(b"fixture")
        (folder / "runtime.sha256").write_text(digest(folder / "runtime.zip"), encoding="ascii")
        program = self.area / "ScreenAxis/_internal/display-lab"
        program.mkdir(parents=True)
        helper = folder / "WindowsSetup.exe"
        for release, keys in [(True, load(RELEASE_TRUST)), (False, LabSigner().keys)]:
            write(program / "update-trust.json", keys)
            with patch("tools.clean_inventory.check_runtime"), patch("tools.clean_inventory.transfer"), \
                    patch("tools.clean_inventory.executable") as inspect:
                helper.unlink(missing_ok=True)
                with self.assertRaisesRegex(UpdateError, "missing_setup_assets"):
                    check_windows(self.area, keys, "a" * 40, release=release)
                helper.write_bytes(b"MZ" + bytes(58) + (64).to_bytes(4, "little") + b"PE\0\0\x64\x86")
                check_windows(self.area, keys, "a" * 40, release=release)
                expected = inspect.call_args.args[1]
                self.assertEqual(expected[helper.relative_to(self.area)], digest(helper))
                marker = Path("setup-assets/release")
                self.assertEqual(marker in expected, release)
                if release:
                    self.assertEqual(expected[marker], hashlib.sha256(b"ScreenAxis").hexdigest())
            with self.assertRaises(UpdateError):
                check_windows(self.area, keys, "a" * 40, release=not release)

    def test_all_component_choices_follow_the_installer_contract(self):
        for size in range(1, 5):
            for selected in itertools.combinations(COMPONENTS, size):
                versions, parts, order = update_plan(selected)
                self.assertEqual(set(parts), set(selected))
                self.assertEqual(order, dependency_order(parts, START))
                self.assertEqual(set(order), set(selected))
                for name in set(COMPONENTS) - set(selected):
                    self.assertEqual(versions[name], START[name])
        for bad in ([], ["server", "server"], ["web"]):
            with self.assertRaisesRegex(UpdateError, "invalid_bundle_parts"):
                update_plan(bad)
        with self.assertRaisesRegex(UpdateError, "downgrade_or_same_version"):
            update_plan(["server"], START)
        with self.assertRaisesRegex(UpdateError, "missing_bundle_dependency"):
            dependency_order({"pages": {"version": NEXT["pages"], "requires": {"server": NEXT["server"]}}}, START)

    def test_versions_preserve_independent_baselines(self):
        info = describe("lab", START)
        self.assertEqual(info["android_version_code"], 17)
        self.assertEqual(info["android_version_name"], "1.0.0-light.17-lab")
        self.assertNotEqual(info["product"], info["components"]["pages"])
        self.assertEqual(START["server"], "1.0.0-light.19")
        self.assertEqual(START["windows"], "1.0.0-light.19")
        self.assertEqual(START["pages"], "1.0.0-light.18")
        self.assertEqual(CONTROLS_WEB_VERSION, "1.0.0-light.19")
        self.assertEqual(baseline_part(), {"version": START["pages"], "requires": {"server": "1.0.0-light.15"}})
        self.assertEqual({NEXT[name] for name in ("server", "windows", "pages")}, {"1.0.0-light.20"})
        self.assertEqual(update_plan(["pages"])[2], ("pages",))
        dependency_order(update_plan(["pages"])[1], dict(START, pages=CONTROLS_WEB_VERSION))
        self.assertEqual(info["schema"], 2)
        for bad in ("invalid", "1.0.0-light.0", "1.0.0-light.018", "1.1.1-light.18"):
            with self.assertRaisesRegex(UpdateError, "invalid_release_version"):
                describe("release", dict(START, android=bad))
        with self.assertRaisesRegex(UpdateError, "missing_component"):
            describe("lab", {})

    def test_separate_production_and_lab_trust_even_when_mixed(self):
        trusted = require_trust(RELEASE_TRUST, "release")
        lab = LabSigner().keys
        path = self.area / "public.json"
        for mode, keys in (("lab", trusted), ("release", lab), ("release", {**lab, **trusted}),
                           ("lab", {**trusted, **lab}), ("release", {"0" * 64: next(iter(trusted.values()))})):
            write(path, keys)
            with self.assertRaises(UpdateError):
                require_trust(path, mode)
        with self.assertRaises(FileNotFoundError):
            require_trust(self.area / "missing", "release")

    def test_unsigned_web_only_does_not_require_a_private_key_or_invoke_signers(self):
        self.original()
        args = ["update", "--batch", "--mode", "release", "--parts", "web"]
        with patch("tools.build_runner.environment", return_value={}), patch("tools.build_lab_identity.create") as lab, \
                patch("tools.build_components.sign_lab") as sign, patch("android.build.sign") as apk, \
                patch("subprocess.Popen", wraps=subprocess.Popen) as invoked:
            self.assertEqual(runner.main(args), 0)
        lab.assert_not_called()
        sign.assert_not_called()
        apk.assert_not_called()
        self.assertFalse(any("sign_update" in str(call) for call in invoked.call_args_list))
        output, = (runner.DIST / "updates").iterdir()
        report = load(output / "report.json")
        self.assertEqual(report["result"], "unsigned_preparation_only")
        self.assertEqual(set(report["artifacts"]), {"pages.zip", "pages.manifest.json"})
        self.assertEqual(load(output / "pages.manifest.json")["parts"]["pages"]["sha256"], digest(output / "pages.zip"))
        self.assertFalse(list(self.area.rglob("*.kiosk-update")))
        self.assertFalse(list(self.area.rglob("*.sig")))

    def test_full_release_defers_final_hashes_without_calling_any_signer(self):
        versions, parts, _ = update_plan(COMPONENTS)
        report = {"base": "a" * 40, "mode": "release", "pending": [], "versions": describe("release", versions)}
        with patch("tools.build_components.sign_lab") as sign, patch("tools.build_lab_identity.LabSigner") as key, \
                patch("tools.build_display_lab.build") as compile_exe, patch("tools.build_components.check_runtime", return_value={"program": "hash"}), \
                patch("tools.build_components.input_archive"), patch("tools.build_lab_identity.resume") as resume, \
                patch("android.build.sign") as apk, \
                patch.object(Components, "apk", return_value=self.area / "ScreenAxis-unsigned.apk"), \
                patch("tools.build_display_lab.installer") as setup, patch("subprocess.Popen") as command:
            build = Components(self.area, None, report)
            build.update(parts)
            compile_exe.assert_called_once()
            self.assertTrue(compile_exe.call_args.kwargs["pending_pages"])
            for forbidden in sign, key, resume, apk, setup, command:
                forbidden.assert_not_called()
        self.assertEqual(report["outer_manifest"], "blocked by inner signatures")
        self.assertEqual(load(self.area / "update-plan.UNSIGNED.json")["targets"], parts)
        self.assertFalse(list(self.area.rglob("*.kiosk-update")))
        with self.assertRaisesRegex(UpdateError, "wrong_release_trust"):
            Components(self.area, None, report, self.area)

    def test_changed_program_is_not_accepted(self):
        program = self.area / "program"
        program.mkdir()
        path = program / "ScreenAxis.exe"
        path.write_bytes(b"first")
        hashes = {Path(path.name): digest(path)}
        path.write_bytes(b"wrong")
        with self.assertRaisesRegex(UpdateError, "changed_runtime"):
            input_archive(program, hashes, self.area / "pending.zip")

    def test_space_interruption_retry_and_prior_output(self):
        self.enterContext(patch.object(runner, "environment", return_value={}))
        self.original()
        args = ["update", "--batch", "--parts", "1", "--mode", "release"]
        with patch("tools.build_runner.ensure_space", side_effect=UpdateError("insufficient_disk_space")):
            self.assertEqual(runner.main(args), 1)
        with patch("tools.build_runner.shutil.copyfile", side_effect=KeyboardInterrupt):
            self.assertEqual(runner.main(args), 130)
        self.assertEqual({load(p)["error"] for p in runner.WORK.glob("*/report.json")},
                         {"insufficient_disk_space", "interrupted"})
        self.assertFalse(list(runner.DIST.glob("*/*")))
        self.assertEqual(runner.main(args), 0)
        output, = runner.DIST.glob("*/*")
        original = {p: digest(p) for p in output.iterdir()}
        self.assertEqual(runner.main(args), 0)
        self.assertEqual(len(list(runner.DIST.glob("*/*"))), 2)
        self.assertEqual(original, {p: digest(p) for p in output.iterdir()})
        for name, metadata in load(output / "report.json")["artifacts"].items():
            self.assertEqual(metadata, {"size": (output / name).stat().st_size, "sha256": digest(output / name)})

    def test_reject_wrong_modes_and_missing_base(self):
        for args in (["release", "--mode", "lab"], ["update"], ["update", "--mode", "lab", "--parts", "server"],
                     ["update", "--mode", "release", "--parts", "1", "--base", "lab"]):
            with patch.object(runner, "environment", return_value={}):
                self.assertEqual(runner.main([*args, "--batch"]), 1)
        self.assertFalse(runner.DIST.exists())

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI and CNG")
    def test_signed_web_uses_the_same_private_lab_line(self):
        from tools.build_lab_identity import create
        from tools.build_steps import Steps

        base = self.area / "install"
        base.mkdir()
        issuer = create(base)
        write(base / "report.json", {"versions": describe("lab", START)})
        work = self.area / "update"
        work.mkdir()
        versions, plan, _ = update_plan(["pages"])
        report = {"task": "update", "mode": "lab", "versions": describe("lab", versions),
                  "from": START, "parts": plan, "pending": [], "lab_base": base.name}
        build = Components(work, None, report, base)
        resources = base / "ScreenAxis/_internal/display-lab"
        resources.mkdir(parents=True)
        write(resources / "lab.json", {"build": "a" * 40, "version": START["server"]})
        write(resources / "update-trust.json", issuer.keys)
        pages, _ = render(base, "baseline", baseline_part(), issuer.key)
        sign_lab(pages, issuer, resources / "baseline.kiosk-update")
        build.update(plan, baseline=original_pages(base, {}, "lab", issuer.keys))
        stage = work / "final"
        stage.mkdir()
        steps = Steps(work, None, report, base)
        outer = steps.inner(stage)
        self.assertEqual(outer.read_bytes(), (work / "pages.manifest.json").read_bytes())
        with patch("tools.build_components.original_renderer", return_value=nullcontext()):
            steps.outer(stage)
            Steps(work, None, report, base).verify_final(stage)
        self.assertGreater(build.report["required_bytes"], 0)
        package, = steps.artifacts
        with open_package(package, issuer.keys, reader=Delivery) as update:
            update.transfer()
            self.assertEqual(update.manifest["key"], issuer.key)
        with ZipFile(package) as archive:
            self.assertEqual(set(archive.namelist()), {"manifest.json", "manifest.sig", "parts/pages"})

    @unittest.skipUnless(os.name == "nt", "Windows command processor")
    def test_batch_exit_and_interactive_selection_from_another_directory(self):
        for name in ("Lab", "Release", "Update"):
            command = ROOT / f"Build_{name}.bat"
            result = subprocess.run([str(command), "--batch", "--mode", "lab"], cwd=self.area,
                                    capture_output=True, timeout=40)
            self.assertEqual(result.returncode, 1)
        with patch("builtins.input", side_effect=["2", "6", "1,4"]):
            self.assertEqual(runner.select(runner.argparse.Namespace(
                task="update", mode=None, parts=None, batch=False, base=None)), ("release", ["pages", "android"]))
