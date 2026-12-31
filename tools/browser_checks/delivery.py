import hmac
import os
import time
from contextlib import ExitStack

from flask import Flask, abort, request

from kiosk.database import get_database
from kiosk.device_transport import DeviceClient, TransportError
from kiosk.device_transport.management_host import ManagementHost
from kiosk.features.devices import feeds
from kiosk.features.devices.receipts import delivery_totals
from kiosk.updates.storage import load
from kiosk.windows_client.session import DisplaySession
from kiosk.windows_client.site import ScreenSite
from tools.build_display_lab import prepare
from tools.seed_story_timeline import seed

from .server import serve_fixture


def run(directory):
    resources = prepare(directory, "1" * 40)
    keys = load(resources / "update-trust.json")
    owner = {"username": "admin", "password": os.environ["KIOSK_EDITOR_TEST_PASSWORD"]}
    control = Flask(__name__, static_folder=None)
    control.config["MAX_CONTENT_LENGTH"] = 1024
    with ExitStack() as cleanup:
        site = ScreenSite(directory / "site", resources)
        cleanup.callback(site.stop)
        site.setup("Local", **owner, language="ru", host="127.0.0.1", port=0)
        grouped = os.environ.get("KIOSK_BROWSER_PLAYBACK") == "groups"
        if not grouped:
            with site.app.app_context(), get_database() as db:
                db.execute("DELETE FROM settings WHERE key GLOB 'axis.*'")
                db.execute("DELETE FROM device_groups")
        seed(site.app)
        with site.app.app_context(), get_database() as db:
            db.execute("UPDATE settings SET value='ru' WHERE key='interface_language'")
            if db.execute("SELECT value FROM settings WHERE key='access_mode'").fetchone()[0] != "restricted":
                raise RuntimeError("Restricted site required")
            if grouped:
                db.execute("INSERT INTO device_groups VALUES (1,'Archive')")
                assert feeds.workspace(db)
                db.execute("UPDATE events SET status='hidden'")
                db.execute("UPDATE post_presentation SET screens=3")
                for event, in db.execute("SELECT id FROM events").fetchall():
                    feeds.write_placement(db, event, 1, 0)
            else:
                db.execute("INSERT INTO post_access SELECT id,1,0,1 FROM events")
        host = ManagementHost(site.manager)
        host.start()
        cleanup.callback(host.stop)
        sessions = {}
        ticks = {}
        prompts = set()

        def connect(mode, automatic=False):
            ticks[mode] = []

            def notify(event, value):
                if event == "current":
                    ticks[mode].append(round(1000 * time.monotonic()))
                elif event == "exit_prompt" and session.player is value:
                    prompts.add(mode)

            client = DeviceClient(directory / mode)
            session = DisplaySession(client, directory / "cache", keys, notify=notify)
            cleanup.callback(session.stop)
            if automatic:
                session.start()
            else:
                session.restore()
            sessions[mode] = session
            return session

        for mode, name in (("tv", "Wall"), ("kiosk", "Desk")):
            client = DeviceClient(directory / mode, create=True)
            ticket = client.begin(*site.address)
            site.server.approve(ticket.request_id, ticket.code, verification=ticket.verification,
                                name=name, mode=mode, language="ru", volume=35, **owner)
            client.confirm(ticket.verification)
            connect(mode).synchronize()
        sessions.pop("kiosk").stop()
        if grouped:
            isolated = DeviceClient(directory / "archive", create=True)
            profile = site.pair_local(isolated, **owner, mode="tv", language="de", volume=12)
            with site.app.app_context(), get_database() as db:
                feeds.move_screen(db, profile["device_id"], 1)
            if isolated.heartbeat()["display"]["events"]:
                raise RuntimeError("Archive is not empty")

        @control.get("/_browser-test/entry")
        def entry():
            if not hmac.compare_digest(request.headers.get("X-Run", ""), os.environ["KIOSK_BROWSER_RUN_ID"]):
                abort(403)
            return {"entry": host.entry_url()}

        @control.post("/<mode>/<action>")
        def command(mode, action):
            if not hmac.compare_digest(request.headers.get("X-Run", ""), os.environ["KIOSK_BROWSER_RUN_ID"]):
                abort(403)
            if mode not in ("tv", "kiosk"):
                abort(404)
            screen = sessions.get(mode)
            if action == "cold" and not screen:
                screen = connect(mode)
            if not screen:
                abort(409)
            if os.environ.get("KIOSK_BROWSER_PLAYBACK") == "exit" and mode == "kiosk":
                if action == "prompt":
                    requested = mode in prompts
                    prompts.discard(mode)
                    return {"requested": requested}
                if action == "check":
                    return {"outcome": screen.client.exit_access.attempt(request.get_data(as_text=True))}
                if action == "offline":
                    site.stop()
                    screen.stop()
                    screen = connect(mode)
                    try:
                        screen.synchronize()
                    except TransportError as error:
                        return {"error": error.code, "restored": bool(screen.player)}
                    abort(409)
            if action in ("automatic", "manual"):
                screen.stop()
                connect(mode, automatic=action == "automatic")
                return {"started": True}
            if action == "open":
                return {"entry": screen.player.entry_url()}
            if grouped and action in ("sync", "cold") and isolated.heartbeat()["display"]["events"]:
                raise RuntimeError("Delivery leaked to the closed group")
            if action in ("sync", "cold"):
                if screen.thread:
                    abort(409)
                try:
                    screen.synchronize()
                except TransportError as error:
                    if error.code == "revoked_device":
                        return {"revoked": True, "empty": screen.cache.current() is None}
                    raise
            elif action != "status":
                abort(404)
            if not screen.snapshot or not screen.player:
                return {"ready": False}
            generation, post = screen.player.displayed()
            with site.app.app_context():
                totals = delivery_totals(get_database()).get(3)
            return {"ready": True, "ticks": list(ticks[mode]), "events": [e["id"] for e in screen.snapshot.display["events"]],
                    "generation": screen.snapshot.generation, "displayed": generation,
                    "post": post, "totals": totals, "bytes": screen.received,
                    "name": screen.client.profile["name"], "mode": screen.client.profile["mode"]}

        serve_fixture(control, directory)
