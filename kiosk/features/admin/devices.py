import sqlite3
import time
from datetime import datetime, timezone

from flask import abort, flash, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from kiosk.core.credentials import USERNAME_PATTERN, validate_password
from kiosk.database import get_database
from kiosk.features.devices.receipts import screen_statuses
from kiosk.features.devices.recipients import SelectionError, allowed_screens, current_selection
from kiosk.features.devices.registration import display_name


def save_assignment(database, actor, action):
    selected = set(request.form.getlist("device"))
    if not selected.issubset({row["id"] for row in allowed_screens(database, actor)}):
        raise SelectionError()
    if action == "group":
        name = display_name(request.form.get("name"))
        if not selected:
            raise SelectionError()
        group = database.execute("INSERT INTO device_groups(name) VALUES (?)", (name,)).lastrowid
        database.executemany("INSERT INTO device_group_members VALUES (?,?)", ((group, key) for key in selected))
        return
    username = request.form.get("username", "").strip()
    if action == "create":
        if not USERNAME_PATTERN.fullmatch(username) or database.execute(
                "SELECT 1 FROM users WHERE username=? COLLATE NOCASE", (username,),
        ).fetchone():
            raise SelectionError()
        password = request.form.get("password", "")
        validate_password(password)
        stamp = datetime.now(timezone.utc).isoformat()
        user = database.execute(
            "INSERT INTO users (username,password_hash,created_at,updated_at) VALUES (?,?,?,?)",
            (username, generate_password_hash(password), stamp, stamp),
        ).lastrowid
        database.execute("INSERT INTO user_roles VALUES (?,'staff')", (user,))
    else:
        user = request.form.get("user_id", type=int)
        if not database.execute("SELECT 1 FROM user_roles WHERE role='staff' AND user_id=?", (user,)).fetchone():
            raise SelectionError()
        database.execute("DELETE FROM device_grants WHERE user_id=?", (user,))
    database.executemany("INSERT INTO device_grants VALUES (?,?)", ((user, key) for key in selected))


def update_device(database, actor):
    action = request.form.get("action")
    actor.check(database, admin=True)
    if action in ("group", "grants", "create"):
        save_assignment(database, actor, action)
        return
    device = request.form.get("device_id")
    if not database.execute(
            "SELECT 1 FROM devices WHERE id=? AND revoked_at IS NULL AND mode IN ('tv','kiosk')", (device,),
    ).fetchone():
        raise SelectionError()
    if action == "edit":
        name = display_name(request.form.get("name"))
        mode = request.form.get("mode")
        if mode not in ("tv", "kiosk"):
            raise SelectionError()
        database.execute("UPDATE devices SET name=?,mode=? WHERE id=?", (name, mode, device))
    elif action == "revoke" and request.form.get("confirm") == "yes":
        database.execute("UPDATE devices SET revoked_at=?,management_allowed=0 WHERE id=?", (int(time.time()), device))
    elif action == "retry":
        database.execute(
            """INSERT INTO settings (key,value,updated_at) VALUES (?,1,?)
               ON CONFLICT(key) DO UPDATE SET value=value+1,updated_at=excluded.updated_at""",
            ("device_retry." + device, datetime.now(timezone.utc).isoformat()),
        )
    else:
        raise SelectionError()


def panel(actor, event=None, error=None):
    db = get_database()
    with db:
        db.execute("BEGIN")
        actor.check(db)
        staff = actor.user if actor.role == "staff" else None
        post = None
        if event is not None:
            post = db.execute("SELECT id,title FROM events WHERE id=? AND status='active'", (event,)).fetchone()
            if not post:
                abort(404)
            current_selection(db, actor, event)
        screens = screen_statuses(db, staff=staff, event=event)
        accounts = []
        if staff is None and not event:
            for user in db.execute(
                "SELECT id,username FROM users JOIN user_roles ON id=user_id WHERE role='staff' ORDER BY username",
            ):
                ids = db.execute("SELECT device_id FROM device_grants WHERE user_id=?", (user["id"],))
                accounts.append({**user, "devices": [row[0] for row in ids]})
    return render_template("admin_devices.html", devices=screens, accounts=accounts, event=post, error=error)


def register_device_routes(blueprint, admin_required, managed_actor):
    @admin_required
    def screen_status():
        actor = managed_actor()
        if not actor:
            abort(404)
        return panel(actor, request.args.get("event", type=int))

    @admin_required
    def change_screen():
        actor = managed_actor()
        if not actor:
            abort(404)
        db = get_database()
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                update_device(db, actor)
        except (ValueError, sqlite3.IntegrityError):
            return panel(actor, error="screens.invalid"), 400
        flash("screens." + request.form["action"] + "_saved")
        return redirect(url_for("admin.screen_status"))

    @blueprint.record_once
    def register_screens(state):
        if state.app.config["DEVICE_STORAGE"]:
            state.add_url_rule("/screens", "screen_status", screen_status, methods=["GET"])
            state.add_url_rule("/screens", "change_screen", change_screen, methods=["POST"])

    @blueprint.errorhandler(SelectionError)
    def denied_selection(error):
        return {"error": error.code}, error.status
