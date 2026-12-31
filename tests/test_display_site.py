import os
import secrets
import tempfile
import unittest
from pathlib import Path

from kiosk.database import get_database
from kiosk.device_transport import DeviceClient, TransportError
from kiosk.features.api.pages import BUNDLED_WEB_VERSION
from kiosk.features.devices.visibility import access_mode
from tests.browser_client import browser_client
from kiosk.features.devices.registration import RegistrationError
from kiosk.updates.bundle import BRIDGE
from kiosk.updates.page_install import install_pages, rollback_pages
from kiosk.updates.storage import UpdateError, load
from kiosk.windows_client.desktop import Desktop
from kiosk.windows_client.page_update import inspect_pages, summary
from kiosk.windows_client.session import DisplaySession
from kiosk.windows_client.site import ScreenSite, open_device
from tools.build_display_lab import CONTROLS_WEB_VERSION, prepare


@unittest.skipUnless(os.name == "nt", "Device identities require Windows DPAPI")
class DisplaySiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name).resolve()
        cls.resources = prepare(cls.root, "1" * 40)

    def test_server_display_setup_controls_and_cold_start(self):
        folder = self.root / "combined"
        site = ScreenSite(folder, self.resources)
        self.addCleanup(site.stop)
        credentials = "admin", secrets.token_urlsafe(24)
        site.setup("Local", *credentials, "de", "127.0.0.1", 0)
        language_query = "SELECT value FROM settings WHERE key='interface_language'"
        with site.app.app_context():
            self.assertEqual(get_database().execute(language_query).fetchone()[0], "de")
        self.assertEqual(site.manager.status()["mode"], "management")
        device = open_device(folder / "display")
        profile = site.pair_local(device, *credentials, "kiosk", "de", 25)
        self.assertEqual((profile["mode"], profile["language"], profile["volume"]), ("kiosk", "de", 25))
        keys = load(self.resources / "update-trust.json")
        display = DisplaySession(device, folder, keys)
        self.addCleanup(display.stop)
        display.synchronize()
        self.assertEqual(display.snapshot.version["web_version"], BUNDLED_WEB_VERSION)
        self.assertEqual(display.snapshot.display["events"], [])
        path = self.root / "controls.kiosk-update"
        with self.assertRaisesRegex(UpdateError, "invalid_credentials"):
            site.update_pages(path, "admin", "wrong")
        self.assertEqual(site.update_pages(path, *credentials), CONTROLS_WEB_VERSION)
        display.synchronize()
        display.stop()
        site.stop()
        cold = DisplaySession(DeviceClient(folder / "display"), folder, keys)
        self.addCleanup(cold.stop)
        cold.restore()
        self.assertEqual(cold.snapshot.version["web_version"], CONTROLS_WEB_VERSION)
        with self.assertRaisesRegex(TransportError, "offline"):
            cold.synchronize()
        reopened = ScreenSite(folder, self.resources)
        self.addCleanup(reopened.stop)
        with self.assertRaisesRegex(RegistrationError, "invalid_credentials"):
            reopened.setup("Local", "admin", "wrong", "de", "127.0.0.1", 0)
        reopened.setup("Local", *credentials, "ru", "127.0.0.1", profile["port"])
        with reopened.app.app_context():
            self.assertEqual(get_database().execute(language_query).fetchone()[0], "de")
        cold.synchronize()
        self.assertEqual(cold.snapshot.generation, 2)

    def test_combined_cold_start_excludes_local_display_from_app_rollouts(self):
        folder = self.root / "installed"
        desktop = Desktop(self.resources, folder, lambda *_: None)
        site = ScreenSite(folder / "site", self.resources)
        self.addCleanup(site.stop)
        credentials = "admin", secrets.token_urlsafe(24)
        site.setup("Local", *credentials, "de", "127.0.0.1", 0)
        profile = site.pair_local(desktop.device(), *credentials, "tv", "de", 25)
        site.stop()
        desktop.options = {"role": "combined", "host": "127.0.0.1", "port": profile["port"]}
        self.addCleanup(desktop.stop)
        desktop.resume_display()
        desktop.resume_server()
        self.assertEqual(desktop.site.server.software.local_device, profile["device_id"])
        self.assertTrue(desktop.client.heartbeat()["generation"])

    def test_browser_transition_protects_old_sessions_and_preserves_known_reach(self):
        folder = self.root / "access"
        site = ScreenSite(folder, self.resources)
        self.addCleanup(site.stop)
        credentials = "admin", secrets.token_urlsafe(24)
        site.setup("Local", *credentials, "de", "127.0.0.1", 0)
        device = open_device(folder / "display")
        site.pair_local(device, *credentials, "tv", "de", 25)
        legacy = browser_client(site.app)
        self.assertEqual(legacy.get("/admin/login").status_code, 404)
        with site.app.app_context(), get_database() as db:
            db.execute("DELETE FROM settings WHERE key='access_mode' OR key GLOB 'axis.*'")
            db.execute("DELETE FROM device_group_members")
            db.execute("DELETE FROM device_groups")
            db.executemany("INSERT INTO events(id,title,status,created_at,updated_at) VALUES (?,?,?,'now','now')",
                           [(1, "TV", "active"), (2, "Private", "hidden"), (3, "Kiosk", "active")])
            db.execute("INSERT INTO post_presentation VALUES (3,1,'post','[]',NULL)")
        self.assertEqual(legacy.post("/admin/login", data=dict(username="admin", password=credentials[1])).status_code, 302)
        self.assertEqual(legacy.get("/admin/posts").status_code, 200)
        with self.assertRaisesRegex(RegistrationError, "invalid_credentials"):
            site.browser_access("admin", "wrong")
        review = site.browser_access(*credentials)
        self.assertEqual([len(post["recipients"]) for post in review["posts"]], [1, 0, 0])
        self.assertTrue(review["posts"][1]["review"])
        with site.app.app_context(), get_database() as db:
            db.execute("UPDATE events SET title='New title' WHERE id=1")
        with self.assertRaisesRegex(UpdateError, "access_changed"):
            site.browser_access(*credentials, expected=review)
        with site.app.app_context():
            self.assertEqual(access_mode(get_database()), "legacy")
            self.assertEqual(get_database().execute("SELECT count(*) FROM post_access").fetchone()[0], 0)
        review = site.browser_access(*credentials)
        site.browser_access(*credentials, expected=review)
        self.assertEqual(site.browser_access(*credentials)["mode"], "restricted")
        for client in (legacy, site.app.test_client()):
            for path in ("/kiosk", "/kiosk/feed", "/tv"):
                self.assertEqual(client.get(path).status_code, 200)
            for path in ("/admin/login", "/admin/posts", "/preview", "/v1/software", "/v1/software-chunk",
                         "/admin/kiosk/auth-status", "/admin/posts/2/preview/tv", "/api/events/2"):
                self.assertEqual(client.get(path).status_code, 404, path)
            for path in ("/admin/login", "/admin/kiosk/login", "/admin/fullscreen/validate", "/v1/software-chunk"):
                self.assertEqual(client.post(path).status_code, 404)
            self.assertEqual([row["id"] for row in client.get("/api/display?screen=tv").json["events"]], [1])
            self.assertEqual(sorted(row["id"] for row in client.get("/api/display?screen=kiosk").json["events"]), [1, 3])
        self.assertEqual([row["id"] for row in device.heartbeat()["display"]["events"]], [1])
        site.server.revoke(site.manager.profile["device_id"], username="admin", password=credentials[1])
        with self.assertRaisesRegex(RegistrationError, "invalid_credentials"):
            site.recover_manager("admin", "wrong", "de")
        site.recover_manager(*credentials, "de")
        restored = site.local_manager()
        status, _, _ = restored.manage(secrets.token_hex(16), "GET", "/admin/login")
        self.assertEqual(status, 200)
        site.recover_manager(*credentials, "en")
        with self.assertRaisesRegex(TransportError, "revoked_device"):
            restored.status()
        site.manager = None
        self.assertEqual(site.local_manager().status()["mode"], "management")
        self.assertEqual([row["id"] for row in device.heartbeat()["display"]["events"]], [1])

    def test_local_page_review_rejects_replacement_and_supports_authorized_rollback(self):
        site = ScreenSite(self.root / "review", self.resources)
        self.addCleanup(site.stop)
        credentials = "admin", secrets.token_urlsafe(24)
        site.setup("Local", *credentials, "en", "127.0.0.1", 0)
        installation = site.installation
        baseline = self.resources / "baseline.kiosk-update"
        path = self.root / "controls.kiosk-update"
        current, previous, _ = summary(installation)
        self.assertEqual((current, previous), (BUNDLED_WEB_VERSION, None))
        review = inspect_pages(installation, path)
        self.assertGreater(review.required_bytes, path.stat().st_size)
        self.assertEqual(review.manifest["parts"]["pages"]["requires"], {"server": BRIDGE})
        with self.assertRaisesRegex(UpdateError, "page_selection_changed"):
            install_pages(installation, baseline, review, *credentials)
        self.assertEqual(summary(installation)[0], current)
        version = install_pages(installation, path, review, *credentials)
        selected, previous, expected = summary(installation)
        self.assertEqual((selected, previous), (version, current))
        with self.assertRaisesRegex(UpdateError, "invalid_credentials"):
            rollback_pages(installation, expected, "admin", "wrong")
        self.assertEqual(rollback_pages(installation, expected, *credentials), current)
        with self.assertRaisesRegex(UpdateError, "downgrade_or_same_version"):
            inspect_pages(installation, path)
        with self.assertRaisesRegex(UpdateError, "page_check_failed"):
            inspect_pages(installation, self.root / "removed.kiosk-update")

    def test_refuse_existing_installation(self):
        folder = self.root / "other"
        (folder / "store").mkdir(parents=True)
        with self.assertRaisesRegex(UpdateError, "existing_installation"):
            ScreenSite(folder, self.resources)
