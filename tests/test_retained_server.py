import os
import shutil
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from kiosk.device_transport.protocol import encode
from kiosk.features.api.pages import build_pages
from kiosk.updates.data import database_path
from kiosk.updates.page_install import page_state
from kiosk.updates.storage import UpdateError, canonical, digest, load, write
from kiosk.windows_client import setup_review, setup_windows, supervision
from kiosk.windows_client.desktop_settings import save_settings
from kiosk.windows_client.retained_server import ERROR
from kiosk.windows_client.runtime_package import RELEASE
from kiosk.windows_client.setup_labels import COPY
from kiosk.windows_client.site_update import ServerRuntime
from tests import test_site_update as lab
from tools import build_bundle
from tools.build_display_lab import CONTROLS, LabSigner


@unittest.skipUnless(os.name == "nt", "Windows LAB profiles")
class RetainedServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.issuer = LabSigner()

    def setUp(self):
        self.enterContext(redirect_stdout(StringIO()))
        case = self.case = lab.SiteUpdateTests()
        case.issuer = self.issuer
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.runtime = case.runtime
        self.active = case.installation.active_path
        self.stamp = case.installation.root / "display-site.json"
        self.delivery = self.runtime.software / "plan.json"
        self.data = self.runtime.home.parent
        self.root = case.pc
        self.payload = case.root / "installer"
        self.payload.mkdir()
        shutil.copytree(self.root / "_internal", self.payload / "_internal")
        shutil.copyfile(self.root / setup_windows.PROGRAM, self.payload / setup_windows.PROGRAM)
        write(self.payload / setup_windows.PRESET, {"language": "ru", "role": "server"})
        self.marker = setup_windows.prepare_record(self.root, self.payload, False, "new")
        for folder in (self.data, self.root):
            write(folder / setup_windows.OWNER, self.marker)
        save_settings(self.data / "screen.json", dict(role="server", language="ru", host="127.0.0.1", port=case.port))
        self.registry = self.enterContext(patch.object(setup_windows, "registered", return_value=self.root))

    def prepare(self, kind="repair"):
        self.assertEqual(setup_windows.installation_type(self.root, False), kind)
        return setup_windows.prepare_record(self.root, self.payload, False, kind)

    def trial(self, *, windows=False):
        web = self.case.root / "web.zip"
        build_pages(self.case.site.app, web, lab.NEXT, CONTROLS)
        requires = {"server": lab.NEXT}
        spec = {"pages": {"path": web, "version": lab.NEXT, "requires": requires}}
        manifest = build_bundle.prepare(spec, self.issuer.key)
        package = self.case.root / "pages.kiosk-update"
        build_bundle.pack(spec, manifest, self.issuer.sign(canonical(manifest)), self.issuer.keys, package)
        self.case.spec["pages"].update(path=package, version=lab.NEXT, requires=requires)
        self.case.spec["windows"]["requires"] = {**requires, "pages": lab.NEXT}
        names = ("server", "pages", "windows") if windows else ("server", "pages")
        self.case.stage(self.case.bundle(names))
        self.case.site.stop()
        return self.runtime.launch()

    def confirm(self, launch):
        site = self.case.start(launch.path.parent / Path(RELEASE).parent)
        try:
            self.runtime.acknowledge(launch, site.server.software)
        finally:
            site.stop()
        self.assertEqual(self.case.installation.active()["version"], lab.NEXT)
        self.assertEqual(self.runtime.state()["active"], launch.slot)
        self.assertEqual(page_state(self.case.installation)["highest"], lab.NEXT)

    def test_same_installer_restores_signed_update_and_repairs_each_missing_pointer(self):
        launch = self.trial(windows=True)
        self.confirm(launch)
        self.assertFalse(load(self.delivery)["closed"])
        self.assertEqual(self.marker["version"], lab.LAB_VERSION)
        self.assertEqual(self.prepare(), self.marker)
        self.assertIn(self.data, setup_review.data_sources(self.root, False))
        database = database_path(self.case.installation.data(self.case.source["slot"]))
        before = digest(database)
        selected = page_state(self.case.installation)
        self.registry.return_value = None
        removed = self.case.root / "removed"
        removed.mkdir()
        for name in (setup_windows.PROGRAM, "_internal", setup_windows.OWNER):
            (self.root / name).rename(removed / name)
        self.runtime.path.unlink()
        self.assertEqual(self.prepare("restore"), self.marker)
        self.assertFalse(self.runtime.path.exists())
        for path in removed.iterdir():
            path.rename(self.root / path.name)
        self.registry.return_value = self.root
        for path in (self.runtime.path, self.active, self.stamp):
            with self.subTest(path=path.name):
                path.unlink(missing_ok=True)
                self.assertEqual(self.prepare(), self.marker)
                self.assertFalse(path.exists())
                current = ServerRuntime(self.root).launch()
                self.assertEqual((current.slot, current.version, current.challenge), (launch.slot, lab.NEXT, None))
                self.assertEqual(self.runtime.state()["active"], launch.slot)
                self.assertEqual(load(self.active), load(self.stamp))
                self.assertEqual(page_state(self.case.installation), selected)
                self.assertEqual(digest(database), before)
        self.assertIn(self.data, setup_review.data_sources(self.root, False))

    def test_unconfirmed_trial_is_not_recovered_by_scanning_slots(self):
        self.trial()
        self.runtime.path.unlink()
        self.assertFalse(self.delivery.exists())
        with self.assertRaisesRegex(UpdateError, ERROR):
            self.prepare()
        with self.assertRaisesRegex(UpdateError, ERROR):
            self.runtime.launch()
        self.assertFalse(self.runtime.path.exists())

    def test_interrupted_trial_retries_then_restores_prior_release_and_keeps_web_floor(self):
        launch = self.trial()
        write(self.stamp, self.case.source)
        self.assertEqual(self.prepare(), self.marker)
        retried = self.runtime.launch()
        self.assertEqual(launch.slot, retried.slot)
        self.assertNotEqual(launch.challenge, retried.challenge)
        self.runtime.prepare_trial(retried)
        self.assertEqual(self.runtime.launch(), self.runtime.original)
        self.assertEqual(self.case.installation.active(), self.case.source)
        self.assertEqual(page_state(self.case.installation)["highest"], lab.NEXT)
        self.assertEqual(self.prepare(), self.marker)

    def test_invalid_or_disagreeing_pointers_never_rewrite_the_primary(self):
        self.confirm(self.trial())
        for path in (self.runtime.path, self.active, self.stamp):
            with self.subTest(path=path.name):
                saved = path.read_bytes()
                path.write_bytes(b"{")
                with self.assertRaisesRegex(UpdateError, ERROR):
                    self.prepare()
                with self.assertRaisesRegex(UpdateError, ERROR):
                    self.runtime.launch()
                self.assertEqual(path.read_bytes(), b"{")
                path.write_bytes(saved)
        primary = self.runtime.path.read_bytes()
        write(self.stamp, self.case.source)
        with self.assertRaisesRegex(UpdateError, ERROR):
            self.runtime.launch()
        self.assertEqual(self.runtime.path.read_bytes(), primary)
        self.stamp.unlink()
        self.runtime.path.unlink()
        with self.assertRaisesRegex(UpdateError, ERROR):
            self.runtime.launch()
        self.assertFalse(self.runtime.path.exists())
        self.assertFalse(self.stamp.exists())

    def test_missing_selector_requires_matching_delivery_signature_build_and_archive(self):
        launch = self.trial()
        self.confirm(launch)
        self.runtime.path.unlink()
        slot = self.runtime.home / launch.slot
        plan = load(self.delivery)
        accepted = load(self.active)
        archive = slot / "runtime.zip"
        saved = archive.read_bytes()
        damaged = {**plan, "signature": "A" * len(plan["signature"])}
        for mismatch in ("delivery", "signature", "build", "archive"):
            with self.subTest(mismatch=mismatch):
                write(self.delivery, {**plan, "id": "e" * 32} if mismatch == "delivery" else
                      damaged if mismatch == "signature" else plan)
                write(slot / "plan.json", damaged if mismatch == "signature" else plan)
                for path in (self.active, self.stamp):
                    write(path, {**accepted, "build": "f" * 40} if mismatch == "build" else accepted)
                archive.write_bytes(b"damaged" if mismatch == "archive" else saved)
                with self.assertRaisesRegex(UpdateError, ERROR):
                    self.prepare()
                with self.assertRaisesRegex(UpdateError, ERROR):
                    self.runtime.launch()
                self.assertFalse(self.runtime.path.exists())

    def test_signed_server_delivery_blocks_stale_base_even_when_both_site_records_match(self):
        self.confirm(self.trial())
        for path in (self.active, self.stamp):
            write(path, self.case.source)
        write(self.runtime.path, {"active": None, "pending": None, "error": None})
        for missing in (False, True):
            with self.subTest(missing=missing):
                if missing:
                    self.runtime.path.unlink()
                with self.assertRaisesRegex(UpdateError, ERROR):
                    self.prepare()
                with self.assertRaisesRegex(UpdateError, ERROR):
                    self.runtime.launch()
                self.assertEqual(self.runtime.path.exists(), not missing)
                self.assertEqual(page_state(self.case.installation)["highest"], lab.NEXT)

    def test_subsequent_client_only_delivery_does_not_replace_server_evidence(self):
        launch = self.trial()
        self.confirm(launch)
        manifest = build_bundle.prepare({"windows": self.case.spec["windows"]}, self.issuer.key)
        raw = canonical(manifest)
        write(self.delivery, {**load(self.delivery), "id": "c" * 32,
                              "manifest": encode(raw), "signature": encode(self.issuer.sign(raw))})
        self.assertEqual(self.prepare(), self.marker)
        self.assertEqual(self.runtime.launch().slot, launch.slot)
        self.runtime.path.unlink()
        with self.assertRaisesRegex(UpdateError, ERROR):
            self.runtime.launch()
        self.assertFalse(self.runtime.path.exists())

    def test_newer_trial_can_still_roll_back_to_the_confirmed_update(self):
        launch = self.trial()
        self.confirm(launch)
        case = self.case
        case.site = case.start(launch.path.parent / Path(RELEASE).parent)
        case.service = case.site.server.software
        candidate = case.root / "later"
        candidate.mkdir()
        version = "1.0.0-light.24"
        inventory = case.runtime_files(candidate, version)
        package = case.root / "later.zip"
        build_bundle.pack_site(candidate, package, [lab.NEXT], inventory)
        case.spec["server"].update(path=package, version=version)
        case.stage(case.bundle(("server",)))
        case.site.stop()
        newer = self.runtime.launch()
        self.assertEqual(newer.version, version)
        self.assertEqual(self.prepare(), self.marker)
        self.assertTrue(self.runtime.failed_launch(newer))
        current = self.runtime.launch()
        self.assertEqual((current.slot, current.version), (launch.slot, lab.NEXT))
        self.assertEqual(page_state(self.case.installation)["highest"], lab.NEXT)

    def test_recovery_refuses_a_new_primary_written_during_verification(self):
        self.confirm(self.trial())
        self.runtime.path.unlink()
        actual = self.runtime.confirmed

        def reappeared(slot):
            launch = actual(slot)
            self.runtime.path.write_bytes(b"keep")
            return launch

        with patch.object(self.runtime, "confirmed", reappeared), self.assertRaisesRegex(UpdateError, ERROR):
            self.runtime.launch()
        self.assertEqual(self.runtime.path.read_bytes(), b"keep")

    def test_initial_start_reports_a_retained_server_error_without_running_a_program(self):
        self.confirm(self.trial())
        self.runtime.path.write_bytes(b"{")
        with patch.object(setup_windows, "maintenance_active", return_value=False), \
                patch("kiosk.windows_client.runtime_launch.run_client", side_effect=lambda runtime, _: runtime.launch()), \
                patch.object(supervision.messagebox, "showerror") as warning:
            self.assertEqual(supervision.launch(self.root), 1)
        warning.assert_called_once_with("SCREEN AXIS", COPY[ERROR][0])
