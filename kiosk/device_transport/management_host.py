import hmac
import queue
import re
import secrets
import threading
import time

from flask import Flask, Response, abort, redirect, request
from waitress import create_server, wasyncore

from kiosk.config import Config

from .management import REQUEST_HEADERS, permitted_path
from .protocol import TransportError, check


LOOPBACK = "127.0.0.1"
UNREACHABLE = {
    "en": "The server could not be verified or reached. Check the connection and try again.",
    "ru": "Не удалось подключиться к серверу или проверить его. Проверьте соединение и повторите попытку.",
    "de": "Der Server ist nicht erreichbar oder konnte nicht überprüft werden. Prüfen Sie die Verbindung.",
}
DENIED = {
    "en": "This device is no longer approved for management. Contact the administrator.",
    "ru": "Устройство больше не имеет доступа к управлению. Обратитесь к администратору.",
    "de": "Dieses Gerät ist nicht mehr zur Verwaltung zugelassen. Wenden Sie sich an die Administration.",
}


def match(value, expected):
    return bool(value and expected and value.isascii() and hmac.compare_digest(value, expected))


class ManagementLogin:
    def __init__(self, device):
        self.device = device
        self.session = secrets.token_hex(16)
        self.cookie = None
        self.authenticated = False


class ManagementHost:
    def __init__(self, client, login=None):
        check(client.profile and client.profile["mode"] == "management", "management_denied", 403)
        self.client = client
        self._language = client.profile["language"]
        self.login = login or ManagementLogin(client.profile["device_id"])
        check(self.login.device == client.profile["device_id"], "management_denied", 403)
        self._session = self.login.session
        self._cookie = "axis_" + secrets.token_hex(12)
        self._secret = secrets.token_urlsafe(32)
        self._entry = None
        self._lock = threading.Lock()
        self._readers = queue.LifoQueue()
        for _ in range(4):
            self._readers.put(None)
        self._monitor = None
        self._thread = None
        self._closed = threading.Event()

    @property
    def _site_cookie(self):
        return self.login.cookie

    def start(self):
        check(not self._thread and not self._closed.is_set(), "host_already_started")
        channels = {}
        server = create_server(self._app(), map=channels, host=LOOPBACK, port=self.client.management_port,
                               threads=9, connection_limit=32, max_request_header_size=16384,
                               max_request_body_size=Config.MAX_CONTENT_LENGTH, log_socket_errors=False)
        try:
            if not self.client.management_port:
                self.client.remember_management_port(int(server.effective_port))
            self._authority = f"m-{self.client.profile['device_id']}.localhost:{server.effective_port}"
            self.origin = "http://" + self._authority
            self._thread = threading.Thread(target=self._serve, args=(server, channels),
                                            name="Management browser", daemon=True)
            self._thread.start()
        except Exception:
            server.task_dispatcher.shutdown(timeout=1)
            wasyncore.close_all(channels, ignore_all=True)
            raise
        return self.entry_url()

    def _serve(self, server, channels):
        try:
            while not self._closed.is_set():
                wasyncore.loop(timeout=0.1, count=1, map=channels)
        finally:
            self._closed.set()
            server.task_dispatcher.shutdown(timeout=10)
            wasyncore.close_all(channels, ignore_all=True)

    @property
    def interrupted(self):
        return self._closed.is_set()

    def serves(self, binding):
        profile = self.client.profile
        return bool(profile and not self.interrupted and binding == [profile["device_id"], self._session])

    def stop(self):
        self._closed.set()
        if self._thread:
            self._thread.join(12)
            check(not self._thread.is_alive(), "shutdown_timeout")
        self._entry = self._secret = None

    def entry_url(self, destination="/admin/posts"):
        check(destination in ("/admin", "/admin/posts", "/admin/posts/create", "/admin/training", "/admin/screens", "/admin/screens/pair", "/admin/login")
              or re.fullmatch(r"/admin/screens\?assign=[0-9a-f]{32}", destination), "management_denied", 403)
        with self._lock:
            check(self._thread and not self._closed.is_set() and self.client.profile, "host_unavailable")
            self._destination = destination
            self._entry = secrets.token_urlsafe(32)
            self._expires = time.monotonic() + 60
            return self.origin + "/open/" + self._entry

    def _guard(self):
        origin = request.headers.get("Origin")
        if (request.remote_addr != LOOPBACK or request.environ.get("HTTP_HOST") != self._authority
                or request.headers.get("Sec-Fetch-Site", "same-origin") not in {"same-origin", "none"}
                or origin is not None and origin != self.origin or request.method == "POST" and not origin):
            abort(403)
        if request.endpoint != "enter" and not match(request.cookies.get(self._cookie), self._secret):
            abort(403)

    def _send(self, query, headers):
        def send(client):
            return client.manage(self._session, request.method, request.path, query, headers, request.get_data())

        if request.method == "GET" and request.path.startswith("/static/"):
            reader = self._readers.get()
            try:
                reader = reader or self.client.management_reader()
                return send(reader)
            finally:
                self._readers.put(reader)
        if request.method == "GET" and request.path == "/admin/update/status":
            self._monitor = self._monitor or self.client.management_reader()
            return send(self._monitor)
        return send(self.client)

    def _forward(self):
        if not permitted_path(request.path):
            abort(404)
        headers = {name: request.headers[name] for name in REQUEST_HEADERS - {"Cookie"} if name in request.headers}
        if self.login.cookie:
            headers["Cookie"] = self.login.cookie
        try:
            query = request.query_string.decode("ascii")
        except UnicodeError:
            abort(400)
        status, response_headers, data = self._send(query, headers)
        cookie = response_headers.pop("Set-Cookie", None)
        if cookie and not self._read_only():
            self.login.cookie = cookie.partition(";")[0]
        if response_headers.get("Location") == "/admin/login" or status == 401:
            self.login.authenticated = False
        elif request.path == "/admin/sessions/status" and status == 200:
            from json import loads

            self.login.authenticated = loads(data).get("state") == "active"
        elif status == 200 and request.path in {"/admin", "/admin/posts", "/admin/screens", "/admin/posts/create", "/admin/training"}:
            self.login.authenticated = True
        if "Location" in response_headers:
            location = response_headers["Location"]
            check(location.startswith("/") and not location.startswith("//") and "\\" not in location,
                  "invalid_redirect")
        return Response(data, status=status, headers=response_headers)

    def _read_only(self):
        return request.method == "GET" and (request.path.startswith("/static/") or request.path == "/admin/update/status")

    def _app(self):
        app = Flask(__name__, static_folder=None)
        app.config["MAX_CONTENT_LENGTH"] = Config.MAX_CONTENT_LENGTH
        app.url_map.merge_slashes = False
        app.before_request(self._guard)

        @app.after_request
        def secure(response):
            response.headers.update({
                "Cache-Control": "no-store", "Referrer-Policy": "no-referrer" if request.endpoint == "enter" else "same-origin",
                "X-Content-Type-Options": "nosniff", "X-Frame-Options": "SAMEORIGIN",
                "Cross-Origin-Resource-Policy": "same-origin", "Cross-Origin-Opener-Policy": "same-origin",
            })
            response.headers.add("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                 "img-src 'self' data: blob:; media-src 'self' blob:; frame-ancestors 'self'; "
                                 "object-src 'none'; form-action 'self'; base-uri 'none'")
            return response

        @app.get("/open/<token>")
        def enter(token):
            with self._lock:
                if (request.method != "GET" or self._closed.is_set() or not match(token, self._entry)
                        or time.monotonic() >= self._expires):
                    abort(403)
                self._entry = None
                response = redirect(self._destination, code=303)
                response.set_cookie(self._cookie, self._secret, httponly=True, samesite="Strict")
                return response

        @app.route("/<path:resource>", methods=["GET", "POST"])
        def forward(resource):
            from contextlib import nullcontext

            with nullcontext() if self._read_only() else self._lock:
                if self._closed.is_set():
                    abort(410)
                try:
                    return self._forward()
                except TransportError as error:
                    if error.status == 403:
                        if not self._read_only():
                            self.login.cookie = None
                            self.login.authenticated = False
                        return Response(DENIED[self._language], 403, mimetype="text/plain")
                    return Response(UNREACHABLE[self._language], error.status or 503, mimetype="text/plain")

        return app
