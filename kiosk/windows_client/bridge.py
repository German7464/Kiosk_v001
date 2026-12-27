import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from kiosk.core.credentials import USERNAME_PATTERN
from kiosk.features.api.pages import BUNDLED_WEB_VERSION
from kiosk.features.devices.visibility import access_mode
from kiosk.updates.backup import PROOF, verify_program
from kiosk.updates.data import (
    copy_file, database_path, inspect_media, projection, read_database, sqlite_backup,
)
from kiosk.updates.device_schema import validate_devices
from kiosk.updates.migrations import program_fixture
from kiosk.updates.operations import administrator
from kiosk.updates.package import MAX_MANIFEST, SUFFIX, ensure_space, trust_keys, validate_keys
from kiosk.updates.page_install import MAX_PAGE_PACKAGE, page_state, read_payload, read_release, save_page_state, validate_payload
from kiosk.updates.platform import Busy, file_lock, private_directory
from kiosk.updates.storage import (
    BUILD, Installation, UpdateError, files, load, require, safe_node, valid_id, version_order, write,
)


SOURCE = "1.0.0-light.16"


def verify_source(source, target, active, owner):
    require(active["version"] == SOURCE and active["schema"] == 2, "unsupported_source_release")
    slot = source.slot(active["slot"])
    data = slot / "data"
    for path in (source.state / "slots", slot, slot / "program", slot / "program/_internal", data, data / "instance"):
        safe_node(path)
    for name, limit in zip(PROOF, (MAX_MANIFEST, 512), strict=True):
        require((slot / name).is_file() and 0 < safe_node(slot / name).st_size <= limit, "signed_program_required")
    verify_program(slot, target, active)
    require(not program_fixture(slot / "program", 2), "candidate_schema_mismatch")
    require((slot / "program/_internal/build-id.txt").read_text(encoding="ascii").strip() == active["build"],
            "backup_release_mismatch")
    validate_devices(data)
    administrator(data, **owner)
    with read_database(database_path(data)) as database:
        require(database.execute("SELECT public_key FROM site_identity").fetchone() == (None,)
                and database.execute("SELECT COUNT(*) FROM users").fetchone() == (1,)
                and access_mode(database) == "legacy"
                and not any(database.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
                            for table in ("devices", "pairing_requests", "post_access", "user_roles")),
                "unconfigured_site_required")
    inspect_media(data)
    return data


def copy_publications(data, destination):
    media = []
    for folder in (data / "instance/uploads", data / "kiosk/static/uploads"):
        if os.path.lexists(folder):
            require(folder.resolve() == folder, "invalid_media_reference")
            media.extend(files(folder))
    size = safe_node(database_path(data)).st_size
    for path in media:
        info = safe_node(path)
        require(info.st_nlink == 1, "invalid_media_reference")
        size += info.st_size
    destination.parent.mkdir()
    ensure_space(destination.parent, size + 64 * 1024**2)
    snapshot = database_path(destination)
    snapshot.parent.mkdir(parents=True)
    sqlite_backup(database_path(data), snapshot, lambda: None)
    with closing(sqlite3.connect(snapshot)) as database, database:
        database.execute("PRAGMA trusted_schema=OFF")
        database.execute("DELETE FROM admin_sessions")
    for path in media:
        output = destination / path.relative_to(data)
        output.parent.mkdir(parents=True, exist_ok=True)
        copy_file(path, output)
    validate_devices(destination)
    inspect_media(destination)
    with read_database(database_path(data)) as original, read_database(snapshot) as copied:
        expected = projection(original)
        actual = projection(copied)
        expected.pop("admin_sessions")
        actual.pop("admin_sessions")
        require(actual == expected and not copied.execute("SELECT 1 FROM admin_sessions LIMIT 1").fetchone(),
                "migration_changed_existing_records")


def adopt_managed(root, destination, resources, *, username, password):
    require(os.name == "nt", "windows_required")
    from kiosk.updates.platform import drive_type

    source = Installation(root)
    destination = Path(destination).absolute()
    require(isinstance(username, str) and USERNAME_PATTERN.fullmatch(username), "invalid_credentials")
    require(source.root == Path(root).absolute() and drive_type(source.root.anchor) == 3
            and drive_type(destination.anchor) == 3, "local_installation_required")
    require(destination.parent.is_dir() and destination.resolve() == destination and not os.path.lexists(destination)
            and not destination.is_relative_to(source.root), "empty_destination_required")
    release = load(resources / "lab.json")
    require(isinstance(release, dict) and release.get("version") == SOURCE and valid_id(release.get("build"), BUILD),
            "matching_runtime_required")
    keys = validate_keys(load(resources / "update-trust.json"))
    for path in (source.state, source.active_path, source.gate, source.lease):
        safe_node(path)
    try:
        with file_lock(source.gate), file_lock(source.lease), tempfile.TemporaryDirectory(dir=destination.parent) as temp:
            require(not source.intent.exists(), "recovery_required")
            require(not (source.root / "display-site.json").exists() and not (source.state / "identity").exists(),
                    "unconfigured_site_required")
            target = Installation(Path(temp) / "site")
            private_directory(target.root)
            target.initialize()
            write(target.root / "update-trust.json", keys)
            require(trust_keys(target) == keys, "matching_runtime_required")
            active = source.active()
            data = verify_source(source, target, active, dict(username=username, password=password))
            target_release = {**active, "build": release["build"]}
            baseline = read_payload(resources / "baseline.kiosk-update")
            version, _ = validate_payload(baseline, target, target_release, minimum="0.0.0-light.0")
            require(version == BUNDLED_WEB_VERSION, "matching_runtime_required")
            selected = page_state(source)
            pages = target.state / "pages"
            pages.mkdir()
            for identity in {selected["current"], selected["previous"]} - {None}:
                path = source.state / "pages" / (identity + SUFFIX)
                size = safe_node(path).st_size
                require(size <= MAX_PAGE_PACKAGE, "package_too_large")
                ensure_space(pages, size)
                copy_file(path, pages / path.name)
                version, _ = read_release(target, target_release, identity)
                require(version_order(version) <= version_order(selected["highest"]), "invalid_page_selection")
            save_page_state(target, selected)
            copy_publications(data, target.data(active["slot"]))
            require(source.active() == active and page_state(source) == selected, "selection_changed")
            target.commit(target_release)
            write(target.root / "display-site.json", target_release)
            target.root.rename(destination)
    except Busy:
        raise UpdateError("stop_managed_server_and_updates") from None
    return Installation(destination)
