import json

from kiosk.features.devices import feeds, group_delivery
import time
from datetime import datetime, timezone

from kiosk.display_cache.manifest import MAX_GENERATION, MAX_SET, positive


REPORT_KEYS = {"applied", "post", "free", "received", "total", "error"}
ERRORS = {
    "low_space", "download_failed", "verification_failed", "render_failed",
    "storage_failed", "incompatible", "wrong_server", "offline",
}
OFFLINE_SECONDS = 120


def valid_report(report):
    return (
        isinstance(report, dict) and report.keys() == REPORT_KEYS
        and all(report[key] is None or positive(report[key]) for key in ("applied", "post"))
        and all(type(report[key]) is int for key in ("free", "received", "total"))
        and 0 <= report["free"] <= MAX_GENERATION and 0 <= report["received"] <= report["total"] <= MAX_SET
        and (report["error"] is None or isinstance(report["error"], str) and report["error"] in ERRORS)
    )


def record_report(database, device_id, scope, report, generation, *, current):
    if report is None:
        return
    now = int(time.time())
    matched = (current and generation is not None and report["applied"] == generation
               and not report["error"] and report["received"] == report["total"])
    current_post = report["post"] if matched and report["post"] in dict(scope.posts) else None
    matched = matched and current_post == report["post"]
    if matched and scope.mode not in ("legacy", feeds.MODEL):
        database.executemany(
            """INSERT INTO delivery_receipts (event_id,version,device_id,applied_at) VALUES (?,?,?,?)
               ON CONFLICT(event_id,version,device_id) DO NOTHING""",
            ((event, version, device_id, now) for event, version in scope.posts),
        )
    status = {**report, "post": current_post, "contact": now, "current": bool(matched)}
    if scope.mode == feeds.MODEL and matched:
        status["feed"] = group_delivery.signature(database, device_id, scope.posts, scope.screen)
    database.execute(
        """INSERT INTO settings (key,value,updated_at) VALUES (?,?,?)
           ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at""",
        ("device_status." + device_id, json.dumps(status, separators=(",", ":")),
         datetime.fromtimestamp(now, timezone.utc).isoformat()),
    )


def delivery_totals(database, *, author=None, event=None, waiting_device=None):
    if feeds.enabled(database):
        return group_delivery.totals(database, author, event, waiting_device)
    match = " AND a.event_id=?" if event is not None else ""
    params = (author, author, author, author) + ((event,) if event is not None else ())
    pending = ""
    if waiting_device:
        pending = ", COUNT(CASE WHEN r.device_id=? AND receipt.applied_at IS NULL THEN 1 END) AS first_playback"
        params = (waiting_device, *params)
    rows = database.execute(
        """SELECT a.event_id, a.version, COUNT(r.device_id) AS selected, COUNT(receipt.applied_at) AS applied""" + pending + """
           FROM post_access a JOIN events AS e ON e.id=a.event_id
           LEFT JOIN post_presentation p ON p.event_id=e.id
           LEFT JOIN post_recipients r ON r.event_id=e.id AND r.version=a.version AND EXISTS (
               SELECT 1 FROM devices d WHERE d.id=r.device_id AND d.revoked_at IS NULL
                   AND ((d.mode='kiosk' AND COALESCE(p.screens,3) & 1) OR (d.mode='tv' AND COALESCE(p.screens,3) & 2))
                   AND (? IS NULL OR EXISTS (SELECT 1 FROM device_grants WHERE user_id=? AND device_id=d.id))
           )
           LEFT JOIN delivery_receipts receipt ON receipt.event_id=r.event_id AND receipt.version=r.version
               AND receipt.device_id=r.device_id
           WHERE e.status='active' AND (? IS NULL OR a.author_id=?)""" + match + " GROUP BY a.event_id",
        params,
    )
    return {row["event_id"]: dict(row) for row in rows}


def screen_statuses(database, *, staff=None, event=None):
    if feeds.enabled(database):
        return list(group_delivery.statuses(database, event, staff))
    rows = database.execute(
        """SELECT d.id,d.name,d.platform,d.mode,s.value,r.event_id,receipt.applied_at
           FROM devices d
           LEFT JOIN settings s ON s.key='device_status.' || d.id
           LEFT JOIN post_access a ON a.event_id=?
           LEFT JOIN post_presentation p ON p.event_id=a.event_id
           LEFT JOIN post_recipients r ON r.device_id=d.id AND r.event_id=a.event_id AND r.version=a.version AND
              ((d.mode='kiosk' AND COALESCE(p.screens,3) & 1) OR (d.mode='tv' AND COALESCE(p.screens,3) & 2))
           LEFT JOIN delivery_receipts receipt ON receipt.event_id=r.event_id AND receipt.version=r.version
               AND receipt.device_id=r.device_id
           WHERE d.mode IN ('kiosk','tv') AND d.revoked_at IS NULL AND (? IS NULL OR r.event_id IS NOT NULL)
              AND (? IS NULL OR EXISTS (SELECT 1 FROM device_grants WHERE user_id=? AND device_id=d.id))
           ORDER BY d.name,d.id""", (event, event, staff, staff),
    )
    now = int(time.time())
    devices = []
    for row in rows:
        device = dict(row)
        raw = device.pop("value")
        status = json.loads(raw) if raw else {}
        last = status.get("contact")
        online = last is not None and 0 <= now - last < OFFLINE_SECONDS
        if staff is not None and status.get("post") is not None and not database.execute(
            "SELECT 1 FROM post_access WHERE event_id=? AND author_id=?", (status["post"], staff),
        ).fetchone():
            status["post"] = None
        devices.append({**device, **status, "online": online})
    return devices
