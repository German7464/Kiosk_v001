import hashlib
import hmac
import os
import secrets
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from werkzeug.security import generate_password_hash

from kiosk.core.credentials import local_admin, validate_password
from kiosk.database import increase_content_version
from kiosk.updates.data import database_path, identifiers, inspect_media, projection, quoted, read_database
from kiosk.updates.device_schema import validate_devices
from kiosk.updates.package import SUFFIX, ensure_space, validate_keys
from kiosk.updates.page_install import page_state, read_release, save_page_state
from kiosk.updates.platform import file_lock, private_directory
from kiosk.updates.storage import HEX, SHA, Installation, canonical, load, require, safe_node, valid_id, write

from .backup import BLOCK, authorize, open_backup
from .identity import Identity


IGNORED = {"settings", "admin_sessions", "pairing_requests", "kiosk_auth_attempts", "sqlite_sequence"}


def fingerprint(database, pages):
    tables = {name: [row[1] for row in database.execute(f"PRAGMA table_info({quoted(name)})")]
              for name in identifiers(database) if name not in IGNORED}
    settings = list(database.execute("SELECT key,value FROM settings WHERE key NOT GLOB 'device_status.*' ORDER BY key"))
    return hashlib.sha256(canonical([projection(database, tables), settings, pages])).hexdigest()


def authenticate(identity, payload):
    return hmac.digest(identity.pairing_key, b"offline-transfer-v1\0" + canonical(payload), "sha256").hex()


def transfer_approval(site, challenge, *, username, password):
    require(valid_id(challenge, SHA), "invalid_recovery_challenge")
    require(site.server.port is None, "stop_original_server")
    installation = site.installation
    with file_lock(site.server.lease), file_lock(installation.gate):
        require(not installation.intent.exists(), "recovery_required")
        authorize(site, username, password)
        data = installation.data(installation.active()["slot"])
        with read_database(database_path(data)) as database, database:
            database.execute("BEGIN")
            state = fingerprint(database, page_state(installation))
            revoked = list(database.execute("SELECT id,revoked_at FROM devices WHERE revoked_at IS NOT NULL"))
        proof = {"challenge": challenge, "issued": int(time.time()), "state": state, "revoked": revoked}
        return {"proof": proof, "mac": authenticate(site.server._site, proof)}


def reconcile(database, pages, identity, approval):
    challenge = secrets.token_hex(32)
    result = approval(challenge)
    require(isinstance(result, dict) and isinstance(result.get("proof"), dict)
            and valid_id(result.get("mac"), SHA), "invalid_transfer_approval")
    proof = result["proof"]
    require(hmac.compare_digest(result["mac"], authenticate(identity, proof))
            and proof["challenge"] == challenge and -30 <= int(time.time()) - proof["issued"] <= 300,
            "invalid_transfer_approval")
    database.executemany(
        """UPDATE devices SET revoked_at=?,management_allowed=0,
           mode=CASE WHEN mode='management' THEN 'kiosk' ELSE mode END WHERE id=? AND revoked_at IS NULL""",
        ((when, device) for device, when in proof["revoked"]),
    )
    require(fingerprint(database, pages) == proof["state"], "newer_site_state_requires_fresh_backup")
    database.execute(
        """UPDATE devices SET revoked_at=MAX(approved_at,?),management_allowed=0,mode='kiosk'
           WHERE mode='management' AND revoked_at IS NULL AND NOT EXISTS
           (SELECT 1 FROM settings WHERE key='management_parent.' || devices.id)
           AND NOT EXISTS (SELECT 1 FROM settings WHERE key='axis.remote.' || devices.id)""", (int(time.time()),),
    )


