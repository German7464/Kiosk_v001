import hashlib
import json
from time import time

from flask import abort, g, redirect, render_template, request, session, url_for

from kiosk.core.credentials import admin_password_matches, session_credential_token
from kiosk.core.request_security import reserve_password_work, security_error
from kiosk.core.security import ADMIN_SESSION_SECONDS, idle_seconds, revoke_admin_session
from kiosk.database import get_database
from kiosk.features.devices import feeds
from kiosk.features.devices.management import approved_management, personal_user


def reference(identifier):
    return hashlib.sha256(identifier.encode()).hexdigest()[:32]


def attach(db, identifier, user, device, now):
    for old, in db.execute("""SELECT id FROM admin_sessions JOIN settings ON key='axis.login.' || id
                              WHERE value=?""", (device,)).fetchall():
        db.execute("DELETE FROM admin_sessions WHERE id=?", (old,))
    db.execute("""DELETE FROM settings WHERE (key GLOB 'axis.login.*' OR key GLOB 'axis.lock.*')
                  AND NOT EXISTS (SELECT 1 FROM admin_sessions WHERE id=substr(key,instr(substr(key,6),'.')+6))""")
    feeds.put(db, "login." + identifier, device)
    key = f"notice.{user}.{device}"
    if feeds.value(db, key) is None:
        feeds.put(db, key, json.dumps([reference(identifier), now]))


def state(db, identifier, user, device):
    if not identifier or not user or feeds.value(db, "login." + identifier) != device:
        return "ended"
    row = db.execute("SELECT issued_at,seen_at FROM admin_sessions WHERE id=? AND user_id=?",
                     (identifier, user)).fetchone()
    now = int(time())
    if (not row or not 0 <= now - row[0] < ADMIN_SESSION_SECONDS or not row[0] <= row[1] <= now
            or not feeds.role(db, user) or not approved_management(db, device)):
        return "ended"
    if feeds.value(db, "lock." + identifier) == "1" or now - row[1] >= idle_seconds(db):
        return "locked"
    return "active"


def current(db):
    return state(db, session.get("admin_session"), session.get("admin_user_id"), g.management_binding[0])


def own(db, user, device):
    rows = db.execute("""SELECT a.id,a.issued_at,a.seen_at,d.id,d.name,d.platform
                         FROM admin_sessions a JOIN settings s ON s.key='axis.login.' || a.id
                         JOIN devices d ON d.id=s.value WHERE a.user_id=? ORDER BY a.seen_at DESC""", (user,))
    active = []
    for identifier, issued, seen, machine, name, platform in rows:
        status = state(db, identifier, user, machine)
        if status != "ended":
            active.append(dict(ref=reference(identifier), issued=issued, seen=seen, name=name,
                               platform=platform, here=device == machine, status=status))
    return active


def notices(db, user, device):
    rows = db.execute("""SELECT d.id,d.name,s.value FROM devices d JOIN settings s
                         ON s.key=? || d.id WHERE d.id<>? AND s.value<>'seen' ORDER BY s.updated_at DESC""",
                      (f"axis.notice.{user}.", device))
    return [dict(machine=key, name=name, ref=ref, issued=issued)
            for key, name, data in rows for ref, issued in [json.loads(data)]]


def locked_page(user, *, failed=False):
    return render_template("admin_lock.html", login=user["username"], error=failed,
                           reference=reference(session["admin_session"])), 401 if failed else 200, {"Cache-Control":"no-store"}


def resume_work(db, user):
    import re

    path = session.get("resume_work", "")
    match = re.fullmatch(r"/admin/posts/([0-9]{1,18})/edit", path)
    if match and feeds.permissions(db, user["id"], int(match[1]))[1]:
        return path
    if path in ("/admin", "/admin/posts/create", "/admin/sessions", "/admin/sessions/pair", "/admin/screens/pair"):
        return path
    if path in ("/admin/screens", "/admin/tags") and user["role"] == "admin":
        return path
    return url_for("admin.admin_events")


def session_action():
    db = get_database()
    if not g.get("management_binding") or not feeds.enabled(db) or g.get("training"):
        abort(404)
    action = request.form.get("action")
    identifier = session.get("admin_session")
    status = current(db)
    if status == "ended":
        session.clear()
        return redirect(url_for("admin.login"))
    user = personal_user(db)
    if not user or session.get("credential_token") != session_credential_token(user):
        abort(403)
    if action in ("switch", "logout"):
        with db:
            revoke_admin_session(db)
        session.clear()
        return redirect(url_for("admin.login"))
    if action == "unlock" and status == "locked":
        wait = reserve_password_work(request.remote_addr or "unknown", user["username"])
        if wait:
            return security_error("security.too_many_attempts", 429, retry_after=wait)
        if not admin_password_matches(user, request.form.get("password", "")):
            return locked_page(user, failed=True)
        with db:
            db.execute("BEGIN IMMEDIATE")
            if current(db) != "locked" or tuple(personal_user(db) or ()) != tuple(user):
                abort(403)
            feeds.put(db, "lock." + identifier, 0)
            db.execute("UPDATE admin_sessions SET seen_at=? WHERE id=?", (int(time()), identifier))
        return redirect(resume_work(db, user))
    with db:
        db.execute("BEGIN IMMEDIATE")
        if current(db) != "active":
            abort(403)
        if action == "lock":
            feeds.put(db, "lock." + identifier, 1)
            return redirect(url_for("admin.login"))
        if action == "seen":
            for item in notices(db, user["id"], g.management_binding[0]):
                if item["ref"] == request.form.get("ref"):
                    feeds.put(db, f"notice.{user['id']}.{item['machine']}", "seen")
        elif action in ("end", "others"):
            for key, in db.execute("SELECT id FROM admin_sessions WHERE user_id=?", (user["id"],)).fetchall():
                if action == "others" and key != identifier or action == "end" and reference(key) == request.form.get("ref"):
                    db.execute("DELETE FROM admin_sessions WHERE id=?", (key,))
        else:
            abort(400)
    if current(db) == "ended":
        session.clear()
        return redirect(url_for("admin.login"))
    return redirect(url_for("admin.sessions"))


def register_sessions(blueprint, required):
    @required
    def sessions():
        db = get_database()
        if not g.get("group_feeds") or g.get("training"):
            abort(404)
        user, device = g.admin_user["id"], g.management_binding[0]
        return render_template("admin_sessions.html", entries=own(db, user, device), notices=notices(db, user, device))

    def status():
        db = get_database()
        if not g.get("management_binding") or not feeds.enabled(db):
            abort(404)
        result = current(db)
        unread = len(notices(db, session.get("admin_user_id"), g.management_binding[0])) if result == "active" else 0
        return {"state": result, "unread": unread, "ref": reference(session["admin_session"]) if result != "ended" else ""}, 200, {"Cache-Control": "no-store"}

    @blueprint.record_once
    def register(state):
        if state.app.config["DEVICE_STORAGE"]:
            state.add_url_rule("/sessions", "sessions", sessions)
            state.add_url_rule("/sessions/status", "session_status", status)
            state.add_url_rule("/sessions/action", "session_action", session_action, methods=["POST"])
