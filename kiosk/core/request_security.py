import hashlib
import hmac
import math
import secrets
import threading
import time
from collections import deque

from werkzeug.exceptions import RequestEntityTooLarge

from flask import current_app, g, jsonify, render_template, request, session

from kiosk.core.i18n import translate
from kiosk.core.images import InvalidImage
from kiosk.database import get_database


KIOSK_PASSWORD_ENDPOINTS = {"admin.fullscreen_validate", "admin.kiosk_login"}


class AuthenticationLimiter:
    def __init__(self, account_limit=10, source_limit=40, window=60, capacity=2048):
        self.account_limit = account_limit
        self.source_limit = source_limit
        self.window = window
        self.capacity = capacity
        self.entries = {}
        self.lock = threading.Lock()

    def reserve(self, source, username):
        account = hashlib.sha256(username.encode("utf-8", errors="replace")).hexdigest()
        limits = ((('source', source), self.source_limit), (('account', source, account), self.account_limit))
        with self.lock:
            now = time.monotonic()
            for key in list(self.entries):
                queue = self.entries[key]
                while queue and queue[0] <= now - self.window:
                    queue.popleft()
                if not queue:
                    del self.entries[key]
            waits = [self.entries[key][0] + self.window - now for key, limit in limits if len(self.entries.get(key, ())) >= limit]
            missing = sum(key not in self.entries for key, limit in limits)
            if len(self.entries) + missing > self.capacity:
                waits.append(min(queue[0] + self.window - now for queue in self.entries.values()))
            if waits:
                return max(1, math.ceil(max(waits)))
            for key, limit in limits:
                self.entries.setdefault(key, deque()).append(now)
        return 0


def csrf_token():
    token = session.get("csrf_token")
    if not isinstance(token, str) or len(token) != 64 or not token.isascii():
        token = secrets.token_hex(32)
        session["csrf_token"] = token
    return token


def security_error(message, status, retry_after=None):
    row = get_database().execute("SELECT value FROM settings WHERE key = 'interface_language'").fetchone()
    language = row["value"] if row is not None else "en"
    if request.endpoint in KIOSK_PASSWORD_ENDPOINTS:
        response = jsonify(success=False, error=translate(message, language))
        response.status_code = status
    else:
        response = current_app.make_response((render_template("admin_security_error.html", message=message), status))
    if retry_after is not None:
        response.headers["Retry-After"] = str(retry_after)
    response.headers["Cache-Control"] = "no-store"
    return response


def protect_admin_request():
    if request.content_length is not None and request.content_length > current_app.config["MAX_CONTENT_LENGTH"]:
        raise RequestEntityTooLarge()
    if request.blueprint != "admin" or request.method in {"GET", "HEAD", "OPTIONS"}:
        return None
    if any(len(value.encode("utf-8")) > current_app.config["MAX_FORM_MEMORY_SIZE"] for name, values in request.form.lists() for value in values):
        raise RequestEntityTooLarge()
    supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token")
    if request.endpoint == "admin.training_view":
        from kiosk.features.training.storage import practice_csrf

        valid = isinstance(supplied, str) and supplied.isascii() and hmac.compare_digest(
            supplied, practice_csrf(request.view_args["ticket"]))
    else:
        valid = valid_csrf(supplied)
    if not valid:
        return security_error("security.request_expired", 403)
    if request.endpoint in KIOSK_PASSWORD_ENDPOINTS:
        payload = request.get_json(silent=True) if request.is_json else request.form
        if not hasattr(payload, "get"):
            return security_error("security.invalid_credentials", 400)
        return None
    return None


def reserve_password_work(source, username, *, heavy=True):
    retry = current_app.extensions["authentication_limiter"].reserve(source, username)
    if retry or not heavy:
        return retry
    busy = current_app.extensions["password_workers"]
    if not busy.acquire(blocking=False):
        return 2
    try:
        retry = current_app.extensions["authentication_global_limiter"].reserve("all", "admin")
        if retry:
            busy.release()
        else:
            g.password_slot = busy
        return retry
    except BaseException:
        busy.release()
        raise


def release_password_work(_error):
    slot = g.pop("password_slot", None)
    if slot:
        slot.release()


def valid_csrf(supplied):
    expected = session.get("csrf_token")
    return (
        isinstance(expected, str) and isinstance(supplied, str)
        and len(expected) == len(supplied) == 64 and expected.isascii() and supplied.isascii()
        and hmac.compare_digest(expected, supplied)
    )


def configure_request_security(app):
    app.register_error_handler(413, lambda error: security_error("security.upload_limit", 413))
    app.register_error_handler(InvalidImage, lambda error: security_error("security.invalid_upload", 400))
    app.extensions["authentication_limiter"] = AuthenticationLimiter()
    app.extensions["authentication_global_limiter"] = AuthenticationLimiter(account_limit=30, source_limit=30)
    app.extensions["password_workers"] = threading.BoundedSemaphore(2)
    app.jinja_env.globals["csrf_token"] = csrf_token
    app.before_request(protect_admin_request)
    app.after_request(prevent_form_caching)
    app.teardown_request(release_password_work)


def prevent_form_caching(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if response.mimetype == "text/html":
        response.headers["Cache-Control"] = "no-store"
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Content-Security-Policy", "frame-ancestors 'self'; object-src 'none'; base-uri 'self'")
    if request.blueprint == "api":
        response.headers["Cache-Control"] = "no-store"
    return response
