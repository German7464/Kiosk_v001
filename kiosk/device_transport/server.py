import logging
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone

from cheroot.wsgi import Server
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge
from werkzeug.wrappers import Request, Response

from kiosk.core.request_security import AuthenticationLimiter
from kiosk.database import get_database
from kiosk.features.devices import exit_code, display_exit, feeds
from kiosk.features.devices.registration import Registration, RegistrationError, site_record
from kiosk.features.devices.sync import SyncError
from kiosk.updates.platform import file_lock
from kiosk.updates.storage import HEX, Installation, UpdateError, canonical, valid_id

from .enrollment import Enrollment
from .identity import Identity
from .management import MANAGEMENT_UPLOAD, dispatch
from .permissions import ManagementPermissions
from .protocol import MAX_REQUEST, Challenges, TransportError, binary, check, document, encode, matches, verification
from .rollout import SoftwareRollout
from .transfers import Transfers


FIELDS = {
    "begin": {"platform"},
    "invitation": {"request_id", "invitation"},
    "cancel": {"request_id", "cancel_token"},
    "status": set(),
    "display-exit": {"username", "password"},
    "heartbeat": {"generation"},
    "fetch": {"generation", "sha256", "offset", "length"},
    "manage": set(),
    "software": {"version", "pages", "report"},
    "software-chunk": {"id", "offset", "length"},
    "request-management": {"public_key", "proof"},
    "cancel-management": {"request_id"},
    "request-switch": {"destination_id", "name", "verification", "request_id"},
    "cancel-switch": {"switch_id"},
    "confirm-switch": {"switch_id"},
    "retire-switch": {"switch_id"},
}


class DeviceListener(Server):
    def error_log(self, msg="", level=logging.INFO, traceback=False):
        if level >= logging.ERROR and self.ready:
            logging.getLogger(__name__).error("Device transport connection failed")


