import json
import threading
import time

from kiosk.updates.storage import HEX, Installation, load, valid_id, write


SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
ACK_PATH = "/admin/update/ack"
TERMINAL = {"installed", "restored", "failed", "cancelled"}
PREPARE_SECONDS = 4
EDITOR_SECONDS = 12
DRAIN_SECONDS = 20


class Maintenance:
    def __init__(self, installation=None, slot=None):
        self.installation = installation
        self.slot = slot
        self.lock = threading.Condition()
        self.operation = None
        self.phase = None
        self.active = 0
        self.clients = {}
        self.waiting = set()
        self.acknowledged = set()
        self.started = 0
        self.deadline = 0

    def status(self, editor):
        with self.lock:
            if valid_id(editor, HEX) and self.phase in (None, "preparing"):
                now = time.monotonic()
                self.clients = {key: last for key, last in self.clients.items() if now - last < EDITOR_SECONDS}
                if len(self.clients) < 128:
                    self.clients[editor] = now
                if self.phase == "preparing" and editor not in self.acknowledged:
                    self.waiting.add(editor)
            operation, phase = self.operation, self.phase
        if operation:
            return {"id": operation, "state": phase, "ready": False}
        report = self.latest()
        if report and report.get("prepared_admin") and report.get("state") in TERMINAL:
            return {"id": report["id"], "state": report["state"], "ready": True}
        return {"id": None, "state": "idle", "ready": True}

    def latest(self):
        if self.installation:
            try:
                report = load(self.installation.history)
                if valid_id(report.get("id"), HEX):
                    return report
            except (OSError, ValueError):
                pass
        return None

    def acknowledge(self, operation, editor, saved):
        with self.lock:
            if operation == self.operation and self.phase == "preparing" and editor in self.waiting:
                if not saved:
                    self.signal("editor_backup_failed")
                else:
                    self.waiting.discard(editor)
                    self.acknowledged.add(editor)

    def signal(self, outcome):
        write(self.installation.request(self.operation).with_suffix(".drain"), {"result": outcome})
        self.phase = "draining" if outcome == "ready" else "waiting"

    def poll(self):
        report = self.latest()
        next_id = None
        if report and report.get("prepared_admin") and report.get("state") == "stop_requested":
            try:
                intent = load(self.installation.intent)
                if intent["id"] == report["id"] and intent["previous"] == self.slot:
                    next_id = report["id"]
            except (OSError, ValueError):
                pass
        now = time.monotonic()
        with self.lock:
            if next_id != self.operation:
                self.operation = next_id
                self.phase = "preparing" if next_id else None
                self.started = now
                self.deadline = 0
                self.acknowledged.clear()
                self.waiting = {key for key, last in self.clients.items() if now - last < 5}
            if self.phase == "preparing" and now - self.started >= PREPARE_SECONDS:
                if not self.waiting:
                    self.phase = "draining"
                    self.deadline = now + DRAIN_SECONDS
                elif now - self.started >= EDITOR_SECONDS:
                    self.signal("editor_backup_timeout")
                    return
            if self.phase == "draining" and self.deadline:
                if not self.active:
                    self.signal("ready")
                    self.deadline = 0
                elif now >= self.deadline:
                    self.signal("accepted_write_timeout")
                    self.deadline = 0

    def watch(self, stopped):
        while not stopped.wait(0.1):
            try:
                self.poll()
            except OSError:
                continue

    def stop_after_writes(self, timeout=None):
        with self.lock:
            owns_gate = self.phase is None
            if owns_gate:
                self.phase = "draining"
            drained = self.lock.wait_for(lambda: not self.active, timeout=timeout)
            if not drained and owns_gate:
                self.phase = None
            return drained

    def wrap(self, application):
        def guarded(environ, start_response):
            if environ.get("REQUEST_METHOD") in SAFE_METHODS or environ.get("PATH_INFO") == ACK_PATH:
                return application(environ, start_response)
            with self.lock:
                blocked = self.phase in ("draining", "waiting")
                operation = self.operation
                if not blocked:
                    self.active += 1
            if blocked:
                headers = [("Retry-After", "3"), ("Cache-Control", "no-store")]
                if operation:
                    headers.append(("X-Kiosk-Update", operation))
                if "application/json" in environ.get("HTTP_ACCEPT", ""):
                    body = json.dumps({"error": "maintenance", "operation": operation}).encode("ascii")
                    headers.append(("Content-Type", "application/json"))
                else:
                    message = ("<p>Идёт обновление. Дождитесь его окончания и повторите сохранение."
                               "<p>Update in progress. Wait for it to finish before saving again." if operation else
                               "<p>Сервер завершает работу. Повторите сохранение, когда он будет доступен."
                               "<p>The server is finishing its work. Try saving again when it is available.")
                    body = ("<!doctype html><meta charset=utf-8>" + message).encode("utf-8")
                    headers.append(("Content-Type", "text/html; charset=utf-8"))
                start_response("503 Service Unavailable", [*headers, ("Content-Length", str(len(body)))])
                return [body]

            def admitted():
                try:
                    result = application(environ, start_response)
                    try:
                        yield from result
                    finally:
                        if hasattr(result, "close"):
                            result.close()
                finally:
                    with self.lock:
                        self.active -= 1
                        self.lock.notify_all()

            return admitted()
        return guarded
