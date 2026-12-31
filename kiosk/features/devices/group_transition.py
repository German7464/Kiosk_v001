from datetime import datetime, timezone
import hashlib
import json

from kiosk.core.credentials import local_admin
from kiosk.database import increase_content_version
from kiosk.features.devices import feeds
from kiosk.features.devices.recipients import SelectionError
from kiosk.features.devices.registration import site_record
from kiosk.features.devices.visibility import access_mode


def require(condition):
    if not condition:
        raise SelectionError("conflict", 409)


def snapshot(db):
    require(db.in_transaction and not feeds.enabled(db) and access_mode(db) == "restricted")
    site_record(db)
    digest = hashlib.sha256()
    for table in ("users", "user_roles", "devices", "device_groups", "device_group_members", "device_grants",
                  "events", "post_presentation", "event_story_slides", "event_story_audio", "tags", "event_tags",
                  "post_access", "post_recipients", "post_drafts", "site_identity"):
        for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid"):
            digest.update(repr((table, tuple(row))).encode())
    for row in db.execute("""SELECT key,value FROM settings WHERE key IN ('content_version','local_admin_id')
                             OR key GLOB 'axis.ready.*' ORDER BY key"""):
        digest.update(repr(tuple(row)).encode())
    return digest.hexdigest()


def review(db, mapping, choices, private, staff, public):
    stamp = snapshot(db)
    owner = local_admin(db)["id"]
    machines = dict(db.execute("SELECT id,name FROM devices WHERE revoked_at IS NULL AND mode<>'management'"))
    names = {0: "Unassigned", **dict(db.execute("SELECT id,name FROM device_groups"))}
    people = dict(db.execute("SELECT id,username FROM users JOIN user_roles ON id=user_id"))
    require(owner in people and set(mapping) == set(machines) and set(staff) == set(people))
    require(set(mapping.values()) | set(staff.values()) | set(private) <= names.keys())
    posts = []
    for event, title, status, author, version, shared, mask in db.execute(
            """SELECT e.id,e.short_description,e.status,a.author_id,a.version,a.shared,COALESCE(p.screens,3)
               FROM events e LEFT JOIN post_access a ON e.id=a.event_id
               LEFT JOIN post_presentation p ON e.id=p.event_id ORDER BY e.id"""):
        groups = choices.get(event, [])
        require(len(groups) == len(set(groups)) and set(groups) <= names.keys())
        require(not groups or status == "active")
        require(event not in public or shared and groups and groups[0] not in private and mask == 3)
        old = [key for key, in db.execute(
            """SELECT d.id FROM devices d JOIN post_recipients r ON r.device_id=d.id
               WHERE r.event_id=? AND r.version=? AND d.revoked_at IS NULL AND
               ((d.mode='tv' AND ? & 2) OR (d.mode='kiosk' AND ? & 1))""", (event, version, mask, mask))]
        scopes = {key if key in private else -1 for key in groups}
        posts.append(dict(id=event, text=title, active=status == "active", previous=old if status == "active" else [],
                          before_public=bool(shared and status == "active"), eligible=bool(shared and mask == 3),
                          shared=event in public, groups=groups, author=author or owner,
                          screens=[k for k, v in mapping.items() if (v if v in private else -1) in scopes],
                          editors=[u for u, v in staff.items() if u == owner or (v if v in private else -1) in scopes]))
    return dict(stamp=stamp, machines=machines, names=names, owner=owner, people=people, posts=posts,
                mapping=mapping, private=sorted(private), staff=staff)


def copy_record(db, source, user, group, *, live):
    original = db.execute("SELECT * FROM events WHERE id=? AND status='active'", (source,)).fetchone()
    require(original)
    new = db.execute("""INSERT INTO events(title,short_description,full_description,event_date,place,image_original,
                        image_kiosk,image_tv,image_thumb,status,sort_order,created_at,updated_at)
                        SELECT title,short_description,full_description,event_date,place,image_original,image_kiosk,
                        image_tv,image_thumb,?,sort_order,datetime('now'),? FROM events WHERE id=?""",
                     ("active" if live else "hidden", datetime.now(timezone.utc).isoformat(), source)).lastrowid
    for table, fields in (("event_story_slides", "position,image_original,image_kiosk,image_tv,image_thumb"),
                          ("event_story_audio", "audio_path"), ("post_presentation", "screens,mode,frames,audio_clip"),
                          ("event_tags", "tag_id")):
        db.execute(f"INSERT INTO {table}(event_id,{fields}) SELECT ?,{fields} FROM {table} WHERE event_id=?",
                   (new, source))
    feeds.write_placement(db, new, user, group, edition=feeds.value(db, f"edition.{source}"))
    return new


def normalize_tags(db):
    seen = {}
    replacements = {}
    for key, name in db.execute("SELECT id,name FROM tags ORDER BY id").fetchall():
        result = seen.setdefault(name.strip().casefold(), key)
        if result != key:
            replacements[key] = result
            db.execute("INSERT OR IGNORE INTO event_tags SELECT event_id,? FROM event_tags WHERE tag_id=?", (result, key))
            db.execute("DELETE FROM tags WHERE id=?", (key,))
    if replacements:
        for owner, post, payload in db.execute("SELECT owner_id,post_id,payload FROM post_drafts").fetchall():
            data = json.loads(payload)
            data["tags"] = list(dict.fromkeys(replacements.get(item, item) for item in data["tags"]))
            db.execute("UPDATE post_drafts SET payload=? WHERE owner_id=? AND post_id=?", (json.dumps(data), owner, post))


def activate(db, plan, owner, backup_stamp, compatible, *, checkpoint=lambda: None):
    require(snapshot(db) == plan["stamp"] == backup_stamp and compatible and owner == plan["owner"])
    require(review(db, plan["mapping"], {item["id"]: item["groups"] for item in plan["posts"]},
                   plan["private"], plan["staff"], {item["id"] for item in plan["posts"] if item["shared"]}) == plan)
    db.execute("DELETE FROM device_group_members")
    db.execute("DELETE FROM device_grants")
    db.execute("DELETE FROM delivery_receipts")
    db.execute("DELETE FROM post_recipients")
    db.execute("UPDATE user_roles SET role='staff' WHERE user_id<>?", (owner,))
    db.execute("DELETE FROM admin_sessions")
    feeds.initialize(db)
    db.execute("INSERT OR REPLACE INTO settings VALUES ('local_admin_id',?,datetime('now'))", (str(owner),))
    for key in plan["private"]:
        feeds.put(db, f"closed.{key}", 1)
    for key, group in plan["mapping"].items():
        feeds.move_screen(db, key, group)
    for key, group in plan["staff"].items():
        feeds.put(db, f"work.{key}", group)
    checkpoint()
    for item in plan["posts"]:
        key, targets = item["id"], item["groups"]
        if not targets:
            db.execute("UPDATE events SET status='hidden' WHERE id=?", (key,))
        feeds.write_placement(db, key, item["author"], targets[0] if targets else 0, public=item["shared"])
        db.execute("UPDATE post_presentation SET screens=3 WHERE event_id=?", (key,))
        for group in targets[1:]:
            copy_record(db, key, owner, group, live=True)
    normalize_tags(db)
    increase_content_version(db)
