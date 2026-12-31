from dataclasses import dataclass

from kiosk.display_cache.manifest import positive
from kiosk.features.devices.management import approved_management
from kiosk.updates.storage import HEX, valid_id


class SelectionError(ValueError):
    def __init__(self, code="recipients", status=403):
        self.code = code
        self.status = status
        super().__init__(code)


@dataclass(frozen=True)
class Actor:
    user: int
    device: str
    role: str
    session_id: str

    def check(self, database, *, admin=False):
        from kiosk.features.devices import feeds

        if feeds.enabled(database):
            from kiosk.features.admin.personal import state

            if state(database, self.session_id, self.user, self.device) != "active":
                raise SelectionError()
        if (not approved_management(database, self.device) or admin and self.role != "admin"
                or not database.execute(
                    """SELECT 1 FROM user_roles r JOIN admin_sessions s ON r.user_id=s.user_id
                       JOIN settings ON key='access_mode' AND value='restricted'
                       WHERE s.id=? AND r.user_id=? AND r.role=?""", (self.session_id, self.user, self.role),
                ).fetchone()):
            raise SelectionError()


def allowed_screens(database, actor):
    return [dict(row) for row in database.execute(
        """SELECT d.id,d.name,d.mode,d.platform,g.user_id IS NOT NULL AS assigned
           FROM devices d LEFT JOIN device_grants g ON g.device_id=d.id AND g.user_id=?
           WHERE d.revoked_at IS NULL AND d.mode IN ('kiosk','tv') AND (? OR g.device_id IS NOT NULL)
           ORDER BY d.name,d.id""", (actor.user, actor.role == "admin"),
    )]


def screen_groups(database, devices):
    allowed = {device["id"] for device in devices}
    groups = {}
    for key, name, device in database.execute(
        """SELECT g.id,g.name,m.device_id FROM device_groups g JOIN device_group_members m ON m.group_id=g.id
           ORDER BY g.name, g.id""",
    ):
        if device in allowed:
            groups.setdefault(key, {"name": name, "devices": []})["devices"].append(device)
    return list(groups.values())


def current_selection(database, actor, event_id, devices=None):
    from kiosk.features.devices import feeds

    if feeds.enabled(database):
        return feeds.selection(database, actor, event_id)
    if not event_id:
        screens = devices if devices is not None else allowed_screens(database, actor)
        return {"version": 0, "devices": [row["id"] for row in screens if row["assigned"]], "shared": False}
    row = database.execute("SELECT * FROM post_access WHERE event_id=?", (event_id,)).fetchone()
    if actor.role == "staff" and (not row or row["author_id"] != actor.user):
        raise SelectionError()
    if not row:
        return {"version": 0, "devices": [], "shared": False}
    recipients = database.execute(
        "SELECT device_id FROM post_recipients WHERE event_id=? AND version=? ORDER BY device_id",
        (event_id, row["version"]),
    )
    return {"version": row["version"], "devices": [entry[0] for entry in recipients], "shared": bool(row["shared"])}


def assigned_counts(database):
    return dict(database.execute(
        """SELECT r.device_id, COUNT(*) FROM post_recipients r
           JOIN post_access a ON a.event_id=r.event_id AND a.version=r.version
           JOIN events e ON e.id=r.event_id AND e.status='active'
           JOIN devices d ON d.id=r.device_id AND d.revoked_at IS NULL
           LEFT JOIN post_presentation p ON p.event_id=e.id
           WHERE (d.mode='kiosk' AND COALESCE(p.screens,3) & 1)
              OR (d.mode='tv' AND COALESCE(p.screens,3) & 2)
           GROUP BY r.device_id""",
    ))


def available_posts(database, device):
    return database.execute(
        """SELECT e.id, e.short_description, e.title, a.version, r.device_id IS NOT NULL AS assigned
           FROM events e JOIN post_access a ON a.event_id=e.id
           LEFT JOIN post_presentation p ON p.event_id=e.id
           JOIN devices d ON d.id=? AND d.revoked_at IS NULL
           LEFT JOIN post_recipients r ON r.event_id=e.id AND r.version=a.version AND r.device_id=d.id
           WHERE e.status='active' AND ((d.mode='kiosk' AND COALESCE(p.screens,3) & 1)
              OR (d.mode='tv' AND COALESCE(p.screens,3) & 2))
           ORDER BY e.sort_order,e.id""", (device,),
    ).fetchall()


def add_recipient(database, actor, device, selected):
    from kiosk.database import increase_content_version

    actor.check(database, admin=True)
    candidates = {f"{row['id']}.{row['version']}": row for row in available_posts(database, device)
                  if not row["assigned"]}
    if not selected or len(set(selected)) != len(selected) or not candidates.keys() >= set(selected):
        raise SelectionError("conflict", 409)
    for value in selected:
        post = candidates[value]["id"]
        selection = current_selection(database, actor, post)
        selection["devices"].append(device)
        validated_selection(selection)
        assign(database, actor, post, selection)
    increase_content_version(database)


def validated_selection(value):
    if (not isinstance(value, dict) or value.keys() != {"version", "devices", "shared"}
            or type(value["shared"]) is not bool or type(value["version"]) is not int
            or value["version"] != 0 and not positive(value["version"])
            or not isinstance(value["devices"], list) or len(value["devices"]) > 4096
            or not all(valid_id(item, HEX) for item in value["devices"])
            or len(set(value["devices"])) != len(value["devices"])):
        raise SelectionError("recipients", 400)
    return value


def authorize_send(database, actor, event_id, selection, screens):
    from kiosk.features.devices import feeds

    if feeds.enabled(database):
        feeds.validate(database, actor, event_id, selection)
        return
    actor.check(database)
    validated_selection(selection)
    original = current_selection(database, actor, event_id)
    if original["version"] != selection["version"]:
        raise SelectionError("conflict", 409)
    if selection["shared"] and actor.role != "admin":
        raise SelectionError()
    if not selection["devices"] and not selection["shared"]:
        raise SelectionError("recipients", 400)
    allowed = {item["id"] for item in allowed_screens(database, actor)
               if screens == "both" or item["mode"] == screens}
    if not allowed.issuperset(selection["devices"]):
        raise SelectionError()


def assign(database, actor, event_id, selection):
    from kiosk.features.devices import feeds

    if feeds.enabled(database):
        feeds.write_placement(database, event_id, actor.user, selection["group"], public=selection["shared"])
        return
    version = selection["version"] + 1
    database.execute(
        """INSERT INTO post_access(event_id,author_id,shared,version) VALUES (?,?,?,?)
           ON CONFLICT(event_id) DO UPDATE SET shared=excluded.shared,version=excluded.version""",
        (event_id, actor.user, int(selection["shared"]), version),
    )
    database.executemany("INSERT INTO post_recipients(event_id,version,device_id) VALUES (?,?,?)",
                         ((event_id, version, device) for device in selection["devices"]))
