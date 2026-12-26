from flask import abort, g, render_template, request, url_for
from werkzeug.exceptions import HTTPException

from kiosk.core.i18n import translate
from kiosk.features.api.pages import system_settings

from . import appearance, editor_lessons, scenarios
from .course import CHAPTERS, catalogue
from .storage import (
    authorized, last_chapter, latest, log, marks, open_run, preference_key, preferences, progress,
    save_preferences, skip_remaining, update,
)


def page_data(db):
    language = system_settings()["interface_language"]

    def t(key):
        return translate(key, language)

    previous = latest(db)
    selected, _ = preferences(db)
    finished = bool(previous and previous["state"] == "finish")
    return {
        "appearance": selected, "appearanceLabels": appearance.translations(language),
        "appearancePresets": appearance.PRESETS, "editorLabels": editor_lessons.labels(language),
        "scenario": {key.removeprefix("training.scene."): value for key, value in scenarios.translations(language).items()
                     if key.startswith("training.scene.")},
        "history": marks(db, historical=True),
        "current": marks(db, previous["id"]) if previous else {}, "finished": finished,
        "chapters": catalogue(t), "marks": marks(db), "resume": previous["id"] if previous else "",
        "labels": {key: t("training." + key) for key in LABELS},
        "contents": url_for("admin.training"), "exit": url_for("admin.admin_events"),
        "staff": g.staff, "other": not previous and last_chapter(db),
    }


def register_training(blueprint, admin_required):
    @blueprint.post("/training/appearance")
    @admin_required
    def training_appearance():
        with progress() as db:
            if "offer" in request.form:
                return {"offer": not preferences(db)[1] and last_chapter(db) is None}
            if "dismiss" in request.form:
                db.execute("""INSERT INTO preferences(owner,device,dismissed) VALUES (?,?,1)
                           ON CONFLICT(owner,device) DO UPDATE SET dismissed=1""", preference_key())
                return {"ok": True}
            return save_preferences(db, request.form.get("appearance"), latest(db))

    @blueprint.route("/training", methods=["GET", "POST"])
    @admin_required
    def training():
        with progress() as db:
            if request.method == "GET":
                return render_template("training.html", course=page_data(db))
            action = request.form.get("action")
            chapter = request.form.get("chapter", "welcome")
            if action not in ("start", "chapter", "resume", "skip_all") or chapter not in CHAPTERS:
                abort(400)
            previous = latest(db)
            paused = previous and previous["state"] in ("contents", "exit", "skip_all")
            reuse = paused and action in ("chapter", "skip_all")
            row = open_run(db, chapter, action == "resume" or reuse)
            if action == "chapter" and reuse:
                db.execute("UPDATE runs SET chapter=?,step=?,ordinal=0 WHERE id=?",
                           (chapter, next(iter(CHAPTERS[chapter]["steps"])), row["id"]))
            if action == "skip_all":
                skip_remaining(db, row["id"])
                db.execute("UPDATE runs SET state='skip_all' WHERE id=?", (row["id"],))
                log(row, "skip_all", "skipped", reason="user")
                return {"url": url_for("admin.admin_events")}
            return {"url": url_for("admin.training_view", ticket=row["ticket"], resource="admin/posts")}

    @blueprint.route("/training/<ticket>/<path:resource>", methods=["GET", "POST"])
    @admin_required
    def training_view(ticket, resource):
        from .practice import finish, serve

        with progress() as db:
            row = authorized(db, ticket)
            if resource == "appearance" and request.method == "POST":
                return save_preferences(db, request.form.get("appearance"), row)
            if resource in ("scenario-log", "scenario-kiosk", "scenario-tv") and request.method == "GET":
                return scenarios.serve(row, resource)
            if resource == "event" and request.method == "POST":
                result = update(db, row, request.form)
                if request.form.get("action") == "finish":
                    finish(row)
                return result
            try:
                return serve(row, resource, db)
            except HTTPException as error:
                log(row, "error", "failed", "server", reason="permission" if error.code == 403 else "rejected")
                raise


LABELS = (
    "title start resume all later contents back more skip section step steps read done skipped "
    "pending unavailable interrupted new ok next example repeat summary remaining exit empty waiting "
    "updating failed missing notice need prepare again hall gallery news events help run stale "
    "recover laterCheck retryResult field prepared photoReady storyReady review skipHelp stop waitingSave safe live rescue "
    "finish status finished partial restart replay results completed checked demonstrated missed "
    "progress historical settingsTry draftExample receiptCount offlineKeep offlineSend offlineTry "
    "previousRun chooseLesson wrongCount verify awaiting failedStep practiceBack"
).split()
