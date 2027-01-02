import sqlite3
import time
from datetime import datetime, timezone

from flask import abort, current_app, flash, g, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from kiosk.core.credentials import USERNAME_PATTERN, admin_password_matches, local_admin, validate_password
from kiosk.core.request_security import reserve_password_work, security_error
from kiosk.core.security import admin_session_is_current, idle_seconds
from kiosk.database import get_database
from kiosk.features.admin.enrollment import pairing_panel
from kiosk.features.devices import exit_code, feeds, preferences
from kiosk.features.admin import people, feed_review
from kiosk.features.devices.management import approved_management, personal_user, revoke_device
from kiosk.features.devices.receipts import delivery_totals, screen_statuses
from kiosk.features.devices.recipients import (
    SelectionError, add_recipient, allowed_screens, assigned_counts, available_posts, current_selection,
)
from kiosk.features.devices.registration import display_name


def save_assignment(database, actor, action, credentials):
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
    if action == "create":
        username, password_hash = credentials
        if database.execute("SELECT 1 FROM users WHERE username=? COLLATE NOCASE", (username,)).fetchone():
            raise SelectionError()
        stamp = datetime.now(timezone.utc).isoformat()
        user = database.execute(
            "INSERT INTO users (username,password_hash,created_at,updated_at) VALUES (?,?,?,?)",
            (username, password_hash, stamp, stamp),
        ).lastrowid
        database.execute("INSERT INTO user_roles VALUES (?,'staff')", (user,))
    else:
        user = request.form.get("user_id", type=int)
        if not database.execute("SELECT 1 FROM user_roles WHERE role='staff' AND user_id=?", (user,)).fetchone():
            raise SelectionError()
        database.execute("DELETE FROM device_grants WHERE user_id=?", (user,))
    database.executemany("INSERT INTO device_grants VALUES (?,?)", ((user, key) for key in selected))


def update_device(database, actor, credentials):
    action = request.form.get("action")
    actor.check(database, admin=True)
    grouped = feeds.enabled(database)
    if grouped and action in ("assign", "grants"):
        raise SelectionError()
    if grouped and action in ("create", "edit_account", "block", "unblock", "delete_account"):
        people.account(database, actor, request.form, credentials)
        return
    if grouped and action in ("group", "rename", "move_screen", "open", "close"):
        people.change_group(database, actor, request.form)
        return
    if grouped and action == "defaults":
        preferences.save_defaults(database, request.form.get("group", type=int), request.form)
        return
    if grouped and action == "revoke_management":
        target = request.form.get("manager")
        if (target == actor.device or request.form.get("confirm") != "yes"
                or not approved_management(database,target)):
            raise SelectionError()
        revoke_device(database, target, int(time.time()))
        return
    if action == "session":
        minutes = request.form.get("minutes", type=int)
        if minutes is None or not 1 <= minutes <= 120:
            raise SelectionError()
        if grouped:
            database.execute("""INSERT OR REPLACE INTO settings
                                SELECT 'axis.lock.' || id,'1',datetime('now') FROM admin_sessions WHERE seen_at<=?""",
                             (int(time.time()) - min(idle_seconds(database), minutes * 60),))
        else:
            database.execute("DELETE FROM admin_sessions WHERE seen_at<=?",
                         (int(time.time()) - min(idle_seconds(database), minutes * 60),))
        database.execute(
            """INSERT INTO settings (key,value,updated_at) VALUES ('management_idle_minutes',?,?)
               ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at""",
            (str(minutes), datetime.now(timezone.utc).isoformat()),
        )
        return
    if action in ("group", "grants", "create"):
        save_assignment(database, actor, action, credentials)
        return
    device = request.form.get("device_id")
    if not database.execute(
            "SELECT 1 FROM devices WHERE id=? AND revoked_at IS NULL AND mode IN ('tv','kiosk')", (device,),
    ).fetchone():
        raise SelectionError()
    if action == "assign":
        add_recipient(database, actor, device, request.form.getlist("publication"))
    elif action == "edit":
        name = display_name(request.form.get("name"))
        mode = request.form.get("mode")
        if mode not in ("tv", "kiosk"):
            raise SelectionError()
        database.execute("UPDATE devices SET name=?,mode=? WHERE id=?", (name, mode, device))
        if grouped and "volume" in request.form:
            volume = request.form.get("volume", type=int)
            language = request.form.get("language")
            if volume is None or not 0 <= volume <= 100 or language not in ("en","ru","de"):
                raise SelectionError()
            database.execute("UPDATE devices SET volume=?,language=? WHERE id=?", (volume,language,device))
        if grouped and "theme" in request.form:
            preferences.save_device(database, device, request.form)
    elif action == "revoke" and request.form.get("confirm") == "yes":
        revoke_device(database, device, int(time.time()))
    elif action == "retry":
        database.execute(
            """INSERT INTO settings (key,value,updated_at) VALUES (?,1,?)
               ON CONFLICT(key) DO UPDATE SET value=value+1,updated_at=excluded.updated_at""",
            ("device_retry." + device, datetime.now(timezone.utc).isoformat()),
        )
    else:
        raise SelectionError()


