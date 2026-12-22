import sqlite3

from flask import Flask, got_request_exception, render_template, send_from_directory

from kiosk.config import Config
from kiosk.core.appearance import css_variables, public_appearance
from kiosk.core.branding import BRAND_ICON, PRODUCT_NAME, WINDOWS_ICON
from kiosk.core.diagnostics import BUILD_VERSION, error_code, error_reason
from kiosk.core.i18n import translate
from kiosk.core.media import serve_referenced_media
from kiosk.core.request_security import configure_request_security
from kiosk.core.security import configure_session_security
from kiosk.database import close_database, get_database, initialize_database
from kiosk.features.admin import admin_blueprint
from kiosk.features.api import api_blueprint
from kiosk.features.api.pages import register_pages, system_settings


def create_app(config_overrides=None, diagnostics=None):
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
    register_pages(app)

    if diagnostics is not None:
        app.extensions["diagnostics"] = diagnostics

        def record_request_failure(_app, exception):
            if isinstance(exception, sqlite3.Error):
                diagnostics.record("database_failed", error_reason(exception), error_code(exception), error=exception)
            elif isinstance(exception, OSError):
                diagnostics.record("file_write_failed", error_reason(exception), error_code(exception), error=exception)
            else:
                diagnostics.record("request_failed", error_reason(exception), error_code(exception), error=exception)

        got_request_exception.connect(record_request_failure, sender=app, weak=False)

    @app.get("/static/<path:filename>", endpoint="static")
    def static_file(filename):
        if filename.startswith("uploads/"):
            return serve_referenced_media(get_database(), filename.removeprefix("uploads/"))

        return send_from_directory(app.config["RESOURCE_STATIC_DIR"], filename)

    @app.context_processor
    def i18n_context():
        settings = system_settings()
        language = settings["interface_language"]

        def t(key):
            return translate(key, language)

        appearance = public_appearance(get_database())
        return {"t": t, "active_language": language, "settings": settings,
                "product_name": PRODUCT_NAME, "brand_icon": BRAND_ICON, "windows_icon": WINDOWS_ICON,
                "appearance": appearance, "appearance_css": css_variables(appearance["palette"])}

    @app.get("/kiosk")
    def kiosk_home():
        return render_template("kiosk_home.html", settings=system_settings())

    @app.get("/kiosk/feed")
    def kiosk_feed():
        return render_template("kiosk_events.html", settings=system_settings(), build_version=BUILD_VERSION)

    @app.get("/tv")
    def tv():
        database = get_database()
        row = database.execute(
            """
            SELECT 1 FROM events LEFT JOIN post_presentation ON post_presentation.event_id = events.id
            WHERE status = ? AND (COALESCE(screens, 3) & 2) != 0
            LIMIT 1
            """,
            ("active",),
        ).fetchone()
        return render_template("tv.html", settings=system_settings(), has_active_events=row is not None)

    @app.get("/preview")
    def preview():
        return render_template("preview.html", settings=system_settings())

    return app
