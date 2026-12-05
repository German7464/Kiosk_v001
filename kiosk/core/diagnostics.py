import errno
import json
import logging
import os
import re
import sqlite3
import threading
import time
from collections import deque
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler


BUILD_VERSION = "1.0.0-light.1"
MAX_BYTES = 2 * 1024 * 1024
BACKUPS = 2
COMPONENTS = ("launcher", "server")
EVENTS = frozenset({
    "launcher_started", "worker_started", "server_start_requested", "server_ready",
    "server_stop_requested", "server_stopped", "server_exited", "server_start_failed",
    "settings_read_failed", "settings_write_failed", "database_failed", "file_write_failed",
    "browser_start_failed", "ui_callback_failed", "pipe_failed", "server_stop_failed",
    "journal_unavailable",
    "display_image_failed", "display_audio_failed", "display_update_failed",
})
REASONS = frozenset({
    "normal", "unexpected", "permission", "disk_full", "storage", "database", "busy",
    "invalid", "address_resolution", "bind", "port_unavailable", "waitress", "protocol",
    "spawn", "readiness_timeout", "browser_unavailable", "browser_spawn", "browser_exited",
    "fullscreen_timeout", "close", "timeout",
})
FAILURES = frozenset(event for event in EVENTS if event.endswith("failed"))
TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}\+00:00")
VERSION = re.compile(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}-light\.[0-9]{1,6}")
FIELDS = {"time", "version", "component", "event", "reason", "code", "count", "view"}
VIEW_ERRORS = {"image_failed": "display_image_failed", "audio_failed": "display_audio_failed", "update_failed": "display_update_failed"}
VIEW_SCREENS = {"kiosk": "Киоск", "tv": "ТВ"}


def valid_view(view):
    if not isinstance(view, dict) or set(view) not in (
        {"screen", "post", "position", "total"}, {"screen", "post", "position", "total", "slide", "slides"}
    ):
        return False
    screen = view["screen"]
    if not isinstance(screen, str) or screen not in VIEW_SCREENS:
        return False
    if any(type(view[key]) is not int for key in view.keys() - {"screen"}):
        return False
    return (
        1 <= view["post"] <= 2 ** 53 - 1
        and 1 <= view["position"] <= view["total"] <= 2 ** 31
        and ("slide" not in view or 1 <= view["slide"] <= view["slides"] <= 20)
    )


def view_text(view):
    text = f'{VIEW_SCREENS[view["screen"]]} · пост {view["post"]} · {view["position"]} из {view["total"]}'
    if "slide" in view:
        text += f' · слайд {view["slide"]} из {view["slides"]}'
    return text


def utc_timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def error_code(error):
    value = getattr(error, "winerror", None) or getattr(error, "errno", None) or getattr(error, "sqlite_errorcode", None)
    return value if type(value) is int and -(2 ** 31) <= value < 2 ** 32 else None


def error_reason(error):
    code = error_code(error)
    if isinstance(error, sqlite3.Error):
        primary = code & 0xFF if code is not None else None
        if primary == sqlite3.SQLITE_FULL:
            return "disk_full"
        if primary in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return "busy"
        return "database"
    if code in (errno.ENOSPC, 112):
        return "disk_full"
    if isinstance(error, PermissionError):
        return "permission"
    if isinstance(error, (ValueError, TypeError)):
        return "invalid"
    return "storage" if isinstance(error, OSError) else "unexpected"


def lock_writer(path):
    stream = path.open("a+b")
    try:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        stream.close()
        raise
    return stream


class JournalHandler(RotatingFileHandler):
    def __init__(self, path, limit, backups, on_failure):
        self.on_failure = on_failure
        self.failed = False
        super().__init__(path, maxBytes=limit, backupCount=backups, encoding="utf-8")

    def _open(self):
        return open(self.baseFilename, self.mode, encoding=self.encoding, newline="\n")

    def emit(self, record):
        if not self.failed:
            super().emit(record)

    def handleError(self, record):
        self.failed = True
        self.on_failure()


