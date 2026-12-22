import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from flask import abort, current_app, send_file

from kiosk.core.diagnostics import error_code, error_reason
from kiosk.core.images import IMAGE_SIZES, discard_images
from kiosk.database import increase_content_version
from kiosk.features.devices.visibility import shared_filter


IMAGE_KEYS = ("image_original", "image_kiosk", "image_tv", "image_thumb")
IMAGE_ID = re.compile(r"[a-f0-9]{32}")


def managed_folders(config):
    private = Path(config["PRIVATE_UPLOAD_DIR"])
    public = Path(config["PUBLIC_UPLOAD_DIR"])
    return (
        private / "original" / "events",
        private / "original" / "icons",
        public / "icons",
        public / "events" / "audio",
        *(public / "events" / variant for variant in IMAGE_SIZES),
    )


def owned_file(path, config):
    if path.parent not in managed_folders(config):
        return None
    try:
        return path if path.resolve() == path.absolute() else None
    except (OSError, ValueError, RuntimeError):
        return None


def media_path(value, config):
    if not value or not isinstance(value, str):
        return None
    location = PurePosixPath(value.replace("\\", "/"))
    if any(part == ".." or ":" in part for part in location.parts):
        return None
    if location.parts[:3] == ("/", "static", "uploads"):
        root = Path(config["PUBLIC_UPLOAD_DIR"])
        relative = location.parts[3:]
    elif not location.is_absolute():
        root = Path(config["BASE_DIR"])
        relative = location.parts
    else:
        return None
    return owned_file(root.joinpath(*relative), config)


def media_paths(values, config):
    return {path for value in values if (path := media_path(value, config)) is not None}


def serve_referenced_media(database, filename, post_id=None):
    value = f"/static/uploads/{filename}"
    config = current_app.config
    path = media_path(value, config)
    if path is None or path.parent not in managed_folders(config)[2:]:
        abort(404)

    if post_id is None and path.parent.name == "icons":
        reference = database.execute("SELECT 1 FROM settings WHERE key='site_icon' AND value=?", (value,)).fetchone()
    else:
        with database:
            database.execute("BEGIN")
            visibility = "events.id=?"
            if post_id is None:
                visibility = f"events.status='active' AND (COALESCE(p.screens, 3) & 3) != 0 {shared_filter(database)}"
            reference = database.execute(
                f"""
                SELECT 1 FROM events LEFT JOIN post_presentation AS p ON p.event_id=events.id
                WHERE {visibility} AND (
                    ? IN (events.image_kiosk, events.image_tv, events.image_thumb)
                    OR EXISTS (SELECT 1 FROM event_story_slides AS s
                               WHERE s.event_id=events.id AND ? IN (s.image_kiosk, s.image_tv, s.image_thumb))
                    OR EXISTS (SELECT 1 FROM event_story_audio AS a WHERE a.event_id=events.id AND a.audio_path=?)
                ) LIMIT 1
                """,
                (value, value, value) if post_id is None else (post_id, value, value, value),
            ).fetchone()
    if reference is None or not path.is_file():
        abort(404)
    mimetype = {".mp3": "audio/mpeg", ".jpg": "image/jpeg", ".png": "image/png"}.get(path.suffix.lower())
    if mimetype is None:
        abort(404)
    try:
        response = send_file(path, mimetype=mimetype)
    except FileNotFoundError:
        abort(404)
    response.headers["Cache-Control"] = "no-store" if post_id is None else "private, no-store"
    return response


def icon_media(database, config):
    values = dict(database.execute(
        "SELECT key, value FROM settings WHERE key IN ('site_icon', 'site_icon_original')"
    ).fetchall())
    paths = media_paths(values.values(), config)
    if not values.get("site_icon_original"):
        legacy_icon = media_path(values.get("site_icon"), config)
        if legacy_icon is not None and legacy_icon.parent == Path(config["PUBLIC_UPLOAD_DIR"]) / "icons" and IMAGE_ID.fullmatch(legacy_icon.stem):
            folder = Path(config["PRIVATE_UPLOAD_DIR"]) / "original" / "icons"
            paths.update(path for candidate in folder.glob(f"{legacy_icon.stem}.*")
                         if (path := owned_file(candidate, config)) is not None)
    return paths


def referenced_media(database, config):
    paths = icon_media(database, config)
    tables = {row[0] for row in database.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for fields, table in (
        (", ".join(IMAGE_KEYS), "events"),
        (", ".join(IMAGE_KEYS), "event_story_slides"),
        ("audio_path", "event_story_audio"),
    ):
        if table in tables:
            for row in database.execute(f"SELECT {fields} FROM {table}"):
                paths.update(media_paths(row, config))
    return paths


@contextmanager
def media_change(database, staged=None):
    config = current_app.config
    new_paths = media_paths(staged.values(), config) if staged else set()
    retired = set()
    try:
        with database:
            database.execute("BEGIN IMMEDIATE")
            yield retired
            increase_content_version(database)
    except BaseException:
        discard_images(new_paths)
        raise
    if not retired:
        return
    try:
        with database:
            database.execute("BEGIN IMMEDIATE")
            discard_images(retired - referenced_media(database, config))
    except (OSError, sqlite3.Error) as error:
        journal = current_app.extensions.get("diagnostics")
        if journal is not None:
            event = "database_failed" if isinstance(error, sqlite3.Error) else "file_write_failed"
            journal.record(event, error_reason(error), error_code(error), error=error)


def orphan_media(database, config):
    with database:
        database.execute("BEGIN")
        references = referenced_media(database, config)
        candidates = set()
        for folder in managed_folders(config):
            for entry in folder.glob("*"):
                if IMAGE_ID.fullmatch(entry.stem) and entry.is_file():
                    if (path := owned_file(entry, config)) is not None:
                        candidates.add(path)
        return sorted(candidates - references)
