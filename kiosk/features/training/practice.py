import hashlib
import io
import json
import secrets
from functools import lru_cache

from flask import abort, current_app, g, request, send_file, session, url_for
from PIL import Image, ImageDraw

from kiosk.core.credentials import session_credential_token
from kiosk.core.images import discard_images
from kiosk.core.security import admin_session_is_current, create_admin_session
from kiosk.database import get_database
from kiosk.features.admin.editor_receipts import OPERATION, receipt
from kiosk.features.devices.receipts import delivery_totals, screen_statuses

from . import editor_lessons as lessons
from .routes import page_data
from .storage import directory, log, platform, practice_csrf, training_site, watch_delivery


VIEWS = {
    "admin.admin_events", "admin.create_event", "admin.edit_event", "admin.published_media",
    "admin.post_editor_result", "admin.post_draft_media", "admin.post_preview",
    "admin.save_post_draft", "admin.publish_post", "admin.toggle_event", "admin.delete_event",
}
OPERATIONS = {
    "admin.save_post_draft": "draft", "admin.publish_post": "publish", "admin.post_preview": "preview",
    "admin.delete_event": "delete", "admin.toggle_event": "toggle", "admin.post_editor_result": "result",
}


@lru_cache(maxsize=8)
def local_app(root, resources, static):
    from kiosk.app import create_app

    data = root / "example"
    instance = data / "instance"
    return create_app({
        "BASE_DIR": data, "INSTANCE_DIR": instance, "DATABASE_PATH": instance / "kiosk.sqlite",
        "RESOURCE_DIR": resources, "RESOURCE_STATIC_DIR": static, "STATIC_FOLDER": data / "static",
        "PUBLIC_UPLOAD_DIR": data / "static/uploads", "PRIVATE_UPLOAD_DIR": instance / "uploads",
        "DEVICE_STORAGE": True, "DATA_SCHEMA": 2, "INSTALL_DIR": None,
    })


def exercise():
    lab = training_site()
    if lab:
        app, targets, _ = lab
        for key in ("DATABASE_PATH", "PUBLIC_UPLOAD_DIR", "PRIVATE_UPLOAD_DIR"):
            if app.config[key].resolve() == current_app.config[key].resolve():
                abort(409)
        if len(set(targets)) != 2:
            abort(409)
        return app, targets
    return local_app(directory(), current_app.config["RESOURCE_DIR"], current_app.config["RESOURCE_STATIC_DIR"]), []


def sample(phone):
    image = Image.new("RGB", (1080, 720), "#1b5369" if phone else "#483b6d")
    draw = ImageDraw.Draw(image)
    draw.ellipse((680, 60, 890, 270), fill="#ffe5a0")
    draw.polygon(((0, 468), (280, 138), (643, 460), (1020, 221), (1080, 280), (1080, 720), (0, 720)), "#70b3a5")
    draw.ellipse((-540, 386, 1120, 1080), fill="#ffa779" if phone else "#f38f87")
    draw.ellipse((154, 526, 1540, 1024), fill="#152e48")
    output = io.BytesIO()
    image.save(output, "JPEG", quality=90)
    output.seek(0)
    return send_file(output, mimetype="image/jpeg")


def add_device(db, owner, name, mode, language):
    identifier = secrets.token_hex(16)
    db.execute("""INSERT INTO devices
        (id,name,platform,public_key,mode,language,volume,approved_by,approved_at,management_allowed)
        VALUES (?,?,'windows',?,?,?,?,?,0,?)""",
        (identifier, name, secrets.token_bytes(32), mode, language, 0, owner, int(mode == "management")))
    return identifier


