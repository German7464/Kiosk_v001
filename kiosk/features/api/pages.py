import base64
import hashlib
import io
import re
import stat
from types import SimpleNamespace
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile

from flask import abort, request, send_file, send_from_directory, url_for

from kiosk.core.appearance import SCREEN_AXIS, css_variables
from kiosk.core.branding import BRAND_ICON, PRODUCT_NAME, WINDOWS_ICON, site_title
from kiosk.database import get_database
from kiosk.core.i18n import SUPPORTED_LANGUAGES, translate
from kiosk.updates.storage import VERSION, UpdateError, canonical, decode


MIN_WEB_VERSION = "1.0.0-light.15"
BUNDLED_WEB_VERSION = "1.0.0-light.21"
TEMPLATES = {"tv": "tv.html", "feed": "kiosk_events.html", "home": "kiosk_home.html"}
DOCUMENTS = {f"{lang}/{name}.html" for lang in SUPPORTED_LANGUAGES for name in TEMPLATES}
STYLE = "static/css/display_controls.css"
RESOURCE = re.compile(r"static/(?:css/[\w.-]+\.css|js/[\w.-]+\.js|img/(?:fluent/)?[\w.-]+\.(?:png|ico|svg))", re.ASCII)


def metadata(data):
    return {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def verify_pages(source, version):
    try:
        with ZipFile(source) as archive:
            entries = archive.infolist()
            names = {item.filename for item in entries}
            if len(entries) > 512 or len(names) != len(entries) or sum(item.file_size for item in entries) > 32 * 1024**2:
                raise ValueError("Invalid page archive size or duplicate entry")
            if not (DOCUMENTS | {"web.json", STYLE, "static/js/story_player.js"}) <= names:
                raise ValueError("Incomplete display pages")
            for item in entries:
                name = item.filename
                if (item.orig_filename != name or item.flag_bits & 1 or item.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                        or stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFREG)
                        or name not in DOCUMENTS and name != "web.json" and not RESOURCE.fullmatch(name)):
                    raise ValueError("Unexpected page resource")
            if archive.getinfo("web.json").file_size > 128 * 1024:
                raise ValueError("Oversized web manifest")
            manifest = decode(archive.read("web.json"))
            if (not VERSION.fullmatch(version) or not isinstance(manifest, dict)
                    or set(manifest) != {"version", "files"} or manifest["version"] != version
                    or not isinstance(manifest["files"], dict) or set(manifest["files"]) != names - {"web.json"}):
                raise ValueError("Invalid web manifest")
            for name, info in manifest["files"].items():
                if not isinstance(info, dict) or type(info.get("size")) is not int or info != metadata(archive.read(name)):
                    raise ValueError("Page resource verification failed")
            return manifest
    except (BadZipFile, UpdateError, NotImplementedError, RecursionError) as error:
        raise ValueError("Invalid display archive") from error


class DisplayPages:
    def __init__(self, app):
        self.app = app
        resources = app.config["RESOURCE_STATIC_DIR"]
        self.resources = resources
        self.controls = {BUNDLED_WEB_VERSION: (resources / "css/display_controls.css").read_bytes()}
        self.active = BUNDLED_WEB_VERSION

    def prepare(self, version, controls):
        if not VERSION.fullmatch(version) or not controls or len(controls) > 256 * 1024:
            raise ValueError("Invalid display controls")
        if self.controls.setdefault(version, controls) != controls:
            raise ValueError("A web version cannot be reused for different content")

    def describe(self):
        version = self.active
        checksum = hashlib.sha256(self.controls[version]).digest()
        return {"web_version": version, "web_integrity": "sha256-" + base64.b64encode(checksum).decode("ascii")}

    def serve(self, version, filename):
        if version not in self.controls or not RESOURCE.fullmatch("static/" + filename):
            abort(404)
        if "static/" + filename == STYLE:
            return send_file(io.BytesIO(self.controls[version]), mimetype="text/css")
        return send_from_directory(self.resources, filename)


def register_pages(app):
    pages = DisplayPages(app)
    app.extensions["display_pages"] = pages
    app.add_url_rule("/web/<version>/static/<path:filename>", "display_resource", pages.serve)

    if app.config.get("INSTALL_DIR"):
        from kiosk.updates.page_install import refresh_pages
        from kiosk.updates.storage import Installation

        installation = Installation(app.config["INSTALL_DIR"])

        @app.before_request
        def update_page_selection():
            if request.endpoint in ("api.get_version", "tv", "kiosk_home", "kiosk_feed", "display_resource"):
                refresh_pages(installation, pages)

    @app.context_processor
    def display_assets():
        if request.endpoint not in ("tv", "kiosk_home", "kiosk_feed"):
            return {}
        version = pages.active

        def address(endpoint, **values):
            if endpoint == "static" and RESOURCE.fullmatch("static/" + values["filename"]):
                return url_for("display_resource", version=version, **values)
            return url_for(endpoint, **values)

        return {"url_for": address, "web_version": version}


def system_settings():
    rows = get_database().execute(
        """
        SELECT key, value
        FROM settings
        WHERE key IN (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "site_title",
            "interface_language",
            "site_icon",
            "tv_slide_duration",
            "kiosk_label",
            "kiosk_heading",
            "kiosk_description",
            "content_version",
        ),
    ).fetchall()
    settings = {row["key"]: row["value"] for row in rows}
    return {
        "site_title": site_title(settings.get("site_title")),
        "interface_language": settings.get("interface_language", "en"),
        "site_icon": settings.get("site_icon", ""),
        "tv_slide_duration": settings.get("tv_slide_duration", "10"),
        "kiosk_label": settings.get("kiosk_label", ""),
        "kiosk_heading": settings.get("kiosk_heading", ""),
        "kiosk_description": settings.get("kiosk_description", ""),
        "content_version": settings.get("content_version", "1"),
    }


def build_pages(app, target, version, controls=None):
    if not VERSION.fullmatch(version):
        raise ValueError("Invalid web version")
    files = {}

    def address(endpoint, **values):
        if endpoint != "static":
            return url_for(endpoint, **values)
        name = "static/" + values["filename"]
        if name not in files:
            files[name] = (app.config["RESOURCE_STATIC_DIR"] / values["filename"]).read_bytes()
        return f"/web/{version}/{name}"

    with app.test_request_context("/"):
        for language in sorted(SUPPORTED_LANGUAGES):
            for page, template in TEMPLATES.items():
                html = app.jinja_env.get_template(template).render(
                    active_language=language, t=lambda key: translate(key, language),
                    settings={"tv_slide_duration": 10, "site_title": PRODUCT_NAME, "content_version": 1},
                    appearance={"palette": SCREEN_AXIS, "dark": True, "standard_decor": False},
                    appearance_css=css_variables(SCREEN_AXIS), product_name=PRODUCT_NAME,
                    brand_icon=BRAND_ICON, windows_icon=WINDOWS_ICON, build_version=version,
                    web_version=version, portable_display=True, has_active_events=False,
                    g=SimpleNamespace(admin_user=None), get_flashed_messages=lambda **kwargs: [],
                    csrf_token=lambda: "", url_for=address,
                )
                files[f"{language}/{page}.html"] = html.encode("utf-8")
    if controls is not None:
        files[STYLE] = controls
    manifest = {"version": version, "files": {name: metadata(body) for name, body in files.items()}}
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("web.json", canonical(manifest))
        for name, body in sorted(files.items()):
            archive.writestr(name, body)
    return verify_pages(target, version)
