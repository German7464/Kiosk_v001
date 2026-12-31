import hashlib
import secrets
from datetime import datetime, timezone
from uuid import uuid4

from werkzeug.security import generate_password_hash

from kiosk.core.credentials import USERNAME_PATTERN, local_admin, validate_password
from kiosk.features.devices import feeds
from kiosk.features.devices.recipients import SelectionError
from kiosk.features.devices.registration import display_name


def check(ok):
    if not ok:
        raise SelectionError()


def passphrase(db, language):
    from kiosk.device_transport.permissions import WORDS

    words = WORDS.get(language, WORDS["en"]).split()
    while True:
        phrase = "-".join(secrets.choice(words) + str(secrets.randbelow(100)).zfill(2) for _ in range(6))
        key = "phrase." + hashlib.sha256(phrase.encode()).hexdigest()
        if not feeds.value(db, key):
            feeds.put(db, key, 1)
            return phrase


def audience_summary(db, groups, screens, accounts):
    from collections import Counter

    displays = Counter(screen["group"]["id"] for screen in screens)
    editors = Counter(person["group"] for person in accounts if person["role"] == "staff" and not person["blocked"])
    editions = {group["id"]: set() for group in groups}
    for key, edition in db.execute("""SELECT p.value,v.value FROM events e
            JOIN settings p ON p.key='axis.post.' || e.id
            JOIN settings v ON v.key='axis.edition.' || e.id
            WHERE e.status='active' AND NOT EXISTS (SELECT 1 FROM settings WHERE key='axis.frozen.' || e.id
                OR (key='axis.detached.' || e.id AND value='1'))"""):
        editions[int(key)].add(edition)
    shared = {group["id"] for group in groups if not group["closed"]}
    def count(keys):
        return dict(screens=sum(displays[key] for key in keys), staff=sum(editors[key] for key in keys),
                    posts=len(set().union(*(editions[key] for key in keys))))
    if feeds.workspace(db):
        for group in groups:
            group["own"] = group["current"] = count({group["id"]})
        return count(editions)
    common = count(shared)
    for group in groups:
        key = group["id"]
        group["own"] = count({key})
        group["current"] = group["own"] if group["closed"] else common
        group["joined"] = count(shared | {key}) if group["closed"] else common
        group["remaining"] = count(shared - {key})
    return count(editions)


def directory(db, actor):
    current = feeds.role(db, actor.user)
    return [dict(id=user, username=name, role=feeds.role(db,user) or (
                "system" if feeds.value(db, f"system.{user}") == "1" else role),
                blocked=feeds.value(db, f"blocked.{user}") == "1", group=feeds.work(db,user))
            for user, name, role in db.execute("""SELECT id,username,role FROM users JOIN user_roles
                                                  ON user_id=id ORDER BY username""")
            if current == "system" or role == "staff"]


def account(db, actor, form):
    actor.check(db, admin=True)
    action = form.get("action")
    system = feeds.role(db, actor.user) == "system"
    user = form.get("user_id", type=int)
    existing = None if action == "create" else next((p for p in directory(db,actor) if p["id"] == user), None)
    if action != "create":
        check(existing and (system or existing["role"] == "staff"))
    username = form.get("username", "").strip()
    password = form.get("password", "")
    stamp = datetime.now(timezone.utc).isoformat()
    role = form.get("role", "staff") if action in ("create", "edit_account") else existing["role"]
    check(role in ("admin", "system", "staff") and (role == "staff" or system))
    if existing and existing["role"] == "system" and (role != "system" or action in ("block","delete_account")):
        successor = form.get("successor", type=int)
        others = [p["id"] for p in directory(db,actor) if p["role"] == "system" and p["id"] != user and not p["blocked"]]
        check(others)
        if user == local_admin(db)["id"]:
            check(successor in others)
            db.execute("UPDATE settings SET value=?,updated_at=? WHERE key='local_admin_id'", (str(successor), stamp))
    if action in ("create", "edit_account"):
        group = feeds.check_group(db, form.get("group", type=int))
        check(USERNAME_PATTERN.fullmatch(username) and not db.execute(
            "SELECT 1 FROM users WHERE username=? COLLATE NOCASE AND id<>?", (username, user if existing else -1)
        ).fetchone())
        if password or not existing:
            validate_password(password)
            digest = generate_password_hash(password)
        if not existing:
            user = db.execute("INSERT INTO users(username,password_hash,created_at,updated_at) VALUES (?,?,?,?)",
                              (username, digest, stamp, stamp)).lastrowid
        else:
            db.execute("UPDATE users SET username=?,updated_at=? WHERE id=?", (username, stamp, user))
            if password:
                db.execute("UPDATE users SET password_hash=? WHERE id=?", (digest, user))
        db.execute("""INSERT INTO user_roles VALUES (?,?) ON CONFLICT(user_id) DO UPDATE SET role=excluded.role""",
                   (user, "staff" if role == "staff" else "admin"))
        feeds.put(db, f"system.{user}", int(role == "system"))
        feeds.put(db, f"work.{user}", group)
    elif action == "delete_account":
        db.execute("DELETE FROM user_roles WHERE user_id=?", (user,))
        db.execute("UPDATE users SET username=?,password_hash='',updated_at=? WHERE id=?",
                   ("removed:" + uuid4().hex, stamp, user))
    elif action in ("block","unblock"):
        feeds.put(db, f"system.{user}", int(role == "system"))
        feeds.put(db, f"blocked.{user}", int(action == "block"))
    else:
        raise SelectionError()
    if existing and (action != "edit_account" or password or username != existing["username"] or role != existing["role"]):
        db.execute("DELETE FROM admin_sessions WHERE user_id=?", (user,))
    feeds.put(db, "policy", uuid4().hex)


def change_group(db, actor, form):
    actor.check(db, admin=True)
    action = form["action"]
    key = form.get("group", type=int)
    if action == "group":
        db.execute("INSERT INTO device_groups(name) VALUES (?)", (display_name(form.get("name")),))
    elif action == "rename":
        check(feeds.check_group(db, key) != 0)
        db.execute("UPDATE device_groups SET name=? WHERE id=?", (display_name(form.get("name")), key))
    elif action == "move_screen":
        feeds.move_screen(db, form.get("device_id"), key)
    elif action in ("open", "close"):
        keys = [g["id"] for g in feeds.groups(db)] if form.get("group") == "all" else [feeds.check_group(db, key)]
        feeds.change_openness(db, keys, action == "close")
    else:
        raise SelectionError()
