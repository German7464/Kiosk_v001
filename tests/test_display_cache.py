import io
import os
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

from kiosk.database import get_database
from kiosk.display_cache import DisplayCache, Limits, media_urls, signed_pages
from kiosk.display_cache.manifest import MAX_CHUNK, MAX_MEDIA
from kiosk.features.api.pages import BUNDLED_WEB_VERSION, STYLE, metadata
from kiosk.updates.platform import Busy
from kiosk.updates.storage import UpdateError, canonical, load, write
from tests import test_page_bundle


PHOTO = "/static/uploads/events/kiosk/cover.jpg"
THUMB = "/static/uploads/events/thumb/cover.jpg"
SECOND = "/static/uploads/events/tv/next.jpg"
SOUND = "/static/uploads/events/audio/music.mp3"
LOGO = "/static/uploads/icons/venue.png"
OTHER = "/static/uploads/events/tv/other.jpg"


ABORT_DOWNLOAD = """
import os
import sys
from pathlib import Path
from kiosk.display_cache import DisplayCache, signed_pages
from kiosk.features.api.pages import BUNDLED_WEB_VERSION
from kiosk.updates.storage import load

root = Path(sys.argv[1])
manifest = load(root.parent / "incoming.json")
verify = signed_pages(load(root.parent / "keys.json"), {"server": BUNDLED_WEB_VERSION})
binding = {name: manifest[name] for name in ("server_id", "device_id", "screen")}
cache = DisplayCache(root, **binding, verify_pages=verify)

def fetch(key, start, count):
    if start:
        os._exit(47)
    return b"y" * count

cache.apply(manifest, fetch)
"""


@unittest.skipUnless(os.name == "nt", "Windows CNG verifies the signed page fixtures")
class DisplayCacheFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pages = test_page_bundle.PageInstallTests()
        cls.addClassCleanup(pages.doClassCleanups)
        pages.setUpClass()
        cls.addClassCleanup(pages.doCleanups)
        pages.setUp()
        cls.packages = {16: pages.candidate(16).read_bytes(), 17: pages.candidate(17, "ru/tv.html").read_bytes()}
        cls.keys = pages.fixture.keys
        with pages.app.app_context():
            db = get_database()
            with db:
                db.execute("UPDATE settings SET value=? WHERE key='site_icon'", (LOGO,))
                for number in (1, 2):
                    db.execute("INSERT INTO tags VALUES (?,?,'stamp','stamp')", (number, f"Label {number}"))
                    db.execute("INSERT INTO events(id,title,status,created_at,updated_at) VALUES (?,?,'active','a','a')",
                               (number, f"Item {number}"))
                    db.execute("INSERT INTO event_tags VALUES (?,?)", (number, number))
                db.execute("UPDATE events SET image_kiosk=?, image_thumb=? WHERE id=1", (PHOTO, THUMB))
                db.execute("UPDATE events SET image_tv=? WHERE id=2", (OTHER,))
                db.execute("INSERT INTO event_story_slides VALUES (1,1,NULL,NULL,?,NULL)", (SECOND,))
                db.execute("INSERT INTO event_story_audio VALUES (1,?)", (SOUND,))
                frames = [{"duration": 4000, "caption": "First"}, {"duration": 5000, "caption": "Next"}]
                db.execute("INSERT INTO post_presentation VALUES (1,3,'story',?,NULL)", (canonical(frames).decode(),))
        with pages.app.test_client().get("/api/display?screen=tv&include=settings") as response:
            if response.status_code != 200:
                raise RuntimeError("Display fixture failed")
            cls.display = response.json

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "screen"
        self.binding = {"server_id": "1" * 32, "device_id": "2" * 32, "screen": "tv"}
        self.verify = Mock(wraps=signed_pages(self.keys, {"server": BUNDLED_WEB_VERSION}))
        self.cache = self.open()
        self.payload = {}
        self.ranges = []
        self.assets = {PHOTO: b"cover", THUMB: b"small", SECOND: b"next", SOUND: b"sound", LOGO: b"logo", OTHER: b"other"}
        self.first = self.manifest(1)

    def open(self, **options):
        return DisplayCache(self.root, **self.binding, verify_pages=options.pop("verify_pages", self.verify), **options)

    def store(self, data):
        info = metadata(data)
        self.payload[info["sha256"]] = data
        return info

    def manifest(self, generation, *, pages=16, hide=False, version=None):
        display = deepcopy(self.display)
        display["content_version"] = version or generation
        display["settings"]["content_version"] = str(display["content_version"])
        if hide:
            display["events"] = display["events"][1:]
            display["tags"] = display["tags"][1:]
        return {**self.binding, "generation": generation, "web_version": f"1.0.0-light.{pages}",
                "display": display, "pages": self.store(self.packages[pages]),
                "media": {url: self.store(self.assets[url]) for url in media_urls(display)}}

    def fetch(self, key, start, length):
        self.assertTrue(0 < length <= MAX_CHUNK)
        self.ranges.append((key, start, length))
        return self.payload[key][start:start + length]


