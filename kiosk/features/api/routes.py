import json
from datetime import datetime, timedelta, timezone

from flask import Blueprint, current_app, request

from kiosk.core.appearance import public_appearance
from kiosk.core.diagnostics import DISPLAY_EVENTS, IDENTIFIER, RETENTION, VIEW_ERRORS, VIEW_SCREENS, matches, parse_timestamp, valid_view
from kiosk.core.request_security import AuthenticationLimiter, csrf_token, valid_csrf
from kiosk.core.security import LOCAL_CHALLENGE, LOCAL_PROOF, local_server_proof
from kiosk.database import get_database, read_story_media
from kiosk.features.api.pages import system_settings
from kiosk.features.devices.visibility import shared_filter


api_blueprint = Blueprint("api", __name__, url_prefix="/api")


def get_event_tags(database, event_id):
    rows = database.execute(
        """
        SELECT tags.id, tags.name, tags.created_at, tags.updated_at
        FROM tags
        INNER JOIN event_tags ON event_tags.tag_id = tags.id
        WHERE event_tags.event_id = ?
        ORDER BY tags.name ASC, tags.id ASC
        """,
        (event_id,),
    ).fetchall()

    return [row_to_tag(row) for row in rows]


def row_to_event(row, tags, slides, audio, presentation=None):
    frames = json.loads(presentation["frames"]) if presentation else []
    story = presentation["mode"] == "story" if presentation else (slides or audio)
    photos = []
    if story:
        for index, slide in enumerate((row, *slides)):
            photo = {name: slide[name] for name in ("image_kiosk", "image_tv", "image_thumb")}
            if index < len(frames):
                photo.update(duration_ms=frames[index].get("duration", 5000), caption=frames[index].get("caption", ""))
            photos.append(photo)
    return {
        "id": row["id"],
        "title": row["title"],
        "short_description": row["short_description"],
        "full_description": row["full_description"],
        "event_date": row["event_date"],
        "place": row["place"],
        "image_kiosk": row["image_kiosk"],
        "image_tv": row["image_tv"],
        "image_thumb": row["image_thumb"],
        "status": row["status"],
        "sort_order": row["sort_order"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "tags": tags,
        "story_slides": photos,
        "story_audio": audio,
        **({"story_audio_clip": json.loads(presentation["audio_clip"])} if presentation and presentation["audio_clip"] else {}),
    }


def row_to_tag(row):
    return {
        "id": row["id"],
        "name": row["name"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def content_version(database):
    row = database.execute(
        """
        SELECT value
        FROM settings
        WHERE key = ?
        """,
        ("content_version",),
    ).fetchone()

    return int(row["value"]) if row is not None else 1


@api_blueprint.get("/version")
def get_version():
    database = get_database()
    with database:
        database.execute("BEGIN")
        data = {"content_version": content_version(database), "appearance": public_appearance(database),
                **current_app.extensions["display_pages"].describe()}
    headers = {}
    if request.remote_addr in {"127.0.0.1", "::1", current_app.config["SERVER_HOST"]}:
        proof = local_server_proof(current_app.secret_key, current_app.config["SERVER_PORT"],
                                   request.headers.get(LOCAL_CHALLENGE))
        if proof:
            headers[LOCAL_PROOF] = proof
    return data, 200, headers


DISPLAY_SCREENS = {"kiosk": 1, "tv": 2}


def active_events(database, screen=3, *, visibility=""):
    rows = database.execute(
        f"""
        SELECT id, title, short_description, full_description, event_date, place,
               image_kiosk, image_tv, image_thumb, status,
               sort_order, created_at, updated_at, mode, frames, audio_clip
        FROM events LEFT JOIN post_presentation ON event_id = id
        WHERE status = ? AND (COALESCE(screens, 3) & ?) != 0 {visibility}
        ORDER BY sort_order ASC, event_date ASC, id ASC
        """,
        ("active", screen),
    ).fetchall()

    all_event_tags = database.execute(
        """
        SELECT event_tags.event_id, tags.id, tags.name, tags.created_at, tags.updated_at
        FROM event_tags
        JOIN events ON events.id = event_tags.event_id
        JOIN tags ON tags.id = event_tags.tag_id
        WHERE events.status = ?
        ORDER BY tags.name ASC, tags.id ASC
        """,
        ("active",),
    )
    tags_by_event = {}
    for tag in all_event_tags:
        tags_by_event.setdefault(tag["event_id"], []).append(row_to_tag(tag))
    slides, audio = read_story_media(database)
    return [
        row_to_event(row, tags_by_event.get(row["id"], []), slides.get(row["id"], []),
                     audio.get(row["id"]), row if row["mode"] else None)
        for row in rows
    ]


@api_blueprint.get("/events")
def get_events():
    database = get_database()
    with database:
        database.execute("BEGIN")
        return {"events": active_events(database, visibility=shared_filter(database))}


@api_blueprint.get("/events/<int:event_id>")
def get_event(event_id):
    database = get_database()
    with database:
        database.execute("BEGIN")
        return event_detail(database, event_id)


def event_detail(database, event_id):
    from kiosk.features.devices import feeds

    source_id = event_id
    event_id = int(feeds.value(database, f"approved.{event_id}", event_id))
    row = database.execute(
        f"""
        SELECT id, title, short_description, full_description, event_date, place,
               image_kiosk, image_tv, image_thumb, status,
               sort_order, created_at, updated_at
        FROM events
        WHERE id = ? AND status = ? {shared_filter(database)}
        """,
        (event_id, "active"),
    ).fetchone()

    if row is None:
        return {"error": "Event not found"}, 404

    slides, audio = read_story_media(database, event_id)
    presentation = database.execute("SELECT * FROM post_presentation WHERE event_id = ?", (event_id,)).fetchone()
    event = row_to_event(row, get_event_tags(database, event_id), slides.get(event_id, []),
                         audio.get(event_id), presentation)
    event["id"] = source_id
    return {"event": event}


def all_tags(database, *, visibility="", screen=3):
    if visibility:
        visibility = f"""WHERE tags.id IN (
            SELECT event_tags.tag_id FROM event_tags
            JOIN events ON events.id=event_tags.event_id
            LEFT JOIN post_presentation AS p ON p.event_id=events.id
            WHERE events.status='active' AND (COALESCE(p.screens, 3) & ?) != 0 {visibility}
        )"""
    rows = database.execute(
        f"""
        SELECT id, name, created_at, updated_at
        FROM tags {visibility}
        ORDER BY name ASC, id ASC
        """,
        (screen,) if visibility else (),
    ).fetchall()

    return [row_to_tag(row) for row in rows]


@api_blueprint.get("/tags")
def get_tags():
    database = get_database()
    with database:
        database.execute("BEGIN")
        return {"tags": all_tags(database, visibility=shared_filter(database))}


@api_blueprint.get("/display")
def get_display():
    database = get_database()
    screen = request.args.get("screen")
    if screen is not None and screen not in DISPLAY_SCREENS:
        return {"error": "Invalid screen"}, 400
    with database:
        database.execute("BEGIN")
        visibility = shared_filter(database)
        mask = DISPLAY_SCREENS.get(screen, 3)
        return {
            "content_version": content_version(database),
            "appearance": public_appearance(database),
            **({"settings": system_settings()} if request.args.get("include") == "settings" else {}),
            "events": active_events(database, mask, visibility=visibility),
            "tags": all_tags(database, visibility=visibility, screen=mask),
        }


@api_blueprint.post("/display/diagnostics")
def report_display_diagnostics():
    if not valid_csrf(request.headers.get("X-CSRF-Token")):
        return "", 403
    if request.content_length is None or request.content_length > 512:
        return "", 413
    data = request.get_json(silent=True)
    if isinstance(data, dict) and "device" in data:
        return report_identified_display(data)
    if not isinstance(data, dict) or set(data) not in ({"view"}, {"view", "error"}) or not valid_view(data["view"]):
        return "", 400
    error = data.get("error")
    if "error" in data and (not isinstance(error, str) or error not in VIEW_ERRORS):
        return "", 400
    throttled = throttle_display_report("legacy")
    if throttled:
        return throttled
    journal = current_app.extensions.get("diagnostics")
    if journal is not None:
        journal.report_view(data["view"], error)
    return "", 204


@api_blueprint.get("/display/diagnostics")
def display_diagnostic_csrf():
    return {"csrf_token": csrf_token()}, 200, {"Cache-Control": "no-store"}


def report_identified_display(data):
    if not {"device", "screen", "view"} <= data.keys() <= {
        "device", "screen", "view", "error", "event_id", "time", "operation"
    }:
        return "", 400
    device, screen, view = data["device"], data["screen"], data["view"]
    if (not matches(IDENTIFIER, device) or not isinstance(screen, str) or screen not in VIEW_SCREENS
            or view is not None and (not valid_view(view) or view["screen"] != screen)):
        return "", 400
    error, event_id, when, operation = (data.get(key) for key in ("error", "event_id", "time", "operation"))
    if "error" in data:
        timestamp = parse_timestamp(when)
        if (not isinstance(error, str) or error not in DISPLAY_EVENTS or not matches(IDENTIFIER, event_id)
                or timestamp is None or ("operation" in data) != (error in {"connection_lost", "connection_restored"})
                or "operation" in data and not matches(IDENTIFIER, operation)):
            return "", 400
        now = datetime.now(timezone.utc)
        if not now - RETENTION <= timestamp <= now + timedelta(minutes=5):
            return "", 422
    elif set(data) != {"device", "screen", "view"}:
        return "", 400
    throttled = throttle_display_report(device)
    if throttled:
        return throttled
    journal = current_app.extensions.get("diagnostics")
    if journal is None or not journal.report_display(device, screen, view, error, event_id, when, operation):
        return "", 503
    return "", 204


def throttle_display_report(device):
    limiter = current_app.extensions["display_diagnostic_limiter"]
    retry = limiter.reserve(request.remote_addr or "unknown", device)
    if not retry:
        retry = current_app.extensions["display_diagnostic_global_limiter"].reserve("display", "display")
    if retry:
        return "", 429, {"Retry-After": str(retry)}


@api_blueprint.record_once
def configure_display_limiter(state):
    state.app.extensions["display_diagnostic_limiter"] = AuthenticationLimiter(account_limit=60, source_limit=180)
    state.app.extensions["display_diagnostic_global_limiter"] = AuthenticationLimiter(account_limit=600, source_limit=600)
