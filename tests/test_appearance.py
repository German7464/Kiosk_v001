import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from flask.testing import FlaskClient

from kiosk.app import create_app
from kiosk.core.appearance import ACTIVE_KEY, BUILTINS, CLASSIC, DARK, blend, contrast, contrast_issues, load_local_palette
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

    def test_existing_database_first_paint_and_offline_fallback(self):
        with closing(sqlite3.connect(self.database)) as database, database:
            database.execute("DROP TABLE appearance_themes")
            database.execute("UPDATE settings SET value='Existing installation' WHERE key='site_title'")
        self.assertEqual(load_local_palette(self.database), CLASSIC)
        self.assertEqual(load_local_palette(self.database.with_name("missing.sqlite")), CLASSIC)
        self.assertFalse(self.database.with_name("missing.sqlite").exists())
        self.app = create_app(self.config)
        self.client = browser_client(self.app)
        page = self.client.get("/kiosk")
        self.assertIn(b"Existing installation", page.data)
        self.assertIn(b"data-theme-standard-decor", page.data)
        self.assertEqual(self.version()["appearance"]["palette"], CLASSIC)
        self.assertEqual(contrast_issues(CLASSIC), [])
        self.assertEqual(contrast_issues(DARK), [])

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
                     *(self.endpoint + "/preview/" + screen for screen in ("home", "kiosk", "tv", "admin"))):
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
        self.assertEqual(load_local_palette(self.database), CLASSIC)
        self.assertEqual(self.version()["appearance"]["palette"], CLASSIC)
