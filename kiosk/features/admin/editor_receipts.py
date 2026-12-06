import json
import re
from datetime import datetime, timedelta, timezone


OPERATION = re.compile(r"[0-9a-f]{32}")
PREFIX = "editor-operation:"
RETENTION = timedelta(days=30)


def receipt_key(owner, operation):
    return f"{PREFIX}{owner}:{operation}"


def receipt(database, owner, operation):
    if not OPERATION.fullmatch(operation):
        return None
    row = database.execute("SELECT value FROM settings WHERE key = ?", (receipt_key(owner, operation),)).fetchone()
    return json.loads(row["value"]) if row else None


def record(database, operation, owner, kind, post_id, result, revision, base_version):
    if operation:
        now = datetime.now(timezone.utc)
        database.execute(
            "DELETE FROM settings WHERE key BETWEEN ? AND ? AND updated_at < ?",
            (PREFIX, PREFIX + "~", (now - RETENTION).isoformat()),
        )
        database.execute("INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)", (
            receipt_key(owner, operation),
            json.dumps(dict(kind=kind, post=post_id, result=result, revision=revision, baseVersion=base_version)),
            now.isoformat(),
        ))
