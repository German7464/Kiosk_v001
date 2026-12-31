import sqlite3
from contextlib import closing
from uuid import uuid4

from kiosk.updates.data import LEGACY, check_integrity, database_path, read_database, schema_fingerprint, schema_version
from kiosk.updates.migrations import BASE_SCHEMA_FINGERPRINTS
from kiosk.updates.storage import require, safe_node, sync_file, write


DEVICE_SCHEMA = 2
DEVICE_SCHEMA_FINGERPRINT = "a2102806ebf22c8c787d27dbb463d5fbfbdedf580fdf2dabff93076e99c422b7"
MIGRATION = "site-device-access"

ADMIN_SESSIONS = """CREATE TABLE admin_sessions (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
                issued_at INTEGER NOT NULL,
                seen_at INTEGER NOT NULL
            )"""

STATEMENTS = (
    """CREATE TABLE site_identity (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        server_id TEXT NOT NULL UNIQUE CHECK (length(server_id) = 32 AND server_id NOT GLOB '*[^0-9a-f]*'),
        name TEXT CHECK (length(trim(name)) BETWEEN 1 AND 120),
        public_key BLOB CHECK (length(public_key) > 0),
        CHECK ((name IS NULL) = (public_key IS NULL))
    ) STRICT""",
    """CREATE TABLE user_roles (
        user_id INTEGER PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
        role TEXT NOT NULL CHECK (role IN ('admin', 'staff'))
    ) STRICT""",
    """CREATE TABLE devices (
        id TEXT PRIMARY KEY CHECK (length(id) = 32 AND id NOT GLOB '*[^0-9a-f]*'),
        name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 120),
        platform TEXT NOT NULL CHECK (platform IN ('windows', 'android')),
        public_key BLOB NOT NULL UNIQUE CHECK (length(public_key) > 0),
        mode TEXT NOT NULL CHECK (mode IN ('kiosk', 'tv', 'management')),
        language TEXT NOT NULL CHECK (language IN ('ru', 'en', 'de')),
        volume INTEGER NOT NULL CHECK (volume BETWEEN 0 AND 100),
        approved_by INTEGER NOT NULL REFERENCES users (id),
        approved_at INTEGER NOT NULL CHECK (approved_at >= 0),
        management_allowed INTEGER NOT NULL DEFAULT 0 CHECK (management_allowed IN (0, 1)),
        revoked_at INTEGER CHECK (revoked_at >= approved_at),
        CHECK (mode <> 'management' OR management_allowed = 1),
        UNIQUE (id, public_key, platform)
    ) STRICT""",
    """CREATE TRIGGER keep_device_revocation BEFORE UPDATE ON devices
        WHEN OLD.revoked_at IS NOT NULL
        BEGIN SELECT RAISE(ABORT, 'device_revoked'); END""",
    """CREATE TABLE device_groups (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL UNIQUE CHECK (length(trim(name)) BETWEEN 1 AND 120)
    ) STRICT""",
    """CREATE TABLE device_group_members (
        group_id INTEGER NOT NULL REFERENCES device_groups (id) ON DELETE CASCADE,
        device_id TEXT NOT NULL REFERENCES devices (id),
        PRIMARY KEY (group_id, device_id)
    ) STRICT""",
    """CREATE TABLE device_grants (
        user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
        device_id TEXT NOT NULL REFERENCES devices (id),
        PRIMARY KEY (user_id, device_id)
    ) STRICT""",
    """CREATE TABLE pairing_requests (
        id TEXT PRIMARY KEY CHECK (length(id) = 32 AND id NOT GLOB '*[^0-9a-f]*'),
        platform TEXT NOT NULL CHECK (platform IN ('windows', 'android')),
        public_key BLOB NOT NULL CHECK (length(public_key) > 0),
        code_digest BLOB NOT NULL CHECK (length(code_digest) = 32),
        created_at INTEGER NOT NULL CHECK (created_at >= 0),
        expires_at INTEGER NOT NULL CHECK (expires_at > created_at AND expires_at <= created_at + 300),
        attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
        status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'cancelled', 'expired', 'locked')),
        device_id TEXT UNIQUE,
        FOREIGN KEY (device_id, public_key, platform) REFERENCES devices (id, public_key, platform),
        CHECK ((status = 'approved') = (device_id IS NOT NULL))
    ) STRICT""",
    "CREATE UNIQUE INDEX pending_code ON pairing_requests (code_digest) WHERE status = 'pending'",
    "CREATE UNIQUE INDEX pending_device ON pairing_requests (public_key) WHERE status = 'pending'",
    """CREATE TRIGGER keep_pairing_result BEFORE UPDATE ON pairing_requests
        WHEN OLD.status <> 'pending'
        BEGIN SELECT RAISE(ABORT, 'pairing_closed'); END""",
    """CREATE TABLE post_access (
        event_id INTEGER PRIMARY KEY REFERENCES events (id) ON DELETE CASCADE,
        author_id INTEGER NOT NULL REFERENCES users (id),
        shared INTEGER NOT NULL DEFAULT 0 CHECK (shared IN (0, 1)),
        version INTEGER NOT NULL CHECK (version > 0)
    ) STRICT""",
    """CREATE TABLE post_recipients (
        event_id INTEGER NOT NULL REFERENCES post_access (event_id) ON DELETE CASCADE,
        version INTEGER NOT NULL CHECK (version > 0),
        device_id TEXT NOT NULL REFERENCES devices (id),
        PRIMARY KEY (event_id, version, device_id)
    ) STRICT""",
    """CREATE TABLE delivery_receipts (
        event_id INTEGER NOT NULL,
        version INTEGER NOT NULL,
        device_id TEXT NOT NULL,
        applied_at INTEGER NOT NULL CHECK (applied_at >= 0),
        PRIMARY KEY (event_id, version, device_id),
        FOREIGN KEY (event_id, version, device_id) REFERENCES post_recipients (event_id, version, device_id)
            ON DELETE CASCADE
    ) STRICT""",
    """CREATE TRIGGER current_delivery BEFORE INSERT ON delivery_receipts
        WHEN NOT EXISTS (
            SELECT 1 FROM post_access JOIN events ON events.id = post_access.event_id
            JOIN devices ON devices.id = NEW.device_id
            WHERE post_access.event_id = NEW.event_id AND post_access.version = NEW.version
                AND events.status = 'active' AND devices.revoked_at IS NULL
        )
        BEGIN SELECT RAISE(ABORT, 'inactive_delivery'); END""",
    """CREATE TRIGGER keep_first_receipt BEFORE INSERT ON delivery_receipts
        WHEN EXISTS (SELECT 1 FROM delivery_receipts
            WHERE event_id = NEW.event_id AND version = NEW.version AND device_id = NEW.device_id)
        BEGIN SELECT RAISE(IGNORE); END""",
    """CREATE TRIGGER immutable_receipt BEFORE UPDATE ON delivery_receipts
        BEGIN SELECT RAISE(ABORT, 'immutable_receipt'); END""",
)


