from flask import Blueprint

from kiosk.database import get_database, read_story_media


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


def row_to_event(row, tags, slides, audio):
    return {
        "id": row["id"],
        "title": row["title"],
        "short_description": row["short_description"],
        "full_description": row["full_description"],
        "event_date": row["event_date"],
        "place": row["place"],
        "image_original": row["image_original"],
        "image_kiosk": row["image_kiosk"],
        "image_tv": row["image_tv"],
        "image_thumb": row["image_thumb"],
        "status": row["status"],
        "sort_order": row["sort_order"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "tags": tags,
        "story_slides": [
            {"image_kiosk": slide["image_kiosk"], "image_tv": slide["image_tv"]}
            for slide in (row, *slides)
        ] if slides or audio else [],
        "story_audio": audio,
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
    return {"content_version": content_version(get_database())}


def active_events(database):
    rows = database.execute(
        """
        SELECT id, title, short_description, full_description, event_date, place,
               image_original, image_kiosk, image_tv, image_thumb, status,
               sort_order, created_at, updated_at
        FROM events
        WHERE status = ?
        ORDER BY sort_order ASC, event_date ASC, id ASC
        """,
        ("active",),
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
        row_to_event(row, tags_by_event.get(row["id"], []), slides.get(row["id"], []), audio.get(row["id"]))
        for row in rows
    ]


@api_blueprint.get("/events")
def get_events():
    database = get_database()
    with database:
        database.execute("BEGIN")
        return {"events": active_events(database)}


@api_blueprint.get("/events/<int:event_id>")
def get_event(event_id):
    database = get_database()
    with database:
        database.execute("BEGIN")
        return event_detail(database, event_id)


def event_detail(database, event_id):
    row = database.execute(
        """
        SELECT id, title, short_description, full_description, event_date, place,
               image_original, image_kiosk, image_tv, image_thumb, status,
               sort_order, created_at, updated_at
        FROM events
        WHERE id = ? AND status = ?
        """,
        (event_id, "active"),
    ).fetchone()

    if row is None:
        return {"error": "Event not found"}, 404

    slides, audio = read_story_media(database, event_id)
    return {"event": row_to_event(row, get_event_tags(database, event_id), slides.get(event_id, []), audio.get(event_id))}


def all_tags(database):
    rows = database.execute(
        """
        SELECT id, name, created_at, updated_at
        FROM tags
        ORDER BY name ASC, id ASC
        """
    ).fetchall()

    return [row_to_tag(row) for row in rows]


@api_blueprint.get("/tags")
def get_tags():
    return {"tags": all_tags(get_database())}


@api_blueprint.get("/display")
def get_display():
    database = get_database()
    with database:
        database.execute("BEGIN")
        return {
            "content_version": content_version(database),
            "events": active_events(database),
            "tags": all_tags(database),
        }