def principal(db, run, targets, language, labels):
    key = "exercise." + run["id"]
    existing = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    if existing:
        details = json.loads(existing[0])
        if targets and targets != details["devices"] or bool(targets) != details["lab"]:
            abort(409)
    else:
        with db:
            if not targets:
                db.execute("INSERT OR IGNORE INTO settings VALUES ('access_mode','restricted',datetime('now'))")
            owner = db.execute("""INSERT INTO users VALUES
                (NULL,?,'!',datetime('now'),datetime('now'))""", (secrets.token_hex(16),)).lastrowid
            db.execute("INSERT INTO user_roles VALUES (?,'staff')", (owner,))
            manager = add_device(db, owner, "SCREEN AXIS", "management", language)
            devices = targets or [add_device(db, owner, labels[role], "tv", language) for role in ("hall", "gallery")]
            db.executemany("INSERT INTO device_grants VALUES (?,?)", [(owner, item) for item in devices])
            details = dict(owner=owner, manager=manager, devices=devices, lab=bool(targets))
            db.execute("INSERT INTO settings VALUES (?,?,datetime('now'))", (key, json.dumps(details)))
            if not db.execute("SELECT 1 FROM tags").fetchone():
                db.executemany("INSERT INTO tags VALUES (NULL,?,datetime('now'),datetime('now'))",
                               [(labels[name],) for name in ("news", "events")])
    actual = {row[0] for row in db.execute("""SELECT device_id FROM device_grants JOIN devices ON devices.id=device_id
        WHERE user_id=? AND revoked_at IS NULL AND mode IN ('kiosk','tv')""", (details["owner"],))}
    if set(details["devices"]) != actual:
        abort(403)
    return details


def facts(db, actor):
    owner = actor["owner"]
    latest = db.execute("""SELECT a.event_id, a.version, e.status FROM post_access a JOIN events e ON e.id=a.event_id
                           WHERE a.author_id=? AND a.event_id!=? ORDER BY a.event_id DESC LIMIT 1""",
                        (owner, actor.get("comparison", 0))).fetchone()
    draft = db.execute("SELECT revision,payload FROM post_drafts WHERE owner_id=? AND post_id=0", (owner,)).fetchone()
    data = json.loads(draft["payload"]) if draft else {}
    result = {
        "lab": actor["lab"], "revision": draft["revision"] if draft else "",
        "text": bool(data.get("text", "").strip()), "photo": bool(data.get("frames")),
        "post": latest["event_id"] if latest else 0, "version": latest["version"] if latest else 0,
        "active": bool(latest and latest["status"] == "active"), "applied": 0, "selected": 0,
        "targets": actor["devices"], "screens": [],
    }
    if result["active"]:
        total = delivery_totals(db, author=owner)[result["post"]]
        result.update(applied=total["applied"], selected=total["selected"])
    for screen in screen_statuses(db, staff=owner, event=result["post"] if result["active"] else None):
        result["screens"].append({"id": screen["id"], "name": screen["name"],
                                  "online": screen["online"], "received": bool(screen["applied_at"])})
    result["shown"] = bool(latest and actor.get("shown") == [result["post"], result["version"]])
    result["deleted"] = actor.get("deleted", 0) if not latest else 0
    result["restored"] = bool(draft and actor.get("restored") == result["revision"])
    result.update(lessons.facts(db, actor, result))
    return result


def authenticate(db, actor, run, csrf):
    session.clear()
    owner = actor["owner"]
    user = db.execute("SELECT * FROM users WHERE id=?", (owner,)).fetchone()
    identifier = db.execute("SELECT id FROM admin_sessions WHERE user_id=?", (owner,)).fetchone()
    if identifier:
        session["admin_session"] = identifier[0]
    if not admin_session_is_current(db, owner, touch=True):
        session["admin_session"] = create_admin_session(db, owner)
    binding = [actor["manager"], run["ticket"]]
    request.environ["screen_axis.management_device"], request.environ["screen_axis.management_session"] = binding
    session.update(admin_user_id=owner, credential_token=session_credential_token(user),
                   management_binding=binding, csrf_token=csrf)