def check_owner(database):
    binding = g.get("management_binding")
    owner = personal_user(database) if binding else None
    if (not owner or owner["role"] != "admin" or owner["password_hash"] != g.admin_user["password_hash"]
            or not approved_management(database, binding[0])
            or not admin_session_is_current(database, owner["id"], touch=False)):
        abort(403)


def issue_exit_code():
    db = get_database()
    check_owner(db)
    owner = g.admin_user
    wait = reserve_password_work(request.remote_addr or "unknown", owner["username"])
    if wait:
        return security_error("security.too_many_attempts", 429, wait)
    if not admin_password_matches(owner, request.form.get("password", "")):
        abort(401)
    device = request.form.get("device_id", "")
    if request.form.get("action") == "recover_display":
        from kiosk.features.devices import display_exit

        enrollment = request.environ.get("screen_axis.enrollment")
        with db:
            db.execute("BEGIN IMMEDIATE")
            check_owner(db)
            if (not enrollment or not feeds.enabled(db) or local_admin(db)["id"] != owner["id"] or not db.execute(
                    "SELECT 1 FROM devices WHERE id=? AND revoked_at IS NULL AND mode IN ('tv','kiosk')",
                    (device,)).fetchone()):
                abort(403)
            try:
                key = display_exit.recovery_key(enrollment._registration, device)
                code = display_exit.answer(key, request.form.get("challenge"))
            except ValueError:
                abort(400)
        return {"code":code}, 200, {"Cache-Control":"no-store"}
    code, grant = exit_code.new_code()
    with db:
        db.execute("BEGIN IMMEDIATE")
        check_owner(db)
        if exit_code.status(db, device)["id"] != request.form.get("previous", ""):
            abort(409)
        try:
            exit_code.assign_code(db, device, grant)
        except ValueError:
            abort(409)
    return {"code": code, "expires": grant["expires"]}, 200, {"Cache-Control": "no-store"}


def review_queue(db, actor):
    from kiosk.features.devices.registration import OwnerSession

    site = current_app.extensions.get("screen_axis_site")
    owner = local_admin(db)
    if not site or not owner or actor.user != owner["id"]:
        return {}
    credentials = dict(username=owner["username"], password=OwnerSession(actor.device, actor.session_id))
    return dict(owner_panel=True, switches=site.server.transfers.pending(**credentials),
                requests=site.server.management.pending(**credentials))


def review_access_request(db, actor):
    from kiosk.device_transport.protocol import TransportError

    site = current_app.extensions.get("screen_axis_site")
    actor.check(db, admin=True)
    owner = local_admin(db)
    if not site or actor.user != owner["id"] or request.form.get("confirm") != "yes":
        abort(403)
    credentials = dict(username=owner["username"], password=request.form.get("password", ""))
    identifier = request.form.get("request_id", "")
    decision = request.form.get("action")
    try:
        if decision in ("accept_transfer", "deny_transfer"):
            site.server.transfers.review(identifier, request.form.get("verification", ""),
                                         approve=decision == "accept_transfer", **credentials)
        elif decision == "accept_access":
            site.server.management.approve(identifier, request.form.get("words", ""), **credentials)
        else:
            site.server.management.deny(identifier, **credentials)
    except TransportError:
        raise SelectionError("conflict", 409) from None
    flash("group.saved")
    return redirect(url_for("admin.screen_status"))


def first_playback_device():
    pending = current_app.extensions.get("first_playback_device")
    if pending and g.get("scoped") and not g.get("training"):
        return pending(g.management_binding)
    return None


