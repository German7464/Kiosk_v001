from datetime import datetime, timezone
from uuid import uuid4

from kiosk.database import increase_content_version
from kiosk.features.devices.recipients import SelectionError


MODEL = "group-feeds-v1"
DEFAULT = 0


def value(db, key, default=None):
    row = db.execute("SELECT value FROM settings WHERE key=?", ("axis." + key,)).fetchone()
    return row[0] if row else default


def put(db, key, data):
    db.execute("""INSERT INTO settings VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET
                  value=excluded.value,updated_at=excluded.updated_at""",
               ("axis." + key, str(data), datetime.now(timezone.utc).isoformat()))


WORKSPACE = "group-feeds-v2"


def workspace(db):
    return value(db, "model") == WORKSPACE


def detached(db, event):
    return value(db, f"detached.{event}") == "1"


def enabled(db):
    model = value(db, "model")
    if model is not None and model not in (MODEL, WORKSPACE):
        raise SelectionError("incompatible", 503)
    return model in (MODEL, WORKSPACE)


def initialize(db):
    if not db.in_transaction or enabled(db):
        raise SelectionError()
    name = "Unassigned"
    while db.execute("SELECT 1 FROM device_groups WHERE name=?", (name,)).fetchone():
        name = "Unassigned " + uuid4().hex[:8]
    db.execute("INSERT INTO device_groups(id,name) VALUES (0,?)", (name,))
    put(db, "model", MODEL)
    put(db, "policy", uuid4().hex)


def groups(db):
    return [dict(id=key, name=name, closed=closed == "1") for key, name, closed in db.execute(
        """SELECT g.id,g.name,s.value FROM device_groups g
           LEFT JOIN settings s ON s.key='axis.closed.' || g.id ORDER BY g.id<>0,g.name"""
    )]


def check_group(db, group):
    if type(group) is not int or not 0 <= group < 2**63 or not db.execute(
            "SELECT 1 FROM device_groups WHERE id=?", (group,)).fetchone():
        raise SelectionError()
    return group


def work(db, user):
    return check_group(db, int(value(db, f"work.{user}", "0")))


def display(db, device):
    rows = db.execute("SELECT group_id FROM device_group_members WHERE device_id=?", (device,)).fetchall()
    if len(rows) != 1:
        raise SelectionError("unassigned", 409)
    return check_group(db, rows[0][0])


def closed(db, group):
    return value(db, f"closed.{group}") == "1"


def audience(db, group):
    return group if workspace(db) or closed(db, group) else -1


def role(db, user):
    row = db.execute("SELECT role FROM user_roles WHERE user_id=?", (user,)).fetchone()
    if not row or value(db, f"blocked.{user}") == "1":
        return None
    if row[0] == "admin" and (value(db, f"system.{user}") == "1" or db.execute(
            "SELECT 1 FROM settings WHERE key='local_admin_id' AND value=?", (str(user),)).fetchone()):
        return "system"
    return row[0]


def can_exit(db, user, device):
    entry = role(db, user)
    return entry in ("admin", "system") or entry == "staff" and (
        audience(db, work(db, user)) == audience(db, display(db, device))
    )


def placement(db, event):
    return check_group(db, int(value(db, f"post.{event}", "-1")))


def permissions(db, user, event):
    row = db.execute("""SELECT status,author_id FROM events JOIN post_access ON event_id=id
                        WHERE id=?""", (event,)).fetchone()
    if not row or value(db, f"frozen.{event}"):
        return False, False, False
    current = role(db, user)
    if current in ("admin", "system"):
        return True, True, True
    if not current:
        return False, False, False
    scope = audience(db, work(db, user)) == audience(db, placement(db, event))
    control = scope and row[1] == user
    live = row[0] == "active" and not detached(db, event)
    return live or control, scope and (live or control), control


def selection(db, actor, event):
    version, shared = 0, False
    group = work(db, actor.user)
    if event:
        if not permissions(db, actor.user, event)[1]:
            raise SelectionError()
        group = placement(db, event)
        version, public = db.execute("SELECT version,shared FROM post_access WHERE event_id=?", (event,)).fetchone()
        shared = bool(public and actor.role != "staff")
    return {"version": version, "group": group, "shared": shared, "policy": value(db, "policy")}


