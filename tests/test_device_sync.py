import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from kiosk.app import create_app
from kiosk.database import get_database, increase_content_version
from kiosk.display_cache import DisplayCache, signed_pages
from kiosk.display_cache.manifest import MAX_CHUNK
from kiosk.features.api.pages import BUNDLED_WEB_VERSION, build_pages
from kiosk.features.devices.sync import DeviceSync, SyncError
from kiosk.updates.bundle import BRIDGE
from kiosk.updates.page_install import page_state, save_page_state
from kiosk.updates.storage import Installation, UpdateError, canonical, digest, write
from tests import test_update_bundle
from tools import build_bundle


@unittest.skipUnless(os.name == "nt", "Windows CNG verifies signed display packages")
class DeviceSyncTests(unittest.TestCase):
    tv = "a" * 32
    kiosk = "b" * 32
    owner = "c" * 32
    photo = "/static/uploads/events/tv/first.jpg"
    other = "/static/uploads/events/kiosk/second.jpg"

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
        write(self.root / "update-trust.json", self.fixture.keys)
        self.site.commit({**self.fixture.site.active(), "schema": 2, "version": "1.0.0-light.16"})
        data = self.site.data(self.site.active()["slot"])
        self.static = data / "kiosk/static"
        self.app = create_app({
            "TESTING": True, "DATA_SCHEMA": 2, "DEVICE_STORAGE": True, "INSTALL_DIR": self.root,
            "BASE_DIR": data, "INSTANCE_DIR": data / "instance", "DATABASE_PATH": data / "instance/kiosk.sqlite",
            "PRIVATE_UPLOAD_DIR": data / "instance/uploads", "PUBLIC_UPLOAD_DIR": self.static / "uploads",
            "STATIC_FOLDER": self.static,
        })
        self.enterContext(self.app.app_context())
        self.db = get_database()
        with self.db:
            self.db.execute("UPDATE site_identity SET name='Lab', public_key=randomblob(32)")
            self.db.execute("INSERT INTO users VALUES (1, 'fixture', 'fixture', 'now', 'now')")
            self.db.executemany(
                """INSERT INTO devices VALUES (?, 'Fixture', 'windows', randomblob(32), ?, 'en', 60, 1, 0, ?, NULL)""",
                [(self.tv, "tv", 0), (self.kiosk, "kiosk", 0), (self.owner, "management", 1)],
            )
            for number, url in enumerate((self.photo, self.other), 1):
                path = self.path(url)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(bytes([number]) * (20 + number))
                self.db.execute(
                    """INSERT INTO events (id, title, status, image_tv, created_at, updated_at)
                       VALUES (?, ?, 'active', ?, 'now', 'now')""", (number, f"Post {number}", url),
                )
                self.db.execute("INSERT INTO tags VALUES (?, ?, 'now', 'now')", (number, f"Tag {number}"))
                self.db.execute("INSERT INTO event_tags VALUES (?, ?)", (number, number))
        self.baseline = self.bundle(BUNDLED_WEB_VERSION)
        self.service = DeviceSync(self.site, self.baseline)

    def path(self, url):
        return self.static / url.removeprefix("/static/")

    def bundle(self, version, controls=None):
        archive = self.root / (version + ".zip")
        target = self.root / (version + ".kiosk-update")
        build_pages(self.app, archive, version, controls)
        spec = {"pages": {"path": archive, "version": version, "requires": {"server": BRIDGE}}}
        manifest = build_bundle.prepare(spec, self.fixture.key)
        build_bundle.pack(spec, manifest, self.fixture.sign(canonical(manifest)), self.fixture.keys, target)
        return target

    def target(self):
        with self.db:
            self.db.executemany("INSERT INTO post_access VALUES (?, 1, ?, 1)", [(1, 0), (2, 1)])
            self.db.executemany("INSERT INTO post_recipients VALUES (?, 1, ?)", [(1, self.tv), (2, self.kiosk)])

    def test_legacy_projection_restart_and_caption_only_change(self):
        with self.db:
            self.db.execute("INSERT INTO post_presentation VALUES (2, 1, 'post', '[]', NULL)")
        expected = self.app.test_client().get("/api/display?screen=tv&include=settings").get_json()
        with patch("kiosk.features.devices.sync.digest", wraps=digest) as hashing:
            first = self.service.heartbeat(self.tv)
            self.assertEqual(first["display"], expected)
            self.assertEqual(first["generation"], 1)
            self.assertEqual(first["web_version"], BUNDLED_WEB_VERSION)
            self.assertEqual(set(first["media"]), {self.photo})
            saved = self.db.total_changes
            same = self.service.heartbeat(self.tv, 1)
            self.assertEqual(same, {"server_id": first["server_id"], "device_id": self.tv, "generation": 1,
                                    "unchanged": True})
            self.service = DeviceSync(self.site, self.baseline)
            self.assertEqual(self.service.heartbeat(self.tv), first)
            self.assertEqual(self.db.total_changes, saved)
            with self.db:
                self.db.execute("UPDATE events SET title='Edited' WHERE id=1")
                increase_content_version(self.db)
            second = self.service.heartbeat(self.tv, 1)
            self.assertEqual(second["generation"], 2)
            self.assertEqual(second["display"]["content_version"], 2)
            self.assertEqual(second["media"], first["media"])
            hashing.assert_called_once_with(self.path(self.photo))
        cache = DisplayCache(self.root / "cache", server_id=first["server_id"], device_id=self.tv, screen="tv",
                             verify_pages=signed_pages(self.fixture.keys, {"server": self.site.active()["version"]}))
        applied = cache.apply(second, lambda *args: self.service.fetch(self.tv, 2, *args))
        self.assertEqual(applied.display, second["display"])
        self.assertEqual(applied.media(self.photo).read_bytes(), self.path(self.photo).read_bytes())
        with self.db:
            self.db.execute("UPDATE events SET title='Edited again' WHERE id=1")
            increase_content_version(self.db)
        third = self.service.heartbeat(self.tv, 2)
        self.assertEqual(cache.apply(third, lambda *args: self.fail("unexpected download")).display, third["display"])

    def test_only_current_recipients_receive_media_tags_and_revisions(self):
        self.target()
        first = self.service.heartbeat(self.tv)
        self.assertEqual([tag["name"] for tag in first["display"]["tags"]], ["Tag 1"])
        self.assertEqual(set(first["media"]), {self.photo})
        second = self.service.heartbeat(self.kiosk)
        self.assertEqual(set(second["media"]), {self.other})
        photo = first["media"][self.photo]["sha256"]
        with self.assertRaisesRegex(SyncError, "unknown_object"):
            self.service.fetch(self.kiosk, 1, photo, 0, 1)
        with self.db:
            self.db.execute("UPDATE post_access SET version=2 WHERE event_id=1")
        with self.assertRaisesRegex(SyncError, "stale_generation"):
            self.service.fetch(self.tv, 1, photo, 0, 1)
        self.assertEqual(self.service.heartbeat(self.tv, 1)["display"]["events"], [])
        with self.db:
            self.db.execute("INSERT INTO post_recipients VALUES (1, 2, ?)", (self.tv,))
        self.assertEqual(self.service.heartbeat(self.tv)["generation"], 3)
        with self.db:
            self.db.execute("UPDATE events SET status='hidden' WHERE id=1")
        with self.assertRaisesRegex(SyncError, "stale_generation"):
            self.service.fetch(self.tv, 3, photo, 0, 1)
        self.assertFalse(self.service.heartbeat(self.tv)["media"])

    def test_empty_target_map_and_revocation_fail_closed(self):
        for mode in ("targeted", "restricted"):
            with self.db:
                self.db.execute("INSERT OR REPLACE INTO settings VALUES ('access_mode', ?, 'now')", (mode,))
            result = self.service.heartbeat(self.tv)
            self.assertEqual((result["display"]["events"], result["display"]["tags"], result["media"]), ([], [], {}))
        with self.db:
            self.db.execute("UPDATE devices SET revoked_at=10 WHERE id=?", (self.tv,))
        for device in (self.owner, "e" * 32, "malformed"):
            with self.assertRaisesRegex(SyncError, "device_denied"):
                self.service.heartbeat(device)
        with self.assertRaisesRegex(SyncError, "revoked_device"):
            self.service.heartbeat(self.tv)
        with self.assertRaisesRegex(SyncError, "revoked_device"):
            self.service.fetch(self.tv, result["generation"], result["pages"]["sha256"], 0, 1)

    def test_ranges_modified_files_and_untrusted_paths(self):
        media = self.service.heartbeat(self.tv)["media"][self.photo]
        sha = media["sha256"]
        for offset, length in ((-1, 1), (0, 0), (True, 1), (0, False), (20, 2), (0, MAX_CHUNK + 1)):
            with self.assertRaisesRegex(SyncError, "invalid_range"):
                self.service.fetch(self.tv, 1, sha, offset, length)
        with self.assertRaisesRegex(SyncError, "unknown_object"):
            self.service.fetch(self.tv, 1, "../instance/kiosk.sqlite", 0, 1)
        self.assertEqual(self.service.fetch(self.tv, 1, sha, 10, 11), bytes([1]) * 11)
        self.path(self.photo).write_bytes(b"replaced")
        with self.assertRaisesRegex(SyncError, "stale_generation"):
            self.service.fetch(self.tv, 1, sha, 0, 1)
        self.assertNotEqual(self.service.heartbeat(self.tv)["media"][self.photo], media)
        with self.db:
            self.db.execute("UPDATE events SET image_tv='instance/uploads/original/events/secret.jpg' WHERE id=1")
        with self.assertRaisesRegex(SyncError, "sync_unavailable"):
            self.service.heartbeat(self.tv)

    def test_page_change_rollback_and_invalid_baseline(self):
        before = self.service.heartbeat(self.tv)
        version = "1.0.0-light.19"
        path = self.bundle(version, b":root{--display-controls-ready:1}body{margin:0}")
        directory = self.site.state / "pages"
        directory.mkdir()
        key = digest(path)
        path.rename(directory / (key + ".kiosk-update"))
        pointer = directory / "current.json"
        write(pointer, {"current": key, "previous": None, "highest": version})
        with self.assertRaisesRegex(SyncError, "stale_generation"):
            self.service.fetch(self.tv, 1, before["pages"]["sha256"], 0, 1)
        after = self.service.heartbeat(self.tv, 1)
        self.assertEqual((after["web_version"], after["generation"], after["pages"]["sha256"]), (version, 2, key))
        write(pointer, {"current": None, "previous": None, "highest": version})
        self.assertEqual(self.service.heartbeat(self.tv, 2), {**before, "generation": 3})
        self.baseline.write_bytes(b"not signed")
        with self.assertRaisesRegex(SyncError, "sync_unavailable"):
            self.service.heartbeat(self.tv)

    def test_running_server_detects_corrupt_web_files_and_falls_back_without_losing_the_version_floor(self):
        directory = self.site.state / "pages"
        directory.mkdir()
        releases = []
        for version in ("1.0.0-light.19", "1.0.0-light.20"):
            path = self.bundle(version, b":root{--display-controls-ready:1;--axis-desktop-contract:2;--axis-desktop-guide:resume;}")
            releases.append(path.rename(directory / (digest(path) + ".kiosk-update")))
        previous, current = releases
        pointer = directory / "current.json"
        write(pointer, {"current": current.stem, "previous": previous.stem, "highest": version})
        original = digest(pointer)
        first = self.service.heartbeat(self.tv)
        self.assertEqual(first["pages"]["sha256"], current.stem)
        data = current.read_bytes()
        current.write_bytes(bytes(len(data)))
        with self.assertRaisesRegex(SyncError, "stale_generation"):
            self.service.fetch(self.tv, first["generation"], current.stem, 0, 1)
        fallback = self.service.heartbeat(self.tv, first["generation"])
        self.assertEqual(fallback["pages"]["sha256"], previous.stem)
        self.assertEqual(fallback["display"], first["display"])
        with self.db:
            self.db.execute("INSERT INTO settings VALUES (?, ?, 'now')", ("software_pages." + self.tv, "1.0.0-light.19"))
        previous.unlink()
        with self.assertRaisesRegex(SyncError, "sync_unavailable"):
            self.service.heartbeat(self.tv, fallback["generation"])
        self.assertEqual(self.service.heartbeat(self.kiosk)["web_version"], BUNDLED_WEB_VERSION)
        current.write_bytes(data)
        restored = self.service.heartbeat(self.tv, fallback["generation"])
        self.assertEqual(restored["pages"]["sha256"], current.stem)
        self.assertEqual(digest(pointer), original)

    def test_shared_bandwidth_and_concurrency_limits(self):
        now = [0]
        self.path(self.photo).write_bytes(b"x" * MAX_CHUNK)
        service = DeviceSync(self.site, self.baseline, bytes_per_second=MAX_CHUNK, max_transfers=1, clock=lambda: now[0])
        sha = service.heartbeat(self.tv)["media"][self.photo]["sha256"]
        service.heartbeat(self.kiosk)
        service.fetch(self.tv, 1, sha, 0, MAX_CHUNK)
        with self.assertRaisesRegex(SyncError, "rate_limited") as error:
            service.fetch(self.kiosk, 1, sha, 0, 1)
        self.assertEqual((error.exception.status, error.exception.retry_after), (429, 1))
        now[0] += 1
        self.assertEqual(service.fetch(self.kiosk, 1, sha, 0, 1), b"x")
        with service._slots:
            with self.assertRaisesRegex(SyncError, "busy"):
                service.fetch(self.tv, 1, sha, 0, 1)

    def test_bad_selection_copies_keep_only_verified_and_compatible_pages_available(self):
        root = self.site.state / "pages"
        root.mkdir()
        version = "1.0.0-light.20"
        path = self.bundle(version, b":root{--display-controls-ready:1;--axis-desktop-contract:2;}")
        identity = digest(path)
        path.rename(root / (identity + ".kiosk-update"))
        selected = {"current": identity, "previous": None, "highest": version}
        save_page_state(self.site, selected)
        first = self.service.heartbeat(self.tv)
        self.assertEqual(first["web_version"], version)
        (root / "current.json").write_bytes(b"bad")
        self.assertEqual(self.service.heartbeat(self.tv)["pages"], first["pages"])
        with self.db:
            self.db.execute("INSERT INTO settings VALUES (?, ?, 'now')", ("software_pages." + self.tv, version))
        (root / "selection.json").write_bytes(b"bad")
        with self.assertRaisesRegex(UpdateError, "invalid_page_selection"):
            page_state(self.site)
        with self.assertRaisesRegex(SyncError, "sync_unavailable"):
            self.service.heartbeat(self.tv)
        fallback = self.service.heartbeat(self.kiosk)
        self.assertEqual(fallback["web_version"], BUNDLED_WEB_VERSION)
        self.assertEqual(fallback["pages"]["sha256"], digest(self.baseline))
        active = self.site.active()
        self.site.commit({**active, "version": "1.0.0-light.14"})
        with self.assertRaisesRegex(SyncError, "sync_unavailable"):
            self.service.heartbeat(self.kiosk)
        self.site.commit(active)
        self.baseline.write_bytes(b"damaged")
        with self.assertRaisesRegex(SyncError, "sync_unavailable"):
            self.service.heartbeat(self.kiosk)
        save_page_state(self.site, selected)
        self.assertEqual(self.service.heartbeat(self.tv)["pages"], first["pages"])

    def test_simultaneous_reports_publish_one_revision(self):
        def report(_):
            with self.app.app_context():
                return self.service.heartbeat(self.tv)

        with ThreadPoolExecutor(max_workers=4) as threads:
            results = list(threads.map(report, range(4)))
        self.assertTrue(all(result == results[0] and result["generation"] == 1 for result in results))

    def test_revocation_during_preparation_cannot_publish_grant(self):
        def withdraw(path):
            with self.db:
                self.db.execute("UPDATE devices SET revoked_at=1 WHERE id=? AND revoked_at IS NULL", (self.tv,))
            return digest(path)

        with patch("kiosk.features.devices.sync.digest", side_effect=withdraw):
            with self.assertRaisesRegex(SyncError, "revoked_device"):
                self.service.heartbeat(self.tv)
        self.assertIsNone(self.db.execute("SELECT 1 FROM settings WHERE key LIKE 'device_sync.%'").fetchone())

    def test_two_independent_caches_catch_up_after_restart_without_retransferring_story(self):
        audio = "/static/uploads/events/audio/music.mp3"
        self.path(audio).parent.mkdir(parents=True, exist_ok=True)
        self.path(audio).write_bytes(b"fixture music")
        with self.db:
            self.db.execute("INSERT INTO event_story_audio VALUES (1, ?)", (audio,))
            self.db.execute("INSERT INTO event_story_slides (event_id, position, image_tv) VALUES (1, 1, ?)", (self.other,))
            self.db.execute("INSERT INTO post_presentation VALUES (1, 3, 'story', ?, NULL)",
                            ('[{"duration":4000,"caption":"Before"},{"duration":8000}]',))
            self.db.execute("INSERT INTO post_access VALUES (1, 1, 0, 1)")
            self.db.executemany("INSERT INTO post_recipients VALUES (1, 1, ?)", [(self.tv,), (self.kiosk,)])
        verify = signed_pages(self.fixture.keys, {"server": self.site.active()["version"]})
        site = self.db.execute("SELECT server_id FROM site_identity").fetchone()[0]

        def cache(device):
            return DisplayCache(self.root / device, device_id=device, server_id=site,
                                screen="tv" if device == self.tv else "kiosk", verify_pages=verify)

        for device in (self.tv, self.kiosk):
            manifest = self.service.heartbeat(device)
            self.assertEqual(set(manifest["media"]), {self.photo, self.other, audio})
            cache(device).apply(manifest, lambda *args: self.service.fetch(device, 1, *args))
        with self.db:
            self.db.execute("UPDATE post_presentation SET frames=replace(frames, 'Before', 'After')")
            increase_content_version(self.db)
        self.service = DeviceSync(self.site, self.baseline)
        for device in (self.tv, self.kiosk):
            self.assertEqual(cache(device).current().display["events"][0]["story_slides"][0]["caption"], "Before")
            latest = self.service.heartbeat(device, 1)
            updated = cache(device).apply(latest, lambda *args: self.fail("unexpected story download"))
            self.assertEqual(updated.display["events"][0]["story_slides"][0]["caption"], "After")
