import io
import json
from pathlib import Path

from flask import abort, request, send_file
from PIL import Image, ImageColor, ImageDraw

from kiosk.database import get_database


CONFIRMED = {"apply", "second", "sequence", "duration", "sound", "loop", "change", "assign", "order", "revise", "verify"}
TAG = "Expo"
LANGUAGES = {"ru": 0, "en": 1, "de": 2}


def labels(language):
    entries = {
        "portrait": ("Взять портрет", "Use portrait", "Hochformat nehmen"),
        "track": ("Взять мелодию", "Use sample tune", "Beispielmelodie"),
        "valid": ("Измените значение и дождитесь сохранения.", "Change the value and wait for the save.",
                  "Wert ändern und auf die Speicherung warten."),
        "confirmOrder": ("Какая запись теперь выше?", "Which post is first now?", "Welcher Beitrag steht jetzt oben?"),
        "original": ("Моя запись", "My post", "Mein Beitrag"),
        "checkOrder": ("Сверьте номера порядка. Меньший номер выше.", "The smaller order number comes first.",
                       "Die kleinere Nummer steht weiter oben."),
        "waiting": ("Дождитесь сохранения изменений.", "Wait for the changes to save.", "Speicherung abwarten."),
        "filter": ("Введите Expo, чтобы остался один тег.", "Enter Expo to leave just one tag.",
                   "Expo eingeben, bis nur ein Tag übrig bleibt."),
        "revised": ("Порядок уже изменён. Проверьте результат в списке.", "Order already changed. Check the list.",
                    "Reihenfolge bereits geändert. Liste prüfen."),
    }
    return {key: values[LANGUAGES.get(language, 1)] for key, values in entries.items()}


