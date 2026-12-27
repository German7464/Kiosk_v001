import io
import json
import tempfile
import unittest
from pathlib import Path
from sqlite3 import OperationalError
from unittest.mock import patch

from PIL import Image

from kiosk.app import create_app
from kiosk.core.credentials import save_admin_password
from kiosk.database import get_database
from kiosk.features.admin.drafts import DEFAULT_FRAME
from tests.browser_client import browser_client
from tests.test_event_stories import mp3


def image(width=320, height=160):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), "teal").save(buffer, "PNG")
    return buffer.getvalue()


class PostEditorTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.config = {
            "TESTING": True, "BASE_DIR": root, "INSTANCE_DIR": root / "instance",
            "DATABASE_PATH": root / "instance/kiosk.sqlite", "PRIVATE_UPLOAD_DIR": root / "instance/uploads",
            "PUBLIC_UPLOAD_DIR": root / "static/uploads", "STATIC_FOLDER": root / "static", "SECRET_KEY": "test-editor",
        }
        self.app = create_app(self.config)
        save_admin_password(self.app, "test-editor-password", setup=True)
        self.sign_in()

    def sign_in(self):
        self.client = browser_client(self.app)
        self.client.post("/admin/login", data={"username": "admin", "password": "test-editor-password"})

    def state(self, post_id=0):
        from html.parser import HTMLParser

        class EditorParser(HTMLParser):
            def handle_starttag(self, tag, attrs):
                attributes = dict(attrs)
                if tag == "form" and "data-story-editor" in attributes:
                    self.editor = json.loads(attributes["data-state"])
                    self.form = attributes
                if tag == "button" and "data-publish-button" in attributes:
                    self.publish = attributes

        parser = EditorParser()
        page = self.client.get(f"/admin/posts/{post_id}/edit" if post_id else "/admin/posts/create")
        self.assertEqual(page.status_code, 200)
        parser.feed(page.text)
        self.assertIn("inert", parser.form)
        self.assertEqual(parser.form.get("aria-busy"), "true")
        self.assertIn("disabled", parser.publish)
        return parser.editor

    def save(self, state, post_id=0, media=None, target=None):
        fields = {"state": json.dumps(state), "revision": state["revision"], "baseVersion": state["baseVersion"]}
        if media:
            fields.update(media=(io.BytesIO(media), "test.mp3" if target == "audio" else "test.png"), target=target)
        response = self.client.post(f"/admin/posts/{post_id}/draft", data=fields)
        response.request.input_stream.close()
        return response

    def add_photo(self, state, post_id=0, media=None):
        state["frames"].append({**DEFAULT_FRAME, "source": "upload"})
        response = self.save(state, post_id, media or image(), "photo")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json

    def publish(self, state, post_id=0):
        return self.client.post(f"/admin/posts/{post_id}/publish", data={"revision": state["revision"]})

    def snapshot(self, screen=None):
        return self.client.get("/api/display" + (f"?screen={screen}" if screen else "")).json

    def test_editor_receipts_confirm_lost_upload_and_publication_without_replay(self):
        state = self.state()
        state["frames"].append({**DEFAULT_FRAME, "source": "upload"})
        upload = "a" * 32
        publish = "b" * 32
        fields = {"state": json.dumps(state), "revision": "", "baseVersion": "", "target": "photo",
                  "media": (io.BytesIO(image()), "sample.png"), "operation": upload}
        saved = self.client.post("/admin/posts/0/draft", data=fields)
        self.assertEqual(saved.status_code, 200)
        result = self.client.get(f"/admin/posts/0/result/{upload}").json
        self.assertEqual(result["state"], saved.json)
        fields = {"revision": saved.json["revision"], "operation": publish}
        posted = self.client.post("/admin/posts/0/publish", data=fields)
        self.assertEqual(posted.status_code, 200)
        self.assertEqual(self.client.post("/admin/posts/0/publish", data=fields).status_code, 409)
        result = self.client.get(f"/admin/posts/0/result/{publish}").json
        self.assertEqual((result["kind"], result["url"]), ("publish", posted.json["url"]))
        self.assertEqual(len(self.snapshot()["events"]), 1)
        self.assertIsNone(self.client.get(f"/admin/posts/1/result/{publish}").json["result"])
        self.assertEqual(self.app.test_client().get(f"/admin/posts/0/result/{publish}").status_code, 302)

    def test_authenticated_maintenance_poll_and_protected_ack(self):
        editor = "c" * 32
        operation = "d" * 32
        self.assertEqual(self.app.test_client().get("/admin/update/status").status_code, 302)
        response = self.client.get(f"/admin/update/status?editor={editor}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["state"], "idle")
        self.assertIn('data-admin-maintenance closedby="none"', self.client.get("/admin/posts/create").text)
        payload = {"id": operation, "editor": editor, "saved": True}
        self.assertEqual(self.client.open("/admin/update/ack", method="POST", json=payload).status_code, 403)
        with self.client.session_transaction() as session:
            csrf = session["csrf_token"]
        response = self.client.post("/admin/update/ack", json=payload, headers={"X-CSRF-Token": csrf})
        self.assertEqual(response.status_code, 204)

    def test_waveform_placement_follows_photos_until_manually_trimmed(self):
        state = self.state()
        state["mode"] = "story"
        state = self.add_photo(self.add_photo(state))
        state["audio"] = {"source": "upload", "fit": True}
        upload = self.save(state, media=mp3(3800), target="audio")
        self.assertEqual(upload.status_code, 200)
        state = upload.json
        self.assertEqual(state["audio"]["end"], 10000)
        state["audio"]["start"] = 70000
        state = self.save(state).json
        self.assertEqual(state["audio"]["end"], 80000)
        state["frames"][0]["duration"] = 6000
        draft = self.save(state)
        self.assertEqual(draft.json["audio"]["end"], 81000)
        self.assertEqual(self.state(), draft.json)
        self.assertEqual(self.publish(draft.json).status_code, 200)
        for screen in ("kiosk", "tv"):
            self.assertEqual(self.snapshot(screen)["events"][0]["story_audio_clip"],
                             {"start": 70000, "end": 81000, "loop": False, "fit": True})

        state = self.state(1)
        state["frames"][1]["duration"] = 44000
        state["audio"].update(fit=False, start=65000, end=95000, loop=True)
        draft = self.save(state, 1)
        self.assertEqual(draft.status_code, 200)
        self.assertEqual(self.publish(draft.json, 1).json["url"], "/admin/posts/1/edit")
        reopened = self.state(1)
        self.assertEqual(sum(frame["duration"] for frame in reopened["frames"]), 50000)
        self.assertEqual(self.snapshot("tv")["events"][0]["story_audio_clip"],
                         {"start": 65000, "end": 95000, "loop": True})
        reopened["audio"] = {"source": "upload", "fit": True}
        replacement = self.save(reopened, 1, mp3(400), "audio")
        self.assertEqual(replacement.status_code, 200)
        self.assertTrue(replacement.json["audio"]["loop"])
        self.assertEqual(replacement.json["audio"]["end"], replacement.json["audio"]["duration"])

    def test_existing_post_keeps_editable_crop_and_camera_orientation(self):
        camera = Image.new("RGB", (160, 100), "navy")
        camera.paste("yellow", (80, 50, 160, 100))
        exif = camera.getexif()
        exif[274] = 6
        jpeg = io.BytesIO()
        camera.save(jpeg, "JPEG", exif=exif)
        self.assertEqual(self.client.post("/admin/posts/create", data={
            "title": "Existing photo", "status": "active",
            "event_image": (io.BytesIO(jpeg.getvalue()), "camera.jpg"),
        }).status_code, 302)
        published = self.snapshot()
        state = self.state(1)
        self.assertEqual(state["mode"], "post")
        with self.client.get(state["frames"][0]["url"]) as response:
            with Image.open(io.BytesIO(response.data)) as source:
                self.assertEqual(source.size, (100, 160))
                self.assertIsNone(source.getexif().get(274))

        state["frames"][0].update(rotation=90, crop=[0, 0, 500, 500])
        draft = self.save(state, 1)
        self.assertEqual(draft.status_code, 200)
        self.assertEqual(self.snapshot(), published)
        self.app = create_app(self.config)
        self.sign_in()
        state = self.state(1)
        self.assertEqual(state, draft.json)
        for screen in ("kiosk", "tv"):
            self.assertEqual(self.client.get(f"/admin/posts/1/preview/{screen}").status_code, 200)
        with self.client.get(state["frames"][0]["photo"]) as response:
            preview = response.data
            with Image.open(io.BytesIO(preview)) as cropped:
                self.assertEqual(cropped.size, (1728, 1080))
                red, green, blue = cropped.getpixel((864, 540))
                self.assertGreater(min(red, green), 235)
                self.assertLess(blue, 20)
        result = self.publish(state, 1)
        self.assertEqual((result.status_code, result.json["url"]), (200, "/admin/posts/1/edit"))
        post = self.snapshot("tv")["events"][0]
        self.assertEqual(post["id"], 1)
        with self.client.get(post["image_tv"]) as response:
            self.assertEqual(response.data, preview)

        state = self.state(1)
        self.assertEqual(state["frames"][0]["crop"], [0, 0, 500, 500])
        self.assertEqual(state["frames"][0]["rotation"], 90)
        with self.app.app_context():
            path = get_database().execute("SELECT image_original FROM events WHERE id=1").fetchone()[0]
        self.assertEqual((self.config["BASE_DIR"] / path).read_bytes(), jpeg.getvalue())
        state["frames"][0].update(rotation=0, crop=[0, 250, 1000, 750])
        draft = self.save(state, 1)
        self.assertEqual(draft.status_code, 200)
        self.assertEqual(self.publish(draft.json, 1).status_code, 200)
        state = self.state(1)
        self.assertEqual(state["frames"][0]["crop"], [0, 250, 1000, 750])
        with self.client.get(self.snapshot("kiosk")["events"][0]["image_kiosk"]) as response:
            with Image.open(io.BytesIO(response.data)) as cropped:
                self.assertEqual(cropped.size, (750, 900))

        with self.app.app_context():
            path = get_database().execute("SELECT image_original FROM events WHERE id=1").fetchone()[0]
        (self.config["BASE_DIR"] / path).unlink()
        fallback = self.state(1)
        self.assertEqual(fallback["frames"][0]["crop"], DEFAULT_FRAME["crop"])
        tv_path = self.snapshot("tv")["events"][0]["image_tv"]
        with self.client.get(tv_path) as saved, self.client.get(fallback["frames"][0]["photo"]) as working:
            self.assertEqual(saved.data, working.data)

    def test_story_staging_preview_edit_and_publish(self):
        original = self.snapshot()
        state = self.state()
        state.update(mode="story", screens="tv", text="Draft <text>")
        state = self.add_photo(state)
        state = self.add_photo(state, media=image(120, 240))
        state["frames"].reverse()
        state["frames"][0].update(rotation=90, crop=[0, 0, 500, 1000], duration=3200, caption="Frame 1")
        state = self.save(state, media=mp3(240), target="audio").json
        self.assertFalse(state["audio"]["loop"])
        self.assertGreater(state["audio"]["duration"], 5000)
        state["audio"].update(start=1000, end=3500, loop=True, offset=2500)
        state = self.save(state).json
        self.assertEqual(self.snapshot(), original)
        self.app = create_app(self.config)
        self.sign_in()
        self.assertEqual(self.state(), state)

        preview = self.client.get("/admin/posts/0/preview/tv")
        self.assertEqual(preview.status_code, 200)
        self.assertIn("tv-screen", preview.text)
        self.assertIn('<div class="tv-status" hidden>', preview.text)
        self.assertIn("data-tv-fullscreen hidden", preview.text)
        public = self.client.get("/tv")
        self.assertEqual(public.status_code, 200)
        self.assertIn('<div class="tv-status">', public.text)
        self.assertNotIn("data-tv-fullscreen hidden", public.text)
        self.assertIn("Frame 1", preview.text)
        self.assertIn('"local_volume": 0', preview.text)
        self.assertIn('"offset": 2500', preview.text)
        self.assertIn("Draft \\u003ctext\\u003e", preview.text)
        audio = self.client.get(state["audio"]["url"], headers={"Range": "bytes=0-8"})
        self.assertEqual(audio.status_code, 206)
        audio.close()
        private_url = state["frames"][0]["url"]
        stranger = self.app.test_client()
        for path in (private_url, state["audio"]["url"], "/admin/posts/0/preview/kiosk"):
            self.assertEqual(stranger.get(path).status_code, 302)
        self.assertEqual(stranger.post("/admin/posts/0/publish").status_code, 302)
        self.assertEqual(stranger.post("/admin/posts/0/draft", headers={"X-CSRF-Token": "invalid"}).status_code, 403)
        self.assertEqual(self.snapshot(), original)

        published = self.publish(state)
        self.assertEqual(published.json["url"], "/admin/posts/1/edit")
        post = self.snapshot("tv")["events"][0]
        self.assertEqual(self.snapshot("kiosk")["events"], [])
        self.assertEqual(self.snapshot()["content_version"], original["content_version"] + 1)
        self.assertEqual(post["story_audio_clip"], {"start": 1000, "end": 3500, "loop": True, "offset": 2500})
        self.assertEqual(post["story_slides"][0]["duration_ms"], 3200)
        self.assertEqual(post["story_slides"][0]["caption"], "Frame 1")
        with self.client.get(post["image_tv"]) as rendered:
            with Image.open(io.BytesIO(rendered.data)) as optimized:
                self.assertEqual(optimized.size, (1080, 1080))
        self.assertEqual(self.client.get(private_url).status_code, 404)
        self.assertEqual(self.client.get("/admin/posts/1/preview/kiosk?published=1").status_code, 200)
        self.assertIn("TV", self.client.get("/admin/posts").text)

        state = self.state(1)
        self.assertEqual(state["audio"]["offset"], 2500)
        outside = {**state, "audio": {**state["audio"], "offset": 8200}}
        draft = self.save(outside, 1)
        self.assertEqual(draft.status_code, 200)
        denied = self.publish(draft.json, 1)
        self.assertEqual((denied.status_code, denied.json), (400, {"error": "audio_outside"}))
        self.assertEqual(self.state(1), draft.json)
        self.assertEqual(self.snapshot("tv")["events"][0], post)
        state = draft.json
        state["audio"]["offset"] = 2500
        state.update(screens="both", text="Updated text")
        state = self.save(state, 1).json
        self.assertEqual(self.snapshot("tv")["events"][0]["short_description"], "Draft <text>")
        self.assertEqual(self.publish(state, 1).status_code, 200)
        self.assertEqual(self.snapshot("kiosk")["events"][0]["id"], 1)
        self.assertEqual(self.snapshot("tv")["events"][0]["image_tv"], post["image_tv"])

        state = self.state(1)
        state.update(screens="kiosk", audio=None)
        state = self.save(state, 1).json
        self.assertEqual(self.publish(state, 1).status_code, 200)
        self.assertEqual(self.snapshot("tv")["events"], [])
        self.assertIsNone(self.snapshot("kiosk")["events"][0]["story_audio"])
        self.assertEqual(self.client.get(post["story_audio"]).status_code, 404)
        self.assertEqual(self.client.post("/admin/posts/1/delete").status_code, 302)
        self.assertEqual(self.snapshot()["events"], [])

    def test_invalid_upload_range_and_publish_rollback(self):
        state = self.add_photo(self.state())
        self.assertEqual(self.publish(state).status_code, 200)
        original = self.snapshot()
        state = self.state(1)
        state.update(mode="story", text="Incomplete story")
        state["frames"][0]["source"] = "upload"
        self.assertEqual(self.save(state, 1, b"not an image", "photo").status_code, 400)
        self.assertEqual(self.snapshot(), original)
        state = self.save(state, 1, image(100, 100), "photo").json
        rejected = self.save(state, 1, b"not a soundtrack", "audio")
        self.assertEqual((rejected.status_code, rejected.json["error"]), (400, "invalid_audio"))
        state = self.save(state, 1, mp3(100), "audio").json
        invalid = {**state, "audio": {**state["audio"], "start": 5000, "end": 10000}}
        self.assertEqual(self.save(invalid, 1).json["error"], "audio_range")
        with patch("kiosk.features.admin.drafts.write_event_story", side_effect=OperationalError("isolated test")):
            with self.assertRaises(OperationalError):
                self.publish(state, 1)
        self.assertEqual(self.snapshot(), original)
        self.assertEqual(self.state(1), state)
        self.assertEqual(len(list(self.config["PUBLIC_UPLOAD_DIR"].rglob("*.jpg"))), 3)
        self.assertEqual(len(list(self.config["PUBLIC_UPLOAD_DIR"].rglob("*.mp3"))), 0)
        self.assertEqual(self.publish(state, 1).status_code, 200)

    def test_stale_tab_cannot_overwrite_and_legacy_full_track_survives_migration(self):
        self.client.post("/admin/posts/create", data={
            "status": "active", "story_order": '["new:0","new:1"]',
            "story_photo_0": (io.BytesIO(image()), "first.png"),
            "story_photo_1": (io.BytesIO(image()), "next.png"),
            "story_audio": (io.BytesIO(mp3(200)), "old.mp3"),
        })
        with self.app.app_context():
            get_database().executescript("DROP TABLE post_drafts; DROP TABLE post_presentation;")
        self.app = create_app(self.config)
        self.sign_in()
        historical = self.snapshot("tv")["events"][0]
        self.assertEqual(self.snapshot("kiosk")["events"], [historical])
        self.assertNotIn("story_audio_clip", historical)

        state = self.state(1)
        self.assertTrue(state["audio"]["loop"])
        self.assertIsNone(state["audio"]["end"])
        self.assertEqual(state["audio"]["offset"], 0)
        first = self.save(state, 1).json
        self.assertEqual(self.save(state, 1).status_code, 409)
        self.assertEqual(self.client.post("/admin/posts/1/toggle").status_code, 302)
        self.assertEqual(self.publish(first, 1).status_code, 409)
        self.assertEqual(self.client.get("/admin/posts/1/preview/tv").status_code, 409)
        self.assertEqual(self.client.post("/admin/posts/1/draft/discard", data={"revision": first["revision"]}).status_code, 200)
        state = self.save(self.state(1), 1).json
        self.assertEqual(self.publish(state, 1).status_code, 200)
        restored = self.snapshot("tv")["events"][0]
        self.assertEqual(restored["story_audio"], historical["story_audio"])
        self.assertNotIn("story_audio_clip", restored)

        with self.app.app_context():
            database = get_database()
            old_clip = {"start": 20, "end": 250, "loop": True}
            database.execute("UPDATE post_presentation SET audio_clip=? WHERE event_id=1", (json.dumps(old_clip),))
            database.commit()
        state = self.state(1)
        self.assertEqual({key: state["audio"][key] for key in old_clip}, old_clip)
        self.assertEqual(state["audio"]["offset"], 0)
        state["audio"]["offset"] = 1500
        draft = self.save(state, 1)
        self.assertEqual(draft.status_code, 200)
        self.assertEqual(self.publish(draft.json, 1).json["url"], "/admin/posts/1/edit")
        self.assertEqual(self.snapshot("tv")["events"][0]["story_audio_clip"], {**old_clip, "offset": 1500})
