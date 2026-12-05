import json
import sqlite3
from datetime import datetime, timezone
from uuid import uuid4

from flask import abort, render_template, request, url_for

from kiosk.core.appearance import (
    ACTIVE_KEY, BACKGROUNDS, BUILTINS, CLASSIC, DECORATION, FONTS, contrast_issues,
    normalize_name, normalize_palette, read_active,
)
from kiosk.core.i18n import translate
from kiosk.database import get_database, increase_content_version
from kiosk.features.api.routes import content_version


def catalog(database):
    themes = [{"id": key, "palette": palette, "builtin": True} for key, palette in BUILTINS.items()]
    for row in database.execute("SELECT id, name, palette FROM appearance_themes ORDER BY name_key"):
        themes.append({"id": row["id"], "name": row["name"], "palette": json.loads(row["palette"]), "builtin": False})
    return {"themes": themes, "active": read_active(database)}


def editor_context():
    database = get_database()
    with database:
        database.execute("BEGIN")
        return {**catalog(database), "decoration": DECORATION, "fonts": FONTS, "backgrounds": BACKGROUNDS}


def activate(database, theme_id, palette):
    next_theme = {"id": theme_id, "palette": palette}
    if read_active(database) == next_theme:
        return
    database.execute(
        """INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)
           ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at""",
        (ACTIVE_KEY, json.dumps(next_theme), datetime.now(timezone.utc).isoformat()),
    )
    increase_content_version(database)


def change_theme():
    if request.content_length is None or request.content_length > 4096:
        return {"error": "appearance.invalid"}, 400
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return {"error": "appearance.invalid"}, 400
    action, theme_id = data.get("action"), data.get("id")
    if action not in ("save", "apply", "delete") or not isinstance(theme_id, str) or len(theme_id) > 32:
        return {"error": "appearance.invalid"}, 400
    if set(data) != ({"action", "id", "palette", "name"} if action == "save" else {"action", "id"}):
        return {"error": "appearance.invalid"}, 400
    database = get_database()
    try:
        with database:
            database.execute("BEGIN IMMEDIATE")
            return update_theme(database, action, theme_id, data)
    except ValueError as error:
        return {"error": str(error)}, 400
    except sqlite3.IntegrityError:
        return {"error": "appearance.duplicate_name"}, 409


def update_theme(database, action, theme_id, data):
    row = database.execute("SELECT palette FROM appearance_themes WHERE id=?", (theme_id,)).fetchone()
    if not row and theme_id not in BUILTINS and not (theme_id == "" and action == "save"):
        return {"error": "appearance.missing"}, 404
    fields = []
    if action == "apply":
        palette = normalize_palette(json.loads(row["palette"])) if row else BUILTINS[theme_id]
        fields = contrast_issues(palette)
        activate(database, theme_id, palette)
    elif theme_id in BUILTINS:
        return {"error": "appearance.builtin_locked"}, 400
    elif action == "save":
        name, name_key = normalize_name(data["name"])
        palette = normalize_palette(data["palette"])
        fields = contrast_issues(palette)
        if not theme_id and database.execute("SELECT COUNT(*) FROM appearance_themes").fetchone()[0] >= 100:
            return {"error": "appearance.limit"}, 409
        theme_id = theme_id or uuid4().hex
        database.execute(
            """INSERT INTO appearance_themes (id, name, name_key, palette) VALUES (?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET name=excluded.name, name_key=excluded.name_key, palette=excluded.palette""",
            (theme_id, name, name_key, json.dumps(palette)),
        )
    else:
        database.execute("DELETE FROM appearance_themes WHERE id=?", (theme_id,))
        if read_active(database)["id"] == theme_id:
            activate(database, "classic", CLASSIC)
        theme_id = read_active(database)["id"]
    return {**catalog(database), "selected": theme_id, "contrast_fields": fields}


def render_sample(screen, settings, build_version):
    headers = {"Cache-Control": "no-store", "X-Frame-Options": "SAMEORIGIN"}
    if screen == "home":
        return render_template("kiosk_home.html", settings=settings, appearance_sample=True), 200, headers
    if screen == "admin":
        return render_template("appearance_admin_sample.html"), 200, headers
    if screen not in {"kiosk", "tv"}:
        abort(404)
    database = get_database()
    photo = database.execute(
        """SELECT image_kiosk, image_tv, image_thumb FROM events
           WHERE status='active' AND image_kiosk IS NOT NULL AND image_kiosk != ''
           ORDER BY sort_order, id LIMIT 1"""
    ).fetchone()
    fallback = url_for("static", filename="img/site_icon.png")
    image = {key: (photo[key] if photo else None) or fallback for key in ("image_kiosk", "image_tv", "image_thumb")}
    example = {"id": 0, "short_description": translate("appearance.sample_caption", settings["interface_language"]),
               "tags": [], **image}
    snapshot = {"events": [example], "tags": [], "content_version": content_version(database)}
    return render_template("tv.html" if screen == "tv" else "kiosk_events.html",
                           has_active_events=True, preview_snapshot=snapshot,
                           appearance_sample=True, build_version=build_version), 200, headers
