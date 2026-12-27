import os
import subprocess
import sys
import time
from pathlib import Path

from kiosk.updates.platform import launcher_process
from kiosk.updates.storage import HEX, UpdateError, load, require, valid_id

from .installed_version import sync_installed_version
from .runtime import ClientRuntime, Launch
from .runtime_package import version
from .portable import profile_folder


RESTART = 72
TRIAL = "--display-trial"
PORTABLE_ROOT = "SCREEN_AXIS_PORTABLE_ROOT"


def original_folder(directory):
    root = Path(directory).resolve()
    if (root.name == "program" and valid_id(root.parent.name, HEX) and root.parents[1].name == "runtime"
            and root.parents[2].name == "ScreenAxisData"):
        if PORTABLE_ROOT in os.environ:
            starter = Path(os.environ[PORTABLE_ROOT]).resolve()
            require(profile_folder(starter) == root.parents[2], "invalid_profile_path")
            return starter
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
        if "--autostart" in sys.argv[1:]:
            command.append("--autostart")
        if selection.challenge:
            command.extend([TRIAL, selection.challenge])
        env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
        env.pop(PORTABLE_ROOT, None)
        if runtime.home.parent.parent != runtime.root:
            env[PORTABLE_ROOT] = str(runtime.root)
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
        if code == RESTART and type(runtime) is ClientRuntime:
            from .supervision import configured_server

            if configured_server(runtime.root):
                return code
            if profile_folder(runtime.root) != runtime.home.parent:
                runtime = ClientRuntime(runtime.root)
        if code != RESTART or (runtime.state()["pending"] or {}).get("phase") != "restart":
            return code


class TrialWatch:
    def __init__(self, window, challenge):
        self.window = window
        desktop = window.desktop
        self.deadline = time.monotonic() + 55
        path = Path(sys.executable).resolve()
        self.runtime = ClientRuntime(original_folder(path.parent))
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
                window.trial = False
                sync_installed_version(desktop, self.runtime)
                if active.software:
                    active.software.check(active)
                return
        if time.monotonic() >= self.deadline and not window.working:
            window.closing = True
            window.outcome = 1
            window.task(desktop.stop)
            return
        window.root.after(500, self.poll)
