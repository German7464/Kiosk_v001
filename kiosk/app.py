from flask import Flask, abort, render_template, request, send_from_directory

from kiosk.config import Config
from kiosk.core.i18n import translate
from kiosk.core.request_security import configure_request_security
from kiosk.core.security import configure_session_security
from kiosk.database import close_database, get_database, initialize_database
from kiosk.features.admin import admin_blueprint
from kiosk.features.api import api_blueprint


def create_app(config_overrides=None):
    app = Flask(
        __name__,
        static_folder=None,
        template_folder=str(Config.RESOURCE_DIR / "kiosk" / "templates"),
    )
    app.config.from_object(Config)
    if config_overrides:
        app.config.update(config_overrides)
        if "STATIC_FOLDER" in config_overrides:
            app.config["STATIC_DIR"] = config_overrides["STATIC_FOLDER"]
        if "RESOURCE_STATIC_DIR" not in config_overrides:
            app.config["RESOURCE_STATIC_DIR"] = Config.RESOURCE_STATIC_DIR
    for name in ("MAX_CONTENT_LENGTH", "MAX_UPLOAD_FILE_BYTES", "MAX_IMAGE_PIXELS", "MAX_FORM_MEMORY_SIZE", "MAX_FORM_PARTS"):
        value = app.config[name]
        if type(value) is not int or value <= 0:
            raise ValueError(f"{name} must be a positive integer.")
    configure_session_security(app)
    app.teardown_appcontext(close_database)
    initialize_database(app)
    configure_request_security(app)
    app.register_blueprint(admin_blueprint)
    app.register_blueprint(api_blueprint)
    from kiosk.delivery import configure_delivery
    configure_delivery(app)
    from kiosk.publication.web import configure as configure_roaming
    configure_roaming(app)
    from kiosk.publication.service_api import register as configure_service_api
    configure_service_api(app)
    workspace = app.extensions.get('roaming_workspace')
    delivery = app.extensions.get('device_delivery')
    if workspace and delivery:
        from kiosk.diagnostics import DiagnosticStore, install
        install(app, DiagnosticStore(delivery.root / 'diagnostics.sqlite'), workspace.group_id, 'content')

    @app.get("/static/<path:filename>", endpoint="static")
    def static_file(filename):
        if filename.startswith("uploads/mvp/"):
            abort(404)
        if filename.startswith("uploads/"):
            return send_from_directory(app.config["PUBLIC_UPLOAD_DIR"], filename.removeprefix("uploads/"))

        return send_from_directory(app.config["RESOURCE_STATIC_DIR"], filename)

    def system_settings():
        rows = get_database().execute(
            """
            SELECT key, value
            FROM settings
            WHERE key IN (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "site_title",
                "interface_language",
                "site_icon",
                "tv_slide_duration",
                "kiosk_label",
                "kiosk_heading",
                "kiosk_description",
            ),
        ).fetchall()
        settings = {row["key"]: row["value"] for row in rows}
        return {
            "site_title": settings.get("site_title", "Kiosk_v001"),
            "interface_language": settings.get("interface_language", "en"),
            "site_icon": settings.get("site_icon", ""),
            "tv_slide_duration": settings.get("tv_slide_duration", "10"),
            "kiosk_label": settings.get("kiosk_label", ""),
            "kiosk_heading": settings.get("kiosk_heading", ""),
            "kiosk_description": settings.get("kiosk_description", ""),
        }

    @app.context_processor
    def i18n_context():
        settings = system_settings()
        language = settings["interface_language"]
        workspace = app.extensions.get("roaming_workspace")
        mvp_language = bool(workspace and workspace.mvp_feed)
        if mvp_language:
            language = "en" if request.cookies.get("kiosk_mvp_language") == "en" else "ru"

        def t(key):
            return translate(key, language)

        return {"t": t, "active_language": language, "mvp_language": mvp_language}

    @app.get("/kiosk")
    def kiosk_home():
        return render_template("kiosk_home.html", settings=system_settings())

    @app.get("/kiosk/events")
    def kiosk_events():
        return render_template("kiosk_events.html", settings=system_settings())

    @app.get("/tv")
    def tv():
        database = get_database()
        row = database.execute(
            """
            SELECT 1
            FROM events
            WHERE status = ?
            LIMIT 1
            """,
            ("active",),
        ).fetchone()
        return render_template("tv.html", settings=system_settings(), has_active_events=row is not None)

    @app.get("/preview")
    def preview():
        return render_template("preview.html", settings=system_settings())

    return app
