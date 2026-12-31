import json

from kiosk.core.appearance import BUILTINS, normalize_palette
from kiosk.features.devices import feeds
from kiosk.features.devices.recipients import SelectionError
from kiosk.features.devices.registration import device_settings


def defaults(db, group):
    return json.loads(feeds.value(db, f"defaults.{group}", '{}')) or {
        "mode": "tv", "language": "ru", "volume": 75, "theme": ""}


def theme(db, identifier):
    if not identifier:
        return ""
    if identifier in BUILTINS:
        return identifier
    row = db.execute("SELECT palette FROM appearance_themes WHERE id=?", (identifier,)).fetchone()
    if not row:
        raise SelectionError()
    normalize_palette(json.loads(row[0]))
    return identifier


def palette(db, identifier):
    if identifier in BUILTINS:
        return BUILTINS[identifier]
    if identifier:
        row = db.execute("SELECT palette FROM appearance_themes WHERE id=?", (identifier,)).fetchone()
        if row:
            return normalize_palette(json.loads(row[0]))


def theme_for(db, device):
    return feeds.value(db, "theme." + device) or defaults(db, feeds.display(db, device))["theme"]


def apply_defaults(db, device, group):
    if feeds.value(db, "inherit." + device) == "1":
        settings = defaults(db, group)
        db.execute("UPDATE devices SET mode=?,language=?,volume=? WHERE id=?",
                   (settings["mode"], settings["language"], settings["volume"], device))


def save_defaults(db, group, form):
    feeds.check_group(db, group)
    values = device_settings("Group", form.get("mode"), form.get("language"), form.get("volume", type=int))
    del values["name"]
    values["theme"] = theme(db, form.get("theme"))
    feeds.put(db, f"defaults.{group}", json.dumps(values))
    for device, in db.execute("""SELECT device_id FROM device_group_members JOIN devices ON devices.id=device_id
                                 WHERE group_id=? AND revoked_at IS NULL""", (group,)).fetchall():
        apply_defaults(db, device, group)


def save_device(db, device, form):
    feeds.put(db, "theme." + device, theme(db, form.get("theme")))
    feeds.put(db, "inherit." + device, int(form.get("inherit") == "yes"))
    apply_defaults(db, device, feeds.display(db, device))
