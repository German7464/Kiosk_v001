import hashlib
import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import timedelta


RETENTION = timedelta(days=30)
MAX_CASES = 3000
MAX_RECEIPTS = 12000
MAX_DISPLAYS = 192
MAX_STORE_PAGES = 8192
RELATED_LIMIT = 6
REPORT_EXCLUSIONS = {"display_update_failed"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
    id INTEGER PRIMARY KEY,
    happened TEXT NOT NULL,
    record TEXT NOT NULL,
    related TEXT NOT NULL,
    recovered TEXT,
    receipt TEXT UNIQUE
);
CREATE INDEX IF NOT EXISTS cases_time ON cases(happened);
CREATE TABLE IF NOT EXISTS receipts (
    device TEXT NOT NULL,
    event_id TEXT NOT NULL,
    received TEXT NOT NULL,
    PRIMARY KEY (device, event_id)
);
CREATE INDEX IF NOT EXISTS receipts_time ON receipts(received);
CREATE TABLE IF NOT EXISTS displays (
    device TEXT PRIMARY KEY,
    screen TEXT NOT NULL,
    seen TEXT NOT NULL,
    view TEXT
);
"""


def report_key(record):
    fields = ("component", "device", "screen", "event", "reason", "code", "location")
    signature = {name: record[name] for name in fields if name in record}
    return hashlib.sha256(json.dumps(signature, sort_keys=True).encode("ascii")).hexdigest()[:32]


def stamp(value):
    return value.isoformat(timespec="milliseconds")


class ReportStore:
    def __init__(self, directory):
        self.path = directory / "reports.sqlite"

    @contextmanager
    def write(self, now):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=0.15)) as db:
            db.execute(f"PRAGMA max_page_count = {MAX_STORE_PAGES}")
            db.executescript(SCHEMA)
            with db:
                db.execute("BEGIN IMMEDIATE")
                cutoff = stamp(now - RETENTION)
                db.execute("DELETE FROM cases WHERE happened < ?", (cutoff,))
                db.execute("DELETE FROM receipts WHERE received < ?", (cutoff,))
                db.execute("DELETE FROM displays WHERE seen < ?", (cutoff,))
                yield db

    def add_case(self, db, record, related, receipt=None):
        db.execute(
            "INSERT INTO cases(happened, record, related, receipt) VALUES (?, ?, ?, ?)",
            (record["time"], json.dumps(record), json.dumps(related[-RELATED_LIMIT:]), receipt),
        )
        db.execute(
            "DELETE FROM cases WHERE id IN (SELECT id FROM cases ORDER BY happened DESC, id DESC LIMIT -1 OFFSET ?)",
            (MAX_CASES,),
        )

    def recover(self, db, record, events, scope):
        placeholders = ",".join("?" for _ in events)
        clauses = ["recovered IS NULL", "happened <= ?", f"json_extract(record, '$.event') IN ({placeholders})"]
        values = [record["time"], *events]
        for field in ("component", "device", "operation"):
            if field in scope:
                clauses.append(f"json_extract(record, '$.{field}') = ?")
                values.append(scope[field])
        db.execute("UPDATE cases SET recovered = ? WHERE " + " AND ".join(clauses), (record["time"], *values))

    def remember_receipt(self, db, device, event_id, received):
        if not db.execute("INSERT OR IGNORE INTO receipts VALUES (?, ?, ?)", (device, event_id, received)).rowcount:
            return False
        db.execute(
            "DELETE FROM receipts WHERE rowid IN (SELECT rowid FROM receipts ORDER BY received DESC, rowid DESC LIMIT -1 OFFSET ?)",
            (MAX_RECEIPTS,),
        )
        return True

    def remember_display(self, db, record, event_id, received, is_state):
        device = record["device"]
        screen = record["screen"]
        row = db.execute("SELECT screen FROM displays WHERE device = ?", (device,)).fetchone()
        if row and row[0] != screen:
            return False
        if event_id is not None:
            if db.execute("SELECT 1 FROM cases WHERE receipt = ?", (device + ":" + event_id,)).fetchone():
                return False
            if not self.remember_receipt(db, device, event_id, received):
                return False
        view = json.dumps(record.get("view")) if is_state else None
        db.execute(
            """INSERT INTO displays VALUES (?, ?, ?, ?)
               ON CONFLICT(device) DO UPDATE SET seen = excluded.seen,
               view = COALESCE(excluded.view, displays.view)""",
            (device, screen, received, view),
        )
        db.execute(
            "DELETE FROM displays WHERE device IN (SELECT device FROM displays ORDER BY seen DESC, device LIMIT -1 OFFSET ?)",
            (MAX_DISPLAYS,),
        )
        return True

    def read(self, now, include_cases=True):
        try:
            self.path.stat()
        except FileNotFoundError:
            return [], []
        cutoff = stamp(now - RETENTION)
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.3)) as db:
            db.execute("BEGIN")
            cases = db.execute(
                """SELECT record, related, recovered FROM cases WHERE happened >= ?
                   ORDER BY happened DESC, id DESC LIMIT ?""",
                (cutoff, MAX_CASES),
            ).fetchall() if include_cases else []
            displays = db.execute(
                "SELECT device, screen, seen, view FROM displays WHERE seen >= ? ORDER BY seen DESC LIMIT ?",
                (cutoff, MAX_DISPLAYS),
            ).fetchall()
        return cases, displays
