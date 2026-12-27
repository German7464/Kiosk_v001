import sys
import time
from pathlib import Path

from kiosk.updates.storage import UpdateError, load, require

from .installed_version import sync_installed_version
from .runtime import Launch
from .site_update import ServerRuntime


class ServerTrial:
    def __init__(self, window, challenge):
        self.window = window
        self.runtime = ServerRuntime(window.desktop.program)
        self.deadline = time.monotonic() + 55
        self.expected_web = None
        path = Path(sys.executable).resolve()
        release = load(window.desktop.resources / "lab.json")
        self.launch = Launch(path, release["version"], path.parents[1].name, challenge)

    def rendered_web(self):
        display = self.window.desktop.display
        snapshot = display and display.snapshot
        player = display and display.player
        try:
            if (snapshot and player and display.profile["server_version"] == self.launch.version
                    and snapshot.applied and player.displayed()[0] == snapshot.generation
                    and snapshot is display.snapshot):
                return snapshot.version["web_version"]
        except (OSError, UpdateError):
            pass
        return None

    def verify(self):
        site = self.window.desktop.site
        status = site.local_manager().status()
        require(status["mode"] == "management" and status["server_version"] == self.launch.version, "wrong_trial")
        rendered = self.rendered_web if self.window.role == "combined" else None
        self.runtime.acknowledge(self.launch, site.server.software, rendered=rendered)
        sync_installed_version(self.window.desktop, self.runtime)

    def poll(self):
        window = self.window
        if window.closing or self.deadline is None:
            return
        if not window.working:
            if time.monotonic() >= self.deadline:
                window.closing = True
                window.outcome = 1
                window.task(window.desktop.stop)
                return
            ready = window.launcher_ready and window.desktop.site and window.desktop.site.address
            if ready and window.role == "combined" and not self.expected_web:
                deadline, self.deadline = self.deadline, 0

                def prepared(version):
                    self.expected_web = version
                    self.deadline = deadline
                    if window.desktop.display:
                        window.desktop.display.wake.set()

                window.task(lambda: self.runtime.prepare_trial(self.launch), prepared)
            elif ready and (window.role == "server" or self.rendered_web() == self.expected_web):
                self.deadline = 0

                def finished(_):
                    self.deadline = None
                    window.trial = False
                    if not window.form_id:
                        window.pages_update()

                window.task(self.verify, finished)
        if self.deadline is not None:
            window.root.after(500, self.poll)
