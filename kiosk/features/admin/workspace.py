import hashlib
import json
import sqlite3
from uuid import uuid4

from flask import abort, g, render_template, request, url_for
from werkzeug.datastructures import MultiDict

from kiosk.core.i18n import translate
from kiosk.core.images import discard_images
from kiosk.core.media import media_change
from kiosk.core.security import idle_seconds
from kiosk.features.admin import drafts, people, personal
from kiosk.features.devices import feeds, preferences, group_delivery
from kiosk.features.devices.group_transition import copy_record
from kiosk.features.devices.registration import display_name


ROLES = ("system", "admin", "staff")
SYMBOLS = "office box coffee map store factory health users screen library settings inbox".split()


def check(db, actor):
    if not actor or g.get("training") or not feeds.workspace(db):
        abort(404)
    actor.check(db)


def revision(db):
    digest = hashlib.sha256()
    for query in (
        "SELECT id,status,updated_at,sort_order FROM events",
        "SELECT event_id,version FROM post_access",
        "SELECT owner_id,post_id,revision FROM post_drafts",
        "SELECT id,updated_at FROM users",
        "SELECT * FROM device_groups",
        "SELECT * FROM device_group_members",
        "SELECT id,name,mode,language,volume,revoked_at FROM devices",
        """SELECT key,value FROM settings WHERE key IN ('axis.policy','management_idle_minutes')
           OR key GLOB 'axis.defaults.*' OR key GLOB 'axis.symbol.*'
           OR key GLOB 'axis.theme.*' OR key GLOB 'axis.inherit.*'"""
    ):
        for row in db.execute(query + " ORDER BY 1,2"):
            digest.update(repr(tuple(row)).encode())
    return digest.hexdigest()