def confirmation(run, check, proof=None):
    if check in lessons.CONFIRMED:
        return lessons.confirm(run, check)
    if check not in {"defer", "restore", "photo", "save", "targets", "story", "apply", "publish", "delivery", "hide", "show", "delete"}:
        return "ui"
    app, targets = exercise()
    with app.app_context():
        db = get_database()
        row = db.execute("SELECT value FROM settings WHERE key=?", ("exercise." + run["id"],)).fetchone()
        if not row:
            abort(409)
        actor = json.loads(row[0])
        if actor["lab"] != bool(targets) or targets and actor["devices"] != targets:
            abort(409)
        state = facts(db, actor)
        identity = [state["post"], state["version"]]
        if check == "defer":
            if state["lab"] and state["active"] and state["selected"] == 2:
                with db:
                    actor["deferred_receipt"] = identity
                    lessons.save(db, actor, run)
            return "ui"
        if check in ("publish", "delivery", "hide", "show", "delete"):
            if check == "delete":
                if not state["deleted"]:
                    abort(409)
            elif not state["post"] or state["active"] != (check != "hide"):
                abort(409)
            elif check == "show" and not state["shown"]:
                abort(409)
            elif check == "delivery":
                if not state["lab"] or state["selected"] != 2 or state["applied"] != state["selected"]:
                    abort(409)
                if proof is not None and actor.get("deferred_receipt") == identity:
                    proof.update(post=state["post"], publication_version=state["version"])
                return "receipt"
            return "server"
        draft = db.execute("SELECT payload FROM post_drafts WHERE owner_id=? AND post_id=0",
                           (actor["owner"],)).fetchone()
        if not draft:
            abort(409)
        payload = json.loads(draft[0])
        if check == "restore":
            if not state["text"] or not state["restored"]:
                abort(409)
        elif check == "targets":
            recipients = payload["recipients"]
            if recipients["shared"] or set(recipients["devices"]) != set(actor["devices"]):
                abort(409)
        elif check == "story":
            if payload["mode"] != "story":
                abort(409)
        elif not state["photo"]:
            abort(409)
        return "server"


def finish(run):
    from kiosk.features.admin.drafts import asset_names, draft_folder

    app, _ = exercise()
    with app.app_context(), get_database() as db:
        db.execute("BEGIN IMMEDIATE")
        key = "exercise." + run["id"]
        row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        if not row:
            return
        owner = json.loads(row[0])["owner"]
        paths = []
        for post, payload in db.execute("SELECT post_id,payload FROM post_drafts WHERE owner_id=?", (owner,)):
            paths.extend(draft_folder(owner, post) / name for name in asset_names(json.loads(payload)))
        db.execute("DELETE FROM post_drafts WHERE owner_id=?", (owner,))
        db.execute("DELETE FROM admin_sessions WHERE user_id=?", (owner,))
        db.commit()
        discard_images(paths)


def validate_write(db, actor, run):
    endpoint = request.endpoint
    if endpoint in ("admin.toggle_event", "admin.delete_event"):
        post = facts(db, actor)
        step = run["step"]
        expected = ("delete" if endpoint == "admin.delete_event" else "hide" if post["active"] else "show")
        if (run["chapter"] != "materials" or step != expected
                or request.view_args["event_id"] != post["post"]):
            abort(409)
        return
    if endpoint not in ("admin.save_post_draft", "admin.publish_post"):
        abort(403)
    if not OPERATION.fullmatch(request.form.get("operation", "")):
        abort(400)
    if endpoint == "admin.save_post_draft":
        try:
            state = json.loads(request.form.get("state", ""))
            selected = state["recipients"]
            if selected["shared"] or not set(selected["devices"]) <= set(actor["devices"]):
                abort(403)
        except (ValueError, KeyError, TypeError, RecursionError):
            abort(400)
    else:
        if run["chapter"] == "materials" and run["step"] == "revise":
            return lessons.validate_revision(db, actor, request.view_args["post_id"])
        if run["chapter"] != "publish" or run["step"] != "send" or request.view_args["post_id"]:
            abort(403)
        row = db.execute("SELECT payload FROM post_drafts WHERE owner_id=? AND post_id=0", (actor["owner"],)).fetchone()
        if not row:
            abort(409)
        payload = json.loads(row[0])
        if (not payload["text"].strip() or not payload["frames"] or payload["recipients"]["shared"]
                or set(payload["recipients"]["devices"]) != set(actor["devices"])):
            abort(403)


