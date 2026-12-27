import json
import secrets
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path

from waitress import create_server

from kiosk.app import create_app
from kiosk.core.credentials import save_admin_password
from kiosk.features.devices.visibility import preview_legacy_access
from kiosk.updates.data import database_path
from kiosk.updates.health import inspect_public, inspect_storage
from kiosk.updates.storage import UpdateError
from tests.browser_client import browser_client


class PublicAccessTests(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.root = Path(area.name).resolve()
        self.path = database_path(self.root)
        self.static = self.root / "kiosk/static"
        self.app = create_app({
            "TESTING": True, "BASE_DIR": self.root, "INSTANCE_DIR": self.path.parent,
            "DATABASE_PATH": self.path, "DATA_SCHEMA": 2, "DEVICE_STORAGE": True,
            "PRIVATE_UPLOAD_DIR": self.path.parent / "uploads", "PUBLIC_UPLOAD_DIR": self.static / "uploads",
            "STATIC_FOLDER": self.static,
        })
        self.client = self.app.test_client()
        self.db = self.enterContext(closing(sqlite3.connect(self.path)))
        self.db.execute("PRAGMA foreign_keys=ON")
        self.password = secrets.token_urlsafe(24)
        save_admin_password(self.app, self.password, setup=True)
        self.paths = {}
        with self.db:
            for identifier, name, screens in ((1, "Shared", 1), (2, "Target", 3), (3, "Hidden", 3),
                                               (4, "Unknown", 3), (5, "Common", 2)):
                self.db.execute("INSERT INTO tags VALUES (?,?,?,?)", (identifier, name, "now", "now"))
                original, *rest = self.media(name)
                self.paths[identifier] = [original, *rest]
                self.db.execute(
                    """INSERT INTO events(id,title,status,created_at,updated_at,image_original,image_kiosk,image_tv,image_thumb)
                       VALUES (?,?,?,'now','now',?,?,?,?)""",
                    (identifier, name, "hidden" if identifier == 3 else "active", original, *rest[:3]),
                )
                self.db.execute("INSERT INTO event_story_slides VALUES (?,1,?,?,?,?)", (identifier, *rest[3:7]))
                self.db.execute("INSERT INTO event_story_audio VALUES (?,?)", (identifier, rest[-1]))
                frames = json.dumps([{"caption": name}, {"duration": 12000}])
                self.db.execute("INSERT INTO post_presentation VALUES (?,?,'story',?,NULL)", (identifier, screens, frames))
                self.db.execute("INSERT INTO event_tags VALUES (?,?)", (identifier, identifier))
            self.db.execute("INSERT INTO tags VALUES (6,'Unused','now','now')")
            self.db.execute("INSERT INTO post_drafts VALUES (1,0,'draft',NULL,?)",
                            (json.dumps({"frames": [], "audio": None, "text": "Draft only"}),))
            self.db.execute("INSERT INTO devices VALUES (?, 'Wall', 'windows', randomblob(32), 'tv', 'en', 60, 1, 0, 0, NULL)",
                            ("a" * 32,))

    def media(self, name):
        for variant in ("original", "kiosk", "tv", "thumb") * 2 + ("audio",):
            folder = "instance/uploads/original/events" if variant == "original" else f"kiosk/static/uploads/events/{variant}"
            path = self.root / folder / (secrets.token_hex(16) + (".mp3" if variant == "audio" else ".jpg"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((name + "-" + variant).encode())
            yield path.relative_to(self.root).as_posix().removeprefix("kiosk")

    def map(self, mode=None):
        with self.db:
            self.db.executemany("INSERT INTO post_access VALUES (?, 1, ?, 1)", [(1, 1), (2, 0), (3, 1), (5, 1)])
            self.db.execute("INSERT INTO post_recipients VALUES (2,1,?)", ("a" * 32,))
            if mode:
                self.db.execute("INSERT INTO settings VALUES ('access_mode',?,'now')", (mode,))

    def test_preview_retains_only_proven_legacy_reach_without_writing(self):
        before = self.db.total_changes
        rows = preview_legacy_access(self.db)
        self.assertEqual(self.db.total_changes, before)
        self.assertEqual([row["public_screens"] for row in rows],
                         [["kiosk"], ["kiosk", "tv"], [], ["kiosk", "tv"], ["tv"]])
        self.assertEqual([row["id"] for row in rows if row["review"]], [3])
        self.map()
        before = self.db.total_changes
        rows = preview_legacy_access(self.db)
        self.assertEqual(self.db.total_changes, before)
        self.assertEqual([row["public_screens"] for row in rows], [["kiosk"], [], [], [], ["tv"]])
        self.assertEqual([row["id"] for row in rows if row["review"]], [4])

    def test_map_limits_all_lists_details_and_screen_tags_even_without_mode(self):
        self.assertEqual(len(self.client.get("/api/tags").json["tags"]), 6)
        self.map()
        for path, expected in (("/api/events", [1, 5]), ("/api/display", [1, 5]),
                               ("/api/display?screen=kiosk", [1]), ("/api/display?screen=tv&include=settings", [5]),
                               ("/api/tags", [1, 5])):
            with self.subTest(path=path):
                result = self.client.get(path)
                self.assertEqual(result.status_code, 200)
                for forbidden in (b"Target", b"Hidden", b"Unknown", b"Unused", b"Draft only", b"image_original"):
                    self.assertNotIn(forbidden, result.data)
                if path != "/api/tags":
                    self.assertEqual([row["id"] for row in result.json["events"]], expected)
                if path != "/api/events":
                    self.assertEqual(sorted(row["id"] for row in result.json["tags"]), expected)
        self.assertEqual(self.client.get("/api/display?screen=management").status_code, 400)
        for identifier in range(7):
            result = self.client.get(f"/api/events/{identifier}?device={'a' * 32}")
            self.assertEqual(result.status_code, 200 if identifier in (1, 5) else 404)

    def test_media_rechecks_current_references_on_get_head_and_range(self):
        self.map("targeted")
        for identifier, paths in self.paths.items():
            for path in paths:
                allowed = identifier in (1, 5) and path.startswith("/static/")
                url = "/" + path.lstrip("/")
                with self.subTest(identifier=identifier, url=url):
                    with self.client.get(url) as result:
                        self.assertEqual(result.status_code, 200 if allowed else 404)
                        if allowed:
                            self.assertIn("no-store", result.headers["Cache-Control"])
                    with self.client.head(url) as result:
                        self.assertEqual(result.status_code, 200 if allowed else 404)
                    with self.client.get(url, headers={"Range": "bytes=0-2"}) as result:
                        self.assertEqual(result.status_code, 206 if allowed else 404)
        with self.db:
            self.db.execute("UPDATE events SET image_thumb=? WHERE id=2", (self.paths[1][3],))
            self.db.execute("UPDATE post_access SET shared=0 WHERE event_id=1")
        self.assertEqual(self.client.get(self.paths[1][3]).status_code, 404)
        self.app.config["RESOURCE_STATIC_DIR"] = self.static
        path = self.paths[2][1]
        for alternate in ("UPLOADS", "uploads.", "./uploads", "uploads/../uploads"):
            with self.client.get(path.replace("uploads", alternate)) as result:
                self.assertEqual(result.status_code, 404)

    def test_restricted_denies_existing_session_preview_management_and_diagnostics(self):
        staff = browser_client(self.app)
        self.assertEqual(staff.post("/admin/login", data={"username": "admin", "password": self.password}).status_code, 302)
        self.assertEqual(staff.get("/admin/posts/2/preview/tv?published=1").status_code, 200)
        self.map("restricted")
        for client in (self.client, staff):
            for url in ("/preview", "/admin", "/admin/login", "/admin/posts", "/admin/posts/2/preview/tv?published=1",
                        "/admin/posts/2/draft/media/saved:0/source?base=now", "/admin/settings/logo/original",
                        self.paths[2][1].replace("/static/uploads/", "/admin/posts/2/published-media/"),
                        "/admin/diagnostics", "/admin/diagnostics/download/all", "/api/display/diagnostics",
                        "/admin/kiosk/auth-status", "/admin/update/status"):
                with self.subTest(url=url), client.get(url) as result:
                    self.assertEqual(result.status_code, 404)
            for url in ("/admin/login", "/admin/kiosk/login", "/admin/fullscreen/validate",
                        "/admin/posts/2/toggle", "/api/display/diagnostics"):
                self.assertEqual(client.post(url).status_code, 404)
            for url in ("/tv", "/kiosk", "/kiosk/feed", "/api/display", "/api/version"):
                self.assertEqual(client.get(url).status_code, 200)
        self.assertEqual(self.db.execute("SELECT status FROM events WHERE id=2").fetchone()[0], "active")

    def test_empty_map_and_unknown_mode_fail_closed(self):
        with self.db:
            self.db.execute("INSERT INTO settings VALUES ('access_mode','restricted','now')")
        self.assertEqual(self.client.get("/api/display").json["events"], [])
        self.assertEqual(self.client.get("/api/tags").json["tags"], [])
        self.assertIn(b"data-tv-card hidden", self.client.get("/tv").data)
        self.assertEqual(self.client.get(self.paths[1][1]).status_code, 404)
        with self.db:
            self.db.execute("UPDATE settings SET value='unknown' WHERE key='access_mode'")
        for url in ("/api/display", "/admin/login", "/api/events/1", self.paths[2][-1]):
            with self.client.get(url) as result:
                self.assertIn(result.status_code, (403, 404, 503))

    def test_installer_probes_real_restricted_waitress(self):
        self.map("restricted")
        contract = inspect_storage(self.root, 2)
        self.assertEqual((contract.event_ids, contract.tags), ({1, 5}, {1, 5}))
        server = create_server(self.app, host="127.0.0.1", port=0, asyncore_loop_timeout=0.1)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            inspect_public(server.effective_port, "trial", contract, lambda: None)
            with self.db:
                self.db.execute("UPDATE post_access SET shared=1 WHERE event_id=2")
            with self.assertRaisesRegex(UpdateError, "candidate_display_mismatch"):
                inspect_public(server.effective_port, "trial", contract, lambda: None)
        finally:
            server.trigger.pull_trigger(server.close)
            thread.join(3)
            server.task_dispatcher.shutdown()
            self.assertFalse(thread.is_alive())