def panel(actor, event=None, error=None):
    db = get_database()
    context = {}
    with db:
        db.execute("BEGIN")
        if actor:
            actor.check(db)
        else:
            check_owner(db)
            if event is not None:
                abort(404)
        staff = actor.user if actor and actor.role == "staff" else None
        post = None
        first_playback = None
        if event is not None:
            post = db.execute("SELECT id,title FROM events WHERE id=? AND status='active'", (event,)).fetchone()
            if not post:
                abort(404)
            selection = current_selection(db, actor, event)
            waiting = first_playback_device()
            if request.method == "GET" and "delivery" in request.args:
                headers = {"Cache-Control": "no-store"}
                if request.args["delivery"] != str(selection["version"]):
                    return {"error": "changed"}, 409, headers
                totals = delivery_totals(db, author=staff, event=event, waiting_device=waiting).get(event)
                if not totals:
                    abort(404)
                result = {key: totals[key] for key in ("version", "selected", "applied")}
                if totals.get("first_playback"):
                    result["first_playback"] = True
                return result, 200, headers
        screens = screen_statuses(db, staff=staff, event=event)
        if event is not None and waiting and any(
                screen["id"] == waiting and screen["applied_at"] is None for screen in screens):
            first_playback = {"device": waiting, "version": selection["version"]}
        if not actor:
            screens = [screen for screen in screens if screen["mode"] == "kiosk"]
        accounts = []
        if staff is None and not event:
            for screen in screens:
                if screen["mode"] == "kiosk":
                    screen["exit_code"] = exit_code.status(db, screen["id"])
        if actor and staff is None and not event and feeds.enabled(db):
            accounts = people.directory(db, actor)
            managers = [dict(row) for row in db.execute("""SELECT d.id,d.name,d.platform,s.value AS parent
                         FROM devices d LEFT JOIN settings s ON s.key='management_parent.' || d.id
                         WHERE mode='management' AND revoked_at IS NULL AND id<>?""", (actor.device,))]
            for screen in screens:
                screen["managers"] = [row for row in managers if row["parent"] == screen["id"]]
                screen["inherit"] = feeds.value(db, "inherit." + screen["id"]) == "1"
                screen["theme"] = feeds.value(db, "theme." + screen["id"])
            from kiosk.features.admin.appearance import catalog

            groups = feeds.groups(db)
            for group in groups:
                group["defaults"] = preferences.defaults(db, group["id"])
            context = dict(groups=groups, managers=managers, themes=catalog(db)["themes"],
                           everyone=people.audience_summary(db, groups, screens, accounts),
                           site=db.execute("SELECT name FROM site_identity").fetchone()[0],
                           online=sum(item["online"] for item in screens),
                           pending=sum(not item["current"] for item in screens),
                           failed=sum(bool(item.get("error")) for item in screens),
                           titles=dict(db.execute("SELECT id,short_description FROM events WHERE status='active'")))
        elif actor and staff is None and not event:
            target = request.args.get("assign")
            screens.sort(key=lambda screen: screen["id"] != target)
            counts = assigned_counts(db)
            for screen in screens:
                screen["assigned_count"] = counts.get(screen["id"], 0)
                if screen["id"] == target:
                    screen["choices"] = [post for post in available_posts(db, target) if not post["assigned"]]
            for user in db.execute(
                "SELECT id,username FROM users JOIN user_roles ON id=user_id WHERE role='staff' ORDER BY username",
            ):
                ids = db.execute("SELECT device_id FROM device_grants WHERE user_id=?", (user["id"],))
                accounts.append({**user, "devices": [row[0] for row in ids]})
    if actor and staff is None and not event and g.get("group_feeds"):
        context.update(review_queue(db, actor))
    return render_template("admin_devices.html", can_migrate=feed_review.local_owner(db), devices=screens, accounts=accounts, event=post, error=error, **context,
                           first_playback=first_playback, idle_minutes=idle_seconds(db) // 60)


def register_device_routes(blueprint, admin_required, managed_actor):
    @admin_required
    def workspace_action():
        from kiosk.features.admin.workspace import action
        return action(get_database(), managed_actor())

    @admin_required
    def workspace_status():
        from kiosk.features.admin.workspace import snapshot
        return snapshot(get_database(), managed_actor()), 200, {"Cache-Control":"no-store"}

    @admin_required
    def migrate_site():
        return feed_review.review_page(check_owner)

    @admin_required
    def pair_screen():
        return pairing_panel(check_owner, managed_actor)

    @admin_required
    def pair_workstation():
        if not g.get("group_feeds"):
            abort(404)
        return pairing_panel(check_owner, managed_actor, workstation=True)

    @admin_required
    def screen_status():
        event = request.args.get("event", type=int)
        if "delivery" in request.args and (g.get("training") or not event):
            abort(404)
        if event is not None and not 0 < event < 2 ** 63:
            abort(404)
        db = get_database()
        if event is None and g.get("group_feeds") and not g.get("training") and feeds.workspace(db) and "service" not in request.args:
            from kiosk.features.admin.workspace import page
            return page(db, managed_actor(), team=True)
        return panel(managed_actor(), event)

    @admin_required
    def change_screen():
        if request.form.get("action") in ("exit_code","recover_display"):
            return issue_exit_code()
        actor = managed_actor()
        if not actor:
            abort(404)
        db = get_database()
        try:
            credentials = None
            if g.get("group_feeds") and request.form.get("action") == "generate":
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    actor.check(db,admin=True)
                    return {"phrase": people.passphrase(db, request.form.get("language"))}, 200, {"Cache-Control":"no-store"}
            if g.get("group_feeds") and request.form.get("password"):
                wait = reserve_password_work(request.remote_addr or "unknown", actor.device)
                if wait:
                    return security_error("security.too_many_attempts", 429, wait)
            if g.get("group_feeds") and request.form.get("action") in {
                    "accept_transfer", "deny_transfer", "accept_access", "deny_access"}:
                return review_access_request(db, actor)
            if g.get("group_feeds") and request.form.get("action") in ("create", "edit_account"):
                actor.check(db, admin=True)
                password = request.form.get("password", "")
                if password or request.form["action"] == "create":
                    validate_password(password)
                    credentials = generate_password_hash(password)
            if not g.get("group_feeds") and request.form.get("action") == "create":
                username = request.form.get("username", "").strip()
                if not USERNAME_PATTERN.fullmatch(username):
                    raise SelectionError()
                password = request.form.get("password", "")
                validate_password(password)
                wait = reserve_password_work(request.remote_addr or "unknown", username)
                if wait:
                    return security_error("security.too_many_attempts", 429, wait)
                credentials = username, generate_password_hash(password)
            with db:
                db.execute("BEGIN IMMEDIATE")
                if "workspace_revision" in request.form:
                    from kiosk.features.admin.workspace import revision
                    if not feeds.workspace(db) or request.form["workspace_revision"] != revision(db):
                        abort(409)
                update_device(db, actor, credentials)
            if "workspace_revision" in request.form:
                if request.form.get("workspace_snapshot") == "1":
                    from kiosk.features.admin.workspace import snapshot
                    return {"saved": True, "panel": snapshot(db, actor)}, 200, {"Cache-Control": "no-store"}
                return {"saved": True}
        except (ValueError, sqlite3.IntegrityError) as error:
            if isinstance(error, SelectionError) and error.status == 409:
                return panel(actor, error="screens.assignment_changed"), 409
            return panel(actor, error="screens.invalid"), 400
        flash("group.saved" if g.get("group_feeds") else "screens." + request.form["action"] + "_saved")
        return redirect(url_for("admin.screen_status"))

    @blueprint.record_once
    def register_screens(state):
        if state.app.config["DEVICE_STORAGE"]:
            state.add_url_rule("/workspace/action", "workspace_action", workspace_action, methods=["POST"])
            state.add_url_rule("/workspace/status", "workspace_status", workspace_status, methods=["GET"])
            state.add_url_rule("/screens/review", "feed_review", migrate_site, methods=["GET", "POST"])
            state.add_url_rule("/screens", "screen_status", screen_status, methods=["GET"])
            state.add_url_rule("/screens", "change_screen", change_screen, methods=["POST"])
            state.add_url_rule("/sessions/pair", "pair_workstation", pair_workstation, methods=["GET", "POST"])
            state.add_url_rule("/screens/pair", "pair_screen", pair_screen, methods=["GET", "POST"])

    @blueprint.errorhandler(SelectionError)
    def denied_selection(error):
        return {"error": error.code}, error.status
