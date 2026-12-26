import sys
import time
from pathlib import Path

from kiosk.updates.storage import load, require

from .runtime import Launch
from .site_update import ServerRuntime


class ServerTrial:
    def __init__(self, window, challenge):
        self.window = window
        self.runtime = ServerRuntime(window.desktop.program)
        self.deadline = time.monotonic() + 55
        path = Path(sys.executable).resolve()
        release = load(window.desktop.resources / "lab.json")
        self.launch = Launch(path, release["version"], path.parents[1].name, challenge)

    def verify(self):
        site = self.window.desktop.site
        status = site.local_manager().status()
        require(status["mode"] == "management" and status["server_version"] == self.launch.version, "wrong_trial")
        self.runtime.acknowledge(self.launch, site.server.software)

    def poll(self):
        window = self.window
        if window.closing or self.deadline is None:
            return
        if not window.working:
            display = window.desktop.display
            rendered = display and display.player and display.player.displayed()[0] is not None
            if time.monotonic() >= self.deadline:
                window.closing = True
                window.outcome = 1
                window.task(window.desktop.stop)
                return
            visible = not hasattr(window, "views") or window.views["launcher"].loaded
            if visible and window.desktop.site and window.desktop.site.address and (window.role == "server" or rendered):
                self.deadline = 0

                def finished(_):
                    self.deadline = None
                    window.trial = False
                    window.pages_update()

                window.task(self.verify, finished)
        if self.deadline is not None:
            window.root.after(500, self.poll)