def quarantine(database, identity, password):
    validate_password(password)
    database.row_factory = sqlite3.Row
    owner = local_admin(database)
    require(owner is not None, "missing_administrator")
    database.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(password), owner["id"]))
    database.execute("DELETE FROM user_roles WHERE user_id<>?", (owner["id"],))
    database.execute("DELETE FROM device_grants")
    database.execute(
        """UPDATE devices SET revoked_at=MAX(approved_at,?),management_allowed=0,mode='kiosk'
           WHERE revoked_at IS NULL""", (int(time.time()),),
    )
    database.execute("UPDATE site_identity SET server_id=?, public_key=?", (uuid4().hex, identity.public_key))
    database.execute("UPDATE events SET status='hidden' WHERE status='active'")
    database.execute("UPDATE post_access SET shared=0")
    database.execute("INSERT OR REPLACE INTO settings VALUES ('access_mode','restricted',datetime('now'))")
    increase_content_version(database)


def restore_files(installation, archive, metadata, data):
    pages = metadata["pages"]
    expected = {"pages/" + pages[key] + SUFFIX for key in ("current", "previous") if pages[key]}
    for member in archive.infolist():
        name = member.filename
        if name == "site.json":
            continue
        parts = name.split("/")
        require(name == member.orig_filename and all(
            part and part.rstrip(". ") == part and not os.path.isreserved(part) for part in parts
        ), "invalid_backup_path")
        if name in expected:
            destination = installation.state / name
            expected.remove(name)
        else:
            require(name == "data/instance/kiosk.sqlite" or
                    name.startswith(("data/instance/uploads/", "data/kiosk/static/uploads/")), "invalid_backup_path")
            destination = data.joinpath(*parts[1:])
        require(destination.resolve().is_relative_to(installation.state), "invalid_backup_path")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(member) as source, destination.open("xb") as target:
            while chunk := source.read(BLOCK):
                target.write(chunk)
            target.flush()
            os.fsync(target.fileno())
    require(not expected, "missing_backup_pages")
    root = installation.state / "pages"
    root.mkdir(exist_ok=True)
    save_page_state(installation, pages)
    require(page_state(installation) == pages, "invalid_page_selection")
    for key in ("current", "previous"):
        read_release(installation, installation.active(), pages[key])
    validate_devices(data)
    inspect_media(data)


def restore_site(archive, password, destination, resources, *, approval=None, new_owner_password=None):
    require((approval is None) != (new_owner_password is None), "recovery_authorization_required")
    destination = Path(destination).absolute()
    require(not destination.exists() and destination.resolve() == destination, "empty_destination_required")
    require(destination.parent.is_dir(), "missing_destination_parent")
    release = load(resources / "lab.json")
    trust = validate_keys(load(resources / "update-trust.json"))
    ensure_space(destination.parent, 2 * safe_node(Path(archive)).st_size + 64 * BLOCK)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        root = Path(temp) / "site"
        private_directory(root)
        installation = Installation(root)
        installation.initialize()
        write(root / "update-trust.json", trust)
        with open_backup(archive, installation.state, password=password) as (source, metadata, keys):
            active = metadata["release"]
            require(active["schema"] == 2 and valid_id(active["slot"], HEX)
                    and release.keys() <= {"version", "build", "windows"}
                    and release.get("version") == active["version"] and release.get("build") == active["build"]
                    and sorted(trust) == metadata["release_keys"], "matching_runtime_required")
            installation.commit(active)
            write(root / "display-site.json", active)
            data = installation.data(active["slot"])
            restore_files(installation, source, metadata, data)
            directory = installation.state / "identity"
            identity = Identity(directory, "server", True)
            if approval is not None:
                identity.save(keys)
                identity = Identity(directory, "server", False)
            with closing(sqlite3.connect(database_path(data))) as db, db:
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("BEGIN IMMEDIATE")
                if approval is None:
                    quarantine(db, identity, new_owner_password)
                else:
                    require(db.execute("SELECT public_key FROM site_identity").fetchone()[0] == identity.public_key,
                            "site_identity_mismatch")
                    reconcile(db, metadata["pages"], identity, approval)
                db.execute("DELETE FROM admin_sessions")
                db.execute("UPDATE pairing_requests SET status='cancelled' WHERE status='pending'")
                db.execute("DELETE FROM settings WHERE key GLOB 'device_status.*'")
            validate_devices(data)
        root.rename(destination)
    return Installation(destination)
