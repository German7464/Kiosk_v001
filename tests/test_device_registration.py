import secrets
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from kiosk.app import create_app
from kiosk.core.credentials import admin_password_matches, local_admin, save_admin_password
from kiosk.features.devices import Registration, RegistrationError
from kiosk.updates.data import database_path
from kiosk.updates.device_schema import migrate_devices


class DeviceRegistrationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.path = database_path(root)
        self.app = create_app({
            "TESTING": True, "BASE_DIR": root, "INSTANCE_DIR": self.path.parent, "DATABASE_PATH": self.path,
            "PRIVATE_UPLOAD_DIR": root / "instance/uploads", "PUBLIC_UPLOAD_DIR": root / "kiosk/static/uploads",
            "STATIC_FOLDER": root / "kiosk/static", "DATA_SCHEMA": 1,
        })
        migrate_devices(root, root / "migration.json")
        self.db = self.connect()
        self.addCleanup(self.db.close)
        self.now = 7000
        self.secret = secrets.token_bytes(32)
        self.service = self.restart()
        self.owner = {"username": "admin", "password": secrets.token_urlsafe(24)}
        self.setup = {**self.owner, "name": "Kulturhaus", "public_key": secrets.token_bytes(32)}
        self.display = {"name": "Lobby", "mode": "tv", "language": "de", "volume": 61}

    def connect(self):
        database = sqlite3.connect(self.path, timeout=5)
        database.row_factory = sqlite3.Row
        database.execute("PRAGMA foreign_keys=ON")
        return database

    def restart(self):
        return Registration(self.secret, clock=lambda: self.now)

    def configure(self):
        self.site = self.service.configure(self.db, **self.setup)

    def begin(self, public_key=None, **changes):
        parameters = {"server_id": self.site, "source": "fixture", "platform": "windows",
                      "public_key": public_key or secrets.token_bytes(32)}
        return self.service.begin(self.db, **{**parameters, **changes})

    def approve(self, ticket, **changes):
        return self.service.approve(self.db, ticket.request_id, ticket.code,
                                    **{**self.owner, **self.display, **changes})

    def test_local_setup_and_management_without_prior_pairing(self):
        with self.assertRaisesRegex(RegistrationError, "invalid_password"):
            self.service.configure(self.db, **{**self.setup, "password": "short"})
        self.assertIsNone(local_admin(self.db))
        self.configure()
        self.assertTrue(admin_password_matches(local_admin(self.db), self.owner["password"]))
        self.assertEqual(self.service.configure(self.db, **self.setup), self.site)
        with self.assertRaisesRegex(RegistrationError, "site_already_configured"):
            self.service.configure(self.db, **{**self.setup, "public_key": secrets.token_bytes(32)})
        local = {"language": "ru", "name": "Server", "public_key": secrets.token_bytes(32)}
        with self.assertRaisesRegex(RegistrationError, "invalid_credentials"):
            self.service.approve_local(self.db, **local, username="admin", password="wrong")
        identifier = self.service.approve_local(self.db, **local, **self.owner)
        device = self.db.execute("SELECT * FROM devices WHERE id=?", (identifier,)).fetchone()
        self.assertEqual((device["mode"], device["management_allowed"]), ("management", 1))
        self.assertIsNone(self.db.execute("SELECT * FROM pairing_requests").fetchone())
        self.assertEqual(self.db.execute("SELECT value FROM settings WHERE key='content_version'").fetchone()[0], "1")

    def test_established_owner_cannot_be_replaced_or_changed_during_authentication(self):
        save_admin_password(self.app, self.owner["password"], setup=True)
        stored = local_admin(self.db)
        with self.assertRaisesRegex(RegistrationError, "invalid_credentials"):
            self.service.configure(self.db, **{**self.setup, "password": secrets.token_urlsafe(24)})
        self.assertEqual(local_admin(self.db), stored)
        self.assertIsNone(self.db.execute("SELECT * FROM user_roles").fetchone())

        def reset_elsewhere(user, supplied):
            valid = admin_password_matches(user, supplied)
            save_admin_password(self.app, secrets.token_urlsafe(24))
            return valid

        with patch("kiosk.features.devices.registration.admin_password_matches", side_effect=reset_elsewhere):
            with self.assertRaisesRegex(RegistrationError, "owner_changed"):
                self.configure()
        self.assertIsNone(self.db.execute("SELECT public_key FROM site_identity").fetchone()[0])
        self.assertIsNone(self.db.execute("SELECT * FROM user_roles").fetchone())

    def test_code_disclosure_expiry_cancellation_and_collision_retry(self):
        self.configure()
        with self.assertRaisesRegex(RegistrationError, "wrong_server"):
            self.begin(server_id=uuid4().hex)
        with patch("kiosk.features.devices.registration.secrets.choice", side_effect="ABCDEFABCDEFZYXWVU"):
            first = self.begin()
            second = self.begin(platform="android")
        self.assertEqual(first.code, "ABC-DEF")
        self.assertEqual(second.code, "ZYX-WVU")
        self.assertNotIn(first.code, repr(first))
        self.assertEqual(first.expires_at, self.now + 300)
        self.assertNotIn(b"ABCDEF", self.path.read_bytes())
        pending = self.service.pending(self.db, **self.owner)
        self.assertEqual({item["platform"] for item in pending}, {"windows", "android"})
        self.assertEqual(set(pending[0]), {"id", "platform", "expires_at", "key_fingerprint"})
        with self.assertRaisesRegex(RegistrationError, "invalid_cancellation"):
            self.service.cancel(self.db, first.request_id, second.cancel_token)
        self.service.cancel(self.db, first.request_id, first.cancel_token)
        with self.assertRaisesRegex(RegistrationError, "request_closed"):
            self.approve(first)
        self.now += 300
        with self.assertRaisesRegex(RegistrationError, "request_closed"):
            self.approve(second)
        self.assertEqual(self.service.pending(self.db, **self.owner), [])
        self.assertEqual({row[0] for row in self.db.execute("SELECT status FROM pairing_requests")}, {"cancelled", "expired"})

    def test_lockout_survives_restart_and_request_budget_cannot_be_reset_by_cancelling(self):
        self.configure()
        key = secrets.token_bytes(32)
        ticket = self.begin(key)
        for _ in range(5):
            with self.assertRaisesRegex(RegistrationError, "invalid_code"):
                self.service.approve(self.db, ticket.request_id, "000-000", **self.owner, **self.display)
        self.service = self.restart()
        with self.assertRaisesRegex(RegistrationError, "request_closed"):
            self.approve(ticket)
        row = self.db.execute("SELECT attempts, status FROM pairing_requests").fetchone()
        self.assertEqual(tuple(row), (5, "locked"))
        for _ in range(4):
            ticket = self.begin(key)
            self.service.cancel(self.db, ticket.request_id, ticket.cancel_token)
        self.service = self.restart()
        with self.assertRaisesRegex(RegistrationError, "rate_limited"):
            self.begin(key, source="other")
        self.now += 300
        self.begin(key)

    def test_rotating_device_keys_cannot_bypass_source_budget(self):
        self.configure()
        for _ in range(30):
            self.begin()
        with self.assertRaisesRegex(RegistrationError, "rate_limited"):
            self.begin()
        self.begin(source="another")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM pairing_requests").fetchone()[0], 31)

    def test_refuse_unverified_schema_and_malformed_settings_before_approval(self):
        self.configure()
        ticket = self.begin()
        for field, value in (("language", []), ("name", " \t "), ("volume", 101), ("volume", False), ("mode", "other")):
            with self.subTest(field=field, value=value), self.assertRaises(RegistrationError):
                self.approve(ticket, **{field: value})
        self.assertIsNone(self.db.execute("SELECT * FROM devices").fetchone())
        self.db.execute("ALTER TABLE devices ADD COLUMN unexpected TEXT")
        with self.assertRaisesRegex(RegistrationError, "device_schema_required"):
            self.approve(ticket)
        self.assertEqual(self.db.execute("SELECT status FROM pairing_requests").fetchone()[0], "pending")

    def test_pairing_is_display_only_and_revocation_survives_restart(self):
        self.configure()
        key = secrets.token_bytes(32)
        ticket = self.begin(key, platform="android")
        with self.assertRaisesRegex(RegistrationError, "already_pending"):
            self.begin(key)
        with self.assertRaisesRegex(RegistrationError, "invalid_mode"):
            self.approve(ticket, mode="management")
        with self.assertRaisesRegex(RegistrationError, "invalid_credentials"):
            self.approve(ticket, password="wrong")
        self.now += 299
        self.service = self.restart()
        device_id = self.approve(ticket)
        device = self.db.execute("SELECT * FROM devices WHERE id=?", (device_id,)).fetchone()
        for parameter, value in self.display.items():
            self.assertEqual(device[parameter], value)
        self.assertEqual((device["management_allowed"], device["platform"], device["public_key"]), (0, "android", key))
        with self.assertRaisesRegex(RegistrationError, "request_closed"):
            self.approve(ticket)
        with self.assertRaisesRegex(RegistrationError, "already_registered"):
            self.begin(key)
        self.service.revoke(self.db, device_id, **self.owner)
        self.service = self.restart()
        with self.assertRaisesRegex(RegistrationError, "revoked_device"):
            self.begin(key)
        with self.assertRaisesRegex(RegistrationError, "revoked_device"):
            self.service.approve_local(self.db, **self.owner, name="Server", language="en", public_key=key)

    def test_competing_approvals_commit_once_and_late_error_leaves_pending_request(self):
        self.configure()
        ticket = self.begin()
        self.db.execute("""CREATE TEMP TRIGGER fail_approval BEFORE UPDATE ON pairing_requests
                           WHEN NEW.status='approved' BEGIN SELECT RAISE(ABORT, 'interrupted'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "interrupted"):
            self.approve(ticket)
        self.db.execute("DROP TRIGGER fail_approval")
        self.assertIsNone(self.db.execute("SELECT * FROM devices").fetchone())
        self.assertEqual(self.db.execute("SELECT status FROM pairing_requests").fetchone()[0], "pending")
        ready = threading.Barrier(2)

        def compete():
            with closing(self.connect()) as database:
                ready.wait(timeout=5)
                try:
                    return self.service.approve(database, ticket.request_id, ticket.code, **self.owner, **self.display)
                except RegistrationError as error:
                    return str(error)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(compete) for _ in range(2)]
            outcomes = [result.result(timeout=10) for result in results]
        approved = self.db.execute("SELECT id FROM devices").fetchall()
        self.assertEqual(len(approved), 1)
        self.assertCountEqual(outcomes, ["request_closed", approved[0][0]])
