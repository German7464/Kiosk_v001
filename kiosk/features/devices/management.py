from flask import abort, g, request, session

from kiosk.database import get_database
from kiosk.updates.storage import HEX, valid_id


STAFF_ENDPOINTS = {
    "admin.admin_home", "admin.logout", "admin.change_password", "admin.change_password_post",
    "admin.admin_events", "admin.create_event", "admin.edit_event", "admin.delete_event", "admin.toggle_event",
    "admin.published_media", "admin.post_editor_result", "admin.save_post_draft", "admin.discard_post_draft",
    "admin.publish_post", "admin.post_draft_media", "admin.post_preview", "admin.update_status", "admin.update_ack",
    "admin.screen_status", "admin.training", "admin.training_view", "admin.training_appearance",
}
UNSCOPED_WRITES = {"admin.create_event_post", "admin.edit_event_post", "admin.edit_event_tags_post"}


def approved_management(database, device):
    return database.execute(
        """SELECT 1 FROM devices d
           LEFT JOIN settings s ON s.key='management_parent.' || d.id
           LEFT JOIN devices parent ON parent.id=s.value
           WHERE d.id=? AND d.management_allowed=1 AND d.mode='management' AND d.revoked_at IS NULL
             AND (s.key IS NULL OR (parent.mode IN ('kiosk','tv') AND parent.revoked_at IS NULL))""", (device,),
    ).fetchone() is not None


def revoke_device(database, device, timestamp):
    changed = database.execute(
        """UPDATE devices SET revoked_at=?,management_allowed=0,
           mode=CASE WHEN mode='management' THEN 'kiosk' ELSE mode END
           WHERE id=? AND revoked_at IS NULL""", (timestamp, device),
    )
    if not changed.rowcount:
        return False
    database.execute(
        """UPDATE devices SET revoked_at=?,management_allowed=0,mode='kiosk'
           WHERE mode='management' AND revoked_at IS NULL AND EXISTS (
               SELECT 1 FROM settings s WHERE s.key='management_parent.' || devices.id AND s.value=?
           )""", (timestamp, device),
    )
    return True


def management_request(mode):
    device = request.environ.get("screen_axis.management_device")
    run = request.environ.get("screen_axis.management_session")
    if device is None and run is None:
        if "management_binding" in session:
            session.clear()
            abort(403)
        return False
    if (mode not in ("legacy", "restricted") or not valid_id(device, HEX) or not valid_id(run, HEX)
            or not approved_management(get_database(), device)):
        abort(403)
    if request.endpoint in {"admin.kiosk_login", "admin.fullscreen_validate", "admin.kiosk_auth_status"}:
        abort(404)
    g.management_binding = [device, run]
    from kiosk.features.devices import feeds

    g.scoped = mode == "restricted"
    g.group_feeds = g.scoped and feeds.enabled(get_database())
    g.content_panel = g.group_feeds and feeds.workspace(get_database())
    if "admin_session" in session and session.get("management_binding") != g.management_binding:
        session.clear()
        abort(403)
    return True


def personal_user(database, *, username=None):
    selector = "users.username=?" if username is not None else "users.id=?"
    user = database.execute(
        f"""SELECT id, username, password_hash, role FROM users JOIN user_roles ON user_id=id
            WHERE {selector} AND (? OR role='admin')""",
        (username if username is not None else session.get("admin_user_id"), g.scoped),
    ).fetchone()
    if user:
        from kiosk.features.devices import feeds

        if feeds.enabled(database) and not feeds.role(database, user["id"]):
            return None
    return user


def restrict_staff(user):
    if not g.get("scoped"):
        return
    if request.endpoint in UNSCOPED_WRITES:
        abort(403)
    g.staff = user["role"] == "staff"
    if g.get("group_feeds"):
        from kiosk.features.devices import feeds

        db = get_database()
        g.system_admin = feeds.role(db, user["id"]) == "system"
        if g.staff and request.endpoint == "admin.screen_status" and not request.args.get("event", type=int):
            abort(403)
        if request.endpoint in {"admin.sessions", "admin.pair_screen", "admin.pair_workstation", "admin.copy_post", "admin.workspace_action", "admin.workspace_status"}:
            return
        post = request.view_args.get("event_id") or request.view_args.get("post_id")
        if post:
            read, edit, control = feeds.permissions(db, user["id"], post)
            preview = request.endpoint == "admin.published_media" or (
                request.endpoint == "admin.post_preview" and request.args.get("published") == "1"
            )
            if not read or not edit and not preview:
                abort(404)
            if not control and request.endpoint in {"admin.toggle_event", "admin.delete_event"}:
                abort(403)
        if g.staff and request.endpoint not in STAFF_ENDPOINTS and request.endpoint != "admin.recover_post":
            abort(403)
        return
    if not g.staff:
        return
    if request.endpoint not in STAFF_ENDPOINTS:
        abort(403)
    post_id = request.view_args.get("event_id") or request.view_args.get("post_id")
    if post_id and not get_database().execute(
            "SELECT 1 FROM post_access WHERE event_id=? AND author_id=?", (post_id, user["id"]),
    ).fetchone():
        abort(404)
