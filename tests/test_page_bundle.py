import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from kiosk.app import create_app
from kiosk.core.credentials import save_admin_password
from kiosk.display_cache import DisplayCache, signed_pages
from kiosk.features.api.pages import BUNDLED_WEB_VERSION, DisplayPages, build_pages, metadata
from kiosk.updates.bundle import BRIDGE, inspect_update
from kiosk.updates.page_install import install_pages, page_state, refresh_pages, rollback_pages, selection_id
from kiosk.updates.storage import Installation, UpdateError, canonical, digest, load, write
from kiosk.windows_client.desktop_skin import presentation, presentation_css
from kiosk.windows_client.page_update import summary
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
        spec = {"pages": {"path": pages, "version": version, "requires": {"server": BRIDGE}}}
        envelope = build_bundle.prepare(spec, self.fixture.key)
        build_bundle.pack(spec, envelope, self.fixture.sign(canonical(envelope)), self.fixture.keys, path)
        return path

    def install(self, number):
        path = self.candidate(number)
        return install_pages(self.site, path, inspect_update(self.site, path), *self.credentials)

    def test_signed_legacy_cache_is_readable_without_allowing_a_server_downgrade(self):
        verifier = signed_pages(self.fixture.keys, {"server": "1.0.0-light.16"})
        with self.assertRaisesRegex(UpdateError, "invalid_page_version"):
            verifier(self.candidate(14).read_bytes(), "1.0.0-light.14")
        for number in (15, 16, 17, 18, 19, 20, 21):
            with self.subTest(number=number):
                path = self.candidate(number)
                self.assertEqual(verifier(path.read_bytes(), f"1.0.0-light.{number}"), path.with_suffix(".zip").read_bytes())
                with self.assertRaisesRegex(UpdateError, "downgrade_or_same_version"):
                    inspect_update(self.site, path)
        self.assertEqual(page_state(self.site)["highest"], BUNDLED_WEB_VERSION)

    def test_hot_switch_cold_restart_and_authenticated_recovery(self):
        initial = digest(self.database), digest(self.site.active_path)
        pages = self.app.extensions["display_pages"]
        refresh_pages(self.site, pages)
        self.assertEqual(pages.active, BUNDLED_WEB_VERSION)
        version = self.install(22)
        with patch.object(pages, "prepare", wraps=pages.prepare) as prepare:
            with ThreadPoolExecutor(max_workers=4) as threads:
                list(threads.map(lambda _: refresh_pages(self.site, pages), range(8)))
            prepare.assert_called_once()
        self.assertEqual(pages.active, version)
        client = self.app.test_client()
        self.assertEqual(client.get("/api/version").get_json()["web_version"], version)
        self.assertEqual(client.get(f"/web/{version}/static/css/display_controls.css").data,
                         b":root{--display-controls-ready:1}button{border-radius:22px}")
        second = self.install(23)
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
            inspect_update(self.site, self.root / "23.kiosk-update")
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
        version = self.install(22)
        self.install(23)
        identity = page_state(self.site)["current"]
        (self.site.state / "pages" / (identity + ".kiosk-update")).write_bytes(b"damaged")
        cold = DisplayPages(self.app)
        refresh_pages(self.site, cold)
        self.assertEqual(cold.active, version)
        self.assertTrue(summary(self.site, details=True)[3])
        self.trust.unlink()
        cold = DisplayPages(self.app)
        refresh_pages(self.site, cold)
        self.assertEqual(cold.active, BUNDLED_WEB_VERSION)

    def test_selection_recovery_preserves_signed_version_and_rollback_floor(self):
        first = self.install(22)
        root = self.site.state / "pages"
        pointer, copy = root / "current.json", root / "selection.json"
        stale = pointer.read_bytes()
        stale_copy = copy.read_bytes()
        second = self.install(23)
        expected = page_state(self.site)
        self.assertFalse(summary(self.site, details=True)[3])
        latest = copy.read_bytes()
        copy.write_bytes(stale_copy)
        self.assertEqual(page_state(self.site), expected)
        copy.write_bytes(latest)
        for damage in (b"{", b"x" * 2048, stale, None):
            with self.subTest(damage=damage and len(damage)):
                if damage is None:
                    pointer.unlink()
                else:
                    pointer.write_bytes(damage)
                cold = DisplayPages(self.app)
                refresh_pages(self.site, cold)
                self.assertEqual(cold.active, second)
                self.assertEqual(page_state(self.site), expected)
                with self.assertRaisesRegex(UpdateError, "downgrade_or_same_version"):
                    inspect_update(self.site, self.root / "23.kiosk-update")
        key = selection_id(self.site.active(), expected)
        self.assertEqual(rollback_pages(self.site, key, *self.credentials), first)
        saved = page_state(self.site)
        self.assertEqual(saved["highest"], second)
        pointer.unlink()
        self.assertEqual(page_state(self.site), saved)
        with self.assertRaisesRegex(UpdateError, "downgrade_or_same_version"):
            inspect_update(self.site, self.root / "23.kiosk-update")
        write(pointer, saved)
        invalid = load(copy)
        invalid["selected"]["highest"] = first
        write(copy, invalid)
        self.assertEqual(page_state(self.site), saved)
        pointer.unlink()
        with self.assertRaisesRegex(UpdateError, "invalid_page_selection"):
            inspect_update(self.site, self.root / "23.kiosk-update")
        copy.unlink()
        with self.assertRaisesRegex(UpdateError, "invalid_page_selection"):
            inspect_update(self.site, self.root / "23.kiosk-update")

    def test_interruption_on_either_side_of_page_commit_keeps_a_consistent_selection(self):
        first = self.install(22)
        path = self.candidate(23)
        review = inspect_update(self.site, path)
        root = self.site.state / "pages"
        pointer, copy = root / "current.json", root / "selection.json"

        def interrupted(target, value):
            if target == pointer or target == copy and value["pending"] is None:
                raise OSError("interrupted")
            write(target, value)

        with patch("kiosk.updates.page_install.write", interrupted), self.assertRaises(OSError):
            install_pages(self.site, path, review, *self.credentials)
        self.assertEqual(page_state(self.site)["highest"], first)

        def crash_after_commit(target, value):
            if target == copy and value["pending"] is None:
                raise SystemExit
            write(target, value)

        with patch("kiosk.updates.page_install.write", crash_after_commit), self.assertRaises(SystemExit):
            install_pages(self.site, path, review, *self.credentials)
        self.assertEqual(page_state(self.site)["current"], digest(path))
        interrupted_copy = copy.read_bytes()
        pointer.unlink()
        self.assertEqual(page_state(self.site)["highest"], "1.0.0-light.23")
        with self.assertRaisesRegex(UpdateError, "downgrade_or_same_version"):
            inspect_update(self.site, path)
        next_version = self.install(24)
        copy.write_bytes(interrupted_copy)
        self.assertEqual(page_state(self.site)["highest"], next_version)

    def test_linked_selection_is_never_used_as_a_recovery_record_or_overwritten(self):
        version = self.install(22)
        root = self.site.state / "pages"
        recovery = root / "selection.json"
        other = self.root / "other.json"
        recovery.rename(other)
        original = digest(other)
        os.link(other, recovery)
        with self.assertRaisesRegex(UpdateError, "invalid_page_selection"):
            self.install(23)
        self.assertEqual(digest(other), original)
        self.assertEqual(page_state(self.site)["highest"], version)
        (root / "current.json").unlink()
        with self.assertRaisesRegex(UpdateError, "invalid_page_selection"):
            page_state(self.site)

    def test_running_launcher_applies_one_signed_model_and_rolls_back_without_a_display_poll(self):
        desktop = SimpleNamespace(site=SimpleNamespace(app=self.app, installation=self.site))
        initial = presentation(desktop, "ru")
        before = digest(self.database), digest(self.site.active_path)
        controls = (
            ':root{--display-controls-ready:1}body{margin:0}'
            ':root{--axis-desktop-contract:2;--axis-desktop-button:#00675a;--axis-desktop-radius:10px;'
            '--axis-desktop-quick:open manage pending register;--axis-desktop-tabs:diagnostics settings service;'
            '--axis-desktop-guide:resume;--axis-desktop-support:status repair outage publish;'
            '--axis-desktop-repeat:outage;--axis-text-ru-guide:"Моё обучение";--axis-text-en-guide:"Training";'
            '--axis-hint-ru-outage:"Как продолжить показ?";--axis-hint-de-outage:"Was tun?";}'
        ).encode()
        path = self.candidate(22, controls=controls)
        version = install_pages(self.site, path, inspect_update(self.site, path), *self.credentials)
        web, selected = presentation(desktop, "ru")
        self.assertEqual(web, version)
        self.assertEqual(selected, {
            "style": {"theme-button": "#00675a", "axis-desktop-radius": "10px"},
            "quick": ["open", "manage", "pending", "register"], "tabs": ["diagnostics", "settings", "service"],
            "guide": "resume", "support": ["status", "repair", "outage", "publish"], "repeat": "outage",
            "labels": {"guide": "Моё обучение"}, "hints": {"outage": "Как продолжить показ?"},
        })
        self.assertEqual(presentation(desktop, "en")[1]["labels"], {"guide": "Training"})
        self.assertEqual(presentation(desktop, "de")[1]["hints"], {"outage": "Was tun?"})
        self.assertEqual(presentation(desktop, "ru"), (web, selected))
        self.assertNotIn("body", presentation_css(desktop))
        self.assertIn("--theme-button:#00675a;", presentation_css(desktop))
        expected = selection_id(self.site.active(), page_state(self.site))
        rollback_pages(self.site, expected, *self.credentials)
        self.assertEqual(presentation(desktop, "ru"), initial)
        self.assertEqual(page_state(self.site)["highest"], web)
        self.assertEqual((digest(self.database), digest(self.site.active_path)), before)

    def test_signed_unsupported_launcher_actions_cannot_change_selection(self):
        self.install(22)
        before = page_state(self.site)
        controls = b":root{--display-controls-ready:1;--axis-desktop-contract:2;--axis-desktop-guide:updates;}"
        invalid = self.candidate(23, controls=controls)
        with self.assertRaisesRegex(UpdateError, "incompatible_display_pages"):
            inspect_update(self.site, invalid)
        self.assertEqual(page_state(self.site), before)
        display = self.app.test_client().get("/api/display?screen=tv&include=settings").get_json()
        binding = dict(server_id="a" * 32, device_id="b" * 32, screen="tv")
        verifier = signed_pages(self.fixture.keys, {"server": BRIDGE})
        cache = DisplayCache(self.root / "cache", **binding, verify_pages=verifier)

        def receive(generation, path):
            payload = path.read_bytes()
            manifest = dict(binding, display=display, media={}, generation=generation, pages=metadata(payload),
                            web_version=f"1.0.0-light.{path.stem}")
            cache.apply(manifest, lambda _, offset, size: payload[offset:offset + size])

        receive(1, self.root / "22.kiosk-update")
        with self.assertRaisesRegex(UpdateError, "incompatible_display_pages"):
            receive(2, invalid)
        self.assertEqual(cache.current().version["web_version"], before["highest"])
        self.assertFalse(cache.current().applied)

    def test_interruption_before_pointer_and_stale_review_leave_working_selection(self):
        first = self.candidate(22)
        second = self.candidate(23)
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
        self.assertEqual(page_state(self.site)["highest"], "1.0.0-light.22")

    def test_signed_changes_outside_controls_need_a_compatible_player(self):
        for number, name in enumerate(("ru/tv.html", "static/js/story_player.js"), 22):
            with self.subTest(name=name), self.assertRaisesRegex(UpdateError, "incompatible_display_pages"):
                inspect_update(self.site, self.candidate(number, name))
        self.assertIsNone(page_state(self.site)["current"])

    def test_signed_controls_need_active_readiness_and_ignore_disabled_launcher_settings(self):
        readiness = b":root{--display-controls-ready:1;}"
        contract = b":root{--axis-desktop-contract:2;--axis-desktop-guide:resume;}"
        invalid = (b"/*" + readiness + b"*/" + contract, b'body{content:"' + readiness + b'"}' + contract,
                   readiness + b"body" + contract, b"body" + readiness + contract,
                   readiness + b":root{--display-controls-ready:0;}" + contract)
        for number, controls in enumerate(invalid, 26):
            with self.subTest(controls=controls), self.assertRaisesRegex(UpdateError, "incompatible_display_pages"):
                inspect_update(self.site, self.candidate(number, controls=controls))
        desktop = SimpleNamespace(site=SimpleNamespace(app=self.app, installation=self.site))
        for number, controls, expected in ((23, readiness + b"/*" + contract + b"*/", {}),
                                           (24, readiness + b'body{content:"' + contract + b'"}', {}),
                                           (25, readiness + contract, {"guide": "resume"})):
            path = self.candidate(number, controls=controls)
            version = install_pages(self.site, path, inspect_update(self.site, path), *self.credentials)
            self.assertEqual(presentation(desktop, "ru"), (version, expected))
