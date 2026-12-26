import os
import re
import time
from contextlib import ExitStack
from pathlib import Path

from kiosk.launcher.settings import available_browsers
from kiosk.launcher.windows import browser_display_windows, close_browser_window, foreground
from kiosk.updates.storage import require, write
from kiosk.windows_client.session import DisplaySession
from kiosk.windows_client.site import private_folder
from tools.browser_checks.windows import Job, listening_ports


def wait_for(predicate, seconds, reason):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if predicate():
            return
        time.sleep(0.1)
    raise TimeoutError(reason)


class StationBrowser:
    def __init__(self, path, *, headless, debug=False):
        self.profile = private_folder(path)
        default = private_folder(self.profile / "Default")
        if not (default / "Preferences").exists():
            write(default / "Preferences", {
                "credentials_enable_service": False, "profile": {"password_manager_enabled": False},
                "translate": {"enabled": False},
            })
        self.headless = headless
        self.debug = debug
        self.port = self.endpoint = None
        self.job = None

    def _debug_ready(self):
        marker = self.profile / "DevToolsActivePort"
        try:
            lines = marker.read_text(encoding="ascii").splitlines()
        except (FileNotFoundError, PermissionError):
            return False
        if len(lines) < 2 or not lines[0].isdigit():
            return False
        port = int(lines[0])
        owners = listening_ports().get(port)
        if not owners or not owners <= self.job.pids():
            return False
        require(re.fullmatch(r"/devtools/browser/[0-9a-f-]+", lines[1]), "invalid_debug_endpoint")
        self.port = port
        self.endpoint = f"ws://127.0.0.1:{port}{lines[1]}"
        return True

    def open(self, entry):
        browsers = available_browsers()
        program = browsers.get("chrome") or browsers.get("edge")
        require(program, "browser_unavailable")
        args = [
            program, "--no-first-run", "--no-default-browser-check", "--disable-background-mode",
            "--noerrdialogs", "--hide-crash-restore-bubble", "--disable-background-networking",
            "--window-size=1280,720", f"--user-data-dir={self.profile}",
        ]
        if self.headless:
            args.extend(["--headless=new", "--mute-audio"])
        if self.debug:
            args.extend(["--do-not-de-elevate", "--remote-debugging-address=127.0.0.1", "--remote-debugging-port=0"])
        self.job = Job()
        try:
            self.job.start([*args, entry], cwd=self.profile, env=os.environ.copy(),
                           log=Path(os.devnull), visible=not self.headless)
            if self.debug:
                wait_for(self._debug_ready, 25, "browser_not_ready")
            return self
        except BaseException:
            self.stop()
            raise

    def windows(self):
        if self.job and not self.headless:
            return [window for pid in self.job.pids() for window in browser_display_windows(pid)]
        return []

    def activate(self):
        windows = self.windows()
        if windows:
            foreground(windows[0])
        return bool(windows)

    def stop(self):
        if self.job:
            try:
                if not self.headless:
                    for window in self.windows():
                        close_browser_window(window)
                    deadline = time.monotonic() + 3
                    while self.job.pids() and time.monotonic() < deadline:
                        time.sleep(0.08)
            finally:
                self.job.__exit__(None, None, None)
                self.job = None


class TrainingDisplay:
    def __init__(self, path, client, keys, debug):
        self.session = DisplaySession(client, path / "cache", keys)
        self.browser = StationBrowser(path / "player", headless=True, debug=debug)
        self._cleanup = ExitStack()

    def prime(self):
        client = self.session.client
        manifest = client.heartbeat()
        self.session.cache.apply(manifest, lambda *args: client.fetch(manifest["generation"], *args))

    def start(self, *, offline=False):
        self._cleanup.callback(self.session.stop)
        try:
            self.session.restore()
            if not offline:
                self.session.synchronize()
            player = self.session.player
            self.browser.open(player.entry_url())
            self._cleanup.callback(self.browser.stop)
            wait_for(lambda: player.displayed()[0] == self.session.snapshot.generation, 35, "player_not_ready")
            if not offline:
                self.session.synchronize()
            self.reported = player.displayed()[0]
            return self
        except BaseException:
            self.stop()
            raise

    def refresh(self, version):
        require(self.browser.job.pids() and self.session.player, "player_closed")
        displayed = self.session.player.displayed()[0]
        if (self.session.snapshot.display["content_version"] != version or time.monotonic() >= self.session.deadline
                or displayed and displayed != self.reported):
            self.session.synchronize()
            self.reported = displayed

    def stop(self):
        self._cleanup.close()
