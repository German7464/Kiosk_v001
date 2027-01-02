import hashlib
import hmac
import json
import sqlite3
from datetime import datetime, timezone
from functools import wraps
from time import time

from flask import Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request, send_file, session, url_for
from werkzeug.exceptions import RequestEntityTooLarge

from kiosk.core.appearance import SCREEN_AXIS
from kiosk.core.branding import site_title
from kiosk.core.credentials import AccountError, admin_password_matches, change_admin_credentials, local_admin, session_credential_token, uses_default_credentials
from kiosk.core.diagnostic_review import (
    MESSAGES, PAGE_SIZE, clean_filters, event_text, export_zip, filter_rows, overview, report_text,
)
from kiosk.core.diagnostics import BUILD_ID, BUILD_VERSION, IDENTIFIER, matches
from kiosk.core.i18n import translate
from kiosk.core.images import IMAGE_SIZES, InvalidImage, discard_images, private_path_value
from kiosk.core.kiosk_auth import check_kiosk_credentials, kiosk_attempt_status
from kiosk.core.native_display import chrome_exit_token
from kiosk.core.media import icon_media, media_change, serve_referenced_media
from kiosk.core.request_security import reserve_password_work, security_error, valid_csrf
from kiosk.core.security import admin_session_is_current, create_admin_session, revoke_admin_session
from kiosk.database import get_database, increase_content_version, read_story_media
from kiosk.features.admin import appearance, drafts, logo
from kiosk.features.admin.devices import first_playback_device, register_device_routes
from kiosk.features.admin.editor_receipts import OPERATION, receipt
from kiosk.features.admin.story import InvalidStory, prepare_story_uploads, retire_event_story, save_event_story, stored_story
from kiosk.features.api.routes import get_event_tags, row_to_event, content_version
from kiosk.features.devices import feeds, recipients
from kiosk.features.admin import personal, publications
from kiosk.features.devices.management import personal_user, restrict_staff
from kiosk.features.devices.receipts import delivery_totals
from kiosk.features.training.routes import register_training
from kiosk.updates.storage import HEX, valid_id


admin_blueprint = Blueprint("admin", __name__, url_prefix="/admin")
EDITOR_PROTOCOL = 1


def managed_actor():
    if g.get("scoped"):
        return recipients.Actor(g.admin_user["id"], g.management_binding[0], g.admin_user["role"], session["admin_session"])


def admin_required(route_handler):
    @wraps(route_handler)
    def wrapped_route(*args, **kwargs):
        delivery_read = request.endpoint == "admin.screen_status" and "delivery" in request.args
        background = delivery_read or request.endpoint == "admin.workspace_status" or request.endpoint == "admin.appearance_sample" or (
            request.endpoint == "admin.update_status" and not valid_csrf(request.headers.get("X-CSRF-Token"))
        )
        if g.get("group_feeds") and session.get("admin_session"):
            status = personal.current(get_database())
            if status == "locked":
                if background or request.method != "GET" or request.endpoint == "admin.update_status":
                    return {"error": "locked"}, 401, {"Cache-Control": "no-store"}
                return redirect(url_for("admin.login"))
            if status == "ended":
                session.clear()
            else:
                g.login_ref = personal.reference(session["admin_session"])
                g.personal_idle = personal.idle_seconds(get_database())
        user = current_admin()
        token = session.get("credential_token")
        if (user is None or user["id"] != session.get("admin_user_id") or not isinstance(token, str)
                or not hmac.compare_digest(token, session_credential_token(user))
                or not admin_session_is_current(
                    get_database(), user["id"], touch=not background,
                )):
            if delivery_read or request.endpoint == "admin.update_status" and request.accept_mimetypes.best == "application/json":
                return {"error": "sign_in"}, 401, {"Cache-Control": "no-store"}
            session.clear()
            if request.method == "GET" and request.endpoint in {
                "admin.admin_home", "admin.pair_screen", "admin.pair_workstation", "admin.sessions", "admin.screen_status", "admin.admin_events", "admin.training", "admin.create_event", "admin.edit_event", "admin.edit_event_tags", "admin.post_preview",
            }:
                options = {"published": "1"} if request.endpoint == "admin.post_preview" and request.args.get("published") == "1" else {}
                if request.endpoint == "admin.screen_status" and valid_id(request.args.get("assign"), HEX):
                    options["assign"] = request.args["assign"]
                session["admin_return"] = url_for(request.endpoint, **request.view_args, **options)
            return redirect(url_for("admin.login"))

        g.admin_user = user
        restrict_staff(user)
        if g.get("group_feeds") and request.method == "GET" and not background and request.endpoint in {
                "admin.admin_events", "admin.create_event", "admin.edit_event", "admin.sessions", "admin.admin_home",
                "admin.screen_status", "admin.pair_workstation", "admin.pair_screen", "admin.admin_tags",
        }:
            if request.endpoint != "admin.screen_status" or not request.args:
                session["resume_work"] = request.path
        return route_handler(*args, **kwargs)

    return wrapped_route


register_device_routes(admin_blueprint, admin_required, managed_actor)
register_training(admin_blueprint, admin_required)
personal.register_sessions(admin_blueprint, admin_required)
publications.register_publications(admin_blueprint, admin_required, managed_actor)


def current_admin(username=None):
    if g.get("management_binding"):
        return personal_user(get_database(), username=username)
    if "local_admin" not in g:
        try:
            g.local_admin = local_admin(get_database())
        except AccountError:
            g.local_admin = None
            g.admin_identity_unavailable = True
    return g.local_admin


def authenticate_admin_credentials(username, password):
    user = current_admin(username)
    return user if user is not None and user["username"] == username and admin_password_matches(user, password) else None