def sample(resource):
    if resource == "sample-audio":
        return send_file(Path(__file__).with_name("three_notes.mp3"), mimetype="audio/mpeg")
    themes = {
        "sample-portrait": ("#67bcbc", "#f7e29b", "#fff4d5", "#6f91a3", "#135766", "#10293d"),
        "sample-poster": ("#444589", "#e6928d", "#ffd38e", "#8b5182", "#342c65", "#171937"),
        "sample-landscape": ("#88abcc", "#ffd9bc", "#fff0bc", "#769bb4", "#345576", "#142f48"),
    }
    if resource not in themes:
        abort(404)
    top, bottom, sun, far, near, ink = themes[resource]
    width, height = (1440, 960) if resource == "sample-landscape" else (1080, 1440)
    image = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(image)
    start, end = ImageColor.getrgb(top), ImageColor.getrgb(bottom)
    for y in range(height):
        factor = min(1, y / height * 1.65)
        draw.line((0, y, width, y), fill=tuple(round(a + (b - a) * factor) for a, b in zip(start, end)))
    x, y = round(width * .62), round(height * .32)
    draw.ellipse((x - 146, y - 146, x + 146, y + 146), fill=sun)
    for color, ridge in (
        (far, ((0, .44), (.13, .33), (.31, .48), (.56, .38), (.75, .51), (1, .34))),
        (near, ((0, .55), (.23, .42), (.52, .57), (.79, .46), (1, .56))),
        (ink, ((0, .66), (.16, .6), (.36, .65), (.6, .63), (.81, .59), (1, .5))),
    ):
        draw.polygon([(round(width * a), round(height * b)) for a, b in ridge] + [(width, height), (0, height)], color)
    for i in range(19):
        x = round(width * (.51 + i % 3 / 60))
        y = round(height * (.69 + i * .013))
        pad = (23 + i * 6) * (.8 if i % 2 else 1)
        draw.rounded_rectangle((x - pad, y, x + pad, y + 5), radius=3, fill=bottom if i < 10 else near)
    for x, y, size in ((.17, .24, 36), (.29, .20, 25), (.25, .28, 19)):
        x, y = round(width * x), round(height * y)
        draw.line(((x - size, y), (x, y + size // 3), (x + size, y)), fill=ink, width=5, joint="curve")
    output = io.BytesIO()
    image.save(output, "JPEG", quality=89, optimize=True)
    output.seek(0)
    return send_file(output, mimetype="image/jpeg")


def save(db, actor, run):
    db.execute("UPDATE settings SET value=? WHERE key=?", (json.dumps(actor), "exercise." + run["id"]))


def comparison(db, actor, run, course_labels):
    with db:
        post = db.execute("""SELECT a.event_id,e.sort_order FROM post_access a JOIN events e ON e.id=a.event_id
            WHERE a.author_id=? AND a.event_id!=? ORDER BY a.event_id DESC LIMIT 1""",
            (actor["owner"], actor.get("comparison", 0))).fetchone()
        if not post or post["event_id"] == actor.get("editable"):
            return
        title = course_labels["events"]
        actor["editable"] = post["event_id"]
        if actor.get("comparison"):
            db.execute("""UPDATE events SET sort_order=? WHERE id=? AND status='hidden' AND id IN (
                SELECT event_id FROM post_access WHERE author_id=?)""",
                (post["sort_order"] + 1, actor["comparison"], actor["owner"]))
        else:
            actor["comparison"] = db.execute("""INSERT INTO events
                (title, short_description, sort_order, status, created_at, updated_at)
                VALUES (?, ?, ?, 'hidden', datetime('now'), datetime('now'))""",
                (title, title, post["sort_order"] + 1)).lastrowid
            db.execute("INSERT INTO post_access VALUES (?,?,0,1)", (actor["comparison"], actor["owner"]))
        db.execute("INSERT OR IGNORE INTO tags VALUES (NULL,?,datetime('now'),datetime('now'))", (TAG,))
        save(db, actor, run)


def ordered(db, actor):
    if not actor.get("comparison"):
        return False
    rows = db.execute("""SELECT e.id FROM events e JOIN post_access a ON e.id=a.event_id
        WHERE a.author_id=? AND e.id IN (?,?) ORDER BY e.sort_order, e.event_date, e.id""",
        (actor["owner"], actor["editable"], actor["comparison"]))
    return [r[0] for r in rows] == [actor["comparison"], actor["editable"]]


def facts(db, actor, result):
    if not actor.get("comparison"):
        return {}
    if actor["editable"] != result["post"]:
        return {"comparison": actor["comparison"]}
    example = db.execute("SELECT short_description,sort_order FROM events WHERE id=?", (actor["comparison"],)).fetchone()
    if not example:
        abort(409)
    return {"comparison": actor["comparison"], "exampleTitle": example[0], "nextOrder": example[1] + 1,
            "revised": actor.get("revised") == result["post"] and ordered(db, actor)}


def snapshot(db, actor, run):
    if run["chapter"] not in ("media", "materials"):
        return {}
    post = request.view_args["post_id"]
    row = db.execute("SELECT payload FROM post_drafts WHERE owner_id=? AND post_id=?", (actor["owner"], post)).fetchone()
    return json.loads(row[0]) if row else {}


def changes(before, after):
    old = before.get("frames", [])
    new = after.get("frames", [])
    originals = {frame["source"]: frame for frame in old}
    for frame in new:
        ref = originals.get(frame["source"])
        if ref:
            if frame["crop"] != ref["crop"] or frame["rotation"] != ref["rotation"]:
                yield "apply"
            if frame["duration"] != ref["duration"]:
                yield "duration"
    sources = [frame["source"] for frame in new]
    if sources != list(originals) and sorted(sources) == sorted(originals):
        yield "sequence"
    if after.get("audio") and before.get("audio") and before["audio"]["loop"] != after["audio"]["loop"]:
        yield "loop"


def observe(db, actor, run, before):
    if run["chapter"] != "media" or request.view_args["post_id"]:
        return
    after = snapshot(db, actor, run)
    changed = set(changes(before, after))
    if changed:
        with db:
            actor["media"] = sorted(set(actor.get("media", [])) | changed)
            save(db, actor, run)


def revision(db, actor, post):
    if not post or post != actor.get("editable"):
        abort(409)
    row = db.execute("""SELECT d.payload,e.short_description FROM post_drafts d
        JOIN post_access a ON a.event_id=d.post_id AND a.author_id=d.owner_id
        JOIN events e ON e.id=d.post_id WHERE d.post_id=? AND d.owner_id=?""", (post, actor["owner"])).fetchone()
    if not row:
        abort(409)
    state = json.loads(row["payload"])
    return state, row["short_description"]


def validate_revision(db, actor, post):
    draft, _ = revision(db, actor, post)
    selection = draft["recipients"]
    if not draft["frames"] or not draft["text"] or selection["shared"] or set(selection["devices"]) != set(actor["devices"]):
        abort(403)
    if not confirmed(db, actor, "order") or actor.get("revised") == post:
        abort(409)


def published(db, actor, run):
    if run["chapter"] == "materials" and run["step"] == "revise" and request.view_args["post_id"] == actor.get("editable"):
        with db:
            actor["revised"] = actor["editable"]
            actor["revised_version"] = db.execute("SELECT version FROM post_access WHERE event_id=?",
                                                  (actor["editable"],)).fetchone()[0]
            save(db, actor, run)


def confirmed(db, actor, check):
    if check in {"revise", "verify"}:
        return bool(actor.get("editable") and actor.get("revised") == actor["editable"] and ordered(db, actor))
    if check in {"change", "assign", "order"}:
        state, text = revision(db, actor, actor.get("editable"))
        if check == "change":
            return state["text"] and state["text"] != text
        if check == "assign":
            tag = db.execute("SELECT id FROM tags WHERE name=?", (TAG,)).fetchone()
            return tag and tag[0] in state["tags"]
        row = db.execute("SELECT sort_order FROM events WHERE id=?", (actor["comparison"],)).fetchone()
        return row and state["sort"] > row[0]
    row = db.execute("SELECT payload FROM post_drafts WHERE owner_id=? AND post_id=0", (actor["owner"],)).fetchone()
    if not row:
        return False
    state = json.loads(row[0])
    if check == "second":
        return len(state["frames"]) >= 2
    if check == "sound":
        return bool(state["audio"] and state["audio"]["duration"])
    return check in actor.get("media", [])


def confirm(run, check):
    from .practice import exercise

    app, targets = exercise()
    with app.app_context():
        db = get_database()
        row = db.execute("SELECT value FROM settings WHERE key=?", ("exercise." + run["id"],)).fetchone()
        if not row:
            abort(409)
        actor = json.loads(row[0])
        if actor["lab"] != bool(targets) or targets and actor["devices"] != targets or not confirmed(db, actor, check):
            abort(409)
        return "server"
