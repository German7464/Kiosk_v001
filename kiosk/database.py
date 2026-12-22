import sqlite3
from datetime import datetime, timezone

from flask import current_app, g

from kiosk.core.branding import PRODUCT_NAME


def get_database():
    if "database" not in g:
        g.database = sqlite3.connect(current_app.config["DATABASE_PATH"])
        g.database.row_factory = sqlite3.Row
        g.database.execute("PRAGMA foreign_keys = ON")

    return g.database


def close_database(exception=None):
    database = g.pop("database", None)

    if database is not None:
        database.close()


def initialize_database(app):
    app.config["INSTANCE_DIR"].mkdir(parents=True, exist_ok=True)

    with app.app_context():
        database = get_database()
        managed_schema = app.config.get("DATA_SCHEMA")
        devices = app.config.get("DEVICE_STORAGE", False)
        if devices and managed_schema != 2:
            raise RuntimeError("Device storage requires a matching release.")
        if managed_schema is not None:
            empty = database.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone() is None
            actual = database.execute("PRAGMA user_version").fetchone()[0]
            if not empty and actual != managed_schema:
                raise RuntimeError("The installed data schema does not match the running release.")
            if empty and (actual or (managed_schema != 1 and not devices)):
                raise RuntimeError("Only the initial release can create an empty data store.")
            if not empty and managed_schema >= 2:
                from kiosk.updates.migrations import validate_schema

                validate_schema(app.config["BASE_DIR"], managed_schema, fixture=not devices)
                return
        database.executescript(
            """
            BEGIN IMMEDIATE;
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS kiosk_auth_attempts (
                source TEXT PRIMARY KEY,
                failures INTEGER NOT NULL,
                step INTEGER NOT NULL,
                blocked_until INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS admin_sessions (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
                issued_at INTEGER NOT NULL,
                seen_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                short_description TEXT NOT NULL DEFAULT '',
                full_description TEXT NOT NULL DEFAULT '',
                event_date TEXT,
                place TEXT NOT NULL DEFAULT '',
                image_original TEXT,
                image_kiosk TEXT,
                image_tv TEXT,
                image_thumb TEXT,
                status TEXT NOT NULL DEFAULT 'hidden',
                sort_order INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS tags (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS event_story_slides (
                event_id INTEGER NOT NULL REFERENCES events (id) ON DELETE CASCADE,
                position INTEGER NOT NULL,
                image_original TEXT,
                image_kiosk TEXT,
                image_tv TEXT,
                image_thumb TEXT,
                PRIMARY KEY (event_id, position)
            );

            CREATE TABLE IF NOT EXISTS event_story_audio (
                event_id INTEGER PRIMARY KEY REFERENCES events (id) ON DELETE CASCADE,
                audio_path TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS post_presentation (
                event_id INTEGER PRIMARY KEY REFERENCES events (id) ON DELETE CASCADE,
                screens INTEGER NOT NULL CHECK (screens BETWEEN 1 AND 3),
                mode TEXT NOT NULL CHECK (mode IN ('post', 'story')),
                frames TEXT NOT NULL,
                audio_clip TEXT
            );

            CREATE TABLE IF NOT EXISTS post_drafts (
                owner_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
                post_id INTEGER NOT NULL,
                revision TEXT NOT NULL,
                base_version TEXT,
                payload TEXT NOT NULL,
                PRIMARY KEY (owner_id, post_id)
            );

            CREATE TABLE IF NOT EXISTS event_tags (
                event_id INTEGER NOT NULL,
                tag_id INTEGER NOT NULL,
                PRIMARY KEY (event_id, tag_id),
                FOREIGN KEY (event_id) REFERENCES events (id) ON DELETE CASCADE,
                FOREIGN KEY (tag_id) REFERENCES tags (id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS content_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                version INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS appearance_themes (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                name_key TEXT NOT NULL UNIQUE,
                palette TEXT NOT NULL
            );
            """
        )
        seed_settings(database)
        if managed_schema is not None and empty:
            database.execute("PRAGMA user_version=1")
            if devices:
                from kiosk.updates.device_schema import create_device_tables

                database.row_factory = None
                create_device_tables(database)
        database.commit()


def seed_settings(database):
    updated_at = datetime.now(timezone.utc).isoformat()
    settings = {
        "interface_language": "en",
        "site_title": PRODUCT_NAME,
        "site_icon": "",
        "tv_slide_duration": "10",
        "kiosk_label": "",
        "kiosk_heading": "",
        "kiosk_description": "",
        "content_version": "1",
    }

    for key, value in settings.items():
        database.execute(
            """
            INSERT OR IGNORE INTO settings (key, value, updated_at)
            VALUES (?, ?, ?)
            """,
            (key, value, updated_at),
        )

    database.execute(
        """
        INSERT INTO content_versions (version, created_at)
        SELECT ?, ?
        WHERE NOT EXISTS (SELECT 1 FROM content_versions)
        """,
        (1, updated_at),
    )


def read_story_media(database, event_id=None, *, include_hidden=False):
    if event_id is not None:
        condition, parameters = "events.id = ?", (event_id,)
    elif include_hidden:
        condition, parameters = "1 = 1", ()
    else:
        condition, parameters = "events.status = ?", ("active",)
    slides = {}
    for row in database.execute(
        f"""
        SELECT slides.*
        FROM event_story_slides AS slides JOIN events ON events.id = slides.event_id
        WHERE {condition}
        ORDER BY slides.event_id, slides.position
        """,
        parameters,
    ):
        slides.setdefault(row["event_id"], []).append(row)
    audio = dict(database.execute(
        f"""
        SELECT audio.event_id, audio.audio_path
        FROM event_story_audio AS audio JOIN events ON events.id = audio.event_id
        WHERE {condition}
        """,
        parameters,
    ))
    return slides, audio


def increase_content_version(database):
    updated_at = datetime.now(timezone.utc).isoformat()
    row = database.execute(
        """
        SELECT value
        FROM settings
        WHERE key = ?
        """,
        ("content_version",),
    ).fetchone()
    current_version = int(row["value"]) if row is not None else 1
    next_version = current_version + 1

    database.execute(
        """
        INSERT INTO settings (key, value, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        ("content_version", str(next_version), updated_at),
    )
    database.execute(
        """
        INSERT INTO content_versions (version, created_at)
        VALUES (?, ?)
        """,
        (next_version, updated_at),
    )

    return next_version