@admin_blueprint.get("/update/status")
@admin_required
def update_status():
    maintenance = current_app.extensions.get("maintenance")
    status = maintenance.status(request.args.get("editor")) if maintenance else {"state": "idle", "ready": True}
    operation = request.args.get("operation")
    if maintenance and status["ready"] and valid_id(operation, HEX) and operation != status.get("id"):
        from kiosk.updates.maintenance import TERMINAL
        from kiosk.updates.storage import load

        try:
            report = load(maintenance.installation.request(operation)) if maintenance.installation else {}
        except (OSError, ValueError):
            report = {}
        if report.get("prepared_admin") and report.get("state") in TERMINAL:
            status.update(id=operation, state=report["state"])
    return {**status, "build": BUILD_ID, "version": BUILD_VERSION, "protocol": EDITOR_PROTOCOL}, 200, {"Cache-Control": "no-store"}


@admin_blueprint.post("/update/ack")
@admin_required
def update_ack():
    if not valid_csrf(request.headers.get("X-CSRF-Token")):
        abort(403)
    maintenance = current_app.extensions.get("maintenance")
    payload = request.get_json(silent=True)
    if (not isinstance(payload, dict) or not valid_id(payload.get("id"), HEX)
            or not valid_id(payload.get("editor"), HEX) or type(payload.get("saved")) is not bool):
        abort(400)
    if maintenance:
        maintenance.acknowledge(payload["id"], payload["editor"], payload["saved"])
    return "", 204


def get_event_by_id(event_id):
    event = get_database().execute(
        """
        SELECT id, title, short_description, full_description, event_date, place,
               image_original, image_kiosk, image_tv, image_thumb,
               status, sort_order, created_at, updated_at
        FROM events
        WHERE id = ?
        """,
        (event_id,),
    ).fetchone()

    if event is None:
        abort(404)

    return event


def published_media_url(post_id, value):
    if value and value.startswith("/static/uploads/"):
        return url_for("admin.published_media", post_id=post_id, filename=value.removeprefix("/static/uploads/"))
    return value


@admin_blueprint.get("/posts/<int:post_id>/published-media/<path:filename>")
@admin_required
def published_media(post_id, filename):
    return serve_referenced_media(get_database(), filename, post_id)


def get_tag_by_id(tag_id):
    tag = get_database().execute(
        """
        SELECT id, name, created_at, updated_at
        FROM tags
        WHERE id = ?
        """,
        (tag_id,),
    ).fetchone()

    if tag is None:
        abort(404)

    return tag


def event_form_data(event):
    status = request.form.get("status", "hidden")

    if status not in {"active", "hidden"}:
        status = "hidden"

    previous = dict(event) if event else {}
    text = request.form.get("short_description", "").strip()
    title = request.form.get("title", previous.get("title", "")).strip()
    return {
        "title": title or text[:120] or "Post",
        "short_description": text,
        "full_description": request.form.get("full_description", previous.get("full_description", "")).strip(),
        "event_date": request.form.get("event_date", previous.get("event_date") or "").strip(),
        "place": request.form.get("place", previous.get("place", "")).strip(),
        "status": status,
        "sort_order": parse_sort_order(request.form.get("sort_order", "0")),
    }


def parse_sort_order(value):
    try:
        return int(value)
    except ValueError:
        return 0


def save_event_change(database):
    increase_content_version(database)
    database.commit()


def tag_form_name():
    return request.form.get("name", "").strip()


def changed_before_action(*, tags=False):
    if g.get("training"):
        abort(409)
    page = render_template("admin_changed.html", tags=tags)
    abort(current_app.response_class(page, status=409))


def check_action_version(row, *, tags=False):
    required = "baseVersion" in request.form or (not tags and g.get("scoped"))
    if required and request.form.get("baseVersion") != row["updated_at"]:
        changed_before_action(tags=tags)


def draft_versions(database, post_id=None):
    rows = (database.execute("SELECT post_id, revision FROM post_drafts WHERE post_id > 0") if post_id is None
            else database.execute("SELECT post_id, revision FROM post_drafts WHERE post_id = ?", (post_id,)))
    revisions = {}
    for row in rows:
        revisions.setdefault(row["post_id"], []).append(row["revision"])
    return {key: hashlib.sha256("|".join(sorted(values)).encode()).hexdigest() for key, values in revisions.items()}


def get_admin_settings():
    rows = get_database().execute(
        """
        SELECT key, value
        FROM settings
        WHERE key IN (?, ?, ?, ?, ?, ?, ?)
        """,
        ("site_title", "interface_language", "site_icon", "kiosk_label", "kiosk_heading", "kiosk_description", "site_icon_crop"),
    ).fetchall()
    settings = {row["key"]: row["value"] for row in rows}
    return {
        "site_title": site_title(settings.get("site_title")),
        "interface_language": settings.get("interface_language", "en"),
        "site_icon": settings.get("site_icon", ""),
        "site_icon_crop": settings.get("site_icon_crop", ""),
        "kiosk_label": settings.get("kiosk_label", ""),
        "kiosk_heading": settings.get("kiosk_heading", ""),
        "kiosk_description": settings.get("kiosk_description", ""),
    }


