import json
import secrets
import threading
import time
from concurrent.futures import Future, TimeoutError

from flask import Flask, abort, jsonify, redirect, request
from waitress import create_server, wasyncore

from kiosk.config import Config
from kiosk.device_transport.management_host import LOOPBACK, match
from kiosk.features import training
from kiosk.features.training.appearance import valid


class LauncherHost:
    def __init__(self, controller):
        self.controller = controller
        self.entry = None
        self.cookie = "screen_" + secrets.token_hex(12)
        self.closed = threading.Event()
        self.channels = {}
        self.lock = threading.Lock()
        self.app = self.application()
        self.server = create_server(self.app, map=self.channels, host=LOOPBACK, port=0, threads=4,
                                    max_request_body_size=32768, connection_limit=20, log_socket_errors=False)
        self.authority = f"{LOOPBACK}:{self.server.effective_port}"
        self.origin = "http://" + self.authority
        self.thread = threading.Thread(target=self.serve, name="Launcher loopback", daemon=True)
        self.thread.start()

    def serve(self):
        try:
            while not self.closed.is_set():
                wasyncore.loop(timeout=0.15, count=1, map=self.channels)
        finally:
            self.closed.set()
            self.server.task_dispatcher.shutdown(timeout=3)
            wasyncore.close_all(self.channels, ignore_all=True)

    def stop(self):
        self.closed.set()
        self.thread.join(5)

    def invalidate(self):
        with self.lock:
            self.entry = self.secret = self.csrf = None

    def entry_url(self):
        with self.lock:
            self.entry = secrets.token_urlsafe(32)
            self.csrf = secrets.token_urlsafe(32)
            self.secret = secrets.token_urlsafe(32)
            self.expiry = time.monotonic() + 40
            return self.origin + "/open/" + self.entry

    def ask(self, command, values=None):
        result = Future()
        self.controller.notify("request", (command, values, result, self.csrf))
        try:
            return result.result(timeout=6)
        except TimeoutError:
            result.cancel()
            abort(503)

    def application(self):
        app = Flask(__name__, template_folder=str(Config.RESOURCE_DIR / "kiosk" / "templates"),
                    static_folder=str(Config.RESOURCE_STATIC_DIR), static_url_path="/static")
        app.config.update(MAX_CONTENT_LENGTH=32768, SESSION_COOKIE_HTTPONLY=True)

        @app.before_request
        def guard():
            if (self.closed.is_set() or request.remote_addr != LOOPBACK
                    or request.environ.get("HTTP_HOST") != self.authority
                    or request.headers.get("Sec-Fetch-Site", "none") not in {"none", "same-origin"}
                    or request.headers.get("Origin", self.origin) != self.origin):
                abort(403)
            if request.endpoint == "enter":
                return
            if not match(request.cookies.get(self.cookie), getattr(self, "secret", None)):
                abort(403)
            if request.method == "POST" and request.headers.get("Origin") != self.origin:
                abort(403)
            if request.endpoint in {"state", "action", "appearance"} and not match(
                request.headers.get("X-Axis") or request.headers.get("X-CSRF-Token"), self.csrf
            ):
                abort(403)

        @app.after_request
        def secure(response):
            response.headers.update({
                "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
                "Cross-Origin-Resource-Policy": "same-origin",
                "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                           "object-src 'none'; img-src 'self' data:; frame-ancestors 'none'; "
                                           "frame-src 'none'; form-action 'none'; base-uri 'none'",
            })
            return response

        @app.get("/open/<token>")
        def enter(token):
            with self.lock:
                if request.method != "GET" or not match(token, self.entry) or time.monotonic() > self.expiry:
                    abort(403)
                self.entry = None
                response = redirect("/", code=303)
                response.set_cookie(self.cookie, self.secret, httponly=True, samesite="Strict")
                return response

        @app.get("/")
        def index():
            from .desktop_text import render

            language, preferences = self.ask("page")
            return render(self.csrf, language, preferences)

        @app.get("/presentation.css")
        def presentation():
            from flask import Response
            from .desktop_skin import presentation_css

            return Response(presentation_css(self.controller.desktop), mimetype="text/css")

        @app.get("/state")
        def state():
            return jsonify(self.ask("state"))

        @app.post("/action")
        def action():
            data = request.get_json()
            if not isinstance(data, dict) or not isinstance(data.get("action"), str):
                abort(400)
            if not training.ENABLED and data["action"] in ("course", "lesson"):
                abort(404)
            return jsonify(self.ask("action", data))

        @app.post("/training/appearance")
        def appearance():
            if not training.ENABLED:
                abort(404)
            try:
                data = json.loads(request.form["appearance"])
                if not valid(data):
                    abort(400)
            except (ValueError, KeyError, TypeError, RecursionError):
                abort(400)
            return jsonify(self.ask("appearance", data))

        return app
