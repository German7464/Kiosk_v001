import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from kiosk.app import create_app
from kiosk.core.credentials import save_admin_password
from tests.browser_client import browser_client


def photo(color="blue", size=(10, 10)):
    stream = io.BytesIO()
    Image.new("RGB", size, color).save(stream, "PNG")
    return io.BytesIO(stream.getvalue()), "photo.png"


def mp3(frame_count=3):
    header = bytes.fromhex("fffb9064")
    return (header + bytes(413)) * frame_count


class EventStoryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.config = {
            "TESTING": True,
            "SECRET_KEY": "story-test-key",
            "BASE_DIR": self.root,
            "INSTANCE_DIR": self.root / "instance",
            "DATABASE_PATH": self.root / "instance" / "test.sqlite",
            "PRIVATE_UPLOAD_DIR": self.root / "instance" / "uploads",
            "STATIC_FOLDER": self.root / "static",
            "PUBLIC_UPLOAD_DIR": self.root / "static" / "uploads",
        }
        self.app = create_app(self.config)
        save_admin_password(self.app, "story-testing-password", setup=True)
        self.client = browser_client(self.app)
        self.assertEqual(self.client.post("/admin/login", data={
            "username": "admin", "password": "story-testing-password",
        }).status_code, 302)

    def create_story(self):
        self.assertEqual(self.client.post("/admin/posts/create", data={
            "title": "Original story",
            "status": "active",
            "story_order": '["new:0","new:1","new:2"]',
            "story_photo_0": photo("red"),
            "story_photo_1": photo("green", (2400, 1200)),
            "story_photo_2": photo("blue"),
            "story_audio": (io.BytesIO(mp3()), "sound.mp3"),
        }).status_code, 302)
        return self.event()

    def event(self):
        return self.client.get("/api/events/1").json["event"]

    def version(self):
        return self.client.get("/api/version").json["content_version"]

    def saved_refs(self):
        with closing(sqlite3.connect(self.config["DATABASE_PATH"])) as connection:
            cover = connection.execute("SELECT image_thumb FROM events WHERE id = 1").fetchone()[0]
            remaining = connection.execute("SELECT image_thumb FROM event_story_slides ORDER BY position")
            return [cover, *(row[0] for row in remaining)]

    def files(self):
        return {
            path.relative_to(self.root): path.read_bytes()
            for key in ("PRIVATE_UPLOAD_DIR", "PUBLIC_UPLOAD_DIR")
            for path in self.config[key].rglob("*") if path.is_file()
        }

    def update(self, event, order, **files):
        return self.client.post("/admin/posts/1/edit", data={
            "title": "Edited story",
            "status": "active",
            "story_version": event["updated_at"],
            "story_order": json.dumps(order),
            **files,
        })

    def test_create_reorder_replace_and_remove_media(self):
        event = self.create_story()
        old_slides = event["story_slides"]
        refs = self.saved_refs()
        self.assertEqual(len(old_slides), 3)
        self.assertEqual(old_slides[0]["image_tv"], event["image_tv"])
        self.assertEqual(set(old_slides[1]), {"image_kiosk", "image_tv", "image_thumb"})
        with self.client.get(old_slides[1]["image_thumb"]) as thumbnail:
            self.assertEqual(thumbnail.status_code, 200)
        with self.client.get(old_slides[1]["image_tv"]) as response:
            with Image.open(io.BytesIO(response.data)) as image:
                self.assertEqual(image.size, (1920, 960))
        with self.client.get(event["story_audio"], headers={"Range": "bytes=0-8"}) as response:
            self.assertEqual(response.status_code, 206)
            self.assertEqual(response.mimetype, "audio/mpeg")
            self.assertEqual(response.data, mp3()[:9])
        self.assertIn(b"data-story-editor", self.client.get("/admin/posts/1/edit").data)
        version = self.version()
        self.assertEqual(self.update(event, [refs[1], "new:1", refs[0]],
                                     story_photo_1=photo("white"),
                                     story_audio=(io.BytesIO(mp3(4)), "new.MP3")).status_code, 302)
        snapshot = self.client.get("/api/display").json
        edited = self.event()
        self.assertEqual(snapshot["content_version"], version + 1)
        self.assertEqual(snapshot["events"], [edited])
        self.assertEqual(self.client.get("/api/events").json["events"], [edited])
        self.assertEqual(edited["image_tv"], old_slides[1]["image_tv"])
        self.assertEqual(edited["story_slides"][2], old_slides[0])
        self.assertEqual(self.client.get(old_slides[2]["image_tv"]).status_code, 404)
        self.assertEqual(self.client.get(event["story_audio"]).status_code, 404)

        self.assertEqual(self.update(edited, [refs[0]], story_remove_audio="1").status_code, 302)
        single = self.event()
        self.assertEqual(single["image_tv"], old_slides[0]["image_tv"])
        self.assertEqual(single["story_slides"], [])
        self.assertIsNone(single["story_audio"])
        self.assertEqual(self.client.get(edited["story_audio"]).status_code, 404)
        self.assertEqual(self.client.post("/admin/posts/1/delete").status_code, 302)
        self.assertFalse(self.files())
        self.assertEqual(self.client.get("/api/events/1").status_code, 404)

    def test_failed_upload_and_database_write_leave_original_story(self):
        event = self.create_story()
        refs = self.saved_refs()
        before = self.files()
        version = self.version()
        order = ["new:0", refs[0]]
        for bad_upload in (
            {"story_photo_0": (io.BytesIO(b"broken"), "bad.jpg")},
            {"story_photo_0": photo(), "story_audio": (io.BytesIO(b"ID3" + bytes(100)), "bad.mp3")},
        ):
            with self.subTest(bad_upload=tuple(bad_upload)):
                self.assertEqual(self.update(event, order, **bad_upload).status_code, 400)
                self.assertEqual(self.files(), before)
        self.app.config["MAX_UPLOAD_FILE_BYTES"] = len(mp3()) - 1
        self.assertEqual(self.update(event, order, story_photo_0=photo(),
                                     story_audio=(io.BytesIO(mp3()), "large.mp3")).status_code, 413)
        self.assertEqual(self.files(), before)
        with patch("kiosk.core.media.increase_content_version", side_effect=sqlite3.OperationalError):
            with self.assertRaises(sqlite3.OperationalError):
                self.update(event, order, story_photo_0=photo())
        self.assertEqual(self.files(), before)
        self.assertEqual(self.event(), event)
        self.assertEqual(self.version(), version)

    def test_hidden_story_withdraws_audio_and_frames_after_restart(self):
        event = self.create_story()
        media = [event["story_audio"], event["story_slides"][1]["image_tv"]]
        self.assertEqual(self.client.post("/admin/posts/1/toggle").status_code, 302)
        anonymous = create_app(self.config).test_client()
        for url in media:
            protected = url.replace("/static/uploads/", "/admin/posts/1/published-media/")
            self.assertEqual(anonymous.get(url, headers={"Range": "bytes=0-8"}).status_code, 404)
            self.assertEqual(anonymous.get(protected).status_code, 302)
            self.assertEqual(self.client.get(protected, buffered=True).status_code, 200)
        self.assertEqual(self.client.post("/admin/posts/1/toggle").status_code, 302)
        self.assertEqual(anonymous.get(media[0], headers={"Range": "bytes=0-8"}, buffered=True).status_code, 206)

    def test_legacy_cover_and_stale_editor(self):
        self.assertEqual(self.client.post("/admin/posts/create", data={
            "title": "Legacy", "status": "active", "event_image": photo(),
        }).status_code, 302)
        legacy = self.event()
        self.assertEqual(legacy["story_slides"], [])
        original_refs = self.saved_refs()
        self.assertEqual(self.update(legacy, [original_refs[0], "new:1"], story_photo_1=photo()).status_code, 302)
        before = self.files()
        stale = self.update(legacy, original_refs)
        self.assertEqual(stale.status_code, 400)
        self.assertIn(b"This post changed", stale.data)
        self.assertEqual(self.files(), before)
        self.assertEqual(len(self.event()["story_slides"]), 2)

        self.assertEqual(self.client.post("/admin/posts/1/edit", data={
            "title": "Legacy edit", "status": "active", "event_image": photo("green"),
        }).status_code, 302)
        changed = self.event()
        self.assertNotEqual(changed["image_tv"], legacy["image_tv"])
        self.assertEqual(len(changed["story_slides"]), 2)
        self.assertEqual(self.client.get(legacy["image_tv"]).status_code, 404)
        self.assertEqual(self.update(changed, [self.saved_refs()[0], "not-owned"]).status_code, 400)
        self.assertEqual(self.event(), changed)

    def test_existing_database_is_extended_without_migrating_legacy_events(self):
        self.assertEqual(self.client.post("/admin/posts/create", data={
            "title": "Pre-upgrade", "event_image": photo(), "status": "active",
        }).status_code, 302)
        event = self.event()
        with closing(sqlite3.connect(self.config["DATABASE_PATH"])) as connection, connection:
            connection.execute("DROP TABLE event_story_slides")
            connection.execute("DROP TABLE event_story_audio")
        old_files, old_version = self.files(), self.version()
        self.client = browser_client(create_app(self.config))
        self.assertEqual(self.event(), event)
        self.assertEqual(self.version(), old_version)
        self.assertEqual(self.files(), old_files)
        for url in ("/kiosk/feed", "/tv", "/static/js/story_player.js", "/api/display"):
            with self.client.get(url) as response:
                self.assertEqual(response.status_code, 200)
