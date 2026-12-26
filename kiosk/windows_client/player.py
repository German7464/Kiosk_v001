import hmac
import secrets
import threading
import time

from flask import Flask, Response, abort, redirect, request, send_file
from waitress import create_server, wasyncore

from kiosk.core.i18n import SUPPORTED_LANGUAGES
from kiosk.display_cache import Snapshot
from kiosk.display_cache.manifest import positive
from kiosk.updates.storage import UpdateError, require


LOOPBACK = "127.0.0.1"
DOCUMENTS = {"tv": {"/tv": "tv"}, "kiosk": {"/kiosk": "home", "/kiosk/feed": "feed"}}
MEDIA_TYPES = {"jpg": "image/jpeg", "png": "image/png", "mp3": "audio/mpeg"}
RESOURCE_TYPES = {**MEDIA_TYPES, "js": "text/javascript", "css": "text/css", "ico": "image/x-icon",
                  "svg": "image/svg+xml"}
DISCONNECTED = {
    "en": "This screen is no longer approved. Connect it again.",
    "de": "Dieser Bildschirm ist nicht mehr freigegeben. Verbinden Sie ihn erneut.",
    "ru": "Доступ экрана отозван. Подключите устройство заново.",
}


def same_secret(value, expected):
    return bool(value and expected and hmac.compare_digest(value.encode(), expected.encode()))


def protect(response):
    response.headers.update({
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Cross-Origin-Resource-Policy": "same-origin",
        "Cross-Origin-Opener-Policy": "same-origin",
        "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                                   "img-src 'self' data:; media-src 'self'; connect-src 'self'; "
                                   "frame-ancestors 'none'; form-action 'none'; base-uri 'none'",
    })
    return response


