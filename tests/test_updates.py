import base64
import hashlib
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from kiosk.app import create_app
from kiosk.core.credentials import change_local_admin, save_admin_password
from kiosk.updates.bootstrap import recover
from kiosk.updates.data import compare_data, copy_data, database_path, inspect_media, read_database, schema_version
from kiosk.updates.migrations import MIGRATIONS, migrate, validate_schema
from kiosk.updates.operations import administrator
from kiosk.updates.package import FORMAT, PLATFORM, PRODUCT, compatible, open_package, trust_keys
from kiosk.updates.platform import Busy, file_lock
from kiosk.updates.storage import CLI, ENTRY, RESUME_ENV, TRUST_ENV, Installation, UpdateError, canonical, load, write


class UpdateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.installation = Installation(self.root)
        self.installation.initialize()

    def fixture(self):
        data = self.root / "source"
        public = data / "kiosk/static/uploads"
        private = data / "instance/uploads"
        database = database_path(data)
        app = create_app({"INSTANCE_DIR": database.parent, "DATABASE_PATH": database, "BASE_DIR": data,
                          "PUBLIC_UPLOAD_DIR": public, "PRIVATE_UPLOAD_DIR": private})
        save_admin_password(app, "update-qa-fixture-password", setup=True)
        for directory in (public / "events/audio", public / "events/kiosk", private / "post-drafts/1/5"):
            directory.mkdir(parents=True)
        (public / "events/audio/sample.mp3").write_bytes(b"test-audio-content")
        (public / "events/kiosk/frame.jpg").write_bytes(b"test-frame-content")
        (private / "post-drafts/1/5/draft.jpg").write_bytes(b"test-draft-content")
        (data / "instance/launcher.json").write_text('{"host":"127.0.0.1","port":5089,"startup_page":"/tv"}', encoding="ascii")
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("DROP TABLE admin_sessions")
            db.execute("INSERT INTO events(id,title,created_at,updated_at) VALUES (5,'Old post','stamp','stamp')")
            db.execute("INSERT INTO event_story_slides VALUES (5,1,NULL,'/static/uploads/events/kiosk/frame.jpg',NULL,NULL)")
            db.execute("INSERT INTO event_story_audio VALUES (5,'/static/uploads/events/audio/sample.mp3')")
            db.execute("INSERT INTO post_presentation VALUES (5,3,'story',?,?)",
                       ('[{"duration":4000},{"duration":6000}]', '{"start":8500,"end":12000,"loop":true,"offset":700}'))
            db.execute("INSERT INTO post_drafts VALUES (1,5,'v1','stamp',?)",
                       ('{"frames":[{"source":"draft.jpg"}],"audio":{"source":"saved"}}',))
        return data

    def test_baseline_restore_and_chain_preserve_owned_files_and_records(self):
        source = self.fixture()
        snapshot = self.root / "snapshot"
        target = self.root / "candidate"
        administrator(source, "admin", "update-qa-fixture-password")
        with self.assertRaisesRegex(UpdateError, "invalid_credentials"):
            administrator(source, "admin", "wrong")
        copy_data(source, snapshot)
        copy_data(snapshot, target)
        progress = self.root / "progress.json"
        migrate(target, 0, 3, progress, fixture=True)
        self.assertEqual(load(progress)["migration"], "fixture-draft-storage-revision")
        for data in (source, snapshot, target):
            inspect_media(data)
        compare_data(source, target)
        with read_database(database_path(source)) as db:
            self.assertEqual(schema_version(db), 0)
        with read_database(database_path(target)) as db:
            self.assertEqual(schema_version(db), 3)
            self.assertEqual(db.execute("SELECT id FROM events").fetchall(), [(5,)])
            self.assertEqual(db.execute("SELECT storage_revision FROM post_drafts").fetchall(), [(1,)])
            self.assertEqual(db.execute("SELECT format FROM storage_catalog").fetchone(), (2,))
        (target / "kiosk/static/uploads/events/kiosk/frame.jpg").unlink()
        with self.assertRaisesRegex(UpdateError, "missing_referenced_media"):
            inspect_media(target)
        with self.assertRaisesRegex(UpdateError, "migration_lost_files"):
            compare_data(snapshot, target)

    def test_update_authorization_follows_the_administrator_id(self):
        data = self.fixture()
        db_path = database_path(data)
        app = create_app({"INSTANCE_DIR": db_path.parent, "DATABASE_PATH": db_path, "BASE_DIR": data})
        password = "update-qa-fixture-password"
        change_local_admin(app, "update-operator", password, "", "")
        administrator(data, "update-operator", password)
        with self.assertRaisesRegex(UpdateError, "invalid_credentials"):
            administrator(data, "admin", password)
        with closing(sqlite3.connect(db_path)) as db, db:
            db.execute("UPDATE settings SET value='99999' WHERE key='local_admin_id'")
        with self.assertRaisesRegex(UpdateError, "ambiguous_administrator"):
            administrator(data, "update-operator", password)

    def test_schema_one_accepts_reviewed_legacy_and_revocable_session_layouts(self):
        data = self.fixture()
        db_path = database_path(data)
        migrate(data, 0, 1, self.root / "migration-state.json")
        validate_schema(data, 1)
        create_app({"INSTANCE_DIR": db_path.parent, "DATABASE_PATH": db_path,
                    "BASE_DIR": data, "DATA_SCHEMA": 1})
        validate_schema(data, 1)
        with closing(sqlite3.connect(db_path)) as db, db:
            db.execute("ALTER TABLE admin_sessions ADD COLUMN unexpected TEXT")
        with self.assertRaisesRegex(UpdateError, "unknown_schema"):
            validate_schema(data, 1)

    def test_unknown_legacy_schema_and_failed_step_leave_original_data(self):
        source = self.fixture()
        target = self.root / "candidate"
        copy_data(source, target)
        progress = self.root / "progress.json"
        migrate(target, 0, 1, progress)
        with patch.dict(MIGRATIONS, {2: ("failing-step", (
            "ALTER TABLE post_drafts ADD COLUMN partial TEXT", "SELECT no_such_function()",
        ))}):
            with self.assertRaises(sqlite3.OperationalError):
                migrate(target, 1, 3, progress, fixture=True)
        with read_database(database_path(target)) as db:
            self.assertEqual(schema_version(db), 2)
            self.assertNotIn("partial", [row[1] for row in db.execute("PRAGMA table_info(post_drafts)")])
        self.assertEqual(load(progress)["migration"], "failing-step")
        compare_data(source, target)
        with closing(sqlite3.connect(database_path(source))) as db, db:
            db.execute("CREATE TABLE unrelated(id INTEGER)")
        with self.assertRaisesRegex(UpdateError, "unknown_legacy_schema"):
            migrate(source, 0, 1, progress)

    def test_interruption_uses_only_confirmed_pointer_and_resumes_server_mode(self):
        previous = {"slot": "1" * 32, "version": "1.0.0-light.2", "build": "3" * 40, "schema": 1}
        candidate = {"slot": "2" * 32, "version": "1.0.0-light.3", "build": "4" * 40, "schema": 1}
        installation = self.installation
        installation.commit(previous)
        write(installation.intent, {"id": "5" * 32, "previous": previous["slot"], "target": candidate["slot"], "running": False})
        self.assertEqual(recover(installation, installation.active()), {RESUME_ENV: "stopped"})
        self.assertEqual(load(installation.history)["state"], "restored")
        write(installation.intent, {"id": "6" * 32, "previous": previous["slot"], "target": candidate["slot"], "running": True})
        installation.commit(candidate)
        self.assertEqual(recover(installation, installation.active()), {RESUME_ENV: "running"})
        self.assertEqual(load(installation.history)["state"], "installed")
        self.assertEqual(installation.active(), candidate)
        self.assertEqual(recover(installation, installation.active()), {RESUME_ENV: "running"})

    def test_parallel_gate_and_shared_runtime_lease(self):
        with file_lock(self.installation.gate), file_lock(self.installation.lease, shared=True):
            with self.assertRaises(Busy), file_lock(self.installation.gate):
                self.fail("parallel updater got the gate")
            with self.assertRaises(Busy), file_lock(self.installation.lease):
                self.fail("update opened while a runtime was active")
            with file_lock(self.installation.lease, shared=True):
                pass
        with file_lock(self.installation.gate), file_lock(self.installation.lease):
            pass

    @patch("kiosk.updates.package.verify")
    def test_package_rejects_hash_path_version_and_extra_members(self, signature):
        files = {name: b"content" for name in (ENTRY, CLI, "_internal/build-id.txt", "_internal/update-release.json")}
        key = "a" * 64
        manifest = {"format": FORMAT, "product": PRODUCT, "platform": PLATFORM, "version": "1.0.0-light.3",
                    "build": "b" * 40, "schema": 1, "key": key, "sources": [{"version": "1.0.0-light.2", "schema": 1}]}

        def write_zip(index, *, tamper=False, extra=False):
            path = self.root / f"{index}.zip"
            value = {**manifest, "files": {name: {"sha256": hashlib.sha256(payload).hexdigest(), "size": len(payload)}
                                          for name, payload in files.items()}}
            with ZipFile(path, "w") as archive:
                archive.writestr("manifest.json", canonical(value))
                archive.writestr("manifest.sig", b"fixture signature")
                for name, payload in files.items():
                    archive.writestr(f"program/{name}", b"damaged" if tamper and name == ENTRY else payload)
                if extra:
                    archive.writestr("program/_internal/extra", b"extra")
            return path

        with open_package(write_zip(1), {key: {}}) as package:
            package.transfer()
            compatible(package.manifest, {"version": "1.0.0-light.2", "schema": 1})
            with self.assertRaisesRegex(UpdateError, "downgrade_or_same_version"):
                compatible(package.manifest, {"version": "1.0.0-light.3", "schema": 1})
            with self.assertRaisesRegex(UpdateError, "unsupported_source_release"):
                compatible(package.manifest, {"version": "1.0.0-light.2", "schema": 2})
        for index, mode, error in ((2, {"tamper": True}, "payload_hash_mismatch"),
                                   (3, {"extra": True}, "unexpected_archive_member")):
            with self.assertRaisesRegex(UpdateError, error), open_package(write_zip(index, **mode), {key: {}}) as package:
                package.transfer()
        files["_internal/../escaped.exe"] = b"unsafe"
        with self.assertRaisesRegex(UpdateError, "unsafe_package_path"), open_package(write_zip(4), {key: {}}):
            self.fail("an unsafe path passed validation")
        with self.assertRaisesRegex(UpdateError, "untrusted_signing_key"), open_package(write_zip(5), {}):
            self.fail("an unknown key passed validation")
        self.assertEqual(signature.call_count, 4)

    def test_shortage_stops_before_server_maintenance(self):
        from kiosk.updates.package import ensure_space

        with patch("kiosk.updates.package.shutil.disk_usage") as usage:
            usage.return_value.free = 2
            with self.assertRaisesRegex(UpdateError, "insufficient_disk_space"):
                ensure_space(self.root, 3)

    def test_packaged_updater_uses_embedded_trust_from_entry(self):
        release_modulus = b"\xe7" * 384
        key_id = hashlib.sha256(release_modulus).hexdigest()
        embedded = {key_id: {"modulus": base64.b64encode(release_modulus).decode("ascii"), "exponent": "AQAB"}}
        write(self.root / "update-trust.json", {"foreign": "edited file"})
        with patch("sys.frozen", True, create=True), patch.dict(os.environ, {TRUST_ENV: canonical(embedded).decode("ascii")}):
            self.assertEqual(trust_keys(self.installation), embedded)
        with patch("sys.frozen", True, create=True), patch.dict(os.environ, clear=True):
            with self.assertRaisesRegex(UpdateError, "embedded_trust_unavailable"):
                trust_keys(self.installation)


if __name__ == "__main__":
    unittest.main()
