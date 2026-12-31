import json
from shutil import copyfileobj
from uuid import uuid4

from flask import abort, redirect, request, url_for

from kiosk.core.images import discard_images
from kiosk.database import get_database
from kiosk.features.admin import drafts
from kiosk.features.devices import feeds
from kiosk.features.devices.group_transition import copy_record
from kiosk.features.devices.recipients import SelectionError


def key(user, event):
    return f"conflict.{user}.{event}"


def preserve(db, event, owner):
    if not event or event["status"] != "active":
        return
    original = event["id"]
    others = db.execute("""SELECT owner_id FROM post_drafts WHERE post_id=? AND owner_id<>? AND base_version=?""",
                        (original, owner, event["updated_at"])).fetchall()
    for user, in others:
        if feeds.value(db, key(user, original)):
            continue
        saved = copy_record(db, original, user, feeds.placement(db, original), live=False)
        feeds.put(db, key(user, original), saved)
        feeds.put(db, f"frozen.{saved}", original)


def discard(db, owner, original):
    saved = feeds.value(db, key(owner, original))
    if saved:
        db.execute("DELETE FROM events WHERE id=? AND status='hidden'", (saved,))
        db.execute("DELETE FROM settings WHERE key=?", ("axis." + key(owner, original),))
        db.executemany("DELETE FROM settings WHERE key=?", [(f"axis.{field}.{saved}",)
                       for field in ("frozen", "post", "edition", "editor")])


def recover(actor, original):
    db = get_database()
    user = actor.user
    created = []
    previous = []
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            actor.check(db)
            saved = feeds.value(db, key(user, original))
            if not saved or not feeds.permissions(db, user, original)[1]:
                abort(404)
            target = int(saved)
            row = drafts.draft_row(db, user, original)
            if not row or request.form.get("revision") != row["revision"]:
                raise SelectionError("conflict", 409)
            state = json.loads(row["payload"])
            version = db.execute("SELECT updated_at FROM events WHERE status='hidden' AND id=?", (target,)).fetchone()
            if not version or feeds.value(db, f"frozen.{target}") != str(original):
                abort(409)
            db.execute("DELETE FROM settings WHERE key IN (?,?)",
                       ("axis." + key(user, original), f"axis.frozen.{target}"))
            feeds.put(db, f"post.{target}", feeds.work(db, user))
            state["recipients"] = feeds.selection(db, actor, target)
            folder = drafts.draft_folder(user, target)
            for name in drafts.asset_names(state):
                folder.mkdir(parents=True, exist_ok=True)
                source = drafts.draft_folder(user, original) / name
                with source.open("rb") as stream, (folder / name).open("xb") as destination:
                    created.append(folder / name)
                    copyfileobj(stream, destination)
                previous.append(source)
            db.execute("""UPDATE post_drafts SET post_id=?,base_version=?,revision=?,payload=?
                          WHERE owner_id=? AND post_id=?""", (target, version[0], uuid4().hex,
                                                               json.dumps(state), user, original))
    except BaseException:
        discard_images(created)
        raise
    discard_images(previous)
    return redirect(url_for("admin.edit_event", event_id=target))