def snapshot(db, actor):
    from kiosk.features.admin.routes import published_media_url, draft_versions
    from kiosk.features.admin.appearance import catalog
    from kiosk.features.api.pages import system_settings

    settings = system_settings()
    language = settings["interface_language"]
    slide_seconds = int(settings["tv_slide_duration"])

    with db:
        db.execute("BEGIN")
        check(db, actor)
        admin = actor.role == "admin"
        me = dict(id=actor.user, name=g.admin_user["username"], role=ROLES.index(feeds.role(db, actor.user)),
                  group=feeds.work(db, actor.user))
        groups = {}
        for row in feeds.groups(db):
            key = row["id"]
            settings = preferences.defaults(db, key) if admin else {}
            if admin:
                settings["mode"] = "TV" if settings["mode"] == "tv" else "kiosk"
            groups[key] = dict(id=key, name=row["name"] if key else translate("group.unassigned", language),
                               symbol=feeds.value(db, f"symbol.{key}", "office" if key else "inbox"),
                               ids=[], **settings)
        accounts = []
        screens = []
        if admin:
            for person in people.directory(db, actor):
                sessions = personal.own(db, person["id"], actor.device)
                accounts.append(dict(id=person["id"], name=person["username"], group=person["group"],
                                     blocked=person["blocked"], role=ROLES.index(person["role"]),
                                     sessions=len(sessions), seen=max((s["seen"] for s in sessions), default=None)))
            for screen in group_delivery.statuses(db):
                device = screen["id"]
                screen["group"] = screen["group"]["id"]
                screen["mode"] = "TV" if screen["mode"] == "tv" else "kiosk"
                screen["inherit"] = feeds.value(db, "inherit." + device) == "1"
                screen["theme"] = feeds.value(db, "theme." + device, "")
                screen.pop("posts")
                screens.append(screen)
        names = dict(db.execute("SELECT id,username FROM users JOIN user_roles ON id=user_id"))
        totals = group_delivery.totals(db, None if admin else actor.user)
        versions = draft_versions(db)
        items = []
        for row in db.execute("""SELECT e.*,a.author_id,p.mode,p.frames FROM events e
                JOIN post_access a ON e.id=a.event_id LEFT JOIN post_presentation p ON e.id=p.event_id
                ORDER BY sort_order,event_date,id"""):
            key = row["id"]
            read, edit, control = feeds.permissions(db, actor.user, key)
            if not read:
                continue
            origin = feeds.placement(db, key)
            if not feeds.detached(db, key):
                groups[origin]["ids"].append(key)
            image = row["image_thumb"] or row["image_kiosk"] or row["image_tv"]
            items.append(dict(id=key, title=row["short_description"] or row["title"], origin=origin,
                              author=row["author_id"], by=names.get(row["author_id"]), hidden=row["status"] != "active",
                              description=row["full_description"] or "",
                              time=(sum(frame["duration"] for frame in json.loads(row["frames"] or "[]")) / 1000
                                    if row["mode"] == "story" else slide_seconds),
                              image=published_media_url(key, image), kind="film" if row["mode"] == "story" else "photo",
                              edition=feeds.value(db, f"edition.{key}"), edit=edit, control=control,
                              delivery=totals.get(key), draft=key in versions and control,
                              preview=url_for("admin.post_preview", post_id=key, screen="kiosk", published=1)))
        themes = {t["id"]: translate("appearance." + t["id"], language) if t["builtin"] else t["name"]
                  for t in catalog(db)["themes"]} if admin else {}
        return dict(groups=list(groups.values()), people=accounts, screens=screens, items=items, me=me,
                    themes=themes, revision=revision(db), idle=idle_seconds(db) // 60)


def page(db, actor, team=False):
    return render_template("content_panel.html", panel=snapshot(db, actor), team=team), 200, {"Cache-Control":"no-store"}


def ids_in(db, group):
    return [row[0] for row in db.execute("""SELECT id FROM events JOIN settings ON key='axis.post.' || id
            WHERE value=? AND NOT EXISTS (SELECT 1 FROM settings WHERE key='axis.frozen.' || id
            OR (key='axis.detached.' || id AND value='1')) ORDER BY sort_order,event_date,id""", (str(group),))]


def reorder(db, group, ids):
    if sorted(ids) != sorted(ids_in(db, group)):
        abort(409)
    db.executemany("UPDATE events SET sort_order=? WHERE id=?", enumerate(ids))


def posts(db, actor, body, retired, removed):
    from kiosk.features.admin.routes import remove_post

    op = body["op"]
    group = feeds.check_group(db, body["group"])
    if actor.role == "staff" and group != feeds.work(db, actor.user):
        abort(403)
    ids = body["ids"]
    if not isinstance(ids, list) or not ids or any(type(i) is not int or not 0 < i < 2**63 for i in ids) or len(set(ids)) != len(ids):
        abort(400)
    if op == "order":
        actor.check(db, admin=True)
        return reorder(db, group, ids)
    order = ids_in(db, group)
    editions = {feeds.value(db, f"edition.{i}") for i in order}
    added = []
    for key in ids:
        read, _, control = feeds.permissions(db, actor.user, key)
        if not read or (op != "copy" and not control):
            abort(403)
        origin = feeds.placement(db, key)
        row = db.execute("SELECT * FROM events WHERE id=?", (key,)).fetchone()
        if op == "delete":
            removed.extend(remove_post(db, row, retired))
        elif op in ("toggle", "detach"):
            if feeds.detached(db, key) or (op == "detach" and origin != group):
                abort(409)
            feeds.release_browser(db, key, retired)
            db.execute("UPDATE post_access SET shared=0,version=version+1 WHERE event_id=?", (key,))
            if op == "detach":
                feeds.put(db, f"detached.{key}", 1)
            else:
                db.execute("UPDATE events SET status=CASE status WHEN 'active' THEN 'hidden' ELSE 'active' END WHERE id=?", (key,))
        elif op == "copy":
            edition = feeds.value(db, f"edition.{key}")
            if edition in editions:
                continue
            editions.add(edition)
            if group == origin and feeds.detached(db, key) and control:
                feeds.put(db, f"detached.{key}", 0)
                db.execute("UPDATE post_access SET version=version+1 WHERE event_id=?", (key,))
                added.append(key)
            elif row["status"] == "active":
                added.append(copy_record(db, key, actor.user, group, live=not body.get("hidden")))
            else:
                abort(403)
        else:
            abort(400)
    if op == "copy":
        if body.get("restore") and len(added) == len(ids) and set(added) == set(ids):
            return
        if not added:
            abort(409)
        before = body.get("before")
        at = order.index(before) if before and actor.role == "admin" else len(order)
        reorder(db, group, order[:at] + added + order[at:])


def manage(db, actor, body):
    actor.check(db, admin=True)
    op = body["op"]
    target = feeds.check_group(db, body["group"])
    system = feeds.role(db, actor.user) == "system"
    if op == "group":
        form = MultiDict(body["fields"])
        if body.get("create"):
            target = db.execute("INSERT INTO device_groups(name) VALUES (?)", (display_name(form["name"]),)).lastrowid
        if target:
            db.execute("UPDATE device_groups SET name=? WHERE id=?", (display_name(form["name"]), target))
            if form["symbol"] not in SYMBOLS:
                abort(400)
            feeds.put(db, f"symbol.{target}", form["symbol"])
        preferences.save_defaults(db, target, form)
    elif op in ("move", "removeGroup"):
        users, devices = body.get("users", []), body.get("devices", [])
        if op == "removeGroup":
            old = feeds.check_group(db, body["old"])
            if not old or old == target:
                abort(400)
            users = [u for u, in db.execute("SELECT user_id FROM user_roles") if feeds.work(db, u) == old]
            devices = [d for d, in db.execute("""SELECT device_id FROM device_group_members JOIN devices
                       ON id=device_id WHERE group_id=? AND revoked_at IS NULL""", (old,))]
        for user in users:
            if type(user) is not int or not db.execute("SELECT 1 FROM user_roles WHERE user_id=?", (user,)).fetchone():
                abort(400)
            if not system and db.execute("SELECT role FROM user_roles WHERE user_id=?", (user,)).fetchone()[0] != "staff":
                abort(403)
            feeds.put(db, f"work.{user}", target)
        for device in devices:
            feeds.move_screen(db, device, target)
        if op == "removeGroup":
            order = ids_in(db, target) + ids_in(db, old)
            db.execute("UPDATE settings SET value=? WHERE key GLOB 'axis.post.*' AND value=?", (str(target), str(old)))
            reorder(db, target, order)
            db.execute("DELETE FROM device_groups WHERE id=?", (old,))
            db.executemany("DELETE FROM settings WHERE key=?", [(f"axis.{field}.{old}",) for field in ("symbol","defaults","closed")])
    else:
        abort(400)
    feeds.put(db, "policy", uuid4().hex)
    return target


def action(db, actor):
    body = request.get_json()
    if not isinstance(body, dict):
        abort(400)
    removed = []
    target = None
    try:
        with media_change(db) as retired:
            check(db, actor)
            if body.get("revision") != revision(db):
                abort(409)
            if body["op"] in ("move", "removeGroup", "group"):
                target = manage(db, actor, body)
            else:
                posts(db, actor, body, retired, removed)
    except feeds.SelectionError:
        raise
    except (KeyError, TypeError, ValueError, OverflowError, sqlite3.IntegrityError):
        abort(400)
    for row in removed:
        folder = drafts.draft_folder(row["owner_id"], row["post_id"])
        discard_images(folder / name for name in drafts.asset_names(json.loads(row["payload"])))
    return {"group": target}
