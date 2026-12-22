import io
import re
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from kiosk.app import create_app
from kiosk.core.security import LOCAL_CHALLENGE, LOCAL_PROOF, local_server_proof
from kiosk.database import get_database
from kiosk.features.api.pages import BUNDLED_WEB_VERSION, DOCUMENTS, STYLE, build_pages, verify_pages


class DisplayPageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.app = create_app({
            "TESTING": True, "BASE_DIR": root, "INSTANCE_DIR": root / "instance",
            "DATABASE_PATH": root / "instance/kiosk.sqlite", "PRIVATE_UPLOAD_DIR": root / "instance/uploads",
            "PUBLIC_UPLOAD_DIR": root / "static/uploads", "STATIC_FOLDER": root / "static",
        })
        self.client = self.app.test_client()

    def test_web_change_keeps_local_proof_and_content(self):
        pages = self.app.extensions["display_pages"]
        before = self.client.get("/api/version").json
        snapshot = self.client.get("/api/display").json
        self.assertEqual(before["web_version"], BUNDLED_WEB_VERSION)
        self.assertIn(f'/web/{BUNDLED_WEB_VERSION}/static/js/tv.js', self.client.get("/tv").text)
        new = "1.0.0-light.16"
        pages.prepare(new, b":root{--display-controls-ready:1}")
        pages.active = new
        challenge = "b" * 48
        version = self.client.get("/api/version", headers={LOCAL_CHALLENGE: challenge})
        self.assertEqual(version.headers[LOCAL_PROOF],
                         local_server_proof(self.app.secret_key, self.app.config["SERVER_PORT"], challenge))
        self.assertEqual(version.json["web_version"], new)
        self.assertNotEqual(before["web_integrity"], version.json["web_integrity"])
        self.assertEqual(before["content_version"], version.json["content_version"])
        self.assertEqual(snapshot, self.client.get("/api/display").json)
        self.assertNotIn(LOCAL_PROOF, self.client.get("/api/version", headers={LOCAL_CHALLENGE: challenge},
                                                       environ_base={"REMOTE_ADDR": "192.0.2.2"}).headers)
        for route in ("/tv", "/kiosk", "/kiosk/feed"):
            response = self.client.get(route)
            self.assertIn(f'data-web-version="{new}"', response.text)
            self.assertNotRegex(response.text, r'(href|src)="/static/(js|css|img)/')
        for path in (f"/web/{new}/static/uploads/file.jpg", "/web/missing/static/js/tv.js", "/api/saved-display"):
            self.assertEqual(self.client.get(path).status_code, 404)
        for version in (new, BUNDLED_WEB_VERSION):
            with self.client.get(f"/web/{version}/{STYLE}") as response:
                self.assertEqual(response.data, pages.controls[version])
        with self.assertRaises(ValueError):
            pages.prepare(new, b"different")

    def test_saved_pages_are_localized_and_independent_of_sessions_and_data(self):
        target = io.BytesIO()
        manifest = build_pages(self.app, target, BUNDLED_WEB_VERSION)
        with self.app.app_context():
            database = get_database()
            with database:
                database.execute("UPDATE settings SET value='Private fixture' WHERE key='site_title'")
        self.assertIn("Private fixture", self.client.get("/tv").text)
        self.assertNotIn("settings", self.client.get("/api/display?screen=tv").json)
        full = self.client.get("/api/display?screen=tv&include=settings")
        self.assertEqual(full.json["settings"]["site_title"], "Private fixture")
        self.assertEqual(manifest, build_pages(self.app, io.BytesIO(), BUNDLED_WEB_VERSION))
        with ZipFile(target) as archive:
            for name in DOCUMENTS:
                html = archive.read(name).decode()
                self.assertIn(f'lang="{name[:2]}"', html)
                self.assertIn("data-portable-display", html)
                self.assertNotIn("Private fixture", html)
                self.assertNotIn("data-preview-snapshot", html)
                self.assertNotRegex(html, r'[a-f0-9]{64}')
                self.assertNotRegex(html, r'(href|src)="/static/')
                for asset in re.findall(r'/web/[^/]+/(static/[^"]+)', html):
                    self.assertIn(asset, manifest["files"])
        with self.assertRaises(ValueError):
            verify_pages(target, "1.0.0-light.16")
        for fault in ("../escape", "static/uploads/foo.png", STYLE):
            corrupted = io.BytesIO()
            with ZipFile(target) as source, ZipFile(corrupted, "w") as archive:
                for name in source.namelist():
                    if name != fault:
                        archive.writestr(name, source.read(name))
                archive.writestr(fault, b"wrong")
            with self.assertRaises(ValueError):
                verify_pages(corrupted, BUNDLED_WEB_VERSION)
