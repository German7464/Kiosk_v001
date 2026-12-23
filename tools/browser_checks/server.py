import json
import mimetypes
import os
from pathlib import Path
from zipfile import ZipFile

from flask import abort, request, send_file
from waitress import create_server, wasyncore

from kiosk.app import create_app
from kiosk.core.credentials import save_admin_password
from kiosk.database import get_database
from kiosk.features.admin.story import stored_story, write_event_story
from kiosk.features.api.pages import BUNDLED_WEB_VERSION, build_pages
from kiosk.updates.maintenance import Maintenance
from kiosk.updates.storage import Installation
from tools.seed_story_timeline import seed


def prepare_playback():
    database = get_database()
    mode = os.environ["KIOSK_BROWSER_PLAYBACK"]
    with database:
        event = database.execute("SELECT * FROM events WHERE id=3").fetchone()
        photos, audio = stored_story(database, event)
        durations = [5500, 5000] if mode.startswith("short") else [5000] * 10
        loop = mode.startswith("repeat")
        clip = {"start": 70000, "end": 100000 if len(durations) == 10 else 80500, "loop": loop}
        write_event_story(database, 3, [photos[index % len(photos)] for index in range(len(durations))], audio)
        database.execute("UPDATE post_presentation SET frames=?, audio_clip=? WHERE event_id=3",
                         (json.dumps([{"duration": duration} for duration in durations]), json.dumps(clip)))
        database.execute("UPDATE events SET sort_order=0 WHERE id=3")
        database.execute("UPDATE events SET status='hidden' WHERE id NOT IN (1, 3)")


def prepare_tv_cycles(mode):
    database = get_database()
    clip = {"start": 8500, "end": 11500 if mode in {"repeat", "once"} else 18500, "loop": mode == "repeat"}
    if mode == "delay":
        clip["offset"] = 2000
    title = "\n\n".join(["A caption holds the final image for reading."] * 4) if mode == "caption" else ""
    visible = (1, 3) if mode == "transition" else (3, 3)
    with database:
        frames = json.dumps([{"duration": 5000}, {"duration": 5000}])
        if mode == "pages":
            frames = json.dumps([{"duration": 5000, "caption": caption} for caption in ("Первый", "Второй")])
        database.execute("UPDATE post_presentation SET frames=?, audio_clip=? WHERE event_id=3", (frames, json.dumps(clip)))
        database.execute("UPDATE events SET sort_order=0, short_description=? WHERE id=3", (title,))
        database.execute("UPDATE events SET status='hidden' WHERE id NOT IN (?, ?)", visible)


def saved_pages(app, directory):
    pages = app.extensions["display_pages"]
    pages.prepare("1.0.0-light.16", b":root{--display-controls-ready:1} [data-tv-fullscreen]{border-radius:50%!important} "
                  b"[data-repeat-post]{border-radius:12px!important}")
    pages.prepare("1.0.0-light.17", b":root{--display-controls-ready:0}")
    bundle = directory / "pages.zip"
    build_pages(app, bundle, BUNDLED_WEB_VERSION)
    with ZipFile(bundle) as archive:
        resources = {name: archive.read(name) for name in archive.namelist()}

    @app.before_request
    def select_fixture():
        pages.active = next((f"1.0.0-light.{n}" for n in (17, 16) if (directory / f"controls-{n}").exists()),
                            BUNDLED_WEB_VERSION)
        prefix = f"/web/{BUNDLED_WEB_VERSION}/"
        if request.path.startswith(prefix):
            name = request.path[len(prefix):]
            if name in resources:
                return resources[name], {"Content-Type": mimetypes.guess_type(name)[0] or "application/octet-stream"}

    @app.get("/api/saved-display")
    def saved_snapshot():
        screen = request.args.get("screen", "kiosk")
        if screen not in ("tv", "kiosk"):
            abort(400)
        return send_file(directory / (screen + ".json"))

    client = app.test_client()
    for screen in ("tv", "kiosk"):
        response = client.get("/api/display?screen=" + screen + "&include=settings")
        if response.status_code != 200:
            raise RuntimeError("Display snapshot unavailable")
        (directory / (screen + ".json")).write_bytes(response.data)


