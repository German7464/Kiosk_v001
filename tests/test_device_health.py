import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from kiosk.app import create_app
from kiosk.updates.data import copy_data, database_path
from kiosk.updates.health import inspect_public, inspect_storage
from kiosk.updates.migrations import migrate
from kiosk.updates.storage import UpdateError


class DeviceHealthTests(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.root = Path(area.name)
        self.data = self.root / "source"
        self.progress = self.root / "migration.json"
        self.database = database_path(self.data)
        static = self.data / "kiosk/static"
        app = create_app({
            "TESTING": True, "BASE_DIR": self.data, "INSTANCE_DIR": self.database.parent,
            "DATABASE_PATH": self.database, "DATA_SCHEMA": 1, "PRIVATE_UPLOAD_DIR": self.database.parent / "uploads",
            "PUBLIC_UPLOAD_DIR": static / "uploads", "STATIC_FOLDER": static,
        })
        self.client = app.test_client()
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("INSERT INTO users VALUES (1,'owner','fixture','stamp','stamp')")
            for identifier, status in enumerate(("active", "active", "hidden", "active"), 1):
                db.execute("INSERT INTO tags VALUES (?,?,?,?)", (identifier, f"Label {identifier}", "stamp", "stamp"))
                db.execute("INSERT INTO events(id,title,status,created_at,updated_at) VALUES (?,?,?,'stamp','stamp')",
                           (identifier, f"Item {identifier}", status))
                if identifier < 4:
                    db.execute("INSERT INTO event_tags VALUES (?,?)", (identifier, identifier))
            self.photo = "/static/uploads/events/kiosk/" + "a" * 32 + ".jpg"
            self.audio = "/static/uploads/events/audio/" + "b" * 32 + ".mp3"
            for url in (self.photo, self.audio):
                path = self.data / ("kiosk" + url)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"fixture")
            db.execute("UPDATE events SET image_kiosk=? WHERE id=1", (self.photo,))
            db.execute("INSERT INTO event_story_audio VALUES (2,?)", (self.audio,))
            db.execute("INSERT INTO post_presentation VALUES (1,3,'story',?,NULL)",
                       (json.dumps([{"duration": 4000, "caption": "First"}]),))
        self.full = self.client.get("/api/display").json
        self.shared = {**self.full, "events": [self.full["events"][0]], "tags": [self.full["tags"][0]]}

    def access(self, mode=None, *, mapped=True):
        migrate(self.data, 1, 2, self.progress)
        with closing(sqlite3.connect(self.database)) as db, db:
            if mapped:
                db.executemany("INSERT INTO post_access VALUES (?, 1, ?, 1)", [(1, 1), (2, 0), (3, 1)])
            if mode:
                db.execute("INSERT INTO settings VALUES ('access_mode',?,'stamp')", (mode,))

    def check_http(self, contract, show, *, denied=False):
        requests = []
        with patch("kiosk.updates.health.http.client.HTTPConnection") as factory:
            connection = factory.return_value

            def read(method, path, headers):
                self.assertEqual((method, headers), ("GET", {"X-Kiosk-Launcher-Probe": "trial"}))
                requests.append(path)
                if path == "/api/display":
                    status, payload = 200, json.dumps(show).encode()
                elif contract.restricted and not denied and path == "/preview":
                    status, payload = 200, b"legacy preview"
                elif denied and path in ("/preview", "/admin/posts", "/admin/login"):
                    status, payload = (403 if path == "/preview" else 404), b""
                else:
                    with self.client.get(path) as result:
                        status, payload = result.status_code, result.data
                connection.getresponse.return_value = SimpleNamespace(status=status, read=io.BytesIO(payload).read)

            connection.request.side_effect = read
            inspect_public(1234, "trial", contract, lambda: None)
        return requests

    def test_existing_schemas_and_unmapped_bridge_keep_all_tags_and_routes(self):
        for schema, fixture in ((1, False), (2, False), (2, True), (3, True)):
            with self.subTest(schema=schema, fixture=fixture):
                target = self.root / f"{schema}-{fixture}"
                copy_data(self.data, target)
                migrate(target, 1, schema, self.progress, fixture=fixture)
                contract = inspect_storage(target, schema)
                self.assertEqual(contract.tags, {1, 2, 3, 4})
                requests = self.check_http(contract, self.full)
                self.assertIn(self.photo, requests)
                self.assertIn(self.audio, requests)
                self.assertIn("/admin/posts", requests)
                with self.assertRaisesRegex(UpdateError, "candidate_display_mismatch"):
                    self.check_http(contract, self.shared)

    def test_access_map_requires_only_shared_active_data_even_before_mode_switch(self):
        self.access()
        contract = inspect_storage(self.data, 2)
        self.assertEqual(contract.event_ids, {1})
        self.assertEqual(contract.tags, {1})
        requests = self.check_http(contract, self.shared)
        self.assertIn(self.photo, requests)
        self.assertNotIn(self.audio, requests)
        with self.assertRaisesRegex(UpdateError, "candidate_display_mismatch"):
            self.check_http(contract, self.full)
        for field, value in (("story_audio", self.audio), ("image_original", "instance/uploads/private.jpg"),
                             ("tags", self.full["tags"])):
            leaked = deepcopy(self.shared)
            leaked["events"][0][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(UpdateError, "candidate_access_mismatch"):
                self.check_http(contract, leaked)
        damaged = deepcopy(self.shared)
        damaged["events"][0]["story_slides"][0]["duration_ms"] = 1000
        with self.assertRaisesRegex(UpdateError, "candidate_story_mismatch"):
            self.check_http(contract, damaged)

    def test_restricted_empty_map_denies_legacy_login_preview_and_redirect(self):
        self.access("restricted", mapped=False)
        contract = inspect_storage(self.data, 2)
        empty = {**self.full, "events": [], "tags": []}
        self.check_http(contract, empty, denied=True)
        with self.assertRaisesRegex(UpdateError, "candidate_http_failed"):
            self.check_http(contract, empty)
        with self.assertRaisesRegex(UpdateError, "candidate_display_mismatch"):
            self.check_http(contract, self.full, denied=True)

    def test_private_files_still_checked_locally_and_unknown_mode_fails_closed(self):
        self.access("targeted")
        (self.data / ("kiosk" + self.audio)).unlink()
        with self.assertRaisesRegex(UpdateError, "missing_referenced_media"):
            inspect_storage(self.data, 2)
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE settings SET value='unknown' WHERE key='access_mode'")
        with self.assertRaisesRegex(UpdateError, "candidate_access_mismatch"):
            inspect_storage(self.data, 2)

    def test_invalid_nonpublic_story_is_rejected_without_fetching_it(self):
        self.access("targeted")
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("INSERT INTO post_presentation VALUES (2,3,'story','bad',NULL)")
        with self.assertRaisesRegex(UpdateError, "candidate_story_mismatch"):
            inspect_storage(self.data, 2)
