import hashlib
import hmac
import os
import re
import secrets
import tempfile
from pathlib import Path
from time import time

from flask import g, has_request_context, session


ADMIN_IDLE_SECONDS = 10 * 60
ADMIN_SESSION_SECONDS = 8 * 60 * 60
ADMIN_TOUCH_SECONDS = 1
LOCAL_CHALLENGE = "X-Kiosk-Local-Challenge"
LOCAL_PROOF = "X-Kiosk-Local-Proof"


def local_server_proof(key, port, challenge):
    if not isinstance(challenge, str) or re.fullmatch(r"[a-f0-9]{48}", challenge) is None:
        return None
    secret = key.encode("utf-8") if isinstance(key, str) else key
    return hmac.new(secret, f"server-proof:{port}:{challenge}".encode("ascii"), hashlib.sha256).hexdigest()


def idle_seconds(database):
    row = database.execute("SELECT value FROM settings WHERE key='management_idle_minutes'").fetchone()
    if row and isinstance(row[0], str) and len(row[0]) <= 3 and row[0].isdecimal() and 1 <= int(row[0]) <= 120:
        return int(row[0]) * 60
    return ADMIN_IDLE_SECONDS


def create_admin_session(database, user_id):
    now = int(time())
    identifier = secrets.token_hex(32)
    with database:
        revoke_admin_session(database)
        from kiosk.features.devices import feeds

        if has_request_context() and g.get("management_binding") and feeds.enabled(database):
            from kiosk.features.admin.personal import attach

            database.execute("DELETE FROM admin_sessions WHERE issued_at <= ?", (now - ADMIN_SESSION_SECONDS,))
            attach(database, identifier, user_id, g.management_binding[0], now)
        else:
            database.execute("DELETE FROM admin_sessions WHERE issued_at <= ? OR seen_at <= ?",
                             (now - ADMIN_SESSION_SECONDS, now - idle_seconds(database)))
        database.execute("INSERT INTO admin_sessions VALUES (?, ?, ?, ?)", (identifier, user_id, now, now))
    return identifier


def revoke_admin_session(database):
    identifier = session.get("admin_session")
    if isinstance(identifier, str):
        database.execute("DELETE FROM admin_sessions WHERE id=?", (identifier,))


def admin_session_is_current(database, user_id, *, touch):
    return valid_session(database, session.get("admin_session"), user_id, touch=touch)


def valid_session(database, identifier, user_id, *, touch=False):
    if not isinstance(identifier, str):
        return False
    row = database.execute("SELECT issued_at, seen_at FROM admin_sessions WHERE id=? AND user_id=?",
                           (identifier, user_id)).fetchone()
    now = int(time())
    if row is None or not 0 <= now - row["issued_at"] < ADMIN_SESSION_SECONDS or not 0 <= now - row["seen_at"] < idle_seconds(database):
        return False
    if database.execute("SELECT 1 FROM settings WHERE key=?", ("axis.lock." + identifier,)).fetchone():
        from kiosk.features.devices import feeds

        if feeds.value(database, "lock." + identifier) == "1":
            return False
    if touch and now - row["seen_at"] >= ADMIN_TOUCH_SECONDS:
        with database:
            return bool(database.execute("UPDATE admin_sessions SET seen_at=? WHERE id=? AND seen_at <= ?",
                                         (now, identifier, now)).rowcount)
    return True


def configure_session_security(app):
    if app.config.get("SECRET_KEY") is not None:
        if not app.config["SECRET_KEY"]:
            raise RuntimeError("Explicit SECRET_KEY must not be empty.")
        return

    app.config["SECRET_KEY"] = load_session_key(app.config["INSTANCE_DIR"])


def load_session_key(instance_directory):
    key_path = Path(instance_directory) / "session.key"
    temporary_path = None
    try:
        key_path.parent.mkdir(parents=True, exist_ok=True)
        if not key_path.exists():
            with tempfile.NamedTemporaryFile(dir=key_path.parent, prefix=".session-", delete=False) as stream:
                temporary_path = Path(stream.name)
                os.chmod(temporary_path, 0o600)
                stream.write(secrets.token_hex(32).encode("ascii"))
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary_path, key_path)
            except FileExistsError:
                pass
        key = key_path.read_bytes()
        if re.fullmatch(rb"[0-9a-f]{64}", key) is None:
            raise ValueError
        return key.decode("ascii")
    except (OSError, ValueError):
        raise RuntimeError("Cannot initialize session key at instance/session.key. Check file access and integrity; the existing key has not been replaced.") from None
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass
