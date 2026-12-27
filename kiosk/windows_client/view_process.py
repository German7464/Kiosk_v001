import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from kiosk.updates.storage import require


def child_command(flag):
    if getattr(sys, "frozen", False):
        return [sys.executable, flag]
    return [sys.executable, "-B", str(Path(__file__).resolve().parents[2] / "screen_axis.py"), flag]


class View:
    def __init__(self, kind, event):
        self.kind = kind
        self.event = event
        self.process = None
        self.write_lock = threading.Lock()
        self.lifecycle = threading.RLock()
        self.restart_ticket = None
        self.status = {}
        self.due = self.started = self.last = self.failures = 0
        self.wanted = False
        self.loaded = False
        self.software = False
        self.choosing = False

    def live(self):
        child = self.process
        return self.wanted and child is not None and child.poll() is None

    def open(self, url, profile, language):
        with self.lifecycle:
            if self.live() and self.send("show"):
                return
            self.stop()
            self.choosing = False
            self.status = {}
            args = dict(kind=self.kind, url=url, profile=str(profile), language=language, software=self.software)
            try:
                child = subprocess.Popen(child_command("--axis-view"), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
                                         env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))
                self.process = child
                threading.Thread(target=self.listen, args=(child,), daemon=True).start()
                if not self.write(child, args):
                    raise OSError("browser_exited")
            except (OSError, RuntimeError):
                self.wanted = True
                self.failed(time.monotonic())
                raise
            self.started = self.last = time.monotonic()
            self.wanted = True

    def listen(self, child):
        try:
            with child.stdout as pipe:
                while data := pipe.readline(65537):
                    if len(data) > 65536:
                        break
                    try:
                        message = json.loads(data)
                    except (ValueError, RecursionError):
                        continue
                    if isinstance(message, dict):
                        self.event("view", (self, child, message))
        finally:
            self.event("view", (self, child, {"event": "ended"}))

    def write(self, child, message):
        with self.write_lock:
            try:
                child.stdin.write(json.dumps(message).encode() + b"\n")
                child.stdin.flush()
                return True
            except (ValueError, OSError):
                return False

    def send(self, command, **values):
        child = self.process
        return self.wanted and child is not None and child.poll() is None and self.write(child, dict(command=command, **values))

    def stop(self):
        with self.lifecycle:
            self._stop()

    def _stop(self):
        self.wanted = self.loaded = False
        self.restart_ticket = None
        self.due = 0
        child = self.process
        if child is None:
            return
        if child.poll() is None:
            self.write(child, {"command": "close"})
            try:
                child.wait(timeout=4)
            except subprocess.TimeoutExpired:
                child.terminate()
                child.wait(timeout=4)
        self.process = None
        try:
            child.stdin.close()
        except OSError:
            pass

    def failed(self, now):
        with self.lifecycle:
            self._failed(now)

    def _failed(self, now):
        if not self.wanted or self.due:
            return
        self.stop()
        self.failures += 1
        self.software |= self.failures >= 2
        if self.failures > 3:
            self.event("exhausted", self.kind)
            return
        self.wanted = True
        self.due = now + (2, 6, 15)[self.failures - 1]

    def poll(self, now):
        if not self.lifecycle.acquire(blocking=False):
            return
        try:
            if not self.wanted or self.restart_ticket is not None:
                return
            if self.due:
                if now >= self.due:
                    self.restart_ticket = object()
                    self.event("restart", (self.kind, self.restart_ticket))
            elif not self.live() or (not self.choosing and now - self.last > 105):
                self.failed(now)
            elif self.loaded and now - self.started > 150:
                self.failures = 0
        finally:
            self.lifecycle.release()

    def take_restart(self, ticket, *, busy):
        with self.lifecycle:
            if ticket is None or self.restart_ticket is not ticket:
                return False
            self.restart_ticket = None
            if busy:
                return False
            self.due = 0
            return self.wanted and self.process is None

    def accept(self, process, data):
        if self.process is not process:
            return None
        with self.lifecycle:
            return self._accept(process, data)

    def _accept(self, process, data):
        if self.process is not process or not self.wanted:
            return None
        name = data.get("event")
        if name == "close" and self.kind == "editor":
            self.wanted = self.loaded = False
        if name == "picker" and self.kind in ("launcher", "editor"):
            self.choosing = data.get("active") is True
            self.last = time.monotonic()
        if name in ("ready", "heartbeat", "recovered"):
            self.last = time.monotonic()
            self.status.update(data)
            self.loaded |= name in ("ready", "recovered")
        elif name in ("ended", "failed"):
            self.failed(time.monotonic())
        return name


class Views:
    def __init__(self, desktop):
        self.desktop = desktop
        self.items = {kind: View(kind, desktop.notify) for kind in ("launcher", "editor", "playback")}
        self.language = "ru"

    def __getitem__(self, key):
        return self.items[key]

    def open(self, kind, url, profile):
        require(kind in self.items, "invalid_mode")
        self.items[kind].open(url, profile, self.language)

    def stop(self):
        for view in self.items.values():
            view.stop()
