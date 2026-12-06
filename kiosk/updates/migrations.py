import sqlite3
from contextlib import closing

from kiosk.updates.data import LEGACY, check_integrity, database_path, read_database, schema_fingerprint, schema_version
from kiosk.updates.storage import require, sync_file, write


BASE_SCHEMA = 1
BASE_SCHEMA_FINGERPRINTS = {
    LEGACY["schema"],
    "1a0440d4fa5c607acba4c83fb7d363e32d0f790d0ce74c4672c63995472cbb41",
}


MIGRATIONS = {
    0: ("legacy-schema-id", ()),
    1: ("fixture-storage-catalog", (
        "CREATE TABLE storage_catalog (name TEXT PRIMARY KEY, format INTEGER NOT NULL)",
        "INSERT INTO storage_catalog VALUES ('posts', 1)",
    )),
    2: ("fixture-draft-storage-revision", (
        "ALTER TABLE post_drafts ADD COLUMN storage_revision INTEGER NOT NULL DEFAULT 1",
        "UPDATE storage_catalog SET format=2 WHERE name='posts'",
    )),
}


def validate_schema(data, expected):
    with read_database(database_path(data)) as database:
        check_integrity(database)
        require(schema_version(database) == expected, "source_schema_mismatch")
        if expected == BASE_SCHEMA:
            require(schema_fingerprint(database) in BASE_SCHEMA_FINGERPRINTS, "unknown_schema")
        elif expected in (2, 3):
            catalog = database.execute("SELECT format FROM storage_catalog WHERE name='posts'").fetchone()
            require(catalog == (expected - 1,), "unknown_schema")
        else:
            require(expected == 0, "unknown_schema")


def migrate(data, start, end, progress, *, fixture=False):
    require(0 <= start <= end and (end <= BASE_SCHEMA or fixture and end <= 3), "missing_migration")
    validate_schema(data, start)
    path = database_path(data)
    for version in range(start, end):
        identifier, statements = MIGRATIONS[version]
        write(progress, {"migration": identifier})
        with closing(sqlite3.connect(path)) as database:
            database.execute("PRAGMA foreign_keys=ON")
            with database:
                database.execute("BEGIN IMMEDIATE")
                for statement in statements:
                    database.execute(statement)
                database.execute(f"PRAGMA user_version={version + 1}")
                check_integrity(database)
        sync_file(path)
    validate_schema(data, end)
