from flask import abort, g, render_template, request, url_for
from werkzeug.exceptions import HTTPException

from kiosk.core.i18n import translate
from kiosk.features.api.pages import system_settings

from .course import CHAPTERS, catalogue
from .storage import authorized, last_chapter, latest, log, marks, open_run, progress, update


def page_data(db):
    language = system_settings()["interface_language"]

    def t(key):
        return translate(key, language)

    previous = latest(db)
    return {
        "chapters": catalogue(t), "marks": marks(db), "resume": previous["id"] if previous else "",
        "labels": {key: t("training." + key) for key in LABELS},
        "contents": url_for("admin.training"), "exit": url_for("admin.admin_events"),
        "staff": g.staff, "other": not previous and last_chapter(db),
    }


def register_training(blueprint, admin_required):
    @blueprint.route("/training", methods=["GET", "POST"])
    @admin_required
    def training():
        with progress() as db:
            if request.method == "GET":
                return render_template("training.html", course=page_data(db))
            action = request.form.get("action")
            chapter = request.form.get("chapter", "welcome")
            if action not in ("start", "resume", "skip_all") or chapter not in CHAPTERS:
                abort(400)
            previous = latest(db)
            reuse = previous and previous["state"] != "active" and chapter in ("delivery", "materials")
            row = open_run(db, chapter, action == "resume" or reuse or
                           (action == "skip_all" and previous and previous["state"] != "active"))
            if action == "start" and reuse:
                db.execute("UPDATE runs SET chapter=?,step=?,ordinal=0 WHERE id=?",
                           (chapter, next(iter(CHAPTERS[chapter]["steps"])), row["id"]))
            if action == "skip_all":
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
    "recover laterCheck retryResult field prepared review skipHelp stop waitingSave safe live rescue "
    "finish status"
).split()
