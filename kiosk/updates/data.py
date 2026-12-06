import hashlib
import json
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import PurePosixPath

from kiosk.updates.storage import CLI, ENTRY, RUNTIME_FOLDERS, canonical, digest, files, require, safe_node, sync_file


LEGACY = {
    "version": "1.0.0-light.1",
    "build": "56f589dbc4c67ee1c50833f9e853a5e622eb7c35",
    "tree": "fd98f74ffd344bd7e03a7afddede5909305cf86f3884fc4f5db68c04d33e0be7",
    "schema": "98e932510a4c3e118dfa69ed189097ae31387870de24555b3811b5127bf22610",
}
DATABASES = ("instance/kiosk.sqlite", "instance/logs/reports.sqlite")


def read_database(path):
    safe_node(path)
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1))


def database_path(data):
    return data / DATABASES[0]


def check_integrity(database):
    require(database.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "database_integrity_failed")
    require(database.execute("PRAGMA foreign_key_check").fetchone() is None, "database_foreign_key_failed")


def schema_fingerprint(database):
    rows = database.execute("""
        SELECT type,name,tbl_name,sql FROM sqlite_master
        WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name
    """).fetchall()
    return hashlib.sha256(canonical(rows)).hexdigest()


def schema_version(database):
    number = database.execute("PRAGMA user_version").fetchone()[0]
    if number == 0:
        require(schema_fingerprint(database) == LEGACY["schema"], "unknown_legacy_schema")
    return number


def verify_legacy(program):
    paths = [program / ENTRY, program / CLI, *files(program / "_internal")]
    for path in paths:
        safe_node(path)
    identity = {path.relative_to(program).as_posix(): digest(path) for path in paths}
    require(hashlib.sha256(canonical(identity)).hexdigest() == LEGACY["tree"], "unsupported_legacy_build")
    with read_database(database_path(program)) as db:
        check_integrity(db)
        require(schema_version(db) == 0, "unknown_legacy_schema")


def data_files(data):
    for relative in RUNTIME_FOLDERS:
        folder = data / relative
        for parent in reversed(folder.relative_to(data).parents):
            if (data / parent).exists():
                safe_node(data / parent)
        if folder.exists() or folder.is_symlink():
            for child in files(folder):
                name = child.relative_to(data).as_posix()
                if not any(name == sqlite + suffix for sqlite in DATABASES for suffix in ("-wal", "-shm", "-journal")):
                    yield name, child


def data_size(data):
    return sum(path.stat().st_size for _, path in data_files(data))


def copy_file(source, destination, cancelled=lambda: None):
    checksum = hashlib.sha256()
    with source.open("rb") as reader, destination.open("xb") as writer:
        while chunk := reader.read(1024 * 1024):
            cancelled()
            checksum.update(chunk)
            writer.write(chunk)
        writer.flush()
        os.fsync(writer.fileno())
    require(digest(destination) == checksum.hexdigest(), "copy_verification_failed")


def sqlite_backup(source, destination, cancelled):
    with read_database(source) as previous, closing(sqlite3.connect(destination)) as copied:
        check_integrity(previous)
        previous.backup(copied, pages=128, progress=lambda *_: cancelled())
        check_integrity(copied)
    sync_file(destination)


def copy_data(source, target, cancelled=lambda: None):
    target.mkdir()
    for name, path in data_files(source):
        cancelled()
        destination = target / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        if name in DATABASES:
            sqlite_backup(path, destination, cancelled)
        else:
            copy_file(path, destination, cancelled)


def identifiers(db):
    return [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]


def quoted(name):
    return '"' + name.replace('"', '""') + '"'


def projection(db, tables=None):
    if tables is None:
        tables = {name: [row[1] for row in db.execute(f"PRAGMA table_info({quoted(name)})")] for name in identifiers(db)}
    result = {}
    for name, columns in tables.items():
        fields = ", ".join(map(quoted, columns))
        available = {row[1] for row in db.execute(f"PRAGMA table_info({quoted(name)})")}
        require(set(columns) <= available, "migration_lost_fields")
        checksum = hashlib.sha256()
        for row in db.execute(f"SELECT {fields} FROM {quoted(name)} ORDER BY {fields}"):
            checksum.update(repr(row).encode("utf-8", errors="surrogatepass") + b"\n")
        result[name] = (columns, checksum.hexdigest())
    return result


def compare_data(previous, target):
    original_files = dict(data_files(previous))
    updated_files = dict(data_files(target))
    require(original_files.keys() <= updated_files.keys(), "migration_lost_files")
    for name, source in original_files.items():
        if name in DATABASES:
            with read_database(source) as old, read_database(updated_files[name]) as new:
                check_integrity(new)
                expected = projection(old)
                require(projection(new, {table: columns for table, (columns, _) in expected.items()}) == expected,
                        "migration_changed_existing_records")
        else:
            require(digest(source) == digest(updated_files[name]), "migration_changed_existing_file")


def media_file(data, value):
    require(isinstance(value, str), "invalid_media_reference")
    relative = value.replace("\\", "/")
    if relative.startswith("/static/uploads/"):
        relative = "kiosk" + relative
    parts = PurePosixPath(relative).parts
    require("/".join(parts) == relative and not any(part in (".", "..") or ":" in part for part in parts)
            and (parts[:2] == ("instance", "uploads") or parts[:3] == ("kiosk", "static", "uploads")),
            "invalid_media_reference")
    path = data / relative
    require(path.is_file() and path.resolve() == path, "missing_referenced_media")


def inspect_media(data):
    with read_database(database_path(data)) as db:
        for table in ("events", "event_story_slides"):
            for row in db.execute(f"SELECT image_original,image_kiosk,image_tv,image_thumb FROM {table}"):
                for value in filter(None, row):
                    media_file(data, value)
        for (value,) in db.execute("SELECT audio_path FROM event_story_audio"):
            media_file(data, value)
        for (value,) in db.execute("SELECT value FROM settings WHERE key IN ('site_icon', 'site_icon_original') AND value != ''"):
            media_file(data, value)
        for owner, post, payload in db.execute("SELECT owner_id,post_id,payload FROM post_drafts"):
            state = json.loads(payload)
            for asset in filter(None, [*state["frames"], state["audio"]]):
                source = asset["source"]
                if not source.startswith("saved"):
                    require(PurePosixPath(source).name == source and "\\" not in source, "invalid_draft_asset")
                    media_file(data, f"instance/uploads/post-drafts/{owner}/{post}/{source}")


def program_files(program):
    return [program / ENTRY, program / CLI, *files(program / "_internal")]


def snapshot_program(source, target, cancelled):
    for path in program_files(source):
        safe_node(path)
        destination = target / path.relative_to(source)
        destination.parent.mkdir(parents=True, exist_ok=True)
        copy_file(path, destination, cancelled)


def copy_tree(source, target, cancelled):
    target.mkdir()
    for path in files(source):
        destination = target / path.relative_to(source)
        destination.parent.mkdir(parents=True, exist_ok=True)
        copy_file(path, destination, cancelled)


def roomy_copy_bytes(source, program):
    files_size = data_size(source)
    program_size = sum(path.stat().st_size for path in program_files(program))
    return files_size * 3 + program_size + 64 * 1024**2
