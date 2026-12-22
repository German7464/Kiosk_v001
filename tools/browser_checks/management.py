import hmac
import os
from base64 import b64encode
from contextlib import ExitStack
from io import BytesIO
from uuid import uuid4

from flask import Flask, abort, request

from kiosk.app import create_app
from kiosk.database import get_database
from kiosk.device_transport import DeviceClient, DeviceServer
from kiosk.device_transport.management_host import ManagementHost
from kiosk.features.devices.pairing_qr import image
from kiosk.features.devices.sync import DeviceSync
from kiosk.updates.storage import Installation
from tools.seed_story_timeline import seed

from .server import serve_fixture


def run(directory, prepare=None):
    installation = Installation(directory)
    installation.initialize()
    slot = uuid4().hex
    installation.commit({"slot": slot, "schema": 2, "version": "1.0.0-light.16", "build": "1" * 40})
    data = installation.data(slot)
    instance, static = data / "instance", data / "kiosk/static"
    app = create_app({
        "BASE_DIR": data, "INSTANCE_DIR": instance, "DATABASE_PATH": instance / "kiosk.sqlite",
        "STATIC_FOLDER": static, "PRIVATE_UPLOAD_DIR": instance / "uploads", "PUBLIC_UPLOAD_DIR": static / "uploads",
        "DEVICE_STORAGE": True, "DATA_SCHEMA": 2, "INSTALL_DIR": directory,
    })
    control = Flask(__name__, static_folder=None)
    control.config["MAX_CONTENT_LENGTH"] = 1024
    owner = {"username": "admin", "password": os.environ["KIOSK_EDITOR_TEST_PASSWORD"]}
    with ExitStack() as cleanup:
        sync = DeviceSync(installation, directory / "unused.kiosk-update")
        server = DeviceServer(app, sync, directory / "site", create=True)
        server.configure(name="Managed post editor", **owner)
        with app.app_context(), get_database() as database:
            database.execute("UPDATE settings SET value='ru' WHERE key='interface_language'")
        seed(app)
        if os.environ.get("KIOSK_BROWSER_PLAYBACK") == "pair":
            with app.app_context(), get_database() as database:
                database.execute("INSERT INTO settings VALUES ('access_mode','restricted','now')")
        if prepare:
            prepare(app)
        server.start(port=0)
        cleanup.callback(server.stop)
        client = DeviceClient(directory / "console", create=True)
        if os.environ.get("KIOSK_BROWSER_PLAYBACK") == "companion":
            display = DeviceClient(directory / "display", create=True)
            ticket = display.begin("127.0.0.1", server.port)
            server.approve(ticket.request_id, ticket.code, verification=ticket.verification,
                           name="Screen", language="ru", mode="tv", volume=60, **owner)
            display.confirm(ticket.verification)
            pending = client.request_management(display)
            server.management.approve(pending["request_id"], pending["words"], **owner)
            client.confirm_management(pending["words"])
        else:
            server.approve_local(client, **owner, name="Console", language="ru")
        host = ManagementHost(client)
        host.start()
        cleanup.callback(host.stop)

        @control.get("/_browser-test/entry")
        def entry():
            if not hmac.compare_digest(request.headers.get("X-Run", ""), os.environ["KIOSK_BROWSER_RUN_ID"]):
                abort(403)
            return {"entry": host.entry_url()}

        if os.environ.get("KIOSK_BROWSER_PLAYBACK") == "pair":
            trials = {}

            @control.post("/_browser-test/pair/<mode>/<action>")
            def pair(mode, action):
                if (not hmac.compare_digest(request.headers.get("X-Run", ""), os.environ["KIOSK_BROWSER_RUN_ID"])
                        or mode not in ("tv", "kiosk") or action not in ("begin", "confirm")):
                    abort(403)
                if action == "begin":
                    device = DeviceClient(directory / mode, create=True)
                    ticket = device.begin("127.0.0.1", server.port)
                    trials[mode] = device, ticket
                    photo = BytesIO()
                    image(ticket, 6).save(photo, format="JPEG")
                    return {"code": ticket.code, "verification": ticket.verification,
                            "photo": b64encode(photo.getvalue()).decode("ascii")}
                device, ticket = trials.pop(mode)
                profile = device.confirm(ticket.verification)
                return {key: profile[key] for key in ("name", "mode", "language", "volume")}

        serve_fixture(control, directory)