def verify_devices(database):
    require(schema_version(database) == DEVICE_SCHEMA and schema_fingerprint(database) == DEVICE_SCHEMA_FINGERPRINT,
            "unknown_device_schema")
    check_integrity(database)
    require(database.execute("SELECT COUNT(*) FROM site_identity").fetchone() == (1,), "missing_site_identity")
    model = database.execute("SELECT value FROM settings WHERE key='axis.model'").fetchone()
    if model:
        require(model[0] in ("group-feeds-v1", "group-feeds-v2"), "unknown_device_schema")
        verify_feeds(database)


def verify_feeds(db):
    require(db.execute("""SELECT 1 FROM device_groups WHERE id=0
                       AND EXISTS (SELECT 1 FROM settings WHERE key='access_mode' AND value='restricted')
                       AND EXISTS (SELECT 1 FROM settings WHERE key='axis.policy' AND length(value)=32)
                       AND NOT EXISTS (SELECT 1 FROM post_recipients)
                       AND NOT EXISTS (SELECT 1 FROM device_grants)""").fetchone(), "candidate_access_mismatch")
    require(not db.execute("""SELECT 1 FROM devices d WHERE revoked_at IS NULL AND mode<>'management'
                           AND (SELECT count(*) FROM device_group_members WHERE device_id=d.id)<>1""").fetchone(),
            "candidate_access_mismatch")
    require(not db.execute("""SELECT 1 FROM events e LEFT JOIN post_access a ON a.event_id=e.id
                           LEFT JOIN settings s ON s.key='axis.post.' || e.id
                           LEFT JOIN device_groups g ON g.id=s.value
                           LEFT JOIN settings c ON c.key='axis.closed.' || g.id
                           LEFT JOIN post_presentation p ON p.event_id=e.id
                           WHERE a.event_id IS NULL OR g.id IS NULL OR COALESCE(p.screens,3)<>3
                           OR NOT EXISTS (SELECT 1 FROM settings WHERE key='axis.edition.' || e.id)
                           OR (a.shared=1 AND (e.status<>'active' OR c.value='1'))""").fetchone(),
            "candidate_access_mismatch")
    require(not db.execute("""SELECT 1 FROM user_roles r JOIN settings s ON s.key='axis.work.' || r.user_id
                           LEFT JOIN device_groups g ON g.id=s.value WHERE g.id IS NULL""").fetchone(),
            "candidate_access_mismatch")
    if db.execute("SELECT 1 FROM users").fetchone():
        require(db.execute("""SELECT 1 FROM user_roles r JOIN settings s ON s.key='local_admin_id' AND s.value=r.user_id
                           LEFT JOIN settings b ON b.key='axis.blocked.' || r.user_id
                           WHERE r.role='admin' AND COALESCE(b.value,'0')='0'""").fetchone(), "missing_administrator")


def validate_devices(data):
    with read_database(database_path(data)) as database, database:
        database.execute("BEGIN")
        verify_devices(database)


def create_device_tables(database, *, cancelled=lambda: None):
    require(database.in_transaction and schema_version(database) == 1, "source_schema_mismatch")
    fingerprint = schema_fingerprint(database)
    require(fingerprint in BASE_SCHEMA_FINGERPRINTS, "unknown_schema")
    check_integrity(database)
    if fingerprint == LEGACY["schema"]:
        database.execute(ADMIN_SESSIONS)
    for statement in STATEMENTS:
        cancelled()
        database.execute(statement)
    database.execute("INSERT INTO site_identity (singleton, server_id) VALUES (1, ?)", (uuid4().hex,))
    database.execute(f"PRAGMA user_version = {DEVICE_SCHEMA}")
    verify_devices(database)


def migrate_devices(data, progress, *, cancelled=lambda: None):
    path = database_path(data)
    for node in (data, path.parent, path):
        safe_node(node)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True, timeout=1)) as database:
        database.execute("PRAGMA trusted_schema = OFF")
        database.execute("PRAGMA foreign_keys = ON")
        with database:
            database.execute("BEGIN IMMEDIATE")
            version = schema_version(database)
            require(version in (1, DEVICE_SCHEMA), "source_schema_mismatch")
            if version == 1:
                write(progress, {"migration": MIGRATION})
                create_device_tables(database, cancelled=cancelled)
            else:
                verify_devices(database)
            cancelled()
    sync_file(path)
    validate_devices(data)
