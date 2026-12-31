from flask import abort, request

from kiosk.database import get_database
from kiosk.features.devices.management import management_request


DISPLAY_ENDPOINTS = frozenset({
    "kiosk_home", "kiosk_feed", "tv", "static", "display_resource", "api.get_display",
    "api.get_events", "api.get_event", "api.get_tags", "api.get_version",
})
SHARED = "AND events.id IN (SELECT event_id FROM post_access WHERE shared=1)"


def access_mode(database):
    row = database.execute("SELECT value FROM settings WHERE key='access_mode'").fetchone()
    return row[0] if row else "legacy"


def restrict_browser():
    if request.endpoint in DISPLAY_ENDPOINTS:
        return
    mode = access_mode(get_database())
    if management_request(mode):
        return
    if mode not in ("legacy", "targeted") or request.endpoint in {
        "admin.screen_status", "admin.change_screen", "admin.pair_screen",
    }:
        abort(404)


def shared_filter(database):
    mode = access_mode(database)
    if mode not in ("legacy", "targeted", "restricted"):
        abort(503)
    if mode == "restricted":
        from kiosk.features.devices import feeds

        if feeds.enabled(database):
            return """AND events.id IN (SELECT a.event_id FROM post_access a
                      JOIN settings p ON p.key='axis.post.' || a.event_id JOIN device_groups g ON g.id=p.value
                      LEFT JOIN settings c ON c.key='axis.closed.' || g.id
                      WHERE a.shared=1 AND COALESCE(c.value,'0')='0')"""
    mapped = database.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='post_access'").fetchone()
    if not mapped:
        if mode != "legacy":
            abort(503)
        return ""
    if mode == "legacy" and not database.execute("SELECT 1 FROM post_access LIMIT 1").fetchone():
        return ""
    return SHARED


def public_tv_has_posts(database):
    with database:
        database.execute("BEGIN")
        return database.execute(
            f"""SELECT 1 FROM events LEFT JOIN post_presentation ON post_presentation.event_id = events.id
                WHERE status='active' AND (COALESCE(screens, 3) & 2) != 0 {shared_filter(database)} LIMIT 1"""
        ).fetchone() is not None


def preview_legacy_access(database):
    with database:
        database.execute("BEGIN")
        return proposed_access(database)


def proposed_access(database):
    mapped = bool(shared_filter(database))
    rows = database.execute(
        """SELECT e.id, e.title, e.status, COALESCE(p.screens, 3) AS screens, a.shared
           FROM events e LEFT JOIN post_presentation p ON p.event_id=e.id
           LEFT JOIN post_access a ON a.event_id=e.id ORDER BY e.id"""
    )
    proposals = []
    for event_id, title, status, mask, shared in rows:
        proven = status == "active" and mask in (1, 2, 3)
        review = shared is None and (mapped or not proven)
        screens = [name for name, flag in (("kiosk", 1), ("tv", 2)) if mask & flag] if proven else []
        proposals.append({"id": event_id, "title": title, "review": review,
                          "public_screens": screens if shared or shared is None and not review else []})
    return proposals
