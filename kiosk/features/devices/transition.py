from kiosk.database import increase_content_version
from kiosk.features.api.routes import content_version
from kiosk.features.devices.management import approved_management
from kiosk.features.devices.visibility import access_mode, proposed_access
from kiosk.updates.storage import require


def access_review(database, client):
    require(database.in_transaction, "transaction_required")
    manager = database.execute("SELECT id FROM devices WHERE public_key=?", (client.public_key,)).fetchone()
    require(manager and client.profile and client.profile["device_id"] == manager[0]
            and approved_management(database, manager[0]), "management_denied")
    mode = access_mode(database)
    require(mode in ("legacy", "targeted", "restricted"), "invalid_access_mode")
    devices = [dict(row) for row in database.execute(
        """SELECT id, name, mode FROM devices WHERE revoked_at IS NULL
           AND mode IN ('tv', 'kiosk') ORDER BY id"""
    )]
    mapped = {row[0] for row in database.execute("SELECT event_id FROM post_access")}
    posts = proposed_access(database)
    for post in posts:
        post["mapped"] = post["id"] in mapped
        post["recipients"] = [device["id"] for device in devices
                              if not post["mapped"] and device["mode"] in post["public_screens"]]
    return {"mode": mode, "posts": posts, "devices": devices, "manager": manager[0],
            "version": content_version(database)}


def restrict_access(database, client, owner, expected):
    review = access_review(database, client)
    require(review["mode"] != "restricted" and review == expected, "access_changed")
    for item in review["posts"]:
        if item["mapped"]:
            continue
        database.execute("INSERT INTO post_access VALUES (?,?,?,1)",
                         (item["id"], owner, int(bool(item["public_screens"]))))
        database.executemany("INSERT INTO post_recipients VALUES (?,1,?)",
                             [(item["id"], device) for device in item["recipients"]])
    database.execute("INSERT OR REPLACE INTO settings VALUES ('access_mode','restricted',datetime('now'))")
    database.execute("DELETE FROM admin_sessions")
    increase_content_version(database)
