from contextlib import nullcontext, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from kiosk.updates.storage import UpdateError, load, write
from tools import build_checkpoint as points
from tools import build_finish, build_lab_identity, build_runner as runner
from tools.build_components import baseline_part, render, sign_lab
from tools.build_policy import APPROVED_KEY
from tools.build_versions import START, describe


@unittest.skipUnless(os.name == "nt", "Windows DPAPI")
class Completion(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "Заявки и сборки"
        self.base = self.home / "build/runs/20261224-123456-abc12345"
        self.base.mkdir(parents=True)
        self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(patch.object(runner, "WORK", self.base.parent))
        self.enterContext(patch.object(runner, "DIST", self.home / "dist"))
        self.enterContext(patch.object(runner, "environment", return_value={}))
        self.enterContext(patch.object(runner, "original", side_effect=lambda mode, identifier: (self.base, self.old)))
        self.enterContext(patch("tools.build_components.original_renderer", return_value=nullcontext()))

    def predecessor(self, mode):
        if mode == "lab":
            issuer = build_lab_identity.create(self.base)
            pages, _ = render(self.base, "baseline", baseline_part(), issuer.key)
            assets = self.base / "ScreenAxis/_internal/display-lab"
            assets.mkdir(parents=True)
            write(assets / "lab.json", {"build": "1" * 40, "version": START["server"]})
            write(assets / "update-trust.json", issuer.keys)
            sign_lab(pages, issuer, assets / "baseline.kiosk-update")
            key = issuer.key
        else:
            key = APPROVED_KEY
            render(self.base, "baseline", baseline_part(), key)
        self.old = {"id": self.base.name, "versions": describe(mode, START), "update_key_id": key,
                    "apk": {"certificate_sha256": "b" * 64},
                    "artifacts": {"baseline.zip": points.evidence(self.base / "baseline.zip")}}
        write(self.base / "report.json", self.old)
        self.work = self.base.parent / runner.fresh_id()
        self.enterContext(patch.object(runner, "fresh_id", return_value=self.work.name))
        self.output = runner.DIST / "updates" / self.work.name
        self.prepare = ["update", "--batch", "--mode", mode, "--parts", "web", "--base", self.base.name]
        self.finish = ["finish", "--batch", "--finish", self.work.name, "--base", self.base.name]

    def test_release_review_never_calls_private_operations(self):
        self.predecessor("release")
        forbidden = [self.enterContext(patch(name, side_effect=AssertionError)) for name in (
            "tools.android_key.location", "tools.android_key.inspect", "tools.build_lab_identity.create",
            "tools.build_lab_identity.resume", "tools.build_steps.sign_lab", "android.build.sign",
            "android.variants.lab_certificate", "tools.build_steps.Steps.inner", "tools.build_steps.Steps.outer")]
        with patch("subprocess.Popen", wraps=subprocess.Popen) as invoked, \
                patch.dict(os.environ, {"SCREEN_AXIS_SIGN": "1"}), patch("builtins.input") as prompt:
            self.assertEqual(runner.main(self.prepare), 0)
            before = points.inventory(self.output)
            self.assertEqual(runner.main(self.finish), 2)
            self.assertEqual(runner.main(self.finish + ["--mode", "lab"]), 1)
            self.assertEqual(runner.main(self.finish[:-2]), 1)
            self.assertEqual(runner.main(["finish", "--batch"]), 1)
            self.assertEqual(runner.main(["release", "--batch", "--finish", "../"]), 1)
            prompt.assert_not_called()
            self.assertFalse(any(any(s in str(call) for s in ("sign_update", "keytool", "apksigner", "android_key"))
                                 for call in invoked.call_args_list))
        for mock in forbidden:
            mock.assert_not_called()
        self.assertEqual(before, points.inventory(self.output))
        with patch("sys.stdin.isatty", return_value=True), patch("sys.stdout.isatty", return_value=True), \
                patch("secrets.token_hex", side_effect=["2a", "3b"]), patch("builtins.input", return_value="2a"):
            report = load(self.output / "report.json")
            self.assertTrue(build_finish.authorization(report, False))
            self.assertFalse(build_finish.authorization(report, False))
        self.assertEqual(build_finish.readiness(report, True), 2)
        self.assertFalse(list(self.home.rglob("*.kiosk-update")))

    def test_mutable_reports_cannot_replace_the_request(self):
        self.predecessor("release")
        self.assertEqual(runner.main(self.prepare), 0)
        stage, record = points.inputs(self.work)
        sums = self.output / points.SUMS
        saved = sums.read_bytes()
        sums.write_bytes(saved + b"\n")
        self.assertEqual(runner.main(self.finish), 1)
        sums.write_bytes(saved)
        for folder in (stage, self.work, self.output):
            path = folder / "pages.zip"
            path.write_bytes(b"edited")
            record["artifacts"]["pages.zip"] = points.evidence(path)
            write(folder / points.REPORT, record)
            (folder / points.SUMS).write_bytes(points.sums(record["artifacts"]))
        with self.assertRaisesRegex(UpdateError, "changed_request"):
            points.inputs(self.work)
        self.assertEqual(runner.main(self.finish), 1)

    def test_continue_from_verified_inner_without_rebuilding_or_replacing(self):
        self.predecessor("lab")
        self.assertEqual(runner.main(self.prepare + ["--prepare-only"]), 0)
        self.assertFalse(self.output.exists())
        with patch("tools.build_components.render", side_effect=AssertionError):
            self.assertEqual(runner.main(self.finish + ["--until-outer"]), 2)
            stage, record = points.recall(self.work, "inner")
            self.assertEqual(record["result"], "waiting_lab_outer")
            self.assertFalse(self.output.exists())
            with patch("tools.build_steps.Steps.inner", side_effect=AssertionError), \
                    patch("tools.build_steps.Steps.outer", side_effect=KeyboardInterrupt):
                self.assertEqual(runner.main(self.finish), 130)
            with patch("tools.build_steps.Steps.inner", side_effect=AssertionError):
                self.assertEqual(runner.main(self.finish), 0)
            before = points.inventory(self.output)
            with patch("tools.build_lab_identity.resume", side_effect=AssertionError):
                self.assertEqual(runner.main(self.finish), 0)
                self.assertEqual(points.inventory(self.output), before)
                self.assertEqual(load(self.output / points.REPORT)["phase"], "ready")
                (self.output / "ScreenAxis-LAB.kiosk-update").write_bytes(b"damaged")
                self.assertEqual(runner.main(self.finish), 1)
                self.assertEqual(points.recall(self.work, "inner"), (stage, record))

    def test_corrupt_inner_and_mismatched_base_rejected_before_signing(self):
        self.predecessor("lab")
        self.assertEqual(runner.main(self.prepare + ["--until-outer"]), 2)
        stage, _ = points.recall(self.work, "inner")
        with patch("tools.build_lab_identity.resume") as key:
            self.assertEqual(runner.main(self.finish[:-1] + [runner.fresh_id()]), 1)
            (stage / "outer.manifest.json").write_bytes(b"{}")
            self.assertEqual(runner.main(self.finish), 1)
            key.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_android_pin_is_permanent_and_not_a_test_identity(self):
        from android import variants
        from tools import build_policy

        pin = build_policy.ANDROID_CERTIFICATE
        self.assertRegex(pin, r"^[0-9a-f]{64}$")
        self.assertNotIn(pin, build_policy.TEST_CERTIFICATES)
        self.assertEqual(variants.PACKAGES["release"], "org.screenaxis.client")
        with self.assertRaises(ValueError):
            variants.test_fingerprint(pin)
        from tools.android_key import initialize

        with patch("tools.android_key.inspect") as unused:
            with self.assertRaisesRegex(UpdateError, "exists"):
                initialize(self.home / "absent", self.home, "test", pin, True)
            unused.assert_not_called()
        record = {"mode": "release", "phase": "prepared", "verification": "passed",
                  "parts": {"android": {}}, "result": "unsigned_preparation_only",
                  "apk": {"package": variants.PACKAGES["release"]},
                  "artifacts": {"ScreenAxis-unsigned.apk": {}, "update-plan.UNSIGNED.json": {}}}
        for substitute in (*build_policy.TEST_CERTIFICATES, "wrong", None):
            with self.subTest(substitute=substitute):
                record["expected_certificate"] = substitute
                with self.assertRaisesRegex(UpdateError, "wrong_release_trust"):
                    build_finish.validate(self.home, record)

    def test_variant_selection_and_missing_base(self):
        for suffix, variant in [("a", "lab"), ("b", "trial")]:
            folder = runner.DIST / "lab" / ("20261224-123456-" + suffix * 8)
            folder.mkdir(parents=True)
            write(folder / "report.json", {"mode": "lab", "android_variant": variant})
        self.assertEqual(runner.newest("lab", "lab"), "20261224-123456-aaaaaaaa")
        self.assertEqual(runner.newest("lab", "trial"), "20261224-123456-bbbbbbbb")
        self.assertIsNone(runner.newest("release", "release"))

    def test_unwritten_index_never_looks_resumable(self):
        work = self.home / "build/runs" / runner.fresh_id()
        work.mkdir()
        asset = work / "test.bin"
        asset.write_bytes(b"fixture")
        original = points.write

        def interrupted(path, data):
            if path == work / points.REPORT:
                raise KeyboardInterrupt
            original(path, data)

        with patch.object(points, "write", side_effect=interrupted), self.assertRaises(KeyboardInterrupt):
            points.prepare(work, {"id": work.name}, [asset])
        self.assertFalse(points.anchor(work, "prepared").exists())