def serve(run, resource, progress):
    if resource == "sample" and request.method == "GET":
        return sample(platform() == "android")
    if resource in ("sample-audio", "sample-portrait", "sample-landscape", "sample-poster") and request.method == "GET":
        return lessons.sample(resource)
    status = resource == "status" and request.method == "GET"
    if not status and not resource.startswith("admin/posts"):
        abort(404)
    app, targets = exercise()
    prefix = "/admin/training/" + run["ticket"]
    env = dict(request.environ, SCRIPT_NAME=prefix, PATH_INFO="/" + resource, HTTP_COOKIE="")
    env.pop("screen_axis.enrollment", None)
    csrf = practice_csrf(run["ticket"])
    data = page_data(progress, run)
    data["contents"] = url_for("admin.training", run=run["id"])
    language = get_database().execute("SELECT value FROM settings WHERE key='interface_language'").fetchone()[0]
    form, files = request.form, request.files
    operation = form.get("operation", "")
    action = None
    with app.request_context(env):
        db = get_database()
        actor = principal(db, run, targets, language, data["labels"])
        if run["chapter"] == "materials" and request.method == "GET" and resource == "admin/posts":
            lessons.comparison(db, actor, run, data["labels"])
        site = db.execute("SELECT server_id FROM site_identity").fetchone()[0] if targets else None
        state = facts(db, actor)
        original = state
        found = None
        if status:
            response = app.json.response(state)
        else:
            if request.endpoint not in VIEWS:
                abort(404)
            request.form, request.files = form, files
            authenticate(db, actor, run, csrf)
            if request.method == "POST":
                validate_write(db, actor, run)
            action = OPERATIONS.get(request.endpoint)
            data.update(run=run["id"], prefix=prefix, epoch=hashlib.sha256(csrf.encode()).hexdigest()[:16],
                        chapter=run["chapter"], step=run["step"],
                        ordinal=run["ordinal"], state=state)
            g.training = data
            g.training_language = language
            before_edit = lessons.snapshot(db, actor, run) if action == "draft" else None
            response = app.full_dispatch_request()
            response.headers.pop("Set-Cookie", None)
            if request.endpoint == "admin.post_editor_result":
                operation = request.view_args["operation"]
            if action and response.status_code < 400:
                if action == "draft":
                    lessons.observe(db, actor, run, before_edit)
                if action == "publish":
                    lessons.published(db, actor, run)
                state = facts(db, actor)
                if action == "delete" and original["post"] and not state["post"]:
                    actor["deleted"] = original["post"]
                elif (action == "toggle" and state["post"] == original["post"]
                      and state["active"] and not original["active"]):
                    actor["shown"] = [state["post"], state["version"]]
                elif (action == "draft" and run["chapter"] == "delivery" and run["step"] == "restore"
                      and not request.view_args["post_id"] and state["revision"] != original["revision"]):
                    actor["restored"] = state["revision"]
                if action in ("delete", "toggle") or action == "draft" and run["step"] == "restore":
                    with db:
                        lessons.save(db, actor, run)
                if action in ("draft", "publish", "result"):
                    found = receipt(db, actor["owner"], operation)
                    if not found or found["post"] != (request.view_args.get("post_id") or 0):
                        action = "wait"
                if action == "publish":
                    response = app.json.response({"url": prefix + "/admin/posts"})
                if action == "result" and found["kind"] == "publish":
                    response = app.json.response({**response.get_json(), "url": prefix + "/admin/posts"})
    if action:
        outcome = "pending" if action == "wait" else "ok" if action in ("preview", "result") else "saved"
        subject = original if action == "delete" else state
        if action in ("draft", "result", "wait", "publish"):
            subject = {"post": 0, "version": 0}
            if action != "wait" and found and found["kind"] == "publish":
                subject = {"post": found["result"], "version": 1 if not found["post"] else actor.get("revised_version", state["version"])}
        log(run, action, outcome if response.status_code < 400 else "failed", "server",
            operation=operation if OPERATION.fullmatch(operation) else "", post=subject["post"],
            publication_version=subject["version"], reason="rejected" if response.status_code >= 400 else "")
    if site and action in ("toggle", "publish", "delete") and response.status_code < 400:
        if state["active"]:
            watch_delivery(progress, site, run, state)
        else:
            progress.execute("DELETE FROM watching WHERE site=? AND post=?", (site, original["post"]))
    if state["lab"] and state["active"] and (status or action == "publish"):
        log(run, "delivery", "applied" if state["applied"] == state["selected"] else "pending", "receipt",
            post=state["post"], publication_version=state["version"], applied=state["applied"], selected=state["selected"])
    response.headers["Cache-Control"] = "private, no-store"
    return response
