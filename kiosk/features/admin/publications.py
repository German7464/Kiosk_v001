from flask import abort, flash, g, redirect, request, url_for

from kiosk.database import get_database, increase_content_version
from kiosk.features.devices import feeds
from kiosk.features.devices.group_transition import copy_record
from kiosk.features.devices.recipients import SelectionError


def catalog(db, events, actor):
    groups = {item["id"]: item for item in feeds.groups(db)}
    accounts = dict(db.execute("SELECT id,username FROM users"))
    placements = {row["event_id"]: row for row in db.execute("SELECT * FROM post_access")}
    items = []
    for row in events:
        event = row["id"]
        readable, edit, control = feeds.permissions(db, actor.user, event)
        if not readable:
            continue
        placement = placements[event]
        author = placement["author_id"]
        editor = int(feeds.value(db, f"editor.{event}", author))
        items.append(dict(row, group=groups[feeds.placement(db,event)], edit=edit, control=control,
                          author=accounts.get(author), editor=accounts.get(editor), revision=placement["version"]))
    return items, list(groups.values()) if actor.role == "admin" else [groups[feeds.work(db, actor.user)]]


def register_publications(blueprint, required, managed_actor):
    @required
    def copy_post(event_id):
        if not g.get("group_feeds") or g.get("training"):
            abort(404)
        actor = managed_actor()
        db = get_database()
        with db:
            db.execute("BEGIN IMMEDIATE")
            actor.check(db)
            source = db.execute("""SELECT status,version,updated_at FROM events JOIN post_access ON id=event_id
                                   WHERE id=?""", (event_id,)).fetchone()
            if not source or feeds.detached(db, event_id) or source["status"] != "active" or feeds.value(db, f"frozen.{event_id}"):
                abort(404)
            if (source["version"] != request.form.get("revision", type=int)
                    or request.form.get("baseVersion") != source["updated_at"]):
                flash("group.changed")
                return redirect(url_for("admin.admin_events"), code=303)
            target = feeds.check_group(db, request.form.get("group", type=int))
            if actor.role == "staff" and target != feeds.work(db, actor.user):
                raise SelectionError()
            live = request.form.get("copy") == "publish"
            key = copy_record(db, event_id, actor.user, target, live=live)
            if live:
                increase_content_version(db)
        flash("group.copied")
        return redirect(url_for("admin.edit_event", event_id=key))

    @required
    def recover_post(post_id):
        from kiosk.features.admin.conflicts import recover

        if not g.get("group_feeds") or g.get("training"):
            abort(404)
        return recover(managed_actor(), post_id)

    @blueprint.record_once
    def register(state):
        if state.app.config["DEVICE_STORAGE"]:
            state.add_url_rule("/posts/<int:post_id>/recover", "recover_post", recover_post, methods=["POST"])
            state.add_url_rule("/posts/<int:event_id>/copy", "copy_post", copy_post, methods=["POST"])
