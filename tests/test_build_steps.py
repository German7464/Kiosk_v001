import itertools
import os
import shutil
import tempfile
import unittest
from contextlib import nullcontext, redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from android import build, variants
from kiosk.updates.bundle import COMPONENTS, Delivery
from kiosk.updates.package import open_package
from kiosk.updates.storage import UpdateError, canonical, digest, files, load, write
from tools import build_lab_identity, build_policy
from tools.build_components import Components, baseline_part, original_pages, render, sign_lab
from tools.build_steps import BUNDLE, OUTER, Steps
from tools.build_versions import START, describe, update_plan


class SigningGuards(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_release_cannot_open_an_issuer_or_finish(self):
        public = load(build_policy.RELEASE_TRUST)
        write(self.home / "update-trust.json", public)
        report = {"task": "release", "mode": "release", "versions": describe("release", START),
                  "update_key_id": next(iter(public))}
        with patch.object(build_lab_identity, "resume") as key, patch.object(build, "sign") as apk, \
                patch("tools.build_steps.sign_lab") as sign, patch.object(variants, "lab_certificate") as cert:
            steps = Steps(self.home, None, report)
            for function in (steps.inner, steps.outer, steps.verify_final):
                with self.assertRaisesRegex(UpdateError, "production_signing_disabled"):
                    function(self.home)
            with self.assertRaisesRegex(UpdateError, "production_signing_disabled"):
                steps.issuer()
            with self.assertRaisesRegex(UpdateError, "unknown_build_mode"):
                Steps(self.home, None, dict(report, android_variant="trial"))
            for forbidden in (key, apk, sign, cert):
                forbidden.assert_not_called()

    def test_wrong_cert_does_not_sign_or_create_test_identity(self):
        badging = "package: name='org.screenaxis.client.trial' versionCode='18'"
        with patch.object(variants, "output", return_value=badging), patch.object(build, "run") as java, \
                patch.object(build, "test_certificate", return_value="b" * 64) as identity:
            with self.assertRaisesRegex(ValueError, "certificate"):
                build.sign(self.home, self.home / "input.apk", self.home / "trial.apk", "trial",
                           expected_certificate="a" * 64)
            identity.assert_called_once_with("trial", create=False)
            java.assert_not_called()
        with patch.object(build_policy, "ANDROID_CERTIFICATE", "b" * 64):
            with self.assertRaisesRegex(ValueError, "certificate"):
                variants.test_fingerprint("b" * 64)

    def test_verbose_apksigner_requires_one_matching_fingerprint(self):
        line = "Signer #1 certificate SHA-256 digest: " + "a" * 64
        with patch.object(variants, "output", return_value=line) as run:
            variants.verify_signature(self.home, self.home / "lab.apk", "a" * 64)
            self.assertEqual(run.call_args.args[3:6], ("verify", "--verbose", "--print-certs"))
            run.return_value += "\n" + line.replace("#1", "#2")
            with self.assertRaisesRegex(ValueError, "certificate"):
                variants.verify_signature(self.home, self.home / "lab.apk", "a" * 64)


@unittest.skipUnless(os.name == "nt", "Windows DPAPI, transport and site inspection")
class TestFinalization(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(StringIO()))
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.base = self.home / "install"
        self.base.mkdir()
        self.issuer = build_lab_identity.create(self.base)
        self.cert = "a" * 64
        write(self.base / "report.json", {"versions": describe("lab", START)})
        resources = self.base / "ScreenAxis/_internal/display-lab"
        resources.mkdir(parents=True)
        write(resources / "lab.json", {"build": "a" * 40, "version": START["server"]})
        write(resources / "update-trust.json", self.issuer.keys)
        pages, _ = render(self.base, "baseline", baseline_part(), self.issuer.key)
        sign_lab(pages, self.issuer, resources / "baseline.kiosk-update")
        self.baseline = original_pages(self.base, {}, "lab", self.issuer.keys)
        self.enterContext(patch("tools.build_components.original_renderer", return_value=nullcontext()))

    def binary_fixtures(self):
        def program(work, resources, *args, **kwargs):
            target = work / "ScreenAxis"
            shutil.copytree(resources, target / "_internal/display-lab")
            (target / "ScreenAxis.exe").write_bytes(b"test runtime")

        def inventory(root, *args, **kwargs):
            return {path.relative_to(root): digest(path) for path in files(root)}

        def unsigned(sdk, trust, *, output_dir, **kwargs):
            path = output_dir / "ScreenAxis-unsigned.apk"
            with ZipFile(path, "x") as archive:
                archive.writestr("assets/pages.json", trust.read_bytes())
            return path

        def test_android(tools, source, target, variant, *, expected_certificate):
            self.assertEqual((variant, expected_certificate), ("lab", self.cert))
            shutil.copyfile(source, target)
            with ZipFile(target, "a") as archive:
                archive.writestr("fixture", b"test APK payload")

        self.enterContext(patch("tools.build_display_lab.build", side_effect=program))
        self.enterContext(patch.object(build, "build", side_effect=unsigned))
        self.enterContext(patch.object(build, "inspect_apk", return_value={"version_name": variants.version_name("lab", 18)}))
        self.enterContext(patch.object(build, "test_certificate", return_value=self.cert))
        self.enterContext(patch.object(build, "sign", side_effect=test_android))
        for module in ("tools.build_components", "tools.build_steps"):
            self.enterContext(patch(module + ".check_runtime", side_effect=inventory))
            self.enterContext(patch(module + ".check_android", return_value=1))

    def prepare(self, selected):
        work = self.home / "-".join(selected)
        work.mkdir()
        stage = work / "stage"
        stage.mkdir()
        versions, parts, _ = update_plan(selected)
        report = {"task": "update", "mode": "lab", "lab_base": self.base.name, "base_certificate": self.cert,
                  "base": "b" * 40, "versions": describe("lab", versions), "from": START, "parts": parts, "pending": []}
        builder = Components(work, self.home, report, self.base)
        builder.update(parts, baseline=None if "server" in selected else self.baseline)
        return Steps(work, self.home, report, self.base), stage

    def test_all_15_subsets_through_outer_review_with_fixture_binaries(self):
        self.binary_fixtures()
        count = 0
        for size in range(1, 5):
            for selected in itertools.combinations(COMPONENTS, size):
                with self.subTest(selected=selected):
                    steps, stage = self.prepare(selected)
                    outer = steps.inner(stage)
                    manifest = load(outer)
                    self.assertFalse((stage / BUNDLE).exists())
                    self.assertEqual(set(manifest["parts"]), set(selected))
                    if "android" in selected:
                        final = manifest["parts"]["android"]["sha256"]
                        self.assertEqual(final, digest(stage / variants.OUTPUTS["lab"]))
                        self.assertNotEqual(final, digest(steps.unsigned))
                    if "pages" in selected:
                        path = steps.inputs / "pages.zip" if size == 1 else stage / "pages.kiosk-update"
                        self.assertEqual(manifest["parts"]["pages"]["sha256"], digest(path))
                    resumed = Steps(steps.inputs, self.home, deepcopy(steps.report), self.base)
                    resumed.outer(stage)
                    output, = resumed.artifacts
                    with open_package(output, self.issuer.keys, reader=Delivery) as package:
                        package.transfer()
                        self.assertEqual(package.manifest, manifest)
                    self.assertEqual(set(resumed.report["order"]), set(selected))
                    count += 1
        self.assertEqual(count, 15)

    def test_refuse_changed_manifest_before_using_issuer(self):
        steps, stage = self.prepare(["pages"])
        path = steps.inputs / "pages.manifest.json"
        path.write_bytes(path.read_bytes() + b"\n")
        with patch.object(build_lab_identity, "resume") as key:
            with self.assertRaisesRegex(UpdateError, "changed_manifest"):
                steps.inner(stage)
            key.assert_not_called()

    def test_reject_modified_outer_and_corrupt_envelope_before_signing(self):
        self.binary_fixtures()
        steps, stage = self.prepare(["windows", "pages"])
        path = steps.inner(stage)
        self.assertEqual(path.name, OUTER)
        raw = path.read_bytes()
        path.write_bytes(raw + b"\n")
        with patch.object(build_lab_identity, "resume") as key:
            with self.assertRaisesRegex(UpdateError, "changed_manifest"):
                steps.outer(stage)
            path.write_bytes(raw)
            envelope = stage / "pages.kiosk-update"
            with ZipFile(envelope) as archive:
                members = {name: archive.read(name) for name in archive.namelist()}
            signature = members["manifest.sig"]
            members["manifest.sig"] = bytes([signature[0] ^ 1]) + signature[1:]
            with ZipFile(envelope, "w") as archive:
                for name, value in members.items():
                    archive.writestr(name, value)
            part = steps.report["manifest"]["parts"]["pages"]
            part.update(size=envelope.stat().st_size, sha256=digest(envelope))
            path.write_bytes(canonical(steps.report["manifest"]))
            with self.assertRaisesRegex(UpdateError, "signature"):
                steps.outer(stage)
            key.assert_not_called()
        self.assertFalse((stage / BUNDLE).exists())
