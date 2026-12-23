import os
import subprocess
import sys
import time
from pathlib import Path

from kiosk.updates.platform import launcher_process
from kiosk.updates.storage import HEX, UpdateError, load, valid_id

from .runtime import ClientRuntime, Launch
from .runtime_package import version


RESTART = 72
TRIAL = "--display-trial"


def original_folder(directory):
    root = Path(directory).resolve()
    if (root.name == "program" and valid_id(root.parent.name, HEX) and root.parents[1].name == "runtime"
            and root.parents[2].name == "ScreenAxisData"):
        return root.parents[3]
    return root


def child_result(process, selection, runtime, *, clock=time.monotonic):
    if not selection.challenge:
        return process.wait()
    deadline = clock() + 75
    while True:
        try:
            return process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            state = runtime.state()
            if state["active"] == selection.slot:
                return process.wait()
            if clock() >= deadline:
                process.terminate()
                return process.wait(timeout=10)


def run_client(runtime, session):
    while True:
        selection = runtime.launch()
        command = [str(selection.path), session]
        if selection.challenge:
            command.extend([TRIAL, selection.challenge])
        env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
        try:
            with launcher_process(command, env=env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as child:
                code = child_result(child, selection, runtime)
        except OSError:
            if not selection.challenge:
                raise
            code = 1
        if selection.challenge and runtime.failed_launch(selection):
            if code:
                continue
            return 0
        if code != RESTART or (runtime.state()["pending"] or {}).get("phase") != "restart":
            return code


class TrialWatch:
    def __init__(self, window, challenge):
        self.window = window
        desktop = window.desktop
        self.deadline = time.monotonic() + 55
        self.runtime = ClientRuntime(desktop.folder.parent)
        path = Path(sys.executable).resolve()
        self.launch = Launch(path, version(load(desktop.resources / "lab.json")), path.parents[1].name, challenge)

    def poll(self):
        window = self.window
        if window.closing:
            return
        desktop = window.desktop
        active = desktop.display
        if active and active.player and active.player.displayed()[0] is not None:
            try:
                self.runtime.acknowledge(self.launch, active.profile["device_id"])
            except (UpdateError, OSError):
                self.deadline = 0
            else:
                if active.software:
                    active.software.check(active)
                return
        if time.monotonic() >= self.deadline and not window.working:
            window.closing = True
            window.outcome = 1
            window.task(desktop.stop)
            return
        window.root.after(500, self.poll)
