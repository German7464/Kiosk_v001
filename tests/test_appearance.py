import json
import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from html import unescape
from pathlib import Path
from time import time

from flask.testing import FlaskClient

from kiosk.app import create_app
from kiosk.core.appearance import ACTIVE_KEY, BUILTINS, CLASSIC, DARK, DEFAULT_THEME, SCREEN_AXIS, blend, contrast, contrast_issues, load_local_palette
from kiosk.core.credentials import save_admin_password
from kiosk.database import get_database
from tests.browser_client import browser_client


class AppearanceTests(unittest.TestCase):
    endpoint = "/admin/settings/appearance"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.database = root / "kiosk.sqlite"
        self.config = {
            "TESTING": True, "BASE_DIR": root, "INSTANCE_DIR": root, "DATABASE_PATH": self.database,
            "PRIVATE_UPLOAD_DIR": root / "private", "PUBLIC_UPLOAD_DIR": root / "public", "SECRET_KEY": "test-key",
        }
        self.app = create_app(self.config)
        save_admin_password(self.app, "appearance-test-password", setup=True)
        self.client = browser_client(self.app)

    def login(self):
        response = self.client.post("/admin/login", data={"username": "admin", "password": "appearance-test-password"})
        self.assertEqual(response.status_code, 302)

    def change(self, action, theme_id="", **updates):
        return self.client.post(self.endpoint, json={"action": action, "id": theme_id, **updates})

    def version(self):
        return self.client.get("/api/version").get_json()

    def preview(self, screen):
        return self.client.get(self.endpoint + "/preview/" + screen)

    def test_display_previews_match_published_screen_snapshots(self):
        self.login()

        def verify(kiosk_ids, tv_ids):
            for screen, ids in (("kiosk", kiosk_ids), ("tv", tv_ids)):
                response = self.preview(screen)
                self.assertEqual(response.status_code, 200)
                snapshot = json.loads(unescape(re.search(r"data-preview-snapshot='([^']+)'", response.text)[1]))
                public = self.client.get(f"/api/display?screen={screen}").json
                public.pop("appearance")
                for event in public["events"]:
                    event.pop("story_audio", None)
                    event.pop("story_audio_clip", None)
                self.assertEqual(snapshot, public)
                self.assertEqual([event["id"] for event in snapshot["events"]], ids)
                self.assertNotIn('class="system-icon-image"', response.text)
                self.assertNotIn("Private draft", response.text)
                if screen == "kiosk" and not ids:
                    self.assertIn("No published posts for this screen yet.", response.text)
                    self.assertNotIn("Select a different tag", response.text)

        verify([], [])
        with closing(sqlite3.connect(self.database)) as database, database:
            for event_id, screen, order, status in (
                (1, 2, 20, "active"), (2, 1, 30, "active"), (3, 3, 10, "active"), (4, 3, 0, "hidden"),
            ):
                database.execute(
                    """INSERT INTO events (id, title, image_kiosk, status, sort_order, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, '', '')""",
                    (event_id, f"Post {event_id}", f"/static/uploads/{event_id}.jpg", status, order),
                )
                database.execute("INSERT INTO post_presentation VALUES (?, ?, 'post', '[]', NULL)", (event_id, screen))
            database.execute(
                """INSERT INTO post_drafts (owner_id, post_id, revision, payload)
                   SELECT id, 0, 'draft', '{"text":"Private draft"}' FROM users"""
            )
        verify([3, 2], [3, 1])
        for event_id, kiosk_ids, tv_ids in [(3, [2], [1]), (2, [], [1]), (1, [], [])]:
            self.assertEqual(self.client.post(f"/admin/posts/{event_id}/toggle").status_code, 302)
            verify(kiosk_ids, tv_ids)

    def test_previews_leave_admin_session_and_flashes_alone(self):
        for screen in ("home", "kiosk", "tv", "admin", "panel"):
            self.assertEqual(self.preview(screen).status_code, 302)
        self.login()
        with self.client.session_transaction() as session:
            session["_flashes"] = [("message", "flash.event_saved")]
        seen = int(time()) - 120
        with closing(sqlite3.connect(self.database)) as database, database:
            database.execute("UPDATE admin_sessions SET seen_at=?", (seen,))
        version = self.version()
        for screen in ("home", "kiosk", "tv", "admin", "panel"):
            response = self.preview(screen)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual(response.headers["X-Frame-Options"], "SAMEORIGIN")
            self.assertNotIn("Set-Cookie", response.headers)
            self.assertNotIn(b'name="csrf-token"', response.data)
            self.assertNotIn(b"data-flash-message", response.data)
        panel = self.preview("panel")
        self.assertIn(b'content-surface', panel.data)
        self.assertNotIn(b'content_panel.js', panel.data)
        self.assertIn("sandbox allow-same-origin", panel.headers["Content-Security-Policy"])
        admin = self.preview("admin")
        self.assertIn("sandbox allow-same-origin", admin.headers["Content-Security-Policy"])
        self.assertIn(b'class="admin-workspace" inert', admin.data)
        self.assertIn(b'href="/admin" aria-current="page"', admin.data)
        self.assertIn(b'id="account"', admin.data)
        self.assertNotIn(b'data-display-dialog', admin.data)
        self.assertEqual(self.preview("unknown").status_code, 404)
        with closing(sqlite3.connect(self.database)) as database:
            self.assertEqual(database.execute("SELECT seen_at FROM admin_sessions").fetchone()[0], seen)
        with self.client.session_transaction() as session:
            self.assertEqual(session["_flashes"], [("message", "flash.event_saved")])
        self.assertEqual(self.version(), version)

    def test_existing_database_first_paint_and_offline_fallback(self):
        with closing(sqlite3.connect(self.database)) as database, database:
            database.execute("DROP TABLE appearance_themes")
            database.execute("UPDATE settings SET value='Existing installation' WHERE key='site_title'")
        self.assertEqual(load_local_palette(self.database), SCREEN_AXIS)
        self.assertEqual(load_local_palette(self.database.with_name("missing.sqlite")), SCREEN_AXIS)
        self.assertFalse(self.database.with_name("missing.sqlite").exists())
        self.app = create_app(self.config)
        self.client = browser_client(self.app)
        page = self.client.get("/kiosk")
        self.assertIn(b"Existing installation", page.data)
        self.assertNotIn(b"data-theme-standard-decor", page.data)
        self.assertEqual(self.version()["appearance"]["palette"], SCREEN_AXIS)
        self.assertEqual(contrast_issues(CLASSIC), [])
        self.assertEqual(contrast_issues(DARK), [])

    def test_branding_and_explicit_classic_survive_restart(self):
        with closing(sqlite3.connect(self.database)) as database, database:
            database.execute("UPDATE settings SET value='Kiosk_v001' WHERE key='site_title'")
        for path in ("/kiosk", "/kiosk/feed", "/tv", "/preview", "/admin/login"):
            with self.subTest(path=path):
                page = self.client.get(path)
                self.assertEqual(page.status_code, 200)
                self.assertIn(b"<title>SCREEN AXIS", page.data)
                self.assertIn(b'/static/img/screen-axis.ico', page.data)
                self.assertNotIn(b">Kiosk_v001<", page.data)
        self.assertIn(b'/static/img/screen-axis.png', self.client.get("/kiosk").data)
        for asset in ("screen-axis.ico", "screen-axis.png"):
            with self.client.get("/static/img/" + asset) as response:
                self.assertEqual(response.status_code, 200)
        self.login()
        original = self.version()
        applied = self.change("apply", DEFAULT_THEME)
        self.assertEqual(applied.status_code, 200)
        self.assertEqual(applied.json["active"]["id"], DEFAULT_THEME)
        with closing(sqlite3.connect(self.database)) as database:
            self.assertEqual(json.loads(database.execute("SELECT value FROM settings WHERE key=?", (ACTIVE_KEY,)).fetchone()[0])["id"], DEFAULT_THEME)
        self.assertEqual(self.version(), original)
        copy = self.change("save", name="Venue palette", palette=SCREEN_AXIS)
        self.assertEqual(copy.status_code, 200)
        self.assertEqual(self.change("apply", "classic").status_code, 200)
        reboot = create_app(self.config).test_client()
        self.assertEqual(reboot.get("/api/version").json["appearance"]["palette"], CLASSIC)
        self.assertEqual(load_local_palette(self.database), CLASSIC)

    def test_saved_and_applied_versions_are_independent(self):
        self.login()
        previous = self.version()
        palette = {**DARK, "font": "georgia"}
        saved = self.change("save", name="Night", palette=palette)
        self.assertEqual(saved.status_code, 200)
        theme_id = saved.json["selected"]
        self.assertEqual(self.version(), previous)
        self.assertEqual(self.change("apply", theme_id).status_code, 200)
        applied = self.version()
        self.assertEqual(applied["appearance"]["palette"], palette)
        self.assertEqual(applied["content_version"], previous["content_version"] + 1)
        self.assertEqual(self.change("apply", theme_id).status_code, 200)
        self.assertEqual(self.version(), applied)
        edited = self.change("save", theme_id, name="Twilight", palette={**palette, "font": "verdana"})
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(self.version(), applied)
        duplicate = self.change("save", name="Twilight copy", palette=palette)
        self.assertNotEqual(duplicate.json["selected"], theme_id)
        self.assertEqual(load_local_palette(self.database), palette)
        new_client = create_app(self.config).test_client()
        for path in ("/kiosk", "/kiosk/feed", "/tv", "/preview", "/admin/login"):
            result = new_client.get(path)
            self.assertEqual(result.status_code, 200, path)
            self.assertIn(b'data-theme-font="georgia"', result.data)
        for path in ("/api/version", "/api/display?screen=kiosk", "/api/display?screen=tv"):
            result = new_client.get(path)
            self.assertEqual(result.status_code, 200, path)
            self.assertEqual(result.json["appearance"], applied["appearance"])
            self.assertNotIn(b"Twilight", result.data)
        self.assertEqual(self.change("delete", theme_id).status_code, 200)
        self.assertEqual(self.version()["appearance"]["palette"], CLASSIC)
        self.assertEqual(self.version()["content_version"], applied["content_version"] + 1)

    def test_new_presets_keep_text_and_controls_readable(self):
        self.login()
        settings = self.client.get("/admin/settings")
        self.assertEqual(settings.status_code, 200)
        presets = {
            DEFAULT_THEME: "SCREEN AXIS",
            "orange": "Orange", "ocean": "Ocean", "forest": "Forest",
            "plum": "Plum", "graphite": "Graphite", "sand": "Sand",
        }
        for theme_id, name in presets.items():
            with self.subTest(theme=theme_id):
                palette = BUILTINS[theme_id]
                self.assertIn(f'data-appearance-label="{theme_id}">{name}</span>'.encode(), settings.data)
                self.assertEqual(contrast_issues(palette), [])
                soft_panel = blend(palette["panel"], palette["text"], .05)
                for key in ("text", "muted", "link", "accent"):
                    self.assertGreaterEqual(contrast(palette[key], soft_panel), 4.5, key)
                for key in ("border", "focus", "button", "button_end"):
                    self.assertGreaterEqual(contrast(palette[key], soft_panel), 3, key)
                applied = self.change("apply", theme_id)
                self.assertEqual(applied.status_code, 200)
                self.assertEqual(applied.json["contrast_fields"], [])
                self.assertEqual(self.version()["appearance"]["palette"], palette)
                self.assertEqual(load_local_palette(self.database), palette)

    def test_authorization_csrf_and_palette_validation(self):
        self.assertEqual(self.client.get("/admin/settings").status_code, 302)
        self.assertEqual(self.client.get(self.endpoint + "/preview/home").status_code, 302)
        self.assertEqual(self.client.get(self.endpoint + "/preview/tv").status_code, 302)
        self.assertEqual(self.change("apply", "dark").status_code, 302)
        self.login()
        self.assertEqual(FlaskClient.post(self.client, self.endpoint, json={"action": "apply", "id": "dark"}).status_code, 403)
        for path in ("/admin/settings", "/admin/diagnostics", "/admin/posts/create",
                     *(self.endpoint + "/preview/" + screen for screen in ("home", "kiosk", "tv", "admin", "panel"))):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            if "/preview/" in path:
                self.assertNotIn(b"js/admin_maintenance.js", response.data)
        preview = self.client.get(self.endpoint + "/preview/home")
        self.assertIn(b"css/kiosk_home_responsive.css", preview.data)
        self.assertIn(b'class="primary-action" href="/kiosk/feed" inert', preview.data)
        self.assertNotIn(b"js/kiosk_home.js", preview.data)
        for fields in ({"font": "url(//example.com)"}, {"background": "#abc"},
                       {"text": "#000000; color:red"}, {"extra": "value"}, {"background_mode": []}):
            self.assertEqual(self.change("save", name="Invalid", palette={**CLASSIC, **fields}).status_code, 400)
        original = self.version()
        palette = {**CLASSIC, "background": "#151823", "background_end": "#22252e"}
        saved = self.change("save", name="Low contrast", palette=palette)
        self.assertEqual(saved.status_code, 200)
        self.assertIn("text", saved.json["contrast_fields"])
        self.assertEqual(self.version(), original)
        applied = self.change("apply", saved.json["selected"])
        self.assertEqual(applied.status_code, 200)
        self.assertEqual(applied.json["contrast_fields"], saved.json["contrast_fields"])
        self.assertEqual(self.version()["appearance"]["palette"], palette)
        self.assertEqual(self.change("apply", "classic").status_code, 200)
        self.assertEqual(self.change("save", name="Классическая", palette=CLASSIC).status_code, 400)
        self.assertEqual(self.change("delete", "classic").status_code, 400)
        self.assertEqual(self.change("save", "dark", name="Edited", palette=CLASSIC).status_code, 400)
        self.assertEqual(self.change("save", name="Named", palette=CLASSIC).status_code, 200)
        self.assertEqual(self.change("save", name="  nAMED ", palette=CLASSIC).status_code, 409)
        self.assertEqual(self.client.post("/admin/settings", data={"site_title": "Separate settings"}).status_code, 302)
        self.assertIn(b"Separate settings", self.client.get("/kiosk").data)
        with self.app.app_context():
            database = get_database()
            with database:
                database.execute("UPDATE settings SET value=? WHERE key=?", ("{", ACTIVE_KEY))
        self.assertEqual(load_local_palette(self.database), SCREEN_AXIS)
        self.assertEqual(self.version()["appearance"]["palette"], SCREEN_AXIS)
