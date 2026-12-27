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
from pathlib import Path

from kiosk.core.branding import PRODUCT_NAME
from kiosk.core.diagnostic_reports import REPORT_EXCLUSIONS, RETENTION, ReportStore, stamp
from kiosk.core.diagnostic_training import valid_details


SOURCE_VERSION = "1.0.0-light.1"
VERSION = re.compile(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}-light\.[0-9]{1,6}")
IDENTIFIER = re.compile(r"[0-9a-f]{32}")
BUILD_PATTERN = re.compile(r"[0-9a-f]{40}")
LOCATION = re.compile(r"kiosk/(?:[a-z_]+/)*[a-z_]+\.py:[1-9][0-9]{0,5}")
KINDS = {"Exception", "OSError", "RuntimeError", "ValueError", "TypeError", "KeyError", "AttributeError", "SQLiteError"}


def build_identity():
    import sys

    if not getattr(sys, "frozen", False):
        return SOURCE_VERSION, None
    root = Path(sys._MEIPASS)
    for path in (root / "display-lab/lab.json", root / "update-release.json"):
        try:
            with path.open("rb") as stream:
                release = json.loads(stream.read(4097))
            version, build = release["version"], release.get("build")
            if not isinstance(version, str) or not VERSION.fullmatch(version):
                return "unknown", None
            if not build and path.parent == root:
                try:
                    with (root / "build-id.txt").open(encoding="ascii") as stream:
                        build = stream.read(128).strip()
                except (OSError, UnicodeError):
                    build = None
            return version, build if isinstance(build, str) and BUILD_PATTERN.fullmatch(build) else None
        except FileNotFoundError:
            continue
        except (OSError, ValueError, RecursionError, TypeError, KeyError):
            return "unknown", None
    return "unknown", None


BUILD_VERSION, BUILD_ID = build_identity()
MAX_BYTES = 2 * 1024 * 1024
BACKUPS = 2
COMPONENTS = ("launcher", "server")
EVENTS = frozenset({
    "launcher_started", "launcher_ready", "worker_started", "server_start_requested", "server_ready",
    "server_stop_requested", "server_stopped", "server_exited", "server_start_failed",
    "settings_read_failed", "settings_write_failed", "database_failed", "file_write_failed",
    "browser_start_failed", "ui_callback_failed", "pipe_failed", "server_stop_failed",
    "journal_unavailable", "request_failed", "display_connection_lost", "display_connection_restored",
    "display_image_failed", "display_audio_failed", "display_update_failed", "training",
})
REASONS = frozenset({
    "normal", "unexpected", "permission", "disk_full", "storage", "database", "busy",
    "invalid", "address_resolution", "bind", "port_unavailable", "waitress", "protocol",
    "spawn", "readiness_timeout", "browser_unavailable", "browser_spawn", "browser_exited",
    "fullscreen_timeout", "close", "timeout", "update_unavailable",
})
FAILURES = frozenset(event for event in EVENTS if event.endswith("failed"))
REPORT_EVENTS = (FAILURES - REPORT_EXCLUSIONS) | {"server_exited", "display_connection_lost", "journal_unavailable"}
RECOVERY_EVENTS = {
    "server_ready": ("server_start_failed", "server_exited"),
    "server_stopped": ("server_stop_failed", "pipe_failed"),
    "display_connection_restored": ("display_connection_lost",),
}
TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}\+00:00")
FIELDS = {"time", "version", "component", "event", "reason", "code", "count", "view", "screen", "device",
          "operation", "build", "location", "kind"}
VIEW_ERRORS = {"image_failed": "display_image_failed", "audio_failed": "display_audio_failed", "update_failed": "display_update_failed"}
DISPLAY_EVENTS = {**VIEW_ERRORS, "connection_lost": "display_connection_lost",
                  "connection_restored": "display_connection_restored"}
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
    return stamp(datetime.now(timezone.utc))


def parse_timestamp(value):
    if isinstance(value, str) and TIMESTAMP.fullmatch(value):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    return None


def matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def exception_details(error):
    if error is None:
        return {}
    saved = getattr(error, "_kiosk_diagnostic_details", None)
    if isinstance(saved, dict) and isinstance(saved.get("kind"), str) and saved["kind"] in KINDS:
        return {"kind": saved["kind"], **({"location": saved["location"]} if matches(LOCATION, saved.get("location")) else {})}
    kind = type(error).__name__
    fields = {"kind": "SQLiteError" if isinstance(error, sqlite3.Error) else kind if kind in KINDS else "Exception"}
    trace = error.__traceback__
    while trace is not None:
        filename = trace.tb_frame.f_code.co_filename.replace("\\", "/")
        tail = filename.rsplit("/kiosk/", 1)[-1]
        location = f"kiosk/{tail.removeprefix('kiosk/')}:{trace.tb_lineno}"
        if ("/kiosk/" in filename or filename.startswith("kiosk/")) and LOCATION.fullmatch(location):
            fields["location"] = location
        trace = trace.tb_next
    return fields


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


def open_log(path):
    if os.name != "nt":
        return path.open("rb")
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel.CreateFileW
    create_file.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create_file.restype = wintypes.HANDLE
    handle = create_file(str(path.absolute()), 0x80000000, 7, None, 3, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        descriptor = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel.CloseHandle(handle)
        raise
    return os.fdopen(descriptor, "rb")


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
        self.store = ReportStore(directory)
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
        if self.store.path.exists():
            try:
                with self.store.write(datetime.now(timezone.utc)):
                    pass
            except (OSError, sqlite3.Error):
                self.mark_unavailable()

    def mark_unavailable(self):
        if not self.unavailable:
            self.unavailable = True
            self.on_unavailable()

    def record(self, event, reason="normal", code=None, view=None, *, operation=None, error=None):
        fields = exception_details(error)
        if operation is not None:
            fields["operation"] = operation
        record = self.make_record(event, reason, code, view, **fields)
        if not valid_record(record):
            return
        with self.lock:
            if event in REPORT_EVENTS or event in RECOVERY_EVENTS:
                try:
                    with self.store.write(datetime.now(timezone.utc)) as db:
                        self.store_event(db, record)
                except (OSError, sqlite3.Error):
                    self.mark_unavailable()
            self.write_record(record)

    def store_event(self, db, record, event_id=None):
        event = record["event"]
        if event in REPORT_EVENTS:
            operation = record.get("operation")
            device = record.get("device")
            if event == "server_start_failed" and operation and self.component == "launcher":
                recorded = db.execute(
                    """SELECT 1 FROM cases WHERE json_extract(record, '$.component') = 'server'
                       AND json_extract(record, '$.event') IN ('server_start_failed', 'database_failed')
                       AND json_extract(record, '$.operation') = ? LIMIT 1""", (operation,),
                ).fetchone()
                if recorded:
                    return
            preceding = []
            for line in self.history:
                previous = json.loads(line)
                if previous["event"] == "training":
                    continue
                if previous["time"] <= record["time"] and (
                    previous.get("device") == device if device
                    else previous.get("operation") == operation if operation else "device" not in previous
                ):
                    preceding.append(previous)
            self.store.add_case(db, record, preceding, device + ":" + event_id if event_id else None)
        if event in RECOVERY_EVENTS:
            scope = (
                {"device": record["device"], "operation": record["operation"]}
                if "device" in record else {"component": record["component"]}
            )
            self.store.recover(db, record, RECOVERY_EVENTS[event], scope)

    def write_record(self, record):
        now = time.monotonic()
        self.flush_repeats(now)
        event = record["event"]
        if event in FAILURES:
            key = json.dumps({key: value for key, value in record.items() if key != "time"}, sort_keys=True)
            if key in self.pending:
                deadline, _, count = self.pending[key]
                self.pending[key] = deadline, record, count + 1
                return
            if len(self.pending) < 128:
                self.pending[key] = now + 30, record, 0
        self.emit(record)

    def flush_repeats(self, now):
        for key, (deadline, record, count) in list(self.pending.items()):
            if now >= deadline:
                del self.pending[key]
                if count:
                    self.emit({**record, "count": count})

    def make_record(self, event, reason="normal", code=None, view=None, **fields):
        record = {
            "time": utc_timestamp(),
            "version": BUILD_VERSION,
            "component": self.component,
            "event": event,
            **fields,
        }
        if BUILD_ID:
            record["build"] = BUILD_ID
        if reason != "normal":
            record["reason"] = reason
        if code is not None:
            record["code"] = code
        if view is not None:
            record["view"] = view
        return record

    def emit(self, record):
        line = json.dumps(record, separators=(",", ":"))
        self.history.append(line)
        if self.handler is not None:
            self.logger.info(line)

    def record_training(self, fields, receipt):
        record = self.make_record("training", **fields)
        if not valid_record(record) or receipt and not matches(IDENTIFIER, receipt):
            return False
        with self.lock:
            if self.handler is None or self.handler.failed:
                return False
            if not receipt:
                self.write_record(record)
                return not self.handler.failed
            try:
                with self.store.write(datetime.now(timezone.utc)) as db:
                    if self.store.remember_receipt(db, "training", receipt, record["time"]):
                        self.write_record(record)
                        if self.handler.failed:
                            raise OSError
            except (OSError, sqlite3.Error):
                self.mark_unavailable()
                return False
            return True

    def report_display(self, device, screen, view, error=None, event_id=None, when=None, operation=None):
        fields = {"device": device, "screen": screen}
        event = DISPLAY_EVENTS[error] if error else "display_state"
        reason = "update_unavailable" if error in {"update_failed", "connection_lost"} else "normal"
        if when:
            fields["time"] = when
        if operation:
            fields["operation"] = operation
        record = self.make_record(event, reason, view=view, **fields)
        with self.lock:
            self.flush_repeats(time.monotonic())
            try:
                with self.store.write(datetime.now(timezone.utc)) as db:
                    if not self.store.remember_display(db, record, event_id, utc_timestamp(), error is None):
                        return True
                    if error:
                        self.store_event(db, record, event_id)
            except (OSError, sqlite3.Error):
                self.mark_unavailable()
                return False
            if error:
                self.write_record(record)
            return True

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
        try:
            _, displays = self.store.read(datetime.now(timezone.utc), include_cases=False)
            for device, screen, seen, raw_view in displays[:8]:
                view = json.loads(raw_view) if raw_view else None
                if matches(IDENTIFIER, device) and parse_timestamp(seen) and valid_view(view) and screen == view["screen"]:
                    yield f"{seen} · {device} · {view_text(view)}"
        except (OSError, sqlite3.Error, ValueError, TypeError):
            pass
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
                    with open_log(self.directory / (component + suffix)) as stream:
                        size = stream.seek(0, os.SEEK_END)
                        stream.seek(max(0, size - 16384))
                        lines.extend(line.decode("ascii", errors="ignore") for line in stream.read(16384).splitlines())
                except OSError:
                    continue
        records = {safe for line in lines if (safe := safe_record(line)) is not None}
        lines = [f"{PRODUCT_NAME} · {BUILD_VERSION}", *self.recent_views(), *sorted(records, key=record_time)[-16:]]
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
    if not isinstance(line, (bytes, str)) or len(line) > 1024:
        return None
    try:
        record = json.loads(line, object_pairs_hook=unique_fields)
        if valid_record(record):
            return json.dumps(record, separators=(",", ":"), sort_keys=True)
    except (ValueError, UnicodeError, RecursionError):
        return None


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate diagnostic key")
    return result


def valid_record(record):
    try:
        if not (
            isinstance(record, dict) and parse_timestamp(record["time"]) is not None
            and (record["version"] == "unknown" or matches(VERSION, record["version"]))
            and ("build" not in record or matches(BUILD_PATTERN, record["build"]))
        ):
            return False
        if record["event"] == "training":
            return valid_details(record)
        return (
            record.keys() <= FIELDS
            and record["component"] in COMPONENTS and record["event"] in EVENTS
            and record.get("reason", "normal") in REASONS
            and ("code" not in record or type(record["code"]) is int and -(2 ** 31) <= record["code"] < 2 ** 32)
            and ("count" not in record or type(record["count"]) is int and 1 <= record["count"] <= 2 ** 31)
            and ("view" not in record or record["event"] in DISPLAY_EVENTS.values() and valid_view(record["view"]))
            and ("screen" not in record or record["screen"] in VIEW_SCREENS
                 and record["event"] in DISPLAY_EVENTS.values()
                 and record.get("view", {}).get("screen", record["screen"]) == record["screen"])
            and ("device" not in record or matches(IDENTIFIER, record["device"]) and "screen" in record)
            and ("operation" not in record or matches(IDENTIFIER, record["operation"]))
            and ("location" not in record or matches(LOCATION, record["location"]))
            and ("kind" not in record or record["kind"] in KINDS)
        )
    except (KeyError, TypeError):
        return False


def record_time(line):
    return json.loads(line)["time"]
