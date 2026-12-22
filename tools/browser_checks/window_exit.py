import json
import os
import secrets
import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from unittest.mock import patch
from uuid import uuid4

from kiosk.database import get_database
from kiosk.features.devices.exit_code import assign_code, new_code
from kiosk.launcher.settings import available_browsers
from kiosk.launcher.windows import browser_profile_pid, browser_window, start_browser_process
from kiosk.updates.storage import UpdateError
from kiosk.windows_client.session import DisplaySession
from kiosk.windows_client.setup import SetupWindow
from kiosk.windows_client.site import ScreenSite
from tools.build_display_lab import prepare

from .windows import Job, listening_ports


ROOT = Path(__file__).resolve().parents[2]


def owned_chrome(executable, arguments):
    return start_browser_process(executable, ["--do-not-de-elevate", *arguments])


def wait(root, check):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        root.update()
        if check():
            return
        time.sleep(.05)
    raise TimeoutError("Window action not completed")


def attempt(window, code):
    entry, = [item for item in window.body.winfo_children() if isinstance(item, ttk.Entry)]
    entry.insert(0, code)
    window.buttons[0].invoke()
    wait(window.root, lambda: not window.working)


def exercise(directory):
    resources = prepare(directory, "1" * 40)
    root = tk.Tk()
    root.withdraw()
    window = SetupWindow(root, resources, directory / "desktop", "Exit_" + uuid4().hex)
    desktop = window.desktop
    site = ScreenSite(directory / "site", resources)
    try:
        owner = ("admin", secrets.token_urlsafe(24))
        site.setup("Local", *owner, "ru", "127.0.0.1", 0)
        desktop.options = {"role": "display", "browser": "chrome"}
        window.role = "display"
        desktop.client = desktop.device()
        profile = site.pair_local(desktop.client, *owner, "kiosk", "ru", 25)
        desktop.display = DisplaySession(desktop.client, desktop.folder / "screens", desktop.keys)
        browser = available_browsers()["chrome"]
        for offline in (False, True):
            code, grant = new_code()
            with site.app.app_context(), get_database() as database:
                assign_code(database, profile["device_id"], grant)
            desktop.display.synchronize()
            if offline:
                site.stop()
                desktop.display.stop()
                desktop.client = desktop.device()
                desktop.display = DisplaySession(desktop.client, desktop.folder / "screens", desktop.keys)
                desktop.display.restore()
            window.dashboard()
            with patch("kiosk.launcher.browser.start_browser_process", owned_chrome):
                desktop.open()
            path = desktop.profiles["playback"][1]
            pid = browser_profile_pid(path, browser)
            assert pid and browser_window(pid)
            assert desktop.exit_locked()
            try:
                desktop.open(manager=True)
            except UpdateError as error:
                assert str(error) == "management_denied"
            else:
                raise AssertionError("Management opened without approval")
            window.notify("exit_prompt", desktop.display.player)
            wait(root, lambda: any(isinstance(item, ttk.Entry) for item in window.body.winfo_children()))
            attempt(window, "invalid")
            assert desktop.exit_locked() and browser_window(pid)
            attempt(window, code)
            assert not desktop.exit_locked() and not desktop.management
            assert not browser_profile_pid(path, browser)
            assert desktop.client.exit_access.attempt(code) == "renew"
            print(json.dumps({"offline": offline, "fullscreen": True, "closed": True, "management": False}), flush=True)
    finally:
        desktop.stop()
        root.destroy()
        site.stop()


def run():
    directory = ROOT / "build" / "browser-checks" / ("window-exit-" + uuid4().hex)
    directory.mkdir(parents=True)
    print(directory, flush=True)
    with Job() as job:
        child = job.start([sys.executable, "-B", "-m", "tools.browser_checks.window_exit", str(directory)],
                          cwd=ROOT, env=os.environ.copy(), log=directory / "test.log", visible=True)
        ports = set()
        deadline = time.monotonic() + 130
        while child.poll() is None and time.monotonic() < deadline:
            pids = job.pids()
            ports.update(port for port, owners in listening_ports().items() if pids & owners)
            time.sleep(.2)
        deadline = time.monotonic() + 5
        while job.pids() and time.monotonic() < deadline:
            time.sleep(.1)
        remaining = sorted(job.pids())
        listeners = sorted(ports.intersection(listening_ports()))
        outcome = {"status": child.poll(), "remaining_pids": remaining, "remaining_ports": listeners}
        (directory / "run.json").write_text(json.dumps(outcome), encoding="utf-8")
        print(outcome)
        return int(child.poll() != 0 or bool(remaining or listeners))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        exercise(Path(sys.argv[1]))
    else:
        raise SystemExit(run())