class OfflinePlayer:
    def __init__(self, snapshot, *, screen, language, volume=100, exit_access=None, request_exit=None):
        require(type(volume) is int and 0 <= volume <= 100, "invalid_player_preferences")
        self._volume = volume
        require(screen in DOCUMENTS and language in SUPPORTED_LANGUAGES, "invalid_player_preferences")
        require(isinstance(snapshot, Snapshot) and snapshot.binding["screen"] == screen, "wrong_cache_binding")
        self._screen = screen
        self._exit_access = exit_access
        self._request_exit = request_exit
        self._next_exit = 0
        self._language = language
        self._binding = snapshot.binding
        self._snapshot = snapshot
        self._condition = threading.Condition()
        self._streams = threading.BoundedSemaphore(2)
        self._revision = 0
        self._displayed = None
        self._revoked = False
        self._stopping = threading.Event()
        self._thread = None
        self._entry = None
        self._cookie = "axis_" + secrets.token_hex(12)
        self._session = secrets.token_urlsafe(32)

    def start(self):
        with self._condition:
            require(self._thread is None and not self._stopping.is_set() and not self._revoked, "invalid_player_state")
            self._snapshot.version
            channels = {}
            server = create_server(self._app(), map=channels, host=LOOPBACK, port=0, threads=6,
                                   channel_request_lookahead=1, connection_limit=32, max_request_header_size=16384,
                                   max_request_body_size=1024, log_socket_errors=False)
            self._authority = f"{LOOPBACK}:{server.effective_port}"
            self._origin = "http://" + self._authority
            self._thread = threading.Thread(target=self._serve, args=(server, channels), daemon=True,
                                            name="screen-axis-player")
            self._thread.start()
            return self.entry_url()

    def _serve(self, server, channels):
        try:
            while not self._stopping.is_set():
                wasyncore.loop(timeout=0.1, count=1, map=channels)
        finally:
            self._stopping.set()
            with self._condition:
                self._condition.notify_all()
            server.task_dispatcher.shutdown(timeout=2)
            wasyncore.close_all(channels, ignore_all=True)

    def stop(self):
        with self._condition:
            self._stopping.set()
            self._condition.notify_all()
        if self._thread:
            self._thread.join(4)
            require(not self._thread.is_alive(), "player_shutdown_timeout")

    @property
    def interrupted(self):
        return self._stopping.is_set() and not self._revoked

    def entry_url(self):
        with self._condition:
            require(self._thread and not self._stopping.is_set() and not self._revoked, "invalid_player_state")
            self._entry = secrets.token_urlsafe(32)
            self._expires = time.monotonic() + 60
            return f"{self._origin}/open/{self._entry}"

    def replace(self, snapshot):
        require(isinstance(snapshot, Snapshot) and snapshot.binding == self._binding, "wrong_cache_binding")
        snapshot.version
        with self._condition:
            require(not self._revoked and not self._stopping.is_set(), "invalid_player_state")
            self._snapshot = snapshot
            self._revision += 1
            self._displayed = None
            self._condition.notify_all()

    def revoke(self):
        with self._condition:
            self._revoked = True
            self._entry = self._snapshot = None
            self._condition.notify_all()

    def displayed(self):
        with self._condition:
            if self._displayed and self._snapshot and not self._stopping.is_set():
                generation, post, expiry = self._displayed
                if time.monotonic() < expiry and self._snapshot.applied:
                    return generation, post
            return None, None

    def _active(self):
        with self._condition:
            if self._revoked or self._stopping.is_set():
                abort(410)
            return self._snapshot

    def _authorize(self):
        if (request.remote_addr != LOOPBACK or request.environ.get("HTTP_HOST") != self._authority
                or request.headers.get("Origin", self._origin) != self._origin
                or request.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none")):
            abort(403)
        if request.endpoint in {"applied", "local_exit"}:
            if request.headers.get("Origin") != self._origin or request.mimetype != "application/json":
                abort(403)
        elif request.method not in ("GET", "HEAD"):
            abort(405)
        if request.endpoint == "enter":
            return
        if not same_secret(request.cookies.get(self._cookie), self._session):
            abort(403)
        if request.endpoint not in ("document", "disconnected") and (
                request.headers.get("Sec-Fetch-Site") == "none" or request.headers.get("Sec-Fetch-Dest") == "document"):
            abort(403)
        if request.endpoint not in ("events", "disconnected"):
            self._active()

    def _events(self, revision, disconnected):
        yield b": ready\n\n"
        while not disconnected():
            with self._condition:
                self._condition.wait_for(lambda: self._stopping.is_set() or self._revoked or revision != self._revision,
                                         timeout=2)
                if self._stopping.is_set():
                    return
                revoked = self._revoked
                changed = revision != self._revision
                revision = self._revision
            if revoked:
                yield b"event: revoked\ndata: 1\n\n"
                return
            if changed:
                yield b"event: changed\ndata: 1\n\n"
            else:
                yield b": alive\n\n"

    def _app(self):
        app = Flask(__name__, static_folder=None)
        app.url_map.merge_slashes = False
        app.before_request(self._authorize)
        app.after_request(protect)

        @app.get("/open/<token>")
        def enter(token):
            with self._condition:
                if (request.method != "GET" or not same_secret(token, self._entry)
                        or time.monotonic() >= self._expires):
                    abort(403)
                self._entry = None
                self._active()
            response = redirect("/" + self._screen, code=303)
            response.set_cookie(self._cookie, self._session, httponly=True, samesite="Strict")
            return response

        @app.get("/disconnected")
        def disconnected():
            if not self._revoked:
                abort(404)
            return Response(DISCONNECTED[self._language], mimetype="text/plain")

        @app.get("/tv")
        @app.get("/kiosk")
        @app.get("/kiosk/feed")
        def document():
            name = DOCUMENTS[self._screen].get(request.path)
            if not name:
                abort(404)
            return Response(self._active().page(f"{self._language}/{name}.html"), mimetype="text/html")

        @app.get("/api/version")
        def version():
            snapshot = self._active()
            return {**snapshot.version, "local_events": True, "local_revision": snapshot.display_revision,
                    "local_generation": snapshot.generation, **exit_capability()}

        @app.get("/api/saved-display")
        def saved():
            if request.args.getlist("screen") not in ([], [self._screen]):
                abort(404)
            snapshot = self._active()
            return {**snapshot.display, "local_events": True, "local_revision": snapshot.display_revision,
                    "local_volume": self._volume, "local_generation": snapshot.generation, **exit_capability()}

        def exit_capability():
            if self._screen == "kiosk" and self._exit_access and self._exit_access.active and self._request_exit:
                return {"local_exit": True}
            return {}

        @app.post("/api/local-exit")
        def local_exit():
            if not exit_capability():
                abort(404)
            if request.get_json() != {}:
                abort(400)
            with self._condition:
                current = time.monotonic()
                if current < self._next_exit:
                    abort(429)
                self._next_exit = current + 3
                self._request_exit(self)
            return Response(status=202)

        @app.post("/api/local-applied")
        def applied():
            data = request.get_json()
            if not isinstance(data, dict) or set(data) != {"generation", "revision", "pages", "post"}:
                abort(400)
            with self._condition:
                snapshot = self._active()
                post = data["post"]
                if (not positive(data["generation"]) or data["generation"] != snapshot.generation
                        or data["revision"] != snapshot.display_revision or data["pages"] != snapshot.version["web_version"]
                        or not snapshot.applied or post is not None and (
                            not positive(post) or not any(event["id"] == post for event in snapshot.display["events"]))):
                    abort(409)
                self._displayed = snapshot.generation, post, time.monotonic() + 45
            return Response(status=204)

        @app.get("/api/local-events")
        def events():
            if request.method != "GET":
                abort(405)
            if not self._streams.acquire(blocking=False):
                abort(429)
            stream = self._events(self._revision, request.environ["waitress.client_disconnected"])
            response = Response(stream, mimetype="text/event-stream")
            response.call_on_close(self._streams.release)
            return response

        @app.get("/web/<version>/static/<path:filename>")
        def asset(version, filename):
            snapshot = self._active()
            if snapshot.version["web_version"] != version:
                abort(404)
            try:
                data = snapshot.page("static/" + filename)
                return Response(data, mimetype=RESOURCE_TYPES[filename.rsplit(".", 1)[-1]])
            except KeyError:
                abort(404)

        @app.get("/static/uploads/<path:filename>")
        def media(filename):
            try:
                path = self._active().media(request.path)
                kind = MEDIA_TYPES[filename.rsplit(".", 1)[-1]]
            except KeyError:
                abort(404)
            return send_file(path, mimetype=kind, download_name=filename.rsplit("/", 1)[-1], conditional=True, etag=False)

        @app.errorhandler(UpdateError)
        @app.errorhandler(OSError)
        def unavailable(_error):
            return Response(status=410 if self._revoked else 503)

        return app
