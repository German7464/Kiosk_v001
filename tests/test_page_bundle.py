import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from kiosk.app import create_app
from kiosk.core.credentials import save_admin_password
from kiosk.features.api.pages import BUNDLED_WEB_VERSION, DisplayPages, build_pages, metadata
from kiosk.updates.bundle import inspect_update
from kiosk.updates.page_install import install_pages, page_state, refresh_pages, rollback_pages, selection_id
from kiosk.updates.storage import Installation, UpdateError, canonical, digest, write
from tests import test_update_bundle
from tools import build_bundle


@unittest.skipUnless(os.name == "nt", "Windows CNG verifies the managed Windows packages")
class PageInstallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = test_update_bundle.BundleTests()
        cls.addClassCleanup(cls.fixture.doClassCleanups)
        cls.fixture.setUpClass()

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.site = Installation(self.root)
        self.site.initialize()
        self.trust = self.root / "update-trust.json"
        write(self.trust, self.fixture.keys)
        self.site.commit(self.fixture.site.active())
        data = self.site.data(self.site.active()["slot"])
        self.database = data / "instance/kiosk.sqlite"
        self.app = create_app({"TESTING": True, "DATA_SCHEMA": 1, "BASE_DIR": data, "INSTANCE_DIR": data / "instance",
                               "INSTALL_DIR": self.root, "DATABASE_PATH": self.database,
                               "PRIVATE_UPLOAD_DIR": data / "instance/uploads", "PUBLIC_UPLOAD_DIR": data / "kiosk/static/uploads",
                               "STATIC_FOLDER": data / "kiosk/static"})
        self.credentials = ("admin", "isolated-page-update-fixture")
        save_admin_password(self.app, self.credentials[1], setup=True)

    def candidate(self, number, change=None, *, controls=None):
        version = f"1.0.0-light.{number}"
        pages = self.root / f"{number}.zip"
        path = self.root / f"{number}.kiosk-update"
        if controls is None:
            controls = b":root{--display-controls-ready:1}" + f"button{{border-radius:{number}px}}".encode("ascii")
        manifest = build_pages(self.app, pages, version, controls)
        if change:
            with ZipFile(pages) as archive:
                files = {name: archive.read(name) for name in manifest["files"]}
            files[change] += b" "
            manifest["files"][change] = metadata(files[change])
            with ZipFile(pages, "w") as archive:
                archive.writestr("web.json", canonical(manifest))
                for name, value in files.items():
                    archive.writestr(name, value)
        spec = {"pages": {"path": pages, "version": version, "requires": {"server": BUNDLED_WEB_VERSION}}}
        envelope = build_bundle.prepare(spec, self.fixture.key)
        build_bundle.pack(spec, envelope, self.fixture.sign(canonical(envelope)), self.fixture.keys, path)
        return path

    def install(self, number):
        path = self.candidate(number)
        return install_pages(self.site, path, inspect_update(self.site, path), *self.credentials)

    def test_hot_switch_cold_restart_and_authenticated_recovery(self):
        initial = digest(self.database), digest(self.site.active_path)
        pages = self.app.extensions["display_pages"]
        refresh_pages(self.site, pages)
        self.assertEqual(pages.active, BUNDLED_WEB_VERSION)
        version = self.install(16)
        with patch.object(pages, "prepare", wraps=pages.prepare) as prepare:
            with ThreadPoolExecutor(max_workers=4) as threads:
                list(threads.map(lambda _: refresh_pages(self.site, pages), range(8)))
            prepare.assert_called_once()
        self.assertEqual(pages.active, version)
        client = self.app.test_client()
        self.assertEqual(client.get("/api/version").get_json()["web_version"], version)
        self.assertEqual(client.get(f"/web/{version}/static/css/display_controls.css").data,
                         b":root{--display-controls-ready:1}button{border-radius:16px}")
        second = self.install(17)
        cold = DisplayPages(self.app)
        refresh_pages(self.site, cold)
        self.assertEqual(cold.active, second)
        self.assertIn(version, cold.controls)
        expected = selection_id(self.site.active(), page_state(self.site))
        with self.assertRaisesRegex(UpdateError, "invalid_credentials"):
            rollback_pages(self.site, expected, "admin", "wrong")
        self.assertEqual(rollback_pages(self.site, expected, *self.credentials), version)
        refresh_pages(self.site, cold)
        self.assertEqual(cold.active, version)
        with self.assertRaisesRegex(UpdateError, "page_selection_changed"):
            rollback_pages(self.site, expected, *self.credentials)
        with self.assertRaisesRegex(UpdateError, "downgrade_or_same_version"):
            inspect_update(self.site, self.root / "17.kiosk-update")
        spec = self.fixture.specification(["windows"])
        spec["windows"]["requires"]["pages"] = second
        envelope = build_bundle.prepare(spec, self.fixture.key)
        path = self.root / "requires-newer-pages.kiosk-update"
        build_bundle.pack(spec, envelope, self.fixture.sign(canonical(envelope)), self.fixture.keys, path)
        with self.assertRaisesRegex(UpdateError, "missing_bundle_dependency"):
            inspect_update(self.site, path)
        self.assertEqual((digest(self.database), digest(self.site.active_path)), initial)
        self.assertFalse(self.site.intent.exists())
        self.assertFalse(self.site.history.exists())

    def test_corruption_and_missing_trust_select_only_verified_pages(self):
        version = self.install(16)
        self.install(17)
        identity = page_state(self.site)["current"]
        (self.site.state / "pages" / (identity + ".kiosk-update")).write_bytes(b"damaged")
        cold = DisplayPages(self.app)
        refresh_pages(self.site, cold)
        self.assertEqual(cold.active, version)
        self.trust.unlink()
        cold = DisplayPages(self.app)
        refresh_pages(self.site, cold)
        self.assertEqual(cold.active, BUNDLED_WEB_VERSION)

    def test_interruption_before_pointer_and_stale_review_leave_working_selection(self):
        first = self.candidate(16)
        second = self.candidate(17)
        review = inspect_update(self.site, first)
        other = inspect_update(self.site, second)
        with self.assertRaisesRegex(UpdateError, "invalid_credentials"):
            install_pages(self.site, first, review, "admin", "wrong")
        with self.assertRaisesRegex(UpdateError, "page_selection_changed"):
            install_pages(self.site, second, review, *self.credentials)
        with patch("kiosk.updates.page_install.write", side_effect=OSError("interruption")), self.assertRaises(OSError):
            install_pages(self.site, first, review, *self.credentials)
        self.assertIsNone(page_state(self.site)["current"])
        install_pages(self.site, first, review, *self.credentials)
        with self.assertRaisesRegex(UpdateError, "page_selection_changed"):
            install_pages(self.site, second, other, *self.credentials)
        self.assertEqual(page_state(self.site)["highest"], "1.0.0-light.16")

    def test_signed_changes_outside_controls_need_a_compatible_player(self):
        for number, name in enumerate(("ru/tv.html", "static/js/story_player.js"), 16):
            with self.subTest(name=name), self.assertRaisesRegex(UpdateError, "incompatible_display_pages"):
                inspect_update(self.site, self.candidate(number, name))
        self.assertIsNone(page_state(self.site)["current"])
