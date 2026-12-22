import getpass
import hashlib
import hmac
import re
import sqlite3
import sys
import warnings
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache

from flask import current_app
from werkzeug.security import check_password_hash, generate_password_hash

from kiosk.database import get_database


ADMIN_ID_KEY = "local_admin_id"
USERNAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


class AccountError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def local_admin(database):
    identity = database.execute("SELECT value FROM settings WHERE key = ?", (ADMIN_ID_KEY,)).fetchone()
    if identity is not None:
        user = database.execute(
            "SELECT id, username, password_hash FROM users WHERE id = ?", (identity[0],),
        ).fetchone()
        if user is not None and str(user["id"]) == identity[0]:
            return user
    else:
        users = database.execute("SELECT id, username, password_hash FROM users LIMIT 2").fetchall()
        if not users:
            return None
        if len(users) == 1 and users[0]["username"] == "admin":
            return users[0]
    raise AccountError("ambiguous", "Cannot identify the administrator in this database.")


def remember_admin(database, user_id, updated_at):
    database.execute(
        "INSERT OR IGNORE INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
        (ADMIN_ID_KEY, str(user_id), updated_at),
    )


@contextmanager
def credential_write(database):
    try:
        database.execute("BEGIN IMMEDIATE")
        try:
            yield
            database.commit()
        except BaseException:
            database.rollback()
            raise
    except sqlite3.Error:
        raise RuntimeError("Cannot save administrator credentials. Check database access and available storage.") from None


def validate_password(password):
    if not 12 <= len(password) <= 128:
        raise ValueError("Password must contain 12 to 128 characters.")


def uses_default_credentials(user):
    return user is not None and user["username"] == "admin" and is_default_password_hash(user["password_hash"])


@lru_cache(maxsize=32)
def is_default_password_hash(password_hash):
    return check_password_hash(password_hash, "admin")


def admin_password_matches(user, password):
    return bool(user is not None and 0 < len(password) <= 128 and (user["username"], password) != ("admin", "admin")
                and check_password_hash(user["password_hash"], password))


def session_credential_token(user):
    key = current_app.secret_key
    if isinstance(key, str):
        key = key.encode("utf-8")
    value = f"credentials:{user['id']}:{user['password_hash']}".encode("utf-8")
    return hmac.new(key, value, hashlib.sha256).hexdigest()


def local_admin_status(app):
    with app.app_context():
        try:
            user = local_admin(get_database())
        except AccountError:
            return "unavailable", None
    if user:
        return ("reset_required" if uses_default_credentials(user) else "reset"), user["username"]
    return "setup", None


def change_admin_credentials(database, user, username, current_password, new_password, confirmation, *,
                             require_new_password=False, personal=False):
    if not admin_password_matches(user, current_password):
        raise AccountError("current_password", "Current password is incorrect.")
    if username != user["username"] and not USERNAME_PATTERN.fullmatch(username):
        raise AccountError("invalid_username", "Use 1 to 64 letters, digits, dots, underscores or hyphens, starting with a letter or digit.")
    if new_password != confirmation:
        raise AccountError("password_mismatch", "New passwords do not match.")
    if new_password or require_new_password:
        try:
            validate_password(new_password)
        except ValueError as error:
            raise AccountError("password_length", str(error)) from None
    elif username == user["username"]:
        raise AccountError("unchanged", "Enter a different username or a new password.")

    password_hash = generate_password_hash(new_password or current_password)
    updated_at = datetime.now(timezone.utc).isoformat()
    with credential_write(database):
        admin = database.execute(
            """SELECT id, username, password_hash, role FROM users JOIN user_roles ON user_id=id WHERE id=?""",
            (user["id"],),
        ).fetchone() if personal else local_admin(database)
        if admin is None or tuple(admin) != tuple(user):
            raise AccountError("stale", "Credentials changed elsewhere. Sign in again and retry.")
        if database.execute(
            "SELECT 1 FROM users WHERE username = ? COLLATE NOCASE AND id != ?", (username, user["id"]),
        ).fetchone() is not None:
            raise AccountError("username_taken", "This username is already in use.")
        database.execute(
            "UPDATE users SET username = ?, password_hash = ?, updated_at = ? WHERE id = ?",
            (username, password_hash, updated_at, user["id"]),
        )
        if not personal:
            remember_admin(database, user["id"], updated_at)
        database.execute("DELETE FROM admin_sessions WHERE user_id = ?", (user["id"],))


def change_local_admin(app, username, current_password, new_password, confirmation):
    with app.app_context():
        database = get_database()
        user = local_admin(database)
        if user is None:
            raise AccountError("stale", "The administrator account has changed. Check its current status.")
        change_admin_credentials(database, user, username, current_password, new_password, confirmation)


def save_admin_password(app, password, setup=False):
    validate_password(password)
    password_hash = generate_password_hash(password)
    updated_at = datetime.now(timezone.utc).isoformat()
    with app.app_context():
        database = get_database()
        with credential_write(database):
            user = local_admin(database)
            if setup:
                if user is not None:
                    raise ValueError("Accounts already exist. Use --reset-admin-password for the existing administrator.")
                username = "admin"
                cursor = database.execute(
                    "INSERT INTO users (username, password_hash, created_at, updated_at) VALUES (?, ?, ?, ?)",
                    (username, password_hash, updated_at, updated_at),
                )
                user_id = cursor.lastrowid
            else:
                if user is None:
                    raise ValueError("Admin account does not exist. Use --setup-admin if no accounts exist.")
                user_id, username = user["id"], user["username"]
                database.execute("UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                                 (password_hash, updated_at, user_id))
            remember_admin(database, user_id, updated_at)
            database.execute("DELETE FROM admin_sessions WHERE user_id = ?", (user_id,))
    return username


def admin_password_command(app_factory, setup=False):
    try:
        if not sys.stdin.isatty():
            raise ValueError("An interactive local terminal is required; passwords cannot be supplied through stdin.")
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("New admin password: ")
            confirmation = getpass.getpass("Confirm admin password: ")
        validate_password(password)
        if password != confirmation:
            raise ValueError("Passwords do not match.")
        username = save_admin_password(app_factory(), password, setup=setup)
    except (EOFError, KeyboardInterrupt):
        print("Administrator password operation cancelled.", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, OSError, getpass.GetPassWarning, sqlite3.Error) as error:
        if isinstance(error, ValueError):
            print(str(error), file=sys.stderr)
        else:
            print("Cannot configure administrator credentials. Check terminal, database, and installation access.", file=sys.stderr)
        return 1
    print(f"Administrator credentials saved. Sign in as {username}.", flush=True)
    return 0
