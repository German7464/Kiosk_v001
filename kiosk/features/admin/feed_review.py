import hashlib
import json
import sqlite3

from flask import abort, current_app, g, redirect, render_template, request, session, url_for

from kiosk.core.credentials import local_admin
from kiosk.core.request_security import reserve_password_work, security_error
from kiosk.database import get_database
from kiosk.device_transport.backup import create_backup
from kiosk.features.devices import feeds, group_transition
from kiosk.features.devices.recipients import SelectionError
from kiosk.updates.device_schema import verify_feeds
from kiosk.updates.storage import UpdateError


def local_owner(db):
    site = current_app.extensions.get("screen_axis_site")
    return bool(site and site.manager and g.get("scoped") and not feeds.workspace(db) and
                g.get("management_binding") and site.manager.profile["device_id"] == g.management_binding[0]
                and local_admin(db)["id"] == g.admin_user["id"] and not g.get("training"))


def proposal(db):
    if feeds.enabled(db):
        from kiosk.features.admin.workspace import revision
        plan = dict(stamp=revision(db), groups=feeds.groups(db), copies=[],
                    screens=[(name, feeds.display(db, key)) for key,name in db.execute(
                        "SELECT id,name FROM devices WHERE revoked_at IS NULL AND mode!='management'")],
                    people=[(name, feeds.work(db, key)) for key,name in db.execute(
                        "SELECT id,username FROM users JOIN user_roles ON id=user_id")])
        posts = list(db.execute("""SELECT id,short_description FROM events WHERE status='active'
                                AND NOT EXISTS (SELECT 1 FROM settings WHERE key='axis.frozen.' || id)
                                ORDER BY sort_order,event_date,id"""))
        for group in plan["groups"]:
            target = group["id"]
            if group["closed"]:
                continue
            present = {feeds.value(db, f"edition.{key}") for key,_ in posts if feeds.placement(db,key)==target}
            for key, title in posts:
                edition = feeds.value(db, f"edition.{key}")
                if not feeds.closed(db, feeds.placement(db,key)) and edition not in present:
                    plan["copies"].append((key, title, target))
                    present.add(edition)
        stamp = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
        return plan, [], stamp
    form = request.form
    machines = db.execute("SELECT id FROM devices WHERE revoked_at IS NULL AND mode<>'management'")
    mapping = {key: int(form.get("machine_" + key, "0")) for key, in machines}
    staff = {key: int(form.get(f"user_{key}", "0")) for key, in db.execute("SELECT user_id FROM user_roles")}
    chosen = {key: [int(group) for group in form.getlist(f"post_{key}")] for key, in db.execute("SELECT id FROM events")}
    private = set(map(int, form.getlist("private")))
    public = set(map(int, form.getlist("public")))
    plan = group_transition.review(db, mapping, chosen, private, staff, public)
    pending = [name for key, name in plan["machines"].items() if feeds.value(db, "ready." + key) != feeds.MODEL]
    fingerprint = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
    return plan, pending, fingerprint


def review_page(check_owner):
    db = get_database()
    if not local_owner(db):
        abort(403)
    site = current_app.extensions["screen_axis_site"]
    try:
        with db:
            db.execute("BEGIN")
            check_owner(db)
            plan, pending, fingerprint = proposal(db)
        confirm = request.form.get("confirm")
        if confirm:
            if confirm != fingerprint or pending:
                raise SelectionError("conflict", 409)
            username = g.admin_user["username"]
            delay = reserve_password_work(request.remote_addr or "unknown", username)
            if delay:
                return security_error("security.too_many_attempts", 429, delay)
            create_backup(site, request.form["folder"], request.form["passphrase"],
                          username=username, password=request.form["password"])
            with db:
                db.execute("BEGIN IMMEDIATE")
                check_owner(db)
                if not local_owner(db):
                    abort(403)
                current, waiting, stamp = proposal(db)
                if stamp != confirm or waiting:
                    raise SelectionError("conflict", 409)
                if feeds.enabled(db):
                    isolate(db, current, g.admin_user["id"])
                else:
                    group_transition.activate(db, current, g.admin_user["id"], plan["stamp"], True)
                verify_feeds(db)
            session.clear()
            return redirect(url_for("admin.login"))
    except (ValueError, KeyError, OSError, UpdateError, sqlite3.Error):
        return render_template("admin_feed_review.html", error=True), 409
    return render_template("admin_feed_review.html", plan=plan, pending=pending,
                           confirmation=fingerprint if request.method == "POST" else None)


def isolate(db, plan, owner):
    from uuid import uuid4
    from kiosk.database import increase_content_version
    from kiosk.features.admin.workspace import revision

    if not db.in_transaction or feeds.workspace(db) or revision(db) != plan["stamp"]:
        raise SelectionError("conflict", 409)
    for source, _, target in plan["copies"]:
        group_transition.copy_record(db, source, owner, target, live=True)
    db.execute("DELETE FROM settings WHERE key GLOB 'axis.closed.*'")
    db.execute("DELETE FROM admin_sessions")
    feeds.put(db, "model", feeds.WORKSPACE)
    feeds.put(db, "policy", uuid4().hex)
    feeds.put(db, "visibility", uuid4().hex)
    increase_content_version(db)