class DisplayCacheTests(DisplayCacheFixture):
    def test_long_local_profile_fits_the_manifest_and_atomic_write_on_windows(self):
        length = len(str(self.root).encode("utf-16-le")) // 2
        if length < 174:
            self.root = self.root / ("p" * (174 - length))
        self.assertTrue(self.open().apply(self.first, self.fetch).applied)
        self.assertEqual(self.open().current().display, self.first["display"])
        self.assertEqual(list(self.root.glob(".pending.*")), [])

    def test_signed_pages_cold_replay_and_independent_changes(self):
        self.assertIsNone(self.cache.current())
        initial = self.cache.apply(self.first, self.fetch)
        self.assertTrue(initial.applied)
        self.assertEqual(len(self.ranges), len(self.assets) + 1)
        self.assertEqual(media_urls(initial.display), set(self.assets))
        for url, expected in self.assets.items():
            self.assertEqual(initial.media(url).read_bytes(), expected)
        self.assertEqual(initial.display["events"][0]["story_slides"][1]["caption"], "Next")
        for document in ("ru/tv.html", "de/feed.html", "en/home.html"):
            self.assertIn(b"data-portable-display", initial.page(document))
        for name in ("web.json", "../ru/tv.html", "static/uploads/events/tv/next.jpg"):
            with self.assertRaises(KeyError):
                initial.page(name)
        self.verify.reset_mock()
        cold = self.open().current()
        self.verify.assert_called_once_with(self.packages[16], self.first["web_version"])
        self.assertEqual(cold.display, self.first["display"])
        self.assertEqual(cold.version["web_version"], self.first["web_version"])
        self.assertEqual(cold.version["appearance"], self.first["display"]["appearance"])
        self.ranges.clear()
        update = self.manifest(2)
        update["display"]["events"][0]["story_slides"][0]["caption"] = "New"
        update["display"]["settings"]["site_title"] = "Local display"
        saved = self.open().apply(update, self.fetch)
        self.assertEqual(saved.display, update["display"])
        self.assertEqual(self.ranges, [])
        pages = {**update, "generation": 3, "web_version": "1.0.0-light.17", "pages": self.store(self.packages[17])}
        changed = self.cache.apply(pages, self.fetch)
        self.assertEqual(self.ranges, [(pages["pages"]["sha256"], 0, pages["pages"]["size"])])
        self.assertEqual(changed.generation, 3)
        self.assertEqual(changed.version["content_version"], 2)
        self.assertIn(b"17px", changed.page(STYLE))
        self.assertTrue(changed.page("ru/tv.html").endswith(b" "))
        self.assertEqual(self.open().current().display, update["display"])
        self.assertEqual(changed.display, update["display"])

    def test_resumes_bounded_ranges_after_failure_and_cancellation(self):
        active = self.cache.apply(self.first, self.fetch)
        self.ranges.clear()
        self.assets[OTHER] = b"A" * 19
        updated = self.manifest(2)
        key = updated["media"][OTHER]["sha256"]
        limited = self.open(limits=Limits(chunk_size=5))

        def disconnected(identity, start, count):
            self.assertEqual(active.media(OTHER).read_bytes(), b"other")
            self.assertFalse(active.applied)
            if start == 5:
                raise ConnectionError
            return self.fetch(identity, start, count)

        with self.assertRaises(ConnectionError):
            limited.apply(updated, disconnected)
        self.assertEqual(self.open().current().generation, 1)
        with self.assertRaisesRegex(UpdateError, "transfer_cancelled"):
            limited.apply(updated, self.fetch, cancelled=lambda: len(self.ranges) == 2)
        progress = []
        loaded = self.open(limits=Limits(chunk_size=5)).apply(
            updated, self.fetch, progress=lambda done, total: progress.append((done, total)))
        self.assertEqual(self.ranges, [(key, 0, 5), (key, 5, 5), (key, 10, 5), (key, 15, 4)])
        self.assertEqual(progress, [(0, 9), (5, 9), (9, 9)])
        self.assertEqual(loaded.media(OTHER).read_bytes(), self.assets[OTHER])

    def test_process_exit_preserves_cold_start_and_resumes_without_duplicate_media(self):
        self.cache.apply(self.first, self.fetch)
        self.ranges.clear()
        self.assets[SOUND] = b"y" * (MAX_CHUNK + 417)
        updated = self.manifest(2)
        write(self.root.parent / "incoming.json", updated)
        write(self.root.parent / "keys.json", self.keys)
        stopped = subprocess.run([sys.executable, "-B", "-c", ABORT_DOWNLOAD, str(self.root)], timeout=15)
        self.assertEqual(stopped.returncode, 47)
        self.assertEqual(self.open().current().media(SOUND).read_bytes(), b"sound")
        resume = self.open().apply(updated, self.fetch)
        self.assertEqual(self.ranges, [(updated["media"][SOUND]["sha256"], MAX_CHUNK, 417)])
        self.assertEqual(resume.media(SOUND).read_bytes(), self.assets[SOUND])

    def test_withdrawal_survives_interruption_corruption_republication_and_replay(self):
        stale = self.cache.apply(self.first, self.fetch)
        original_version = stale.version["content_version"]
        updated = self.manifest(2, pages=17, hide=True)
        with self.assertRaises(ConnectionError):
            self.cache.apply(updated, Mock(side_effect=ConnectionError))
        with self.assertRaisesRegex(UpdateError, "inactive_snapshot"):
            stale.media(SOUND)
        fallback = self.open().current()
        self.assertEqual(fallback.generation, 1)
        self.assertFalse(fallback.applied)
        self.assertEqual([event["id"] for event in fallback.display["events"]], [2])
        self.assertEqual([tag["id"] for tag in fallback.display["tags"]], [2])
        self.assertNotEqual(fallback.version["content_version"], original_version)
        self.assertEqual(fallback.version["content_version"], fallback.display["content_version"])
        for url in (PHOTO, SOUND, THUMB, SECOND):
            with self.assertRaises(KeyError):
                fallback.media(url)
        with self.assertRaisesRegex(UpdateError, "stale_display_manifest"):
            self.cache.apply(self.first, self.fetch)
        with self.assertRaisesRegex(UpdateError, "stale_display_manifest"):
            self.cache.apply(self.manifest(2), self.fetch)
        fallback_display = fallback.display
        self.cache.apply(updated, self.fetch)
        page = self.root / (updated["pages"]["sha256"] + ".blob")
        page.write_bytes(b"damage")
        recovery = self.open().current()
        self.assertEqual(recovery.generation, 1)
        self.assertFalse(recovery.applied)
        self.assertEqual(recovery.display, fallback_display)
        with self.assertRaises(ConnectionError):
            self.cache.apply(self.manifest(3, pages=17), Mock(side_effect=ConnectionError))
        self.assertEqual([event["id"] for event in self.open().current().display["events"]], [2])

    def test_corrupt_media_and_interrupted_pointer_retain_the_verified_predecessor(self):
        self.cache.apply(self.first, self.fetch)
        self.assets[SOUND] = b"new sound"
        next_set = self.manifest(2)
        original = self.cache._select

        def interrupted(state):
            if len(state["slots"]) == 2:
                raise OSError("interrupted")
            original(state)

        with patch.object(self.cache, "_select", side_effect=interrupted), self.assertRaises(OSError):
            self.cache.apply(next_set, self.fetch)
        self.assertEqual(self.open().current().media(SOUND).read_bytes(), b"sound")
        activated = self.cache.apply(next_set, self.fetch)
        activated.media(SOUND).write_bytes(b"bad sound")
        self.assertEqual(self.open().current().media(SOUND).read_bytes(), b"sound")
        self.ranges.clear()
        repaired = self.open().apply(next_set, self.fetch)
        self.assertEqual(repaired.media(SOUND).read_bytes(), self.assets[SOUND])
        self.assertEqual(self.ranges, [(next_set["media"][SOUND]["sha256"], 0, 9)])
        selected = load(self.cache.selection)["state"]["slots"][0]["id"]
        (self.root / (selected + ".json")).write_bytes(b"{}")
        self.assertEqual(self.open().current().generation, 1)
        self.cache.selection.write_bytes(b"{}")
        with self.assertRaisesRegex(UpdateError, "invalid_cache_selection"):
            self.open().current()

    def test_storage_and_response_limits_preserve_the_old_set(self):
        self.cache.apply(self.first, self.fetch)
        self.assets[SOUND] = b"new sound"
        next_set = self.manifest(2)
        with self.assertRaisesRegex(UpdateError, "cache_limit_exceeded"):
            self.open(limits=Limits(total_bytes=10)).apply(next_set, self.fail)
        with patch("kiosk.updates.package.shutil.disk_usage") as usage, self.assertRaisesRegex(
                UpdateError, "insufficient_disk_space"):
            usage.return_value.free = 1
            self.open().apply(next_set, self.fail)
        for data, error in ((b"", "invalid_download_range"), (b"x" * 10, "invalid_download_range"),
                            (b"x" * 9, "download_hash_mismatch")):
            with self.subTest(data=data), self.assertRaisesRegex(UpdateError, error):
                self.open().apply(next_set, lambda *_: data)
            self.assertEqual(self.open().current().generation, 1)
        self.assertEqual(self.cache.apply(next_set, self.fetch).generation, 2)

    def test_unchanged_contact_needs_no_write_and_new_sets_are_pruned_by_digest(self):
        self.assets[OTHER] = self.assets[PHOTO]
        first = self.manifest(1)
        initial = self.cache.apply(first, self.fetch)
        self.assertEqual(initial.media(OTHER), initial.media(PHOTO))
        self.assertEqual(len(self.ranges), len(self.assets))
        self.ranges.clear()
        with patch("kiosk.display_cache.cache.write", side_effect=AssertionError), patch(
                "kiosk.display_cache.cache.ensure_space", side_effect=AssertionError):
            self.assertTrue(self.open().apply(first, self.fetch).applied)
        self.assertEqual(self.ranges, [])
        unused = initial.media(SOUND)
        self.assets[SOUND] = b"another sound"
        self.cache.apply(self.manifest(2), self.fetch)
        self.assertTrue(unused.is_file())
        self.cache.apply(self.manifest(3), self.fetch)
        self.assertFalse(unused.exists())
        self.assertEqual(len(list(self.root.glob("*.blob"))), len(self.assets))
        self.assertEqual(len(list(self.root.glob("*.json"))), 3)

    def test_rejects_malformed_manifest_and_unlisted_or_private_urls_before_fetch(self):
        self.cache.apply(self.first, self.fetch)
        self.ranges.clear()
        for name, value in (("screen", "kiosk"), ("device_id", "8" * 32), ("server_id", "9" * 32),
                            ("generation", True), ("web_version", "../"), ("media", {})):
            with self.subTest(name=name), self.assertRaises(UpdateError):
                self.cache.apply({**self.manifest(2), name: value}, self.fetch)
        for url in ("https://unknown.invalid/logo.png", "/static/uploads/events/tv/../next.jpg",
                    "/static/uploads/original/events/next.jpg", "/static/uploads/events/tv/next.jpg?raw"):
            with self.subTest(url=url), self.assertRaisesRegex(UpdateError, "invalid_media_url"):
                updated = self.manifest(2)
                updated["display"]["events"][0]["story_slides"][1]["image_tv"] = url
                self.cache.apply(updated, self.fetch)
        for size in (0, -1, True, MAX_MEDIA + 1):
            with self.subTest(size=size), self.assertRaisesRegex(UpdateError, "invalid_object"):
                updated = self.manifest(2)
                updated["media"][PHOTO]["size"] = size
                self.cache.apply(updated, self.fetch)
        updated = self.manifest(2)
        updated["display"]["events"][0]["status"] = "hidden"
        with self.assertRaisesRegex(UpdateError, "invalid_display_event"):
            self.cache.apply(updated, self.fetch)
        self.assertEqual(self.ranges, [])
        self.assertTrue(self.open().current().applied)

    def test_trust_is_required_on_activation_and_restart(self):
        with self.assertRaisesRegex(UpdateError, "missing_page_verifier"):
            self.open(verify_pages=None)
        self.cache.apply(self.first, self.fetch)
        self.assertIsNone(self.open(verify_pages=lambda *_: False).current())
        self.assertIsNone(self.open(verify_pages=Mock(side_effect=UpdateError("untrusted_signing_key"))).current())
        self.assertIsNone(self.open(verify_pages=signed_pages(self.keys, {})).current())
        package = self.packages[17]
        with ZipFile(io.BytesIO(package)) as archive:
            signature = archive.read("manifest.sig")
            unsigned = archive.read("parts/pages")
        damaged = package.replace(signature, b"x" * len(signature))
        self.assertNotEqual(damaged, package)
        for generation, data in enumerate((damaged, unsigned, self.packages[16]), 2):
            with self.subTest(generation=generation), self.assertRaises(UpdateError):
                updated = self.manifest(generation, pages=17)
                updated["pages"] = self.store(data)
                self.cache.apply(updated, self.fetch)
            self.assertEqual(self.open().current().generation, 1)

    def test_one_writer_and_revocation_during_transfer_invalidates_live_and_cold_reads(self):
        active = self.cache.apply(self.first, self.fetch)
        updated = self.manifest(2, pages=17)

        def revoked_during_transfer(*args):
            with self.assertRaises(Busy):
                self.open().apply(updated, self.fail)
            self.open().revoke()
            return self.fetch(*args)

        with self.assertRaisesRegex(UpdateError, "inactive_snapshot|device_revoked"):
            self.cache.apply(updated, revoked_during_transfer)
        self.assertIsNone(self.open().current())
        self.cache.revoke()
        for action in (lambda: active.display, lambda: active.version, lambda: active.page(STYLE), lambda: active.media(LOGO)):
            with self.assertRaisesRegex(UpdateError, "inactive_snapshot"):
                action()
        with self.assertRaisesRegex(UpdateError, "device_revoked"):
            self.open().apply(self.manifest(3), self.fail)