class DeviceServer:
    def __init__(self, app, sync, root, *, create=False):
        self.app = app
        self.sync = sync
        self.installation = Installation(app.config["INSTALL_DIR"])
        self.software = SoftwareRollout(self.installation, sync)
        self._site = Identity(root, "server", create)
        self.lease = self._site.path.parent / "service.lock"
        self.public_key = self._site.public_key
        self._ca = binary(self._site.record["ca"])
        self.registration = Registration(self._site.pairing_key)
        self.exit_attempts = AuthenticationLimiter(account_limit=8, source_limit=20)
        self.management = ManagementPermissions(self)
        self.enrollment = Enrollment(self)
        self.transfers = Transfers(self)
        self._attempts = AuthenticationLimiter(account_limit=120, source_limit=120)
        self._listener = None
        self.port = None
        self._renew_lock = threading.Lock()
        self.renewal_error = None

    def configure(self, *, username, password, name, initial_language=None):
        with self.app.app_context():
            return self.registration.configure(get_database(), username=username, password=password,
                                               name=name, public_key=self.public_key, initial_language=initial_language)

    def _checked_database(self):
        database = get_database()
        site = site_record(database)
        if site["public_key"] != self.public_key:
            raise RegistrationError("site_identity_mismatch")
        return database, site

    def _verification(self, database, ticket_id):
        row = database.execute("SELECT public_key FROM pairing_requests WHERE id=?", (ticket_id,)).fetchone()
        if not row:
            raise RegistrationError("request_closed")
        return verification(self._ca, row["public_key"])

    def pending(self, *, username, password):
        with self.app.app_context():
            database, _ = self._checked_database()
            rows = self.registration.pending(database, username=username, password=password)
            return [{**row, "verification": self._verification(database, row["id"])} for row in rows]

    def review_pending(self, *, username, password):
        with self.app.app_context():
            database, _ = self._checked_database()
            rows, review = self.registration.review_pending(database, username=username, password=password)
            entries = [{**row, "verification": self._verification(database, row["id"])} for row in rows]

        def approve(ticket_id, code, verification, **settings):
            with self.app.app_context():
                db, _ = self._checked_database()
                if not matches(verification, self._verification(db, ticket_id)):
                    raise RegistrationError("verification_mismatch")
                return review(db, ticket_id, code, **settings)

        return entries, approve

    def approve(self, ticket_id, code, *, verification, username, password, name, mode, language, volume):
        with self.app.app_context():
            database, _ = self._checked_database()
            if not matches(verification, self._verification(database, ticket_id)):
                raise RegistrationError("verification_mismatch")
            return self.registration.approve(database, ticket_id, code, username=username, password=password,
                                             name=name, mode=mode, language=language, volume=volume)

    def approve_local(self, client, *, username, password, name, language):
        check(self.port is not None, "server_not_running")
        client.require_unpaired()
        with self.app.app_context():
            database, site = self._checked_database()
            device_id = self.registration.approve_local(database, username=username, password=password, name=name,
                                                        public_key=client.public_key, language=language)
            profile = self._status(database, client.public_key, site["server_id"])
            client.bind_local(self._ca, self.port, profile)
            return device_id

    def replace_local(self, create, *, username, password, language):
        check(self.port is not None, "server_not_running")
        with self.app.app_context():
            database, site = self._checked_database()

            def prepare(identifier):
                client = create(identifier)
                client.require_unpaired()

                def bind():
                    profile = self._status(database, client.public_key, site["server_id"])
                    client.bind_local(self._ca, self.port, profile)

                return client, bind

            return self.registration.replace_local(database, username=username, password=password, language=language,
                                                   prepare=prepare)

    def revoke(self, device_id, *, username, password):
        with self.app.app_context():
            database, _ = self._checked_database()
            self.registration.revoke(database, device_id, username=username, password=password)

    def _status(self, database, key, server_id):
        row = database.execute(
            "SELECT id, name, mode, language, volume, revoked_at FROM devices WHERE public_key=?", (key,),
        ).fetchone()
        if row:
            check(row["revoked_at"] is None, "revoked_device", 403)
            result = {"device_id": row["id"], "name": row["name"], "mode": row["mode"], "language": row["language"],
                      "volume": row["volume"], "server_id": server_id, "server_version": self.installation.active()["version"]}
            if row["mode"] == "management":
                parent = database.execute("SELECT value FROM settings WHERE key=?", ("management_parent." + row["id"],)).fetchone()
                if parent:
                    result["parent_device_id"] = parent[0]
            elif database.execute(
                """SELECT 1 FROM devices d JOIN settings s ON s.key='management_parent.' || d.id
                   WHERE s.value=? AND d.revoked_at IS NULL AND d.management_allowed=1""", (row["id"],),
            ).fetchone():
                result["management_allowed"] = True
            return result
        now = int(time.time())
        pending = database.execute(
            """SELECT 1 FROM pairing_requests WHERE public_key=? AND status='pending'
               AND created_at<=? AND expires_at>?""", (key, now, now),
        ).fetchone()
        check(pending or self.management.awaiting(key), "request_closed", 403)
        return {"pending": True}

    def _action(self, action, database, key, data, source):
        if action == "begin":
            ticket = self.registration.begin(database, public_key=key, server_id=self.server_id, source=source,
                                             platform=data["platform"])
            return {"request_id": ticket.request_id, "expires_at": ticket.expires_at, "code": ticket.code,
                    "cancel_token": encode(ticket.cancel_token)}
        if action == "cancel":
            request_id = data["request_id"]
            check(valid_id(request_id, HEX) and database.execute(
                "SELECT 1 FROM pairing_requests WHERE id=? AND public_key=?", (request_id, key),
            ).fetchone(), "invalid_cancellation", 403)
            self.registration.cancel(database, request_id, binary(data["cancel_token"]))
            return {"cancelled": True}
        if action == "status":
            return self._status(database, key, self.server_id)
        if action == "invitation":
            self.enrollment.redeem(database, key, source, **data)
            return self._status(database, key, self.server_id)
        row = database.execute("SELECT id, revoked_at FROM devices WHERE public_key=?", (key,)).fetchone()
        check(row, "device_denied", 403)
        check(row["revoked_at"] is None, "revoked_device", 403)
        if action == "display-exit":
            return display_exit.authenticate(database, row["id"], data["username"], data["password"], self.exit_attempts)
        if action == "manage":
            return dispatch(self.app, database, row["id"], source, data, enrollment=self.enrollment)
        if action == "request-management":
            return self.management.begin(database, row["id"], source, **data)
        if action == "cancel-management":
            return self.management.cancel(row["id"], **data)
        if action == "request-switch":
            return self.transfers.begin(database, row["id"], source, **data)
        if action in ("cancel-switch", "confirm-switch", "retire-switch"):
            return self.transfers.finish(database, row["id"], action=action, **data)
        if action == "software":
            result = self.software.offer(database, row["id"], **data)
            if feeds.value(database,"app." + row["id"]) != data["version"]:
                with database:
                    feeds.put(database,"app." + row["id"],data["version"])
            return result
        if action == "software-chunk":
            return self.software.chunk(row["id"], data["id"], data["offset"], data["length"])
        if action == "heartbeat":
            ready = data.pop("feed_model", "") == feeds.MODEL
            check(ready or not feeds.enabled(database), "incompatible_client", 409)
            stamp = "ready." + row["id"]
            if ready != (feeds.value(database, stamp) == feeds.MODEL):
                with database:
                    feeds.put(database, stamp, feeds.MODEL if ready else "")
            return self.sync.heartbeat(row["id"], **data)
        return self.sync.fetch(row["id"], **data)

    def _dispatch(self, request):
        check(request.is_secure and not request.query_string, "invalid_request", 400)
        check(request.path.startswith("/v1/"), "unknown_route", 404)
        action = request.path[4:]
        source = request.remote_addr
        if request.method == "GET" and action == "identity":
            delay = self._attempts.reserve(source, "identity")
            if delay:
                raise TransportError("rate_limited", 429, delay)
            return {"server_id": self.server_id, "name": self.name, "nonce": self._challenges.issue()}, {}
        check(request.method == "POST", "unknown_route", 404)
        binary_request = action == "manage"
        media = "application/octet-stream" if binary_request else "application/json"
        size = MANAGEMENT_UPLOAD if binary_request else MAX_REQUEST
        check(request.mimetype == media and 0 < (request.content_length or 0) <= size, "invalid_request", 400)
        body = request.get_data()
        check(action in FIELDS, "unknown_route", 404)
        key = self._challenges.consume(request.headers, self.server_id, action, body)
        data = body
        receipt = None
        if not binary_request:
            data = document(body, 400)
            fields = FIELDS[action]
            if action == "heartbeat" and "feed_model" in data:
                fields = fields | {"feed_model"}
            if action == "heartbeat" and "report" in data:
                fields = fields | {"report"}
            if action == "heartbeat" and "exit_code" in data:
                receipt = data.pop("exit_code")
                check(exit_code.valid_receipt(receipt), "invalid_request", 400)
            check(data.keys() == fields, "invalid_request", 400)
        headers = {}
        with self.app.app_context():
            database = get_database()
            site = database.execute("SELECT server_id, public_key FROM site_identity WHERE singleton=1").fetchone()
            check(site and site["server_id"] == self.server_id and site["public_key"] == self.public_key,
                  "site_identity_mismatch", 503)
            result = self._action(action, database, key, data, source)
            if action == "heartbeat":
                profile = self._status(database, key, self.server_id)
                check(result.get("screen", profile["mode"]) == profile["mode"], "stale_generation", 409)
                if self.software.available:
                    headers["X-Axis-Software"] = "1"
                headers["X-Axis-Version"] = profile["server_version"]
                headers["X-Axis-Profile"] = encode(canonical(profile))
                if feeds.enabled(database):
                    headers["X-Axis-Recovery"] = display_exit.recovery_key(self.registration,profile["device_id"]).hex()
                if profile["mode"] == "kiosk":
                    grant = exit_code.delivery(database, profile["device_id"], receipt)
                    if grant:
                        headers[exit_code.EXIT_HEADER] = encode(canonical(grant))
        headers["X-Axis-Nonce"] = self._challenges.issue(key)
        return result, headers

    def _serve(self, environ, start_response):
        request = Request(environ)
        request.max_content_length = MANAGEMENT_UPLOAD
        status, headers = 200, {}
        try:
            data, headers = self._dispatch(request)
        except (TransportError, SyncError) as error:
            status, data = error.status or 400, {"error": error.code}
            if error.retry_after:
                headers["Retry-After"] = str(error.retry_after)
        except RegistrationError as error:
            status, data = 403, {"error": str(error)}
            if str(error) == "rate_limited":
                status, headers["Retry-After"] = 429, "300"
        except (ValueError, BadRequest, RequestEntityTooLarge):
            status, data = 400, {"error": "invalid_request"}
        except (OSError, sqlite3.Error, UpdateError):
            status, data = 503, {"error": "service_unavailable"}
        headers["X-Axis-Feeds"] = "1"
        headers["Cache-Control"] = "no-store"
        raw = isinstance(data, bytes)
        response = Response(data if raw else canonical(data), status=status, headers=headers,
                            mimetype="application/octet-stream" if raw else "application/json")
        return response(environ, start_response)

    @property
    def interrupted(self):
        return self._listener is not None and not self._stopping.is_set() and not self._thread.is_alive()

    def start(self, host="127.0.0.1", port=5443):
        check(self._listener is None, "server_running")
        with self.app.app_context():
            _, site = self._checked_database()
            self.server_id, self.name = site["server_id"], site["name"]
        self._challenges = Challenges()
        listener = DeviceListener((host, port), self._serve, numthreads=8, accepted_queue_size=32, timeout=5)
        listener.max_request_body_size = MANAGEMENT_UPLOAD
        listener.max_request_header_size = 16384
        listener.ssl_adapter, self._expires = self._site.tls()
        self._running = file_lock(self.lease)
        self._running.__enter__()
        try:
            if self.software.available:
                with self.app.app_context():
                    try:
                        self.software.recover_activation(get_database())
                    except (UpdateError, OSError, ValueError, TypeError, KeyError):
                        logging.getLogger(__name__).error("Could not resume software delivery")
            listener.prepare()
        except BaseException:
            self._running.__exit__(None, None, None)
            raise
        self._listener = listener
        self.port = listener.socket.getsockname()[1]
        self._stopping = threading.Event()
        self._thread = threading.Thread(target=listener.serve, name="Device HTTPS", daemon=True)
        self._renewal = threading.Thread(target=self._renew_loop, name="Device TLS renewal", daemon=True)
        self._thread.start()
        self._renewal.start()
        return self.port

    @property
    def certificate_expiry(self):
        check(self._listener is not None, "server_not_running")
        return self._expires

    def rotate_tls(self, *, username, password):
        with self.app.app_context():
            database, _ = self._checked_database()
            with self.registration._owner(database, username, password) as (site, _):
                check(site["public_key"] == self.public_key, "site_identity_mismatch")
                self.renew(force=True)
                return self.certificate_expiry

    def renew(self, *, force=False):
        with self._renew_lock:
            check(self._listener is not None and not self._stopping.is_set(), "server_not_running")
            if not force and self._expires > datetime.now(timezone.utc) + timedelta(days=1):
                return False
            try:
                adapter, expires = self._site.tls()
            except (OSError, ValueError, TransportError):
                self.renewal_error = "certificate_renewal_failed"
                raise TransportError(self.renewal_error) from None
            self._listener.ssl_adapter = adapter
            self._expires = expires
            self.renewal_error = None
            return True

    def _renew_loop(self):
        while not self._stopping.wait(3600):
            try:
                self.renew()
            except TransportError:
                continue

    def stop(self):
        if self._listener is not None:
            with self._renew_lock:
                self._stopping.set()
            self._renewal.join(10)
            self._listener.stop()
            self._thread.join(10)
            check(not self._thread.is_alive() and not self._renewal.is_alive(), "shutdown_timeout")
            self._listener = self.port = None
            self.management = ManagementPermissions(self)
            self.enrollment = Enrollment(self)
            self.transfers = Transfers(self)
            self._running.__exit__(None, None, None)
