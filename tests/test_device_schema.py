import hashlib
import io
import json
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from kiosk.app import create_app
from kiosk.core.appearance import DARK
from kiosk.core.credentials import save_admin_password
from kiosk.features.admin.drafts import DEFAULT_FRAME
from kiosk.updates.data import compare_data, copy_data, database_path, inspect_media, read_database, schema_version
from kiosk.updates.device_schema import MIGRATION, migrate_devices, validate_devices
from kiosk.updates.migrations import DEVICE_FORMAT, DEVICE_MARKER, manifest_fixture, migrate, program_fixture, validate_schema
from kiosk.updates.operations import administrator
from kiosk.updates.storage import UpdateError, load
from tests.browser_client import browser_client
from tests.test_event_stories import mp3, photo


class DeviceSchemaTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.source = self.root / "source"
        self.target = self.root / "candidate"
        self.progress = self.root / "migration.json"
        static = self.source / "kiosk/static"
        self.app = create_app({
            "TESTING": True, "BASE_DIR": self.source, "INSTANCE_DIR": self.source / "instance",
            "DATABASE_PATH": database_path(self.source), "PRIVATE_UPLOAD_DIR": self.source / "instance/uploads",
            "PUBLIC_UPLOAD_DIR": static / "uploads", "STATIC_FOLDER": static, "DATA_SCHEMA": 1,
        })

    def test_device_starter_is_atomic_and_does_not_upgrade_an_existing_site_on_start(self):
        config = {**self.app.config, "BASE_DIR": self.target, "INSTANCE_DIR": self.target / "instance",
                  "DATABASE_PATH": database_path(self.target), "DEVICE_STORAGE": True, "DATA_SCHEMA": 2}
        with patch("kiosk.updates.device_schema.verify_devices", side_effect=RuntimeError("power off")):
            with self.assertRaisesRegex(RuntimeError, "power off"):
                create_app(config)
        with read_database(database_path(self.target)) as database:
            self.assertIsNone(database.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchone())
        create_app(config)
        validate_devices(self.target)
        before = database_path(self.target).read_bytes()
        client = create_app(config).test_client()
        for route in ["/admin/login", "/tv", "/kiosk", "/api/display?screen=kiosk"]:
            self.assertEqual(client.get(route).status_code, 200)
        with self.assertRaises(UpdateError):
            create_app({**config, "DEVICE_STORAGE": False})
        self.assertEqual(database_path(self.target).read_bytes(), before)
        with self.assertRaisesRegex(RuntimeError, "does not match"):
            create_app({**self.app.config, "DEVICE_STORAGE": True, "DATA_SCHEMA": 2})
        validate_schema(self.source, 1)

    def test_signed_program_marker_identifies_devices_without_changing_the_v1_format(self):
        manifest = {"schema": 2, "files": {}}
        self.assertTrue(manifest_fixture(manifest))
        self.assertTrue(program_fixture(self.target, 2))
        path = self.target / DEVICE_MARKER
        path.parent.mkdir(parents=True)
        for body in (b"incorrect", DEVICE_FORMAT):
            path.write_bytes(body)
            manifest["files"][DEVICE_MARKER] = {"size": len(body), "sha256": hashlib.sha256(body).hexdigest()}
            if body != DEVICE_FORMAT:
                with self.assertRaises(UpdateError):
                    manifest_fixture(manifest)
                with self.assertRaises(UpdateError):
                    program_fixture(self.target, 2)
            else:
                self.assertFalse(manifest_fixture(manifest))
                self.assertFalse(program_fixture(self.target, 2))
        for schema in (1, 3, 5):
            with self.assertRaises(UpdateError):
                manifest_fixture({**manifest, "schema": schema})
            with self.assertRaises(UpdateError):
                program_fixture(self.target, schema)

    def populate(self):
        self.password = secrets.token_urlsafe(24)
        save_admin_password(self.app, self.password, setup=True)
        client = browser_client(self.app)
        login = client.post("/admin/login", data={"username": "admin", "password": self.password})
        self.assertEqual(login.status_code, 302)
        settings = {"site_title": "Unser Haus", "interface_language": "de", "site_icon": photo("red")}
        self.assertEqual(client.post("/admin/settings", data=settings).status_code, 302)
        palette = client.post("/admin/settings/appearance", json={"action": "save", "id": "", "name": "Night", "palette": DARK})
        self.assertEqual(palette.status_code, 200)
        applied = client.post("/admin/settings/appearance", json={"action": "apply", "id": palette.json["selected"]})
        self.assertEqual(applied.status_code, 200)
        state = {"mode": "story", "screens": "both", "text": "Programm", "sort": 2, "tags": [], "frames": []}

        def save(data, media, kind):
            fields = {"state": json.dumps(data), "target": kind, "media": media,
                      "revision": data.get("revision", ""), "baseVersion": data.get("baseVersion", "")}
            result = client.post("/admin/posts/0/draft", data=fields)
            self.assertEqual(result.status_code, 200, result.text)
            return result.json

        for color in ("red", "green"):
            state["frames"].append({**DEFAULT_FRAME, "source": "upload", "caption": color})
            state = save(state, photo(color), "photo")
        state = save(state, (io.BytesIO(mp3(200)), "sound.mp3"), "audio")
        published = client.post("/admin/posts/0/publish", data={"revision": state["revision"]})
        self.assertEqual(published.status_code, 200)
        self.assertEqual(client.post("/admin/posts/create", data={
            "short_description": "First", "status": "active", "sort_order": 1,
        }).status_code, 302)
        save({"mode": "post", "screens": "tv", "text": "Not yet", "sort": 0, "tags": [],
              "frames": [{**DEFAULT_FRAME, "source": "upload"}]}, photo("blue"), "photo")
        events = client.get("/api/display?screen=tv").json["events"]
        self.assertEqual([item["short_description"] for item in events], ["First", "Programm"])
        self.assertEqual([frame["caption"] for frame in events[1]["story_slides"]], ["red", "green"])
        self.assertTrue(events[1]["story_audio"])
        inspect_media(self.source)

    def test_both_clean_schema_one_layouts_converge_without_implicit_grants(self):
        identities = set()
        for layout in ("current", "legacy"):
            target = self.root / layout
            copy_data(self.source, target)
            if layout == "legacy":
                with closing(sqlite3.connect(database_path(target))) as database:
                    database.execute("DROP TABLE admin_sessions")
            validate_schema(target, 1)
            migrate(target, 1, 2, self.progress)
            validate_devices(target)
            validate_schema(target, 2)
            validate_schema(target, 2, fixture=False)
            with self.assertRaisesRegex(UpdateError, "unknown_schema"):
                validate_schema(target, 2, fixture=True)
            compare_data(self.source, target)
            with read_database(database_path(target)) as database:
                self.assertEqual(schema_version(database), 2)
                site = database.execute("SELECT server_id, name, public_key FROM site_identity").fetchone()
                identities.add(site[0])
                self.assertEqual(site[1:], (None, None))
                for table in ("users", "user_roles", "devices", "device_grants", "post_access", "pairing_requests"):
                    self.assertIsNone(database.execute(f"SELECT * FROM {table}").fetchone())
        self.assertEqual(len(identities), 2)
        validate_schema(self.source, 1)

    def test_device_dispatch_from_unversioned_legacy_and_same_release_repair(self):
        copy_data(self.source, self.target)
        with closing(sqlite3.connect(database_path(self.target))) as database:
            database.execute("DROP TABLE admin_sessions")
            database.execute("PRAGMA user_version=0")
        migrate(self.target, 0, 2, self.progress, fixture=False)
        self.assertEqual(load(self.progress), {"migration": MIGRATION})
        validate_schema(self.target, 2)
        compare_data(self.source, self.target)
        before = database_path(self.target).read_bytes()
        migrate(self.target, 2, 2, self.progress)
        with self.assertRaisesRegex(UpdateError, "unknown_schema"):
            migrate(self.target, 2, 3, self.progress, fixture=True)
        with self.assertRaisesRegex(UpdateError, "missing_migration"):
            migrate(self.target, 2, 3, self.progress)
        self.assertEqual(database_path(self.target).read_bytes(), before)

    def test_fixture_dispatch_rejects_mixed_and_modified_layouts(self):
        for legacy in (False, True):
            for version in (2, 3):
                with self.subTest(legacy=legacy, version=version):
                    target = self.root / f"fixture-{legacy}-{version}"
                    copy_data(self.source, target)
                    if legacy:
                        with closing(sqlite3.connect(database_path(target))) as database:
                            database.execute("DROP TABLE admin_sessions")
                    migrate(target, 1, version, self.progress, fixture=True)
                    validate_schema(target, version)
                    validate_schema(target, version, fixture=True)
                    with self.assertRaisesRegex(UpdateError, "unknown_schema"):
                        validate_schema(target, version, fixture=False)
                    if version == 2:
                        with self.assertRaisesRegex(UpdateError, "unknown_schema"):
                            migrate(target, 2, 2, self.progress)
                    with closing(sqlite3.connect(database_path(target))) as database, database:
                        database.execute("UPDATE storage_catalog SET format=99")
                    with self.assertRaisesRegex(UpdateError, "unknown_schema"):
                        validate_schema(target, version)
                    with closing(sqlite3.connect(database_path(target))) as database, database:
                        database.execute("UPDATE storage_catalog SET format=?", (version - 1,))
                        database.execute("CREATE TABLE unexpected (id INTEGER)")
                    with self.assertRaisesRegex(UpdateError, "unknown_schema"):
                        validate_schema(target, version)

    def test_abrupt_exit_before_commit_preserves_old_slot_and_retry_preserves_every_record(self):
        self.populate()
        backup = self.root / "backup"
        copy_data(self.source, backup)
        copy_data(backup, self.target)
        interrupted = """
import os
import sys
from pathlib import Path
from kiosk.updates.device_schema import migrate_devices

steps = iter(range(100))
def interrupt():
    if next(steps) == 5:
        os._exit(79)

migrate_devices(Path(sys.argv[1]), Path(sys.argv[2]), cancelled=interrupt)
"""
        child = subprocess.run([sys.executable, "-B", "-c", interrupted, self.target, self.progress], timeout=20)
        self.assertEqual(child.returncode, 79)
        self.assertEqual(load(self.progress), {"migration": MIGRATION})
        with closing(sqlite3.connect(database_path(self.target))) as database:
            self.assertEqual(schema_version(database), 1)
        validate_schema(self.target, 1)
        compare_data(self.source, self.target)
        with patch("kiosk.updates.device_schema.sync_file", side_effect=OSError("interrupted after commit")):
            with self.assertRaises(OSError):
                migrate_devices(self.target, self.progress)
        validate_devices(self.target)
        with read_database(database_path(self.target)) as database:
            server_id = database.execute("SELECT server_id FROM site_identity").fetchone()
        migrate_devices(self.target, self.progress)
        with read_database(database_path(self.target)) as database:
            self.assertEqual(database.execute("SELECT server_id FROM site_identity").fetchone(), server_id)
            self.assertIsNone(database.execute("SELECT * FROM user_roles").fetchone())
            self.assertIsNone(database.execute("SELECT * FROM post_access").fetchone())
        for data in (backup, self.target):
            administrator(data, "admin", self.password)
            compare_data(self.source, data)
            inspect_media(data)
        validate_schema(self.source, 1)
        validate_schema(backup, 1)

    def test_unknown_and_fixture_layouts_are_rejected_without_writes(self):
        for version in (1, 2, 3, 99):
            target = self.root / str(version)
            copy_data(self.source, target)
            if version in (2, 3):
                migrate(target, 1, version, self.progress, fixture=True)
                validate_schema(target, version)
            else:
                with closing(sqlite3.connect(database_path(target))) as database:
                    database.execute("CREATE TABLE unexpected (id INTEGER)")
                    database.execute(f"PRAGMA user_version = {version}")
            before = database_path(target).read_bytes()
            with self.assertRaises(UpdateError):
                migrate_devices(target, self.progress)
            with self.assertRaises(UpdateError):
                validate_schema(target, 2, fixture=False)
            with self.assertRaises(UpdateError):
                validate_devices(target)
            self.assertEqual(database_path(target).read_bytes(), before)

    def test_reject_tampered_structure_or_missing_identity_on_resume(self):
        for index, command in enumerate(("ALTER TABLE devices ADD COLUMN bypass INTEGER", "DELETE FROM site_identity")):
            target = self.root / str(index)
            copy_data(self.source, target)
            migrate_devices(target, self.progress)
            with closing(sqlite3.connect(database_path(target))) as database, database:
                database.execute(command)
            with self.assertRaises(UpdateError):
                migrate_devices(target, self.progress)
            with self.assertRaises(UpdateError):
                validate_schema(target, 2)

    def test_pairing_permissions_revocation_and_versioned_receipts(self):
        self.populate()
        copy_data(self.source, self.target)
        migrate_devices(self.target, self.progress)
        first, second = uuid4().hex, uuid4().hex
        key = secrets.token_bytes(32)
        with closing(sqlite3.connect(database_path(self.target))) as db, db:
            db.execute("PRAGMA foreign_keys = ON")
            request = """INSERT INTO pairing_requests (id, platform, public_key, code_digest, created_at, expires_at)
                         VALUES (?, 'windows', ?, ?, 10, ?)"""
            values = uuid4().hex, key, secrets.token_bytes(32)
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(request, (*values, 311))
            db.execute(request, (*values, 310))
            register = """INSERT INTO devices (id, name, platform, public_key, mode, language, volume, approved_by, approved_at)
                          VALUES (?, ?, 'windows', ?, 'tv', 'de', 75, 1, 20)"""
            db.execute(register, (first, "Hall", key))
            db.execute(register, (second, "Cafe", secrets.token_bytes(32)))
            approve = "UPDATE pairing_requests SET status='approved', device_id=?"
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(approve, (second,))
            db.execute(approve, (first,))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(approve, (first,))
            self.assertEqual(db.execute("SELECT management_allowed FROM devices").fetchall(), [(0,), (0,)])
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE devices SET mode='management'")
            db.execute("INSERT INTO user_roles VALUES (1, 'admin')")
            db.execute("INSERT INTO device_groups VALUES (1, 'Floor')")
            db.execute("INSERT INTO device_group_members VALUES (1, ?)", (first,))
            db.execute("INSERT INTO device_grants VALUES (1, ?)", (first,))
            db.execute("INSERT INTO post_access (event_id, author_id, version) VALUES (1, 1, 4)")
            self.assertEqual(db.execute("SELECT shared FROM post_access").fetchone(), (0,))
            db.execute("INSERT INTO post_recipients VALUES (1, 4, ?)", (first,))
            receipt = "INSERT INTO delivery_receipts VALUES (1, ?, ?, ?)"
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(receipt, (4, second, 90))
            db.execute(receipt, (4, first, 101))
            db.execute(receipt, (4, first, 102))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE delivery_receipts SET applied_at=109")
            db.execute("INSERT INTO post_recipients VALUES (1, 4, ?)", (second,))
            db.execute("UPDATE post_access SET version=5")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(receipt, (4, second, 110))
            db.executemany("INSERT INTO post_recipients VALUES (1, 5, ?)", [(first,), (second,)])
            db.execute(receipt, (5, first, 111))
            db.execute("UPDATE devices SET revoked_at=112 WHERE id=?", (second,))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(receipt, (5, second, 113))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE devices SET revoked_at=NULL WHERE id=?", (second,))
            self.assertEqual(db.execute("SELECT version, applied_at FROM delivery_receipts ORDER BY version").fetchall(),
                             [(4, 101), (5, 111)])
        validate_devices(self.target)
        compare_data(self.source, self.target)