class DiagnosticJournal:
    def __init__(self, directory, component, on_unavailable=lambda: None, limit=MAX_BYTES, backups=BACKUPS):
        if component not in COMPONENTS:
            raise ValueError("Invalid diagnostic component")
        self.directory = directory
        self.component = component
        self.on_unavailable = on_unavailable
        self.unavailable = False
        self.lock = threading.RLock()
        self.history = deque(maxlen=32)
        self.pending = {}
        self.view_updates = {}
        self.view_errors = {screen: deque(maxlen=60) for screen in VIEW_SCREENS}
        self.writer = None
        self.handler = None
        self.logger = logging.Logger("kiosk.diagnostic." + component, logging.INFO)
        try:
            directory.mkdir(parents=True, exist_ok=True)
            self.writer = lock_writer(directory / f"{component}.lock")
            self.handler = JournalHandler(directory / f"{component}.log", limit, backups, self.mark_unavailable)
            self.logger.addHandler(self.handler)
        except OSError:
            self.mark_unavailable()

    def mark_unavailable(self):
        if not self.unavailable:
            self.unavailable = True
            self.on_unavailable()

    def record(self, event, reason="normal", code=None, view=None):
        if event not in EVENTS or reason not in REASONS or (code is not None and (type(code) is not int or not -(2 ** 31) <= code < 2 ** 32)):
            return
        if view is not None and (event not in VIEW_ERRORS.values() or not valid_view(view)):
            return
        with self.lock:
            now = time.monotonic()
            self.flush_repeats(now)
            if event in FAILURES:
                key = event, reason, tuple(sorted(view.items())) if view else ()
                if key in self.pending:
                    deadline, previous_code, count = self.pending[key]
                    self.pending[key] = deadline, previous_code, count + 1
                    return
                if len(self.pending) < 128:
                    self.pending[key] = now + 30, code, 0
            self.emit(event, reason, code, view=view)

    def flush_repeats(self, now):
        for key, (deadline, code, count) in list(self.pending.items()):
            if now >= deadline:
                del self.pending[key]
                if count:
                    event, reason, view = key
                    self.emit(event, reason, code, count, dict(view) if view else None)

    def emit(self, event, reason, code, count=None, view=None):
        record = {
            "time": utc_timestamp(),
            "version": BUILD_VERSION,
            "component": self.component,
            "event": event,
        }
        if reason != "normal":
            record["reason"] = reason
        if code is not None:
            record["code"] = code
        if count is not None:
            record["count"] = count
        if view is not None:
            record["view"] = view
        line = json.dumps(record, separators=(",", ":"))
        self.history.append(line)
        if self.handler is not None:
            self.logger.info(line)

    def report_view(self, view, error=None):
        if self.component != "server" or not valid_view(view) or (error is not None and error not in VIEW_ERRORS):
            return
        screen = view["screen"]
        with self.lock:
            now = time.monotonic()
            if (
                error is None and self.handler is not None and not self.unavailable
                and now - self.view_updates.get(screen, -float("inf")) >= 0.4
            ):
                self.view_updates[screen] = now
                path = self.directory / f"view-{screen}.json"
                temporary = path.with_suffix(".tmp")
                try:
                    temporary.write_text(json.dumps({"time": utc_timestamp(), "view": view}), encoding="ascii")
                    temporary.replace(path)
                except OSError:
                    self.mark_unavailable()
            if error is not None:
                recent = self.view_errors[screen]
                if len(recent) < recent.maxlen or now - recent[0] >= 60:
                    recent.append(now)
                    self.record(VIEW_ERRORS[error], view=view)

    def recent_views(self):
        for screen in VIEW_SCREENS:
            try:
                with (self.directory / f"view-{screen}.json").open("rb") as stream:
                    record = json.loads(stream.read(513))
                if (
                    isinstance(record, dict) and set(record) == {"time", "view"} and TIMESTAMP.fullmatch(record["time"])
                    and valid_view(record["view"]) and record["view"]["screen"] == screen
                ):
                    yield f'{record["time"]} · {view_text(record["view"])}'
            except (OSError, ValueError, TypeError):
                continue

    def summary(self):
        with self.lock:
            self.flush_repeats(float("inf"))
            lines = list(self.history)
        for component in COMPONENTS:
            for suffix in (".log.1", ".log"):
                try:
                    with (self.directory / (component + suffix)).open("rb") as stream:
                        size = stream.seek(0, os.SEEK_END)
                        stream.seek(max(0, size - 16384))
                        lines.extend(line.decode("ascii", errors="ignore") for line in stream.read(16384).splitlines())
                except OSError:
                    continue
        records = {safe for line in lines if (safe := safe_record(line)) is not None}
        lines = [f"Kiosk Light v1 · {BUILD_VERSION}", *self.recent_views(), *sorted(records, key=record_time)[-16:]]
        return "\n".join(lines)

    def close(self):
        with self.lock:
            self.flush_repeats(float("inf"))
            if self.handler is not None:
                self.logger.removeHandler(self.handler)
                try:
                    self.handler.close()
                except OSError:
                    self.mark_unavailable()
                self.handler = None
            if self.writer is not None:
                try:
                    self.writer.close()
                except OSError:
                    self.mark_unavailable()
                self.writer = None


def safe_record(line):
    if len(line) > 512:
        return None
    try:
        record = json.loads(line)
        if (
            isinstance(record, dict)
            and record.keys() <= FIELDS
            and TIMESTAMP.fullmatch(record["time"])
            and VERSION.fullmatch(record["version"])
            and record["component"] in COMPONENTS
            and record["event"] in EVENTS
            and record.get("reason", "normal") in REASONS
            and ("code" not in record or type(record["code"]) is int and -(2 ** 31) <= record["code"] < 2 ** 32)
            and ("count" not in record or type(record["count"]) is int and 1 <= record["count"] <= 2 ** 31)
            and ("view" not in record or record["event"] in VIEW_ERRORS.values() and valid_view(record["view"]))
        ):
            return json.dumps(record, separators=(",", ":"), sort_keys=True)
    except (ValueError, KeyError, TypeError):
        return None


def record_time(line):
    return json.loads(line)["time"]