def main():
    directory = Path(os.environ["KIOSK_BROWSER_RUN_DIR"])
    kind = os.environ["KIOSK_BROWSER_FIXTURE"]
    if kind == "delivery":
        from .delivery import run

        return run(directory)
    if kind == "recipients":
        from .recipients import run

        return run(directory)
    if kind == "management":
        from .management import run

        return run(directory)
    if kind == "offline":
        from .offline import run

        return run(directory, prepare_tv_cycles)
    instance = directory / "instance"
    static = directory / "kiosk" / "static"
    app = create_app({
        "BASE_DIR": directory, "INSTANCE_DIR": instance, "DATABASE_PATH": instance / "kiosk.sqlite",
        "STATIC_FOLDER": static, "PRIVATE_UPLOAD_DIR": instance / "uploads", "PUBLIC_UPLOAD_DIR": static / "uploads",
        **({"DEVICE_STORAGE": True, "DATA_SCHEMA": 2} if kind == "public-access" else {}),
    })
    if kind in {"demo", "playback", "tv-cycles", "appearance", "admin", "feed-repeat", "public-access"}:
        save_admin_password(app, os.environ["KIOSK_EDITOR_TEST_PASSWORD"], setup=True)
        with app.app_context():
            database = get_database()
            with database:
                database.execute("UPDATE settings SET value='ru' WHERE key='interface_language'")
        seed(app)
        if kind == "playback":
            with app.app_context():
                prepare_playback()
        if kind == "feed-repeat":
            with app.app_context():
                prepare_tv_cycles("transition")
                database = get_database()
                with database:
                    clip = {"start": 8500, "end": 11500, "offset": 1000, "loop": False}
                    database.execute("UPDATE post_presentation SET audio_clip=? WHERE event_id=3", (json.dumps(clip),))
        if kind == "tv-cycles":
            mode = os.environ["KIOSK_BROWSER_PLAYBACK"]
            with app.app_context():
                prepare_tv_cycles(mode)

            if mode == "compare":
                @app.get(f"/web/{BUNDLED_WEB_VERSION}/static/js/story_player.js")
                @app.get("/static/js/story_player.js")
                def cycle_player():
                    player = directory / "legacy-story-player.js"
                    if not player.is_file():
                        return app.view_functions["static"]("js/story_player.js")
                    return send_file(player, mimetype="text/javascript", max_age=0)

        if kind in {"appearance", "admin"}:
            with app.app_context():
                prepare_tv_cycles("appearance")
                database = get_database()
                with database:
                    frames = [{"duration": 60000}, {"duration": 60000}]
                    clip = {"start": 8500, "end": 128500, "loop": False}
                    database.execute("UPDATE post_presentation SET frames=?, audio_clip=? WHERE event_id=3",
                                     (json.dumps(frames), json.dumps(clip)))

    maintenance = None
    if kind == "admin":
        installation = Installation(directory)
        (installation.state / "requests").mkdir(parents=True)
        maintenance = Maintenance(installation, "a" * 32)
        app.extensions["maintenance"] = maintenance
        app.wsgi_app = maintenance.wrap(app.wsgi_app)

    serve_fixture(app, directory, maintenance, saved=kind == "tv-cycles" and mode == "pages")


def serve_fixture(app, directory, maintenance=None, *, saved=False):
    identity = {"run_id": os.environ["KIOSK_BROWSER_RUN_ID"], "pid": os.getpid()}

    @app.get("/_browser-test/ready")
    def ready():
        if os.environ["KIOSK_BROWSER_FIXTURE"] == "public-access":
            from .public_access import prepare_restricted_site

            prepare_restricted_site(directory)
        return identity

    if saved:
        saved_pages(app, directory)

    channels = {}
    server = create_server(app, map=channels, host="127.0.0.1", port=0,
                           max_request_body_size=app.config["MAX_CONTENT_LENGTH"])
    stop = directory / "stop-server"
    marker = directory / "server.tmp"
    marker.write_text(json.dumps({**identity, "port": int(server.effective_port)}), encoding="utf-8")
    marker.replace(directory / "server.json")

    try:
        while not stop.exists():
            wasyncore.loop(timeout=0.1, count=1, map=channels)
            if maintenance:
                maintenance.poll()
    finally:
        server.task_dispatcher.shutdown(timeout=1)
        wasyncore.close_all(channels, ignore_all=True)


if __name__ == "__main__":
    main()
