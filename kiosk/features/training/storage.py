import hashlib
import hmac
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

from flask import abort, current_app, g, session

from kiosk.database import get_database
from kiosk.updates.storage import HEX, valid_id

from .course import CHAPTERS, position
from .journal import record_training


def practice_csrf(ticket):
    seed = session.get("csrf_token")
    if not seed or not valid_id(ticket, HEX):
        abort(403)
    return hmac.digest(seed.encode(), ("practice:" + ticket).encode(), "sha256").hex()


def directory():
    root = current_app.config.get("INSTALL_DIR")
    base = Path(root) / "store" if root else current_app.config["INSTANCE_DIR"]
    site = get_database().execute("SELECT server_id FROM site_identity").fetchone()[0]
    if not valid_id(site, HEX):
        abort(409)
    return base / "training" / site


@contextmanager
def progress():
    if not g.get("scoped") or not g.get("management_binding"):
        abort(404)
    with ledger() as db:
        yield db


@contextmanager
def ledger():
    path = directory()
    path.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path / "progress.sqlite")) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS runs (
            id TEXT PRIMARY KEY, owner INTEGER, device TEXT, ticket TEXT UNIQUE, binding TEXT,
            chapter TEXT, step TEXT, ordinal INTEGER, state TEXT, touched INTEGER, attempt INTEGER)""")
        db.execute("""CREATE TABLE IF NOT EXISTS marks (
            owner INTEGER, chapter TEXT, step TEXT, version INTEGER, result TEXT,
            PRIMARY KEY(owner, chapter, step))""")
        db.execute("CREATE TABLE IF NOT EXISTS recent (run TEXT, event TEXT, PRIMARY KEY(run,event))")
        db.execute("""CREATE TABLE IF NOT EXISTS watching (
            site TEXT, post INTEGER, version INTEGER, run TEXT, platform TEXT, attempt INTEGER,
            chapter TEXT, step TEXT, chapter_version INTEGER, PRIMARY KEY(site,post))""")
        db.execute("BEGIN IMMEDIATE")
        yield db


def watch_delivery(db, site, run, state):
    chapter, step, _ = position(run["chapter"], run["step"], run["ordinal"])
    db.execute("INSERT OR REPLACE INTO watching VALUES (?,?,?,?,?,?,?,?,?)", (
        site, state["post"], state["version"], run["id"], platform(), run["attempt"],
        chapter, step, CHAPTERS[chapter]["version"],
    ))


def observe_deliveries(site, posts):
    with ledger() as db:
        for item in posts:
            if item["selected"] != 2 or not item["applied"]:
                continue
            row = db.execute("SELECT * FROM watching WHERE site=? AND post=? AND version=?",
                             (site, item["event_id"], item["version"])).fetchone()
            if not row:
                continue
            finished = item["applied"] == item["selected"]
            recorded = record_training(
                row["run"], row["chapter"], row["step"], row["chapter_version"], row["platform"],
                "delivery", "applied" if finished else "pending", "receipt", row["attempt"],
                post=row["post"], publication_version=row["version"], applied=item["applied"], selected=2,
            )
            if recorded and finished:
                db.execute("DELETE FROM watching WHERE site=? AND post=?", (site, row["post"]))


def fingerprint():
    return hashlib.sha256((session["admin_session"] + ":" + g.management_binding[1]).encode()).hexdigest()


def platform():
    return get_database().execute("SELECT platform FROM devices WHERE id=?", (g.management_binding[0],)).fetchone()[0]


def log(run, action, result, source="ui", **fields):
    chapter, step, _ = position(run["chapter"], run["step"], run["ordinal"])
    return record_training(run["id"], chapter, step, CHAPTERS[chapter]["version"], platform(),
                           action, result, source, run["attempt"], **fields)


def marks(db):
    result = {}
    for chapter, step, version, status in db.execute(
            "SELECT chapter,step,version,result FROM marks WHERE owner=?", (g.admin_user["id"],)):
        if chapter in CHAPTERS and version == CHAPTERS[chapter]["version"] and step in CHAPTERS[chapter]["steps"]:
            result[chapter + "." + step] = status
    return result


def mark(db, chapter, step, result):
    db.execute("""INSERT INTO marks VALUES (?,?,?,?,?) ON CONFLICT(owner,chapter,step)
        DO UPDATE SET version=excluded.version, result=excluded.result WHERE
        marks.version!=excluded.version OR marks.result NOT IN ('read','done') OR excluded.result='done'""",
        (g.admin_user["id"], chapter, step, CHAPTERS[chapter]["version"], result))


def latest(db):
    return db.execute("""SELECT * FROM runs WHERE owner=? AND device=?
                       ORDER BY touched DESC,rowid DESC LIMIT 1""", (g.admin_user["id"], g.management_binding[0])).fetchone()


def last_chapter(db):
    row = db.execute("SELECT chapter FROM runs WHERE owner=? ORDER BY touched DESC,rowid DESC LIMIT 1",
                     (g.admin_user["id"],)).fetchone()
    return position(row[0])[0] if row else None


def open_run(db, chapter, resume):
    previous = latest(db) if resume else None
    if resume and not previous:
        chapter = last_chapter(db) or chapter
    ticket = secrets.token_hex(16)
    now = time.time_ns()
    if previous:
        chapter, step, index = position(previous["chapter"], previous["step"], previous["ordinal"])
        db.execute("""UPDATE runs SET ticket=?,binding=?,state='active',chapter=?,step=?,ordinal=?,touched=?
                      WHERE id=?""", (ticket, fingerprint(), chapter, step, index, now, previous["id"]))
    else:
        chapter, step, index = position(chapter)
        db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
            secrets.token_hex(8), g.admin_user["id"], g.management_binding[0], ticket, fingerprint(),
            chapter, step, index, "active", now, 1))
    row = authorized(db, ticket)
    log(row, "resume" if previous else "start", "started")
    return row


def authorized(db, ticket):
    if not valid_id(ticket, HEX):
        abort(404)
    run = db.execute("""SELECT * FROM runs WHERE owner=? AND device=? AND ticket=? AND binding=?
                      AND state='active'""", (g.admin_user["id"], g.management_binding[0], ticket, fingerprint())).fetchone()
    if not run:
        abort(410)
    return run


def update(db, row, data):
    action = data.get("action")
    chapter, step, index = position(data.get("chapter"), data.get("step"))
    event = data.get("id")
    if not valid_id(event, HEX) or data.get("chapter") != chapter or data.get("step") != step:
        abort(400)
    if action not in {"enter", "attempt", "complete", "skip_step", "skip_chapter", "skip_all", "retry",
                      "hint", "cancel", "error", "wait", "recover", "back", "contents", "exit", "finish"}:
        abort(400)
    if not db.execute("INSERT OR IGNORE INTO recent VALUES (?,?)", (row["id"], event)).rowcount:
        return {"ok": True}
    db.execute("DELETE FROM recent WHERE rowid <= (SELECT max(rowid) FROM recent)-12000")
    result = {"skip_step": "skipped", "skip_chapter": "skipped", "skip_all": "skipped", "cancel": "cancelled",
              "error": "failed", "wait": "pending", "recover": "recovered", "exit": "interrupted",
              "attempt": "started", "finish": "done"}.get(action, "shown")
    source = "ui"
    if action == "complete":
        from .practice import confirmation

        check = CHAPTERS[chapter]["steps"][step]["check"]
        source = confirmation(row, check)
        result = "read" if check == "read" else "done"
    reason = {"skipped": "skipped", "cancelled": "user", "interrupted": "user", "pending": "pending"}.get(result, "")
    if action == "error":
        reason = data.get("reason")
        if reason not in ("target", "unavailable", "offline", "permission", "timeout", "conflict"):
            reason = "invalid"
        if reason in ("target", "unavailable", "permission"):
            result = "unavailable"
    if result in ("skipped", "read", "done", "pending", "unavailable", "interrupted") and action != "finish":
        steps = CHAPTERS[chapter]["steps"] if action == "skip_chapter" else (step,)
        for item in steps:
            mark(db, chapter, item, result)
    state = action if action in ("exit", "contents", "skip_all", "finish") else "active"
    attempt = row["attempt"] + 1 if action == "retry" else row["attempt"]
    db.execute("UPDATE runs SET chapter=?,step=?,ordinal=?,state=?,touched=?,attempt=? WHERE id=?",
               (chapter, step, index, state, time.time_ns(), attempt, row["id"]))
    log({**row, "chapter": chapter, "step": step, "attempt": attempt}, action, result, source,
        reason=reason, event_id=event)
    return {"ok": True}