def validate(db, actor, event, data):
    actor.check(db)
    original = selection(db, actor, event)
    if (not isinstance(data, dict) or data.keys() != original.keys() or type(data["shared"]) is not bool
            or type(data["version"]) is not int or data["version"] != original["version"]
            or data["policy"] != original["policy"]):
        raise SelectionError("conflict", 409)
    group = check_group(db, data["group"])
    if (group != original["group"] and (event or actor.role == "staff")
            or data["shared"] and (actor.role == "staff" or closed(db, group))):
        raise SelectionError()
    return data


def write_placement(db, event, author, group, *, editor=None, public=False, edition=None):
    db.execute("""INSERT INTO post_access VALUES (?,?,?,1)
                  ON CONFLICT(event_id) DO UPDATE SET shared=excluded.shared,version=post_access.version+1""",
               (event, author, int(public)))
    put(db, f"post.{event}", group)
    put(db, f"editor.{event}", editor or author)
    put(db, f"edition.{event}", edition or uuid4().hex)


def feed(db, device):
    target = audience(db, display(db, device))
    return tuple(map(tuple, db.execute(
        """SELECT e.id,a.version FROM events e JOIN post_access a ON e.id=a.event_id
           JOIN settings p ON p.key='axis.post.' || e.id
           JOIN device_groups g ON g.id=p.value
           LEFT JOIN settings s ON s.key='axis.closed.' || g.id
           WHERE e.status='active' AND NOT EXISTS (SELECT 1 FROM settings WHERE key='axis.frozen.' || e.id)
             AND NOT EXISTS (SELECT 1 FROM settings WHERE key='axis.detached.' || e.id AND value='1')
             AND CASE WHEN ? OR s.value='1' THEN g.id ELSE -1 END=?
           ORDER BY e.sort_order,e.event_date,e.id""", (workspace(db), target)
    )))


def distinct(db, entries):
    editions = dict(db.execute("SELECT key,value FROM settings WHERE key GLOB 'axis.edition.*'"))
    seen = set()
    for entry in entries:
        edition = editions.get("axis.edition." + str(entry["id"]), entry["id"])
        if edition not in seen:
            seen.add(edition)
            yield entry


def move_screen(db, device, group):
    check_group(db, group)
    if not db.execute("SELECT 1 FROM devices WHERE id=? AND mode IN ('tv','kiosk') AND revoked_at IS NULL",
                      (device,)).fetchone():
        raise SelectionError()
    db.execute("DELETE FROM device_group_members WHERE device_id=?", (device,))
    db.execute("INSERT INTO device_group_members VALUES (?,?)", (group, device))
    put(db, "moved." + device, uuid4().hex)
    from kiosk.features.devices.preferences import apply_defaults

    apply_defaults(db, device, group)


def change_openness(db, targets, close):
    if workspace(db):
        raise SelectionError()
    for group in targets:
        check_group(db, group)
        put(db, f"closed.{group}", int(close))
        if close:
            for event, in db.execute("SELECT id FROM events JOIN settings ON key='axis.post.' || id WHERE value=?",
                                     (str(group),)).fetchall():
                release_browser(db, event)
            db.execute("""UPDATE post_access SET shared=0 WHERE event_id IN (
                          SELECT id FROM events JOIN settings ON key='axis.post.' || id WHERE value=?)""",
                       (str(group),))
    put(db, "policy", uuid4().hex)
    put(db, "visibility", uuid4().hex)
    increase_content_version(db)


def release_browser(db, event, retired=None):
    key = value(db, f"approved.{event}")
    if not key:
        return
    if retired is not None:
        from kiosk.features.admin.story import retire_event_story

        retire_event_story(db, db.execute("SELECT * FROM events WHERE id=?", (key,)).fetchone(), retired)
    db.execute("DELETE FROM events WHERE id=?", (key,))
    db.execute("DELETE FROM settings WHERE key=?", (f"axis.approved.{event}",))
    db.executemany("DELETE FROM settings WHERE key=?", [(f"axis.{field}.{key}",)
                   for field in ("frozen", "post", "edition", "editor")])


def pin_browser(db, event):
    from kiosk.features.devices.group_transition import copy_record

    row = db.execute("SELECT author_id FROM post_access WHERE event_id=? AND shared=1", (event,)).fetchone()
    if not row or value(db, f"approved.{event}"):
        return
    key = copy_record(db, event, row[0], placement(db, event), live=True)
    db.execute("UPDATE post_access SET shared=1 WHERE event_id=?", (key,))
    put(db, f"frozen.{key}", event)
    put(db, f"approved.{event}", key)
