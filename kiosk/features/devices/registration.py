import hashlib
import hmac
import secrets
import sqlite3
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import uuid4

from werkzeug.security import generate_password_hash

from kiosk.core.credentials import (
    AccountError, USERNAME_PATTERN, admin_password_matches, local_admin, remember_admin, validate_password,
)
from kiosk.core.i18n import SUPPORTED_LANGUAGES
from kiosk.core.request_security import AuthenticationLimiter
from kiosk.core.security import valid_session
from kiosk.features.devices.management import approved_management, revoke_device
from kiosk.updates.data import schema_fingerprint, schema_version
from kiosk.updates.device_schema import DEVICE_SCHEMA, DEVICE_SCHEMA_FINGERPRINT


ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
LIFETIME = 300
MAX_ATTEMPTS = 5


@dataclass(frozen=True)
class OwnerSession:
    device: str
    identifier: str = field(repr=False)

    def valid(self, database, owner):
        return approved_management(database, self.device) and valid_session(database, self.identifier, owner)


class RegistrationError(ValueError):
    pass


@dataclass(frozen=True)
class PairingTicket:
    request_id: str
    expires_at: int
    code: str = field(repr=False)
    cancel_token: bytes = field(repr=False)


def require(condition, reason):
    if not condition:
        raise RegistrationError(reason)


def display_name(value):
    require(isinstance(value, str) and len(value) <= 120, "invalid_name")
    value = unicodedata.normalize("NFC", value.strip())
    require(value and not any(unicodedata.category(char).startswith("C") for char in value), "invalid_name")
    return value


def new_code():
    return "".join(secrets.choice(ALPHABET) for _ in range(6))


def normalize_code(value):
    entered = value.upper() if isinstance(value, str) and value.isascii() and len(value) in (6, 7) else ""
    if len(entered) == 7 and entered[3] == "-":
        entered = entered[:3] + entered[4:]
    return entered


def device_settings(name, mode, language, volume, *, local=False):
    require(mode in (("management",) if local else ("tv", "kiosk")), "invalid_mode")
    require(isinstance(language, str) and language in SUPPORTED_LANGUAGES, "invalid_language")
    require(type(volume) is int and 0 <= volume <= 100, "invalid_volume")
    return {"name": display_name(name), "mode": mode, "language": language, "volume": volume}


def check_key(public_key):
    require(isinstance(public_key, bytes) and 32 <= len(public_key) <= 4096, "invalid_public_key")


def site_record(database):
    cursor = database.cursor()
    cursor.row_factory = None
    require(database.row_factory is sqlite3.Row and cursor.execute("PRAGMA foreign_keys").fetchone() == (1,)
            and schema_version(cursor) == DEVICE_SCHEMA and schema_fingerprint(cursor) == DEVICE_SCHEMA_FINGERPRINT,
            "device_schema_required")
    site = database.execute("SELECT * FROM site_identity WHERE singleton=1").fetchone()
    require(site is not None, "missing_site_identity")
    return site


def owner_record(database):
    try:
        return local_admin(database)
    except AccountError:
        raise RegistrationError("ambiguous_owner") from None


def ensure_unregistered(database, public_key):
    previous = database.execute("SELECT revoked_at FROM devices WHERE public_key=?", (public_key,)).fetchone()
    if previous:
        raise RegistrationError("revoked_device" if previous["revoked_at"] is not None else "already_registered")


