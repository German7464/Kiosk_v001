import hashlib
import sqlite3
from contextlib import closing

from kiosk.updates.data import LEGACY, check_integrity, database_path, read_database, schema_fingerprint, schema_version
from kiosk.updates.storage import require, sync_file, write


BASE_SCHEMA = 1
DEVICE_MARKER = "_internal/device-schema-v2"
DEVICE_FORMAT = b"site-device-access\n"
BASE_SCHEMA_FINGERPRINTS = {
    LEGACY["schema"],
    "1a0440d4fa5c607acba4c83fb7d363e32d0f790d0ce74c4672c63995472cbb41",
}
FIXTURE_FINGERPRINTS = {
    2: {
        "ebc3cda9b1c395b0dea4f6872892242151f2c86943edd29040e25e9997597422",
        "f09a21c197a77a5e129158761a77d3c6f6e1676f5decb3778de5723f9816d6c3",
    },
    3: {
        "46de650fc42086141653db488f6b4829a759d73011c97e25ffccaf1c7409bc95",
        "3088b8400d8d9d71cd0b8d9bd189eac4855fe908fe62c84c182c3303b401999f",
    },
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


def manifest_fixture(manifest):
    schema = manifest["schema"]
    require(schema in (1, 2, 3), "missing_migration")
    marker = manifest["files"].get(DEVICE_MARKER)
    if marker is not None:
        require(schema == 2 and marker == {"size": len(DEVICE_FORMAT), "sha256": hashlib.sha256(DEVICE_FORMAT).hexdigest()},
                "candidate_schema_mismatch")
    return schema > 1 and marker is None


def program_fixture(program, schema):
    marker = program / DEVICE_MARKER
    require(schema in (1, 2, 3), "missing_migration")
    if marker.exists():
        require(schema == 2 and marker.read_bytes() == DEVICE_FORMAT, "candidate_schema_mismatch")
        return False
    return schema > 1


def validate_schema(data, expected, *, fixture=None):
    from kiosk.updates.device_schema import DEVICE_SCHEMA, DEVICE_SCHEMA_FINGERPRINT, verify_devices

    require(type(expected) is int and (fixture is None or type(fixture) is bool), "unknown_schema")
    with read_database(database_path(data)) as database, database:
        database.execute("BEGIN")
        require(schema_version(database) == expected, "source_schema_mismatch")
        fingerprint = schema_fingerprint(database)
        if expected == DEVICE_SCHEMA and fingerprint == DEVICE_SCHEMA_FINGERPRINT:
            require(fixture is not True, "unknown_schema")
            verify_devices(database)
            return
        check_integrity(database)
        if expected == BASE_SCHEMA:
            require(fingerprint in BASE_SCHEMA_FINGERPRINTS, "unknown_schema")
        elif expected in FIXTURE_FINGERPRINTS:
            require(fixture is not False and fingerprint in FIXTURE_FINGERPRINTS[expected], "unknown_schema")
            catalog = database.execute("SELECT format FROM storage_catalog WHERE name='posts'").fetchone()
            require(catalog == (expected - 1,), "unknown_schema")
        else:
            require(expected == 0, "unknown_schema")


def migrate(data, start, end, progress, *, fixture=False):
    from kiosk.updates.device_schema import DEVICE_SCHEMA, migrate_devices

    require(type(fixture) is bool and type(start) is int and type(end) is int
            and 0 <= start <= end <= (3 if fixture else DEVICE_SCHEMA), "missing_migration")
    if not fixture and end == DEVICE_SCHEMA:
        if start == 0:
            migrate(data, start, BASE_SCHEMA, progress)
        else:
            validate_schema(data, start, fixture=False)
        migrate_devices(data, progress)
        return
    validate_schema(data, start, fixture=fixture)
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
    validate_schema(data, end, fixture=fixture)
