import hashlib
import json
import time

from kiosk.features.devices import feeds


def signature(db, device, posts, screen):
    retry = db.execute("SELECT value FROM settings WHERE key=?", ("device_retry." + device,)).fetchone()
    return hashlib.sha256(repr((screen, posts, feeds.display(db, device), feeds.value(db, "moved." + device),
                                retry[0] if retry else 0,
                                feeds.value(db, "tags"), feeds.value(db, "visibility"))).encode()).hexdigest()


def statuses(db, event=None, staff=None):
    rows = db.execute("""SELECT d.id,d.name,d.platform,d.mode,d.volume,d.language,s.value,r.value AS expected
                         FROM devices d LEFT JOIN settings s ON s.key='device_status.' || d.id
                         LEFT JOIN settings r ON r.key='device_sync.' || d.id
                         WHERE d.mode IN ('kiosk','tv') AND d.revoked_at IS NULL ORDER BY d.name,d.id""")
    now = int(time.time())
    scopes = {}
    groups = {item["id"]: item for item in feeds.groups(db)}
    for row in rows:
        item = dict(row)
        key = item["id"]
        group = feeds.display(db, key)
        scope = feeds.audience(db, group)
        if scope not in scopes:
            scopes[scope] = feeds.feed(db, key)
        posts = scopes[scope]
        if event and event not in dict(posts):
            continue
        status = json.loads(item.pop("value") or "{}")
        expected = int((item.pop("expected") or "0:").split(":")[0])
        stamp = signature(db, key, posts, item["mode"])
        current = bool(expected and status.get("applied") == expected and status.get("current")
                       and status.get("feed") == stamp)
        last = status.get("contact")
        if not current or staff and status.get("post") != event:
            status["post"] = None
        item.update(status)
        item.update(current=current, online=last is not None and 0 <= now-last < 120,
                    applied_at=last if current else None, group=groups[group], posts=posts,
                    expected=expected if feeds.value(db, "expected." + key) == stamp else None,
                    application=feeds.value(db,"app." + key))
        yield item


def totals(db, author=None, event=None, waiting_device=None):
    result = {}
    for key, version in db.execute("""SELECT event_id,version FROM post_access JOIN events ON id=event_id
                                     WHERE status='active' AND NOT EXISTS (SELECT 1 FROM settings WHERE key='axis.frozen.' || id)
                                     AND NOT EXISTS (SELECT 1 FROM settings WHERE key='axis.detached.' || id AND value='1') AND (? IS NULL OR id=?)""", (event,event)):
        if author is None or feeds.permissions(db, author, key)[1]:
            result[key] = dict(event_id=key,version=version,selected=0,applied=0)
    for screen in statuses(db, event, author):
        for key, version in screen["posts"]:
            if key in result:
                item = result[key]
                item["selected"] += 1
                item["applied"] += int(screen["current"])
                if screen["id"] == waiting_device and not screen["current"]:
                    item["first_playback"] = 1
    return result
