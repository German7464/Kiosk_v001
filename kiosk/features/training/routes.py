from flask import abort, g, render_template, request, url_for
from werkzeug.exceptions import HTTPException

from kiosk.core.i18n import translate
from kiosk.features.api.pages import system_settings
from kiosk.features import training as guided_practice

from . import appearance, editor_lessons, scenarios
from .course import CHAPTERS, catalogue, course_result
from .storage import (
    account_device, authorized, last_chapter, log, marks, open_run, preferences, progress,
    save_preferences, selected_run, skip_remaining, training_site, update,
)


def page_data(db, previous):
    language = system_settings()["interface_language"]

    def t(key):
        return translate(key, language)

    selected, _ = preferences(db)
    finished = bool(previous and previous["state"] == "finish")
    current = marks(db, previous["id"]) if previous else {}
    result = course_result(current, bool(training_site()))
    labels = {key: t("training." + key) for key in LABELS}
    labels["postDeleted"] = t("flash.event_deleted")
    return {
        "appearance": selected, "appearanceLabels": appearance.translations(language),
        "appearancePresets": appearance.PRESETS, "editorLabels": editor_lessons.labels(language),
        "scenario": {key.removeprefix("training.scene."): value for key, value in scenarios.translations(language).items()
                     if key.startswith("training.scene.")},
        "history": marks(db, historical=True),
        "current": current, "finished": finished, "result": result,
        "chapters": catalogue(t, result["unavailable"]), "marks": marks(db), "resume": previous["id"] if previous else "",
        "labels": labels,
        "contents": url_for("admin.training"), "exit": url_for("admin.admin_events"),
        "staff": g.staff, "other": not previous and last_chapter(db),
    }


def register_training(blueprint, admin_required):
    @blueprint.app_context_processor
    def training_availability():
        return {"training_enabled": guided_practice.ENABLED}

    @blueprint.before_request
    def guard_training():
        if not guided_practice.ENABLED and request.endpoint in {
            "admin.training", "admin.training_view", "admin.training_appearance",
        }:
            abort(404)

    @blueprint.post("/training/appearance")
    @admin_required
    def training_appearance():
        with progress() as db:
            if "offer" in request.form:
                return {"offer": not preferences(db)[1] and last_chapter(db) is None}
            if "dismiss" in request.form:
                db.execute("""INSERT INTO preferences(owner,device,dismissed) VALUES (?,?,1)
                           ON CONFLICT(owner,device) DO UPDATE SET dismissed=1""", account_device())
                return {"ok": True}
            identifier = request.form.get("run")
            return save_preferences(db, request.form.get("appearance"), selected_run(db, identifier) if identifier else None)

    @blueprint.route("/training", methods=["GET", "POST"])
    @admin_required
    def training():
        with progress() as db:
            if request.method == "GET":
                run = selected_run(db, request.args.get("run"))
                return render_template("training.html", course=page_data(db, run))
            action = request.form.get("action")
            chapter = request.form.get("chapter", "welcome")
            if action not in ("start", "chapter", "resume", "skip_all") or chapter not in CHAPTERS:
                abort(400)
            identifier = request.form.get("run")
            previous = selected_run(db, identifier) if identifier != "" else None
            paused = previous and previous["state"] in ("contents", "exit", "skip_all")
            reuse = paused and action in ("chapter", "skip_all")
            row = open_run(db, chapter, action == "resume" or reuse, previous)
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
    "previousRun chooseLesson wrongCount verify awaiting failedStep practiceBack "
    "availableSteps availableFinished requiresScreens receiptHelp practiceSaved tryOffline"
).split()