def save_setting(database, key, value, updated_at):
    database.execute(
        """
        INSERT INTO settings (key, value, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (key, value, updated_at),
    )


@admin_blueprint.get("")
@admin_required
def admin_home():
    return render_admin_account()


def render_admin_account(error=None, username=None, error_field=None, action=None, appearance_sample=False):
    current_name = g.admin_user["username"]
    return render_template("admin_home.html", username=current_name,
                           edited_username=current_name if username is None else username, error=error,
                           error_field=error_field, account_action=action, appearance_sample=appearance_sample)


def diagnostic_overview():
    return overview(current_app.config["INSTANCE_DIR"] / "logs")


@admin_blueprint.get("/diagnostics")
@admin_required
def diagnostics_home():
    from kiosk.core.diagnostic_training import filter_labels, training_message

    filters = clean_filters(request.args)
    section = "reports" if not filters["mode"] and request.args.get("section") == "reports" else "logs"
    data = diagnostic_overview()
    rows = filter_rows(data, section, filters)
    pages = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(pages, max(1, request.args.get("page", 1, type=int)))
    start = (page - 1) * PAGE_SIZE
    return render_template(
        "admin_diagnostics.html", section=section, filters=filters, data=data, events=MESSAGES,
        rows=rows[start:start + PAGE_SIZE], total=len(rows), page=page, pages=pages, event_text=event_text,
        version=BUILD_VERSION, build=BUILD_ID, training_labels=filter_labels, training_message=training_message,
        training_runs=dict.fromkeys(row["run"] for row in data["logs"] if row["event"] == "training"),
    )


@admin_blueprint.get("/diagnostics/reports/<report_id>")
@admin_required
def diagnostic_report(report_id):
    if not matches(IDENTIFIER, report_id):
        abort(404)
    data = diagnostic_overview()
    report = next((item for item in data["reports"] if item["id"] == report_id), None)
    if report is None:
        abort(503 if data["issues"] and "reports and displays: unavailable" in data["issues"] else 404)
    return render_template("admin_diagnostic_report.html", report=report, details=report_text(report))


@admin_blueprint.get("/diagnostics/download/<kind>")
@admin_required
def download_diagnostics(kind):
    if kind not in {"all", "logs", "reports", "report"}:
        abort(404)
    report_id = request.args.get("id") if kind == "report" else None
    if kind == "report" and not matches(IDENTIFIER, report_id):
        abort(404)
    filters = clean_filters(request.args) if kind in {"logs", "reports"} and request.args.get("filtered") == "1" else None
    data = diagnostic_overview()
    if report_id and not any(report["id"] == report_id for report in data["reports"]):
        abort(503 if "reports and displays: unavailable" in data["issues"] else 404)
    response = send_file(export_zip(data, kind, filters, report_id), mimetype="application/zip", as_attachment=True,
                         download_name=f"kiosk-diagnostics-{kind}.zip", conditional=False)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@admin_blueprint.get("/settings")
@admin_required
def admin_settings():
    return render_admin_settings()


def render_admin_settings(error=None, edits=None):
    settings = get_admin_settings()
    source, _ = logo.source_for_icon(get_database(), settings)
    if edits:
        settings.update(edits)
    return render_template("admin_settings.html", settings=settings, has_logo_source=source is not None,
                           appearance_editor=appearance.editor_context(), error=error)


@admin_blueprint.get("/settings/logo/original")
@admin_required
def settings_logo_original():
    source, _ = logo.source_for_icon(get_database(), get_admin_settings())
    return logo.icon_source_response(source)


@admin_blueprint.post("/settings/appearance")
@admin_required
def change_appearance():
    return appearance.change_theme()


@admin_blueprint.context_processor
def management_theme():
    return {"panel_defaults": SCREEN_AXIS}


@admin_blueprint.get("/settings/appearance/preview/<screen>")
@admin_required
def appearance_sample(screen):
    if screen in ("admin", "panel"):
        sample = render_admin_account(appearance_sample=True) if screen == "admin" else render_template(
            "admin_panel_sample.html", appearance_sample=True
        )
        return sample, 200, {
            "Content-Security-Policy": "frame-ancestors 'self'; object-src 'none'; base-uri 'self'; sandbox allow-same-origin",
        }
    return appearance.render_sample(screen, BUILD_VERSION)


@admin_blueprint.post("/settings")
@admin_required
def save_admin_settings():
    fields = ("site_title", "interface_language", "kiosk_label", "kiosk_heading", "kiosk_description")
    edits = {field: request.form.get(field, "").strip() for field in fields}
    edits["site_title"] = site_title(edits["site_title"])
    if edits["interface_language"] not in {"ru", "en", "de"}:
        edits["interface_language"] = "en"
    database = get_database()
    settings = get_admin_settings()
    upload = request.files.get("site_icon")
    recropping = bool(request.form.get("site_icon_crop")) and not (upload and upload.filename)
    expected_icon = request.form.get("site_icon_base")
    source, has_original = logo.source_for_icon(database, settings) if recropping else (None, False)
    updated_at = datetime.now(timezone.utc).isoformat()
    try:
        if recropping and settings["site_icon"] != expected_icon:
            raise StaleLogo
        crop = logo.icon_crop(request.form.get("site_icon_crop"))
        icon_paths = logo.prepare_icon(upload, crop, source, has_original)
        with media_change(database, icon_paths) as retired:
            if recropping and get_admin_settings()["site_icon"] != expected_icon:
                raise StaleLogo
            for key, value in edits.items():
                save_setting(database, key, value, updated_at)
            if icon_paths is not None:
                retired.update(icon_media(database, current_app.config))
                save_setting(database, "site_icon", icon_paths["site_icon"], updated_at)
                save_setting(database, "site_icon_original",
                             private_path_value(source) if has_original else icon_paths["icon_original"], updated_at)
                save_setting(database, "site_icon_crop", json.dumps(crop) if crop else "", updated_at)
    except StaleLogo:
        return render_admin_settings("admin.logo_stale", edits), 409
    except (InvalidImage, ValueError):
        return render_admin_settings("admin.logo_invalid", edits), 400
    except RequestEntityTooLarge:
        return render_admin_settings("security.upload_limit", edits), 413
    flash("flash.settings_saved", "system-settings")

    return redirect(url_for("admin.admin_settings", _anchor="system-settings-result"))


class StaleLogo(ValueError):
    pass


@admin_blueprint.get("/tags")
@admin_required
def admin_tags():
    return render_tags()


def render_tags(error=None, name=""):
    tags = get_database().execute(
        """
        SELECT tags.id, tags.name, tags.created_at, tags.updated_at,
               COUNT(event_tags.event_id) AS event_count
        FROM tags
        LEFT JOIN event_tags ON event_tags.tag_id = tags.id
        GROUP BY tags.id
        ORDER BY tags.name ASC, tags.id ASC
        """
    ).fetchall()

    return render_template("admin_tags.html", tags=tags, error=error, name=name)


@admin_blueprint.post("/tags/create")
@admin_required
def create_tag():
    name = tag_form_name()
    inline = request.form.get("editor") == "select" and request.accept_mimetypes.best == "application/json"

    if not name:
        if inline:
            return {"error": "tagRequired"}, 400
        return render_tags("admin.tag_required"), 400

    database = get_database()
    created_at = datetime.now(timezone.utc).isoformat()

    try:
        database.execute("BEGIN IMMEDIATE")
        duplicate = next((row for row in database.execute("SELECT id,name FROM tags")
                          if row["name"].strip().casefold() == name.casefold()), None)
        if duplicate:
            database.rollback()
            if inline:
                return dict(duplicate)
            return render_tags("admin.tag_duplicate", name), 409
        created = database.execute(
            """
            INSERT INTO tags (name, created_at, updated_at)
            VALUES (?, ?, ?)
            """,
            (name, created_at, created_at),
        )
    except sqlite3.IntegrityError:
        database.rollback()
        if inline:
            tag = database.execute("SELECT id, name FROM tags WHERE name = ?", (name,)).fetchone()
            if tag:
                return dict(tag)
            return {"error": "failed"}, 400
        return render_tags("admin.tag_duplicate", name), 409

    save_event_change(database)
    if inline:
        return {"id": created.lastrowid, "name": name}, 201
    flash("flash.tag_created")

    return redirect(url_for("admin.admin_tags"))


@admin_blueprint.get("/tags/<int:tag_id>/edit")
@admin_required
def edit_tag(tag_id):
    tag = get_tag_by_id(tag_id)
    return render_template("admin_tag_form.html", tag=tag)


@admin_blueprint.post("/tags/<int:tag_id>/edit")
@admin_required
def edit_tag_post(tag_id):
    name = tag_form_name()
    database = get_database()
    try:
        with database:
            database.execute("BEGIN IMMEDIATE")
            tag = get_tag_by_id(tag_id)
            check_action_version(tag, tags=True)
            submitted = {**dict(tag), "name": name}
            if any(row[0].strip().casefold() == name.casefold() for row in database.execute(
                    "SELECT name FROM tags WHERE id<>?", (tag_id,))):
                return render_template("admin_tag_form.html", tag=submitted, error="admin.tag_duplicate"), 409
            if not name:
                return render_template("admin_tag_form.html", tag=submitted, error="admin.tag_required"), 400
            database.execute(
                "UPDATE tags SET name = ?, updated_at = ? WHERE id = ?",
                (name, datetime.now(timezone.utc).isoformat(), tag_id),
            )
            if g.get("group_feeds"):
                feeds.put(database, "tags", datetime.now(timezone.utc).isoformat())
            increase_content_version(database)
    except sqlite3.IntegrityError:
        return render_template("admin_tag_form.html", tag=submitted, error="admin.tag_duplicate"), 409

    flash("flash.tag_saved")

    return redirect(url_for("admin.admin_tags"))


@admin_blueprint.post("/tags/<int:tag_id>/delete")
@admin_required
def delete_tag(tag_id):
    database = get_database()
    with database:
        database.execute("BEGIN IMMEDIATE")
        check_action_version(get_tag_by_id(tag_id), tags=True)
        database.execute("DELETE FROM event_tags WHERE tag_id = ?", (tag_id,))
        database.execute("DELETE FROM tags WHERE id = ?", (tag_id,))
        if g.get("group_feeds"):
            feeds.put(database, "tags", datetime.now(timezone.utc).isoformat())
        increase_content_version(database)
    flash("flash.tag_deleted")

    return redirect(url_for("admin.admin_tags"))


@admin_blueprint.get("/posts")
@admin_required
def admin_events():
    database = get_database()
    staff = g.get("staff", False)
    grouped = g.get("group_feeds")
    if grouped and not g.get("training") and feeds.workspace(database):
        from kiosk.features.admin.workspace import page
        return page(database, managed_actor())
    own_only = staff and not grouped
    events = database.execute(
        f"""
        SELECT id, short_description, image_thumb, image_kiosk, image_tv, status, sort_order, updated_at,
               COALESCE(screens, 3) AS screens, mode, d.revision AS draft_revision
        FROM events
        LEFT JOIN post_presentation ON event_id = id
        LEFT JOIN post_drafts AS d ON d.post_id = id AND d.owner_id = ?
        {"WHERE events.id IN (SELECT event_id FROM post_access WHERE author_id=?)" if own_only else ""}
        ORDER BY sort_order, event_date, id
        """,
        (session["admin_user_id"],) * (2 if own_only else 1),
    ).fetchall()
    choices = []
    if grouped:
        from kiosk.features.admin.publications import catalog
        events, choices = catalog(database, events, managed_actor())
    slides, audio = read_story_media(database, include_hidden=True)
    receipts = delivery_totals(database, author=session["admin_user_id"] if staff else None) if g.get("scoped") else {}
    return render_template("admin_events.html", events=events, slides=slides, audio=audio, choices=choices,
                           new_draft=drafts.draft_row(database, session["admin_user_id"], 0),
                           draft_sets=draft_versions(database),
                           receipts=receipts,
                           screens=drafts.SCREEN_KEYS, published_media_url=published_media_url)


def render_event_form(event=None, form_data=None, error=None, story_error=None):
    post_id = event["id"] if event is not None else 0
    database = get_database()
    owner = session["admin_user_id"]
    row = drafts.draft_row(database, owner, post_id)
    state, revision = drafts.get_state(database, owner, post_id, event)
    if form_data and not revision:
        state["text"] = form_data["short_description"]
    tags, _ = event_tag_selection(database, post_id)
    actor = managed_actor()
    devices = groups = []
    active = event is not None and event["status"] == "active"
    delivery = None
    shared = False
    if actor:
        if g.get("group_feeds"):
            groups = feeds.groups(database)
            if g.staff:
                permitted = feeds.placement(database,post_id) if post_id else feeds.work(database,owner)
                groups = [item for item in groups if item["id"] == permitted]
        else:
            devices = recipients.allowed_screens(database, actor)
            groups = recipients.screen_groups(database, devices)
        published = recipients.current_selection(database, actor, post_id, devices)
        if g.get("group_feeds"):
            state["screens"] = "both"
            candidate = state.get("recipients", {})
            if not post_id and not g.staff:
                requested = candidate.get("group", request.args.get("group", type=int))
                if requested in {item["id"] for item in groups}:
                    published["group"] = requested
            if (not g.staff and candidate.get("policy") == published["policy"]
                    and candidate.get("version") == published["version"]):
                published["shared"] = candidate.get("shared", False)
            state["recipients"] = published
        else:
            state.setdefault("recipients", published)
        if active and not g.get("training"):
            delivery = delivery_totals(database, author=owner if g.staff else None, event=post_id,
                                       waiting_device=first_playback_device()).get(post_id)
            shared = published["shared"]
        if g.get("training"):
            state["recipients"]["devices"] = [row["id"] for row in devices]
    secret = current_app.secret_key
    if isinstance(secret, str):
        secret = secret.encode()
    scope = hmac.new(secret, f"editor:{owner}:{current_app.config.get('INSTALL_DIR') or current_app.config['INSTANCE_DIR']}".encode(),
                     hashlib.sha256).hexdigest()
    return render_template(
        "admin_event_form.html",
        tag_creation=not g.get("staff") and not g.get("training"),
        post_id=post_id,
        editing=event is not None,
        error=error,
        story_error=story_error,
        tags=tags,
        devices=devices,
        groups=groups,
        editor=drafts.editor_state(state, post_id, revision, event),
        editor_scope=scope if not g.get("training") else "training-" + g.training["run"] + "-" + scope,
        conflict=drafts.broken_draft(row, event),
        recoverable=g.get("group_feeds") and feeds.value(database, f"conflict.{owner}.{post_id}"),
        active=active,
        delivery=delivery,
        shared=shared,
    ), 400 if (error or story_error) else 200


def editor_operation():
    operation = request.form.get("operation", "")
    if operation and not OPERATION.fullmatch(operation):
        abort(400)
    return operation


@admin_blueprint.get("/posts/<int:post_id>/result/<operation>")
@admin_required
def post_editor_result(post_id, operation):
    database = get_database()
    owner = session["admin_user_id"]
    result = receipt(database, owner, operation)
    if result is None or result["post"] != post_id:
        return {"result": None}, 200, {"Cache-Control": "no-store"}
    if result["kind"] == "publish":
        result["url"] = url_for("admin.edit_event", event_id=result["result"])
    else:
        row = drafts.draft_row(database, owner, post_id)
        if row and row["revision"] == result["revision"]:
            event = get_event_by_id(post_id) if post_id else None
            if not drafts.broken_draft(row, event):
                result["state"] = drafts.editor_state(json.loads(row["payload"]), post_id, row["revision"], event)
    return result, 200, {"Cache-Control": "no-store"}


@admin_blueprint.post("/posts/<int:post_id>/draft")
@admin_required
def save_post_draft(post_id):
    database = get_database()
    owner = session["admin_user_id"]
    try:
        state, revision = drafts.store_draft(
            database, owner, post_id, request.form.get("revision", ""), request.form.get("baseVersion", ""),
            json.loads(request.form.get("state", "")), request.files.get("media"),
            request.form.get("target"), get_event_by_id, editor_operation(),
            actor=managed_actor(),
        )
    except (drafts.DraftError, recipients.SelectionError) as error:
        return {"error": error.code}, error.status
    except InvalidImage:
        return {"error": "invalid_photo"}, 400
    except (ValueError, RecursionError):
        return {"error": "invalid"}, 400
    return drafts.editor_state(state, post_id, revision, get_event_by_id(post_id) if post_id else None)


@admin_blueprint.post("/posts/<int:post_id>/draft/discard")
@admin_required
def discard_post_draft(post_id):
    database = get_database()
    owner = session["admin_user_id"]
    with database:
        database.execute("BEGIN IMMEDIATE")
        row = drafts.draft_row(database, owner, post_id)
        if row and row["revision"] != request.form.get("revision", ""):
            return {"error": "conflict"}, 409
        if g.get("group_feeds"):
            from kiosk.features.admin.conflicts import discard

            managed_actor().check(database)
            discard(database, owner, post_id)
        database.execute("DELETE FROM post_drafts WHERE owner_id = ? AND post_id = ?", (owner, post_id))
    if row:
        folder = drafts.draft_folder(owner, post_id)
        discard_images(folder / name for name in drafts.asset_names(json.loads(row["payload"])))
    return {"ok": True}


@admin_blueprint.post("/posts/<int:post_id>/publish")
@admin_required
def publish_post(post_id):
    try:
        result = drafts.publish_draft(get_database(), session["admin_user_id"], post_id,
                                      request.form.get("revision", ""), get_event_by_id, editor_operation(),
                                      actor=managed_actor())
    except (drafts.DraftError, recipients.SelectionError) as error:
        return {"error": error.code}, error.status
    return {"url": url_for("admin.edit_event", event_id=result)}


@admin_blueprint.get("/posts/<int:post_id>/draft/media/<source>/<variant>")
@admin_required
def post_draft_media(post_id, source, variant):
    database = get_database()
    owner = session["admin_user_id"]
    event = get_event_by_id(post_id) if post_id else None
    row = drafts.draft_row(database, owner, post_id)
    editor_variants = {"source": "source", "editor": "tv", "editor-thumb": "thumb", "editor-audio": "audio"}
    if variant in editor_variants:
        current, requested = event["updated_at"] if event is not None else "", request.args.get("base", "")
    else:
        current, requested = row["revision"] if row else "", request.args.get("rev", "")
    if drafts.broken_draft(row, event) or requested != current:
        abort(404)
    variant = editor_variants.get(variant, variant)
    state = json.loads(row["payload"]) if row else drafts.published_state(database, event, read_duration=False)
    folder = drafts.draft_folder(owner, post_id)
    photos, audio_url = stored_story(database, event)
    if variant == "audio" and state["audio"] and source == state["audio"]["source"]:
        path = drafts.readable_media(audio_url) if source == "saved" else folder / source
        if path is None or not path.is_file():
            abort(404)
        response = send_file(path, mimetype="audio/mpeg")
    elif variant in (*IMAGE_SIZES, "source"):
        frame = next((frame for frame in state["frames"] if frame["source"] == source), None)
        if frame is None:
            abort(404)
        published_frames = drafts.stored_frames(photos, drafts.presentation(database, post_id) if event is not None else None)
        response = send_file(drafts.render_draft_photo(frame, photos, folder, variant, published_frames),
                             mimetype="image/jpeg")
    else:
        abort(404)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@admin_blueprint.get("/posts/<int:post_id>/preview/<screen>")
@admin_required
def post_preview(post_id, screen):
    if screen not in {"tv", "kiosk"}:
        abort(404)
    database = get_database()
    owner = session["admin_user_id"]
    with database:
        database.execute("BEGIN")
        event = get_event_by_id(post_id) if post_id else None
        if request.args.get("published") == "1" and event is not None:
            slides, audio = read_story_media(database, post_id, include_hidden=True)
            preview = row_to_event(event, get_event_tags(database, post_id), slides.get(post_id, []),
                                   audio.get(post_id), drafts.presentation(database, post_id))
            for photo in [preview, *preview["story_slides"]]:
                for field in ("image_kiosk", "image_tv", "image_thumb"):
                    photo[field] = published_media_url(post_id, photo[field])
            preview["story_audio"] = published_media_url(post_id, preview["story_audio"])
        else:
            row = drafts.draft_row(database, owner, post_id)
            if drafts.broken_draft(row, event):
                abort(409)
            state, revision = drafts.get_state(database, owner, post_id, event, read_duration=False)
            preview = drafts.draft_display(state, post_id, revision)
        snapshot = {"events": [preview], "tags": preview["tags"], "content_version": content_version(database),
                    "local_volume": 0}
    return render_template("tv.html" if screen == "tv" else "kiosk_events.html",
                           has_active_events=True, preview_snapshot=snapshot, build_version=BUILD_VERSION), 200, {
        "Cache-Control": "private, no-store",
        "X-Frame-Options": "SAMEORIGIN",
    }


@admin_blueprint.get("/posts/create")
@admin_required
def create_event():
    return render_event_form()


@admin_blueprint.post("/posts/create")
@admin_required
def create_event_post():
    return save_event_form()


@admin_blueprint.get("/posts/<int:event_id>/edit")
@admin_required
def edit_event(event_id):
    return render_event_form(get_event_by_id(event_id))


@admin_blueprint.post("/posts/<int:event_id>/edit")
@admin_required
def edit_event_post(event_id):
    return save_event_form(event_id)


def save_event_form(event_id=None):
    editing = event_id is not None
    event = get_event_by_id(event_id) if editing else None
    form_data = event_form_data(event)
    database = get_database()
    updated_at = datetime.now(timezone.utc).isoformat()
    try:
        with prepare_story_uploads() as prepared, media_change(database) as retired:
            if editing:
                event = get_event_by_id(event_id)
                form_data = event_form_data(event)
            values = (*form_data.values(), updated_at)
            if editing:
                database.execute(
                    """
                    UPDATE events
                    SET title = ?, short_description = ?, full_description = ?, event_date = ?,
                        place = ?, status = ?, sort_order = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (*values, event_id),
                )
            else:
                cursor = database.execute(
                    """
                    INSERT INTO events (
                        title, short_description, full_description, event_date, place,
                        status, sort_order, updated_at, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (*values, updated_at),
                )
                event_id = cursor.lastrowid
            save_event_story(database, event_id, event, prepared, retired)
            if request.form.get("edit_tags") == "1":
                replace_event_tags(database, event_id, submitted_tag_ids())
    except InvalidStory as error:
        return render_event_form(event, form_data, story_error=str(error))
    except InvalidImage:
        if request.form.get("story_order") is None:
            raise
        return render_event_form(event, form_data, story_error="story.invalid_photo")

    flash("flash.event_saved" if editing else "flash.event_created")
    return redirect(url_for("admin.edit_event", event_id=event_id))


def event_tag_selection(database, event_id):
    tags = database.execute("SELECT id, name FROM tags ORDER BY name, id").fetchall()
    assigned = database.execute("SELECT tag_id FROM event_tags WHERE event_id = ?", (event_id,))
    return tags, {row["tag_id"] for row in assigned}


def submitted_tag_ids():
    return {int(value) for value in request.form.getlist("tag_ids") if value.isascii() and value.isdecimal() and len(value) < 19}


def replace_event_tags(database, event_id, selected_tag_ids):
    database.execute("DELETE FROM event_tags WHERE event_id = ?", (event_id,))
    database.executemany(
        "INSERT INTO event_tags (event_id, tag_id) SELECT ?, id FROM tags WHERE id = ?",
        ((event_id, tag_id) for tag_id in selected_tag_ids),
    )


@admin_blueprint.get("/posts/<int:event_id>/tags")
@admin_required
def edit_event_tags(event_id):
    event = get_event_by_id(event_id)
    tags, assigned_tag_ids = event_tag_selection(get_database(), event_id)
    return render_template("admin_event_tags.html", event=event, tags=tags, assigned_tag_ids=assigned_tag_ids)


@admin_blueprint.post("/posts/<int:event_id>/tags")
@admin_required
def edit_event_tags_post(event_id):
    get_event_by_id(event_id)
    database = get_database()
    replace_event_tags(database, event_id, submitted_tag_ids())
    database.execute("UPDATE events SET updated_at = ? WHERE id = ?", (datetime.now(timezone.utc).isoformat(), event_id))
    save_event_change(database)
    flash("flash.tags_updated")
    return redirect(url_for("admin.edit_event_tags", event_id=event_id))


@admin_blueprint.post("/posts/<int:event_id>/delete")
@admin_required
def delete_event(event_id):
    database = get_database()
    with media_change(database) as retired:
        event = get_event_by_id(event_id)
        if actor := managed_actor():
            actor.check(database)
            recipients.current_selection(database, actor, event_id)
            if feeds.enabled(database) and not feeds.permissions(database, actor.user, event_id)[2]:
                abort(403)
        check_action_version(event)
        if "draftSet" in request.form and request.form["draftSet"] != draft_versions(database, event_id).get(event_id, ""):
            changed_before_action()
        rows = remove_post(database, event, retired, reviewed=False)
    for row in rows:
        folder = drafts.draft_folder(row["owner_id"], event_id)
        discard_images(folder / name for name in drafts.asset_names(json.loads(row["payload"])))
    flash("flash.event_deleted")

    return redirect(url_for("admin.admin_events"))


@admin_blueprint.post("/posts/<int:event_id>/toggle")
@admin_required
def toggle_event(event_id):
    database = get_database()
    with database:
        database.execute("BEGIN IMMEDIATE")
        event = get_event_by_id(event_id)
        if feeds.detached(database, event_id):
            abort(409)
        next_status = "hidden" if event["status"] == "active" else "active"
        check_action_version(event)
        if actor := managed_actor():
            actor.check(database)
            targets = recipients.current_selection(database, actor, event_id)
            if next_status == "active":
                presentation = drafts.presentation(database, event_id)
                screens = drafts.SCREEN_KEYS[presentation["screens"]] if presentation else "both"
                recipients.authorize_send(database, actor, event_id, targets, screens)
            if feeds.enabled(database):
                if not feeds.permissions(database,actor.user,event_id)[2]:
                    abort(403)
                feeds.release_browser(database, event_id)
                database.execute("UPDATE post_access SET shared=0,version=version+1 WHERE event_id=?", (event_id,))
            else:
                recipients.assign(database, actor, event_id, targets)
        database.execute("UPDATE events SET status=?,updated_at=? WHERE id=?",
                         (next_status, datetime.now(timezone.utc).isoformat(), event_id))
        increase_content_version(database)
    flash("flash.event_status_changed")

    return redirect(url_for("admin.admin_events"))


@admin_blueprint.post("/posts/<int:event_id>/move")
@admin_required
def move_event(event_id):
    database = get_database()
    if feeds.workspace(database):
        abort(409)
    direction = request.form.get("direction")
    submitted = request.form.get("sort_order")
    updated_at = datetime.now(timezone.utc).isoformat()
    with database:
        database.execute("BEGIN IMMEDIATE")
        get_event_by_id(event_id)
        if submitted is not None:
            database.execute("UPDATE events SET sort_order = ?, updated_at = ? WHERE id = ?",
                             (parse_sort_order(submitted), updated_at, event_id))
        elif direction in {"up", "down"}:
            rows = database.execute("""SELECT id FROM events WHERE NOT EXISTS (
                                        SELECT 1 FROM settings WHERE key='axis.frozen.' || events.id)
                                        ORDER BY sort_order, event_date, id""").fetchall()
            ids = [row["id"] for row in rows]
            index = ids.index(event_id)
            adjacent = index + (-1 if direction == "up" else 1)
            if adjacent < 0 or adjacent >= len(ids):
                return redirect(url_for("admin.admin_events"))
            ids[index], ids[adjacent] = ids[adjacent], ids[index]
            database.executemany(
                "UPDATE events SET sort_order = ? WHERE id = ? AND sort_order != ?",
                ((order, post_id, order) for order, post_id in enumerate(ids)),
            )
        save_event_change(database)
    flash("flash.event_order_changed")
    return redirect(url_for("admin.admin_events"))


@admin_blueprint.get("/login")
def login():
    if g.get("group_feeds") and personal.current(get_database()) == "locked":
        return personal.locked_page(personal_user(get_database()))
    return render_login()


def active_admin_language():
    row = get_database().execute("SELECT value FROM settings WHERE key = 'interface_language'").fetchone()
    return row["value"] if row is not None else "en"


def render_login(error=None, status=200):
    admin = current_admin()
    setup_message = None
    if g.get("management_binding"):
        setup_message = None
    elif g.get("admin_identity_unavailable"):
        setup_message = "admin.account_ambiguous"
    elif admin is None:
        setup_message = "admin.setup_required"
    elif uses_default_credentials(admin):
        setup_message = "admin.default_blocked"
    return render_template("admin_login.html", error=error, setup_message=setup_message), status


@admin_blueprint.post("/login")
def login_post():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    admin = current_admin(username)
    wait = reserve_password_work(kiosk_auth_source(), username, heavy=admin is not None and admin["username"] == username)
    if wait:
        return security_error("security.too_many_attempts", 429, retry_after=wait)
    user = authenticate_admin_credentials(username, password)

    if user is None:
        return render_login(error="security.invalid_credentials", status=401)

    destination = session.get("admin_return") or url_for("admin.admin_home")
    start_admin_session(user)
    return redirect(destination)


def start_admin_session(user):
    identifier = create_admin_session(get_database(), user["id"])
    session.clear()
    session["admin_user_id"] = user["id"]
    session["admin_username"] = user["username"]
    session["credential_token"] = session_credential_token(user)
    session["admin_session"] = identifier
    if g.get("management_binding"):
        session["management_binding"] = g.management_binding


def kiosk_auth_source():
    return request.remote_addr or "unknown"


@admin_blueprint.get("/kiosk/auth-status")
def kiosk_auth_status():
    response = jsonify(kiosk_attempt_status(kiosk_auth_source(), int(time())))
    response.headers["Cache-Control"] = "no-store"
    return response


def validate_kiosk_credentials():
    payload = request.get_json(silent=True) if request.is_json else request.form
    username = payload.get("username")
    password = payload.get("password")
    if not isinstance(username, str) or not username.strip() or not isinstance(password, str) or not password:
        return None, {}, 400, "security.invalid_credentials"

    source = kiosk_auth_source()
    username = username.strip()
    admin = current_admin()
    user, attempts, blocked = check_kiosk_credentials(
        source, int(time()),
        lambda: authenticate_admin_credentials(username, password),
        lambda: reserve_password_work(source, username, heavy=admin is not None and admin["username"] == username),
    )
    if blocked:
        return None, attempts, 429, "security.too_many_attempts"
    return user, attempts, 200, None if user else "security.invalid_credentials"


def kiosk_auth_response(user, attempts, status, message, **extra):
    if message:
        extra = {"error": translate(message, active_admin_language())}
    response = jsonify(success=user is not None, attempts=attempts, **extra)
    response.status_code = status
    response.headers["Cache-Control"] = "no-store"
    if attempts.get("retry_after"):
        response.headers["Retry-After"] = str(attempts["retry_after"])
    return response


@admin_blueprint.post("/kiosk/login")
def kiosk_login():
    user, attempts, status, message = validate_kiosk_credentials()
    if user:
        start_admin_session(user)
    return kiosk_auth_response(user, attempts, 401 if status == 200 and not user else status, message,
                               destination=url_for("admin.admin_home"))


@admin_blueprint.post("/fullscreen/validate")
def fullscreen_validate():
    user, attempts, status, message = validate_kiosk_credentials()
    token = request.headers.get("X-Kiosk-Native-Exit")
    if user and token:
        close_display = current_app.extensions.get("close_chrome_display")
        expected = chrome_exit_token(current_app.secret_key, current_app.config["SERVER_PORT"])
        if request.remote_addr not in {"127.0.0.1", "::1"} or not token.isascii() or not hmac.compare_digest(token, expected):
            return kiosk_auth_response(None, attempts, 403, "security.request_expired")
        if not close_display or not close_display():
            return kiosk_auth_response(None, attempts, 409, "kiosk.native_exit_unavailable")
    if status == 200 and not token and request.headers.get("X-Kiosk-Controls") != "1":
        response = jsonify(success=user is not None)
        response.headers["Cache-Control"] = "no-store"
        return response
    return kiosk_auth_response(user, attempts, status, message)


@admin_blueprint.post("/logout")
@admin_required
def logout():
    destination = request.form.get("destination")
    if destination is not None and destination not in {url_for(name) for name in ("kiosk_home", "kiosk_feed", "tv")}:
        abort(400)
    database = get_database()
    with database:
        revoke_admin_session(database)
    session.clear()
    if destination is not None and request.accept_mimetypes.best == "application/json":
        return "", 204
    return redirect(destination or url_for("admin.login"))


@admin_blueprint.get("/password/change")
@admin_required
def change_password():
    return redirect(url_for("admin.admin_home", _anchor="account"))


@admin_blueprint.post("/password/change")
@admin_required
def change_password_post():
    user = g.admin_user
    action = request.form.get("action")
    if action not in {"username", "password"}:
        return render_admin_account("admin.account_choose_action"), 400
    changing_password = action == "password"
    username = user["username"] if changing_password else request.form.get("username", "").strip()
    wait = reserve_password_work(kiosk_auth_source(), user["username"])
    if wait:
        return render_admin_account("security.too_many_attempts", username[:64], "current_password", action), 429, {
            "Retry-After": str(wait),
        }
    try:
        change_admin_credentials(
            get_database(), user, username, request.form.get("current_password", ""),
            request.form.get("new_password", "") if changing_password else "",
            request.form.get("confirm_password", "") if changing_password else "",
            require_new_password=changing_password,
            personal=bool(g.get("management_binding")),
        )
    except AccountError as error:
        if error.code == "stale":
            session.clear()
            return redirect(url_for("admin.login"))
        status = {"current_password": 401, "username_taken": 409, "ambiguous": 409}.get(error.code, 400)
        message = {"password_length": "admin.password_length", "unchanged": "admin.account_username_unchanged"}.get(
            error.code, f"admin.account_{error.code}",
        )
        field = {
            "current_password": "current_password", "username_taken": "username", "invalid_username": "username",
            "password_length": "new_password", "password_mismatch": "confirm_password",
            "unchanged": "username",
        }.get(error.code)
        return render_admin_account(message, username[:64], field, action), status
    except RuntimeError:
        return render_admin_account("admin.account_storage", username[:64], action=action), 503
    session.clear()
    flash("flash.account_changed")

    return redirect(url_for("admin.login"))


def remove_post(database, event, retired, *, reviewed=True):
    event_id = event["id"]
    if g.get("group_feeds"):
        feeds.release_browser(database, event_id, retired)
    retire_event_story(database, event, retired)
    rows = database.execute("SELECT * FROM post_drafts WHERE post_id = ?", (event_id,)).fetchall()
    if g.get("group_feeds"):
        from kiosk.features.admin.conflicts import discard

        if not reviewed and rows and "draftSet" not in request.form:
            changed_before_action()
        for item in rows:
            discard(database, item["owner_id"], event_id)
    database.execute("DELETE FROM post_drafts WHERE post_id = ?", (event_id,))
    database.execute("DELETE FROM events WHERE id = ?", (event_id,))
    if g.get("content_panel"):
        database.executemany("DELETE FROM settings WHERE key=?", [(f"axis.{field}.{event_id}",)
                             for field in ("post", "edition", "editor", "detached")])
    return rows