def _register_device(database, owner, name, platform, public_key, mode, language, volume, now, *, local=False):
    settings = device_settings(name, mode, language, volume, local=local)
    ensure_unregistered(database, public_key)
    device_id = uuid4().hex
    database.execute(
        """INSERT INTO devices (id, name, platform, public_key, mode, language, volume,
                               approved_by, approved_at, management_allowed)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (device_id, settings["name"], platform, public_key, mode, language, volume, owner, now, int(local)),
    )
    from kiosk.features.devices import feeds

    if not local and feeds.enabled(database):
        feeds.move_screen(database, device_id, feeds.DEFAULT)
    return device_id


class Registration:
    def __init__(self, pairing_key, *, clock=time.time):
        require(isinstance(pairing_key, bytes) and len(pairing_key) >= 32, "invalid_pairing_key")
        self._key = pairing_key
        self._clock = clock
        self._requests = AuthenticationLimiter(account_limit=5, source_limit=30, window=LIFETIME)
        self._owners = AuthenticationLimiter(account_limit=15, source_limit=30)

    def _digest(self, purpose, value):
        return hmac.digest(self._key, purpose + b"\x00" + value.encode("ascii"), "sha256")

    def owner_stamp(self, database):
        owner = owner_record(database)
        require(owner and database.execute(
            "SELECT 1 FROM user_roles WHERE user_id=? AND role='admin'", (owner["id"],),
        ).fetchone(), "owner_required")
        return self._digest(b"owner", str(owner["id"]) + ":" + owner["password_hash"])

    @contextmanager
    def _owner(self, database, username, password, *, setup=False, initial_language=None):
        require(not database.in_transaction, "transaction_in_progress")
        authenticated = not setup and isinstance(password, OwnerSession)
        require(isinstance(username, str) and USERNAME_PATTERN.fullmatch(username)
                and (authenticated or isinstance(password, str) and 0 < len(password) <= 128), "invalid_credentials")
        if not authenticated:
            require(not self._owners.reserve("local", username), "rate_limited")
        site_record(database)
        original = owner_record(database)
        if original is None:
            require(setup, "owner_required")
            try:
                validate_password(password)
            except ValueError:
                raise RegistrationError("invalid_password") from None
            password_hash = generate_password_hash(password)
        else:
            require(original["username"] == username and (authenticated or admin_password_matches(original, password)),
                    "invalid_credentials")
        with database:
            database.execute("BEGIN IMMEDIATE")
            site = site_record(database)
            require(owner_record(database) == original, "owner_changed")
            if not setup:
                require(site["public_key"] is not None, "site_not_configured")
            if original is None:
                require(site["public_key"] is None, "owner_required")
                stamp = datetime.now(timezone.utc).isoformat()
                owner = database.execute(
                    "INSERT INTO users (username, password_hash, created_at, updated_at) VALUES (?, ?, ?, ?)",
                    (username, password_hash, stamp, stamp),
                ).lastrowid
                if initial_language is not None:
                    require(isinstance(initial_language, str) and initial_language in SUPPORTED_LANGUAGES,
                            "invalid_language")
                    database.execute("UPDATE settings SET value=?, updated_at=? WHERE key='interface_language'",
                                     (initial_language, stamp))
            else:
                owner = original["id"]
            if setup:
                remember_admin(database, owner, datetime.now(timezone.utc).isoformat())
                database.execute("INSERT OR IGNORE INTO user_roles (user_id, role) VALUES (?, 'admin')", (owner,))
            require(database.execute("SELECT 1 FROM user_roles WHERE user_id=? AND role='admin'", (owner,)).fetchone(),
                    "owner_required")
            if authenticated:
                require(password.valid(database, owner), "permission_expired")
            yield site, owner

    def configure(self, database, *, username, password, name, public_key, initial_language=None):
        name = display_name(name)
        check_key(public_key)
        with self._owner(database, username, password, setup=True, initial_language=initial_language) as (site, _):
            if site["public_key"] is None:
                database.execute("UPDATE site_identity SET name=?, public_key=? WHERE singleton=1", (name, public_key))
            else:
                require((site["name"], site["public_key"]) == (name, public_key), "site_already_configured")
            return site["server_id"]

    def approve_local(self, database, *, username, password, name, public_key, language):
        check_key(public_key)
        with self._owner(database, username, password) as (site, owner):
            require(site["public_key"] != public_key, "invalid_public_key")
            now = int(self._clock())
            device = _register_device(database, owner, name, "windows", public_key, "management", language, 100,
                                      now, local=True)
            database.execute("UPDATE pairing_requests SET status='cancelled' WHERE public_key=? AND status='pending'",
                             (public_key,))
            return device

    def replace_local(self, database, *, username, password, language, prepare):
        with self._owner(database, username, password) as (site, owner):
            now = int(self._clock())
            previous = database.execute(
                """SELECT id FROM devices WHERE mode='management' AND revoked_at IS NULL
                   AND NOT EXISTS (SELECT 1 FROM settings WHERE key='management_parent.' || devices.id)
                   AND NOT EXISTS (SELECT 1 FROM settings WHERE key='axis.remote.' || devices.id)"""
            ).fetchall()
            identifier = uuid4().hex
            client, bind = prepare(identifier)
            check_key(client.public_key)
            require(site["public_key"] != client.public_key, "invalid_public_key")
            _register_device(database, owner, site["name"], "windows", client.public_key, "management", language,
                             100, now, local=True)
            bind()
            for row in previous:
                require(revoke_device(database, row["id"], now), "unknown_device")
            database.execute("INSERT OR REPLACE INTO settings VALUES ('local_manager_folder',?,datetime('now'))",
                             (identifier,))
            return client

    def begin(self, database, *, server_id, source, platform, public_key):
        require(not database.in_transaction, "transaction_in_progress")
        check_key(public_key)
        require(platform in ("windows", "android"), "invalid_platform")
        require(isinstance(source, str) and 0 < len(source) <= 128, "invalid_source")
        require(not self._requests.reserve(source, hashlib.sha256(public_key).hexdigest()), "rate_limited")
        with database:
            database.execute("BEGIN IMMEDIATE")
            site = site_record(database)
            require(site["public_key"] is not None, "site_not_configured")
            require(site["server_id"] == server_id, "wrong_server")
            require(site["public_key"] != public_key, "invalid_public_key")
            ensure_unregistered(database, public_key)
            now = int(self._clock())
            self._expire(database, now)
            database.execute("DELETE FROM pairing_requests WHERE created_at<=? AND status IN ('cancelled', 'expired', 'locked')",
                             (now - LIFETIME,))
            recent = database.execute(
                "SELECT COUNT(*) FROM pairing_requests WHERE public_key=? AND created_at>?",
                (public_key, now - LIFETIME),
            ).fetchone()[0]
            require(recent < 5, "rate_limited")
            require(not database.execute(
                "SELECT 1 FROM pairing_requests WHERE public_key=? AND status='pending'", (public_key,),
            ).fetchone(), "already_pending")
            request_id = uuid4().hex
            for _ in range(10):
                code = new_code()
                inserted = database.execute(
                    """INSERT INTO pairing_requests (id, platform, public_key, code_digest, created_at, expires_at)
                       VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(code_digest) WHERE status='pending' DO NOTHING""",
                    (request_id, platform, public_key, self._digest(b"code", code), now, now + LIFETIME),
                )
                if inserted.rowcount:
                    return PairingTicket(request_id, now + LIFETIME, code[:3] + "-" + code[3:],
                                         self._digest(b"cancel", request_id))
            raise RegistrationError("codes_busy")

    @staticmethod
    def _expire(database, now):
        database.execute(
            """UPDATE pairing_requests SET status='expired'
               WHERE status='pending' AND (expires_at<=? OR created_at>?)""", (now, now),
        )

    def pending(self, database, *, username, password):
        with self._owner(database, username, password):
            return self._pending(database)

    def _pending(self, database):
        self._expire(database, int(self._clock()))
        rows = database.execute("SELECT * FROM pairing_requests WHERE status='pending' ORDER BY created_at, id")
        return [{"id": row["id"], "platform": row["platform"], "expires_at": row["expires_at"],
                 "key_fingerprint": hashlib.sha256(row["public_key"]).hexdigest()} for row in rows]

    def review_pending(self, database, *, username, password):
        with self._owner(database, username, password) as (_, owner):
            rows = self._pending(database)
            stamp = self.owner_stamp(database)
            authorization = password if isinstance(password, OwnerSession) else None
            deadline = time.monotonic() + 120
            allowed = {row["id"] for row in rows}

        def review(db, ticket_id, code, **settings):
            require(ticket_id in allowed and not db.in_transaction, "request_closed")
            with db:
                db.execute("BEGIN IMMEDIATE")
                current = authorization.valid(db, owner) if authorization else time.monotonic() < deadline
                require(current and hmac.compare_digest(stamp, self.owner_stamp(db)),
                        "permission_expired")
                result = self._check_code(db, ticket_id, code, owner, **settings)
            if isinstance(result, str) and result in ("invalid_code", "request_closed"):
                raise RegistrationError(result)
            allowed.clear()
            return result

        return rows, review

    def cancel(self, database, ticket_id, cancel_token):
        require(not database.in_transaction, "transaction_in_progress")
        require(isinstance(ticket_id, str) and len(ticket_id) == 32 and ticket_id.isascii()
                and isinstance(cancel_token, bytes) and hmac.compare_digest(self._digest(b"cancel", ticket_id), cancel_token),
                "invalid_cancellation")
        with database:
            database.execute("BEGIN IMMEDIATE")
            site_record(database)
            self._expire(database, int(self._clock()))
            changed = database.execute("UPDATE pairing_requests SET status='cancelled' WHERE id=? AND status='pending'",
                                       (ticket_id,))
        require(changed.rowcount == 1, "request_closed")

    def approve(self, database, ticket_id, code, *, username, password, name, mode, language, volume):
        with self._owner(database, username, password) as (_, owner):
            result = self._check_code(database, ticket_id, code, owner, name=name, mode=mode, language=language,
                                      volume=volume)
        if isinstance(result, str) and result in ("invalid_code", "request_closed"):
            raise RegistrationError(result)
        return result

    def _check_code(self, database, ticket_id, code, owner, **settings):
        row = self.open_request(database, ticket_id, optional=True)
        if row:
            if hmac.compare_digest(self._digest(b"code", normalize_code(code)), row["code_digest"]):
                return self.finish_request(database, row, owner, **settings)
            self.reject_code(database, ticket_id)
        return "invalid_code" if row else "request_closed"

    def open_request(self, database, ticket_id, *, optional=False):
        require(database.in_transaction, "transaction_required")
        self._expire(database, int(self._clock()))
        row = database.execute("SELECT * FROM pairing_requests WHERE id=? AND status='pending'", (ticket_id,)).fetchone()
        require(optional or row, "request_closed")
        return row

    @staticmethod
    def reject_code(database, ticket_id):
        database.execute(
            """UPDATE pairing_requests SET attempts=attempts+1,
               status=CASE WHEN attempts+1>=? THEN 'locked' ELSE 'pending' END WHERE id=? AND status='pending'""",
            (MAX_ATTEMPTS, ticket_id),
        )

    def finish_request(self, database, row, owner, *, name, mode, language, volume, workstation=False):
        require(database.in_transaction, "transaction_required")
        device = _register_device(database, owner, name, row["platform"], row["public_key"], mode, language, volume,
                                  int(self._clock()), local=workstation)
        if workstation:
            from kiosk.features.devices import feeds

            feeds.put(database, "remote." + device, 1)
        database.execute("UPDATE pairing_requests SET status='approved', device_id=? WHERE id=?", (device, row["id"]))
        return device

    def revoke(self, database, device_id, *, username, password):
        with self._owner(database, username, password):
            require(revoke_device(database, device_id, int(self._clock())), "unknown_device")
