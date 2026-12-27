import argparse
import ctypes
import os
import secrets
import subprocess
import time
from unittest.mock import patch
import tkinter as tk
from ctypes import wintypes as wt
from pathlib import Path
from uuid import uuid4

from kiosk.database import get_database
from kiosk.launcher.settings import available_browsers
from kiosk.launcher.windows import (
    EnumProc, api, browser_profile_pid, browser_window, find_window, installation_id,
    is_visible, post_message, user, window_pid,
)
from kiosk.updates.bundle import inspect_update
from kiosk.updates.storage import digest, require
from kiosk.windows_client.installation import install, package
from kiosk.windows_client.runtime import ClientRuntime
from kiosk.windows_client.runtime_launch import RESTART
from kiosk.windows_client.session import DisplaySession
from kiosk.windows_client.setup import SetupWindow
from kiosk.windows_client.site import ScreenSite
from kiosk.windows_client.software import SoftwareUpdates
from tools.browser_checks.windows import Job, listening_ports
from tools.build_versions import NEXT


ROOT = Path(__file__).resolve().parents[1]


def wait(check, reason, seconds=20):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(.1)
    raise TimeoutError(reason)


def close_window(directory, job):
    tray = find_window("KioskLauncher_Display_" + installation_id(directory), None)
    owner = wt.DWORD()
    window_pid(tray, ctypes.byref(owner))
    require(owner.value in job.pids(), "missing_trial_window")
    handles = []

    @EnumProc
    def check(hwnd, _):
        process = wt.DWORD()
        window_pid(hwnd, ctypes.byref(process))
        if process.value == owner.value and is_visible(hwnd):
            name = ctypes.create_unicode_buffer(80)
            api(user, "GetClassNameW", ctypes.c_int, wt.HWND, wt.LPWSTR, ctypes.c_int)(hwnd, name, len(name))
            if name.value == "TkTopLevel":
                handles.append(hwnd)
        return True

    api(user, "EnumWindows", wt.BOOL, EnumProc, wt.LPARAM)(check, 0)
    require(len(handles) == 1 and post_message(handles[0], 0x0010, 0, 0), "ambiguous_trial_window")


def approve(window, site, archive, role, *, qt=False, migrating=False):
    desktop = window.desktop
    credentials = {"username": "admin", "password": secrets.token_urlsafe(24)}
    site.setup("Local", **credentials, language="en", host="127.0.0.1", port=0)
    if migrating:
        from kiosk.updates.storage import write

        with patch("kiosk.windows_client.desktop.save_settings", write), patch(
                "kiosk.windows_client.desktop.available_browsers", return_value={"chrome": "legacy"}):
            desktop.configure(role, "en", *site.address, "chrome")
    else:
        desktop.configure(role, "en", *site.address, "qt" if qt else "chrome")
    profile = site.pair_local(desktop.client, **credentials, mode="tv", language="en", volume=0)
    review = inspect_update(site.installation, archive)
    with site.app.app_context(), get_database() as database:
        database.execute("""INSERT INTO events (title, status, created_at, updated_at)
                            VALUES ('Windows trial', 'active', 'now', 'now')""")
        database.commit()
        site.server.software.begin(database, archive, review, **credentials)
    desktop.display = display = DisplaySession(desktop.client, desktop.folder / "screens", desktop.keys)
    display.software = updates = SoftwareUpdates(desktop.program, desktop.resources)
    display.synchronize()
    wait(lambda: not updates.thread.is_alive(), "download_incomplete", 240)
    require(updates.phase == "software_approval", updates.phase or "missing_approval")
    print("Verified", updates.total, "bytes", flush=True)
    if qt:
        from kiosk.windows_client.software_panel import automatic_install

        automatic_install(window)

        def accepted():
            window.root.cycle()
            return not window.working

        wait(accepted, "approval_incomplete", 90)
        require(window.closing and window.outcome == RESTART, "restart_not_requested")
        require(updates.runtime.state()["pending"]["phase"] == "restart", "missing_approval")
        return profile["device_id"]
    for language in ("ru", "de", "en"):
        window.language = language
        window.dashboard()
        next(button for button in window.buttons if button["text"] == window.t("software_ready")).invoke()
        window.root.update()
        width, height = window.root.winfo_reqwidth(), window.root.winfo_reqheight()
        print(language, width, height, flush=True)
        require(width <= 620 and height <= 530, "oversize_panel")
        button = next(item for item in window.buttons if item["text"] == window.t("software_install"))
        require(not button.instate(["disabled"]), "install_button_disabled")
        if language != "en":
            window.buttons[-1].invoke()
            require(updates.runtime.state()["pending"]["phase"] == "approval", "premature_install")
    button.invoke()

    def completed():
        window.root.update()
        return not window.working

    wait(completed, "approval_incomplete", 60)
    require(window.closing and window.outcome == RESTART, "restart_not_requested")
    require(updates.runtime.state()["pending"]["phase"] == "restart", "missing_approval")
    return profile["device_id"]


def launch(site, exe, device, job, *, qt=False):
    runtime = ClientRuntime(exe.parent)
    trial = runtime.state()["pending"]
    profile = runtime.home.parent / ("playback-" + device)

    def start(name):
        return job.start([exe], cwd=exe.parent, env=os.environ.copy(), log=exe.parent.parent / name, visible=True)

    child = start("first.log")
    with site.app.app_context():
        last = None

        def confirmed():
            nonlocal last
            state = runtime.state()
            require(child.poll() is None and not state["error"], state["error"] or "unexpected_exit")
            service = site.server.software.status(get_database())
            progress = ((state["pending"] or {}).get("phase") or state["version"], service["devices"][device]["state"])
            if progress != last:
                print("Local and server", *progress, flush=True)
                last = progress
            return (state["active"] == trial["slot"] and not state["report"] and service["closed"]
                    and service["devices"][device]["state"] == "launched")

        wait(confirmed, "no_launch_receipt", 100)
    selected = runtime.launch()
    require(selected.slot == trial["slot"], "selected_runtime_changed")
    if qt:
        from kiosk.updates.platform import running_programs
        from tools.check_clean_lab import qt_frames

        helper = selected.path.parent / "_internal/PySide6/QtWebEngineProcess.exe"
        require(running_programs([helper]) & job.pids(), "missing_engine_process")
        playback, = qt_frames(job)
        duplicate = start("second.log")
        wait(lambda: duplicate.poll() is not None, "duplicate_running")
        require(duplicate.poll() == 0 and child.poll() is None and playback in qt_frames(job), "duplicate_window")
        ports = {port for port, owners in listening_ports().items() if job.pids() & owners}
        job.terminate()
        wait(lambda: not job.pids(), "leftover_processes")
        wait(lambda: not ports.intersection(listening_ports()), "listener_after_exit")
        print("Trial display confirmed with packaged Qt WebEngine. Duplicate reused session. Test job stopped.", flush=True)
        return
    browser = available_browsers()["chrome"]
    pid = browser_profile_pid(profile, browser)
    require(pid and browser_window(pid), "missing_chrome_window")
    print("Launched", trial["version"], "with full-screen Chrome", flush=True)
    duplicate = start("second.log")
    wait(lambda: duplicate.poll() is not None, "duplicate_running")
    require(duplicate.poll() == 0 and child.poll() is None and browser_profile_pid(profile, browser) == pid,
            "duplicate_window")
    ports = {port for port, owners in listening_ports().items() if job.pids() & owners}
    close_window(exe.parent, job)
    wait(lambda: child.poll() is not None, "shutdown_incomplete")
    wait(lambda: not job.pids() and not browser_profile_pid(profile, browser), "leftover_processes")
    require(child.poll() == 0 and not ports.intersection(listening_ports()), "listener_after_exit")
    print("Second launch reused the window. Clean shutdown.", flush=True)


def managed_pair(source, previous=None):
    from tools.build_display_lab import LabSigner, build, client_update, prepare

    source.mkdir(parents=True)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    print("Source base", revision, flush=True)
    if previous:
        from tools.build_lab_identity import resume
        from tools.build_runner import WORK, original

        base, record = original("lab", previous)
        require(record["android_variant"] == "lab" and record["result"] == "lab_verified", "wrong_lab_identity")
        issuer = resume(WORK / previous)
        require(issuer.key == record["update_key_id"], "wrong_lab_identity")
    else:
        base = None
        issuer = LabSigner()
        assets = prepare(source, revision, issuer=issuer)
        build(source, assets, "ScreenAxis", ROOT / "screen_axis.py", "--windowed")
    client_update(source, revision, NEXT["windows"], issuer)
    return base


def exercise(name, *, managed=False, portable=False, previous=None):
    require(name.isalnum(), "invalid_build")
    source = ROOT / "build" / "display-lab" / name
    require(source.resolve() == source, "invalid_build")
    require(not previous or managed, "missing_lab_base")
    base = managed_pair(source, previous) if managed else None
    directory = ROOT / "build" / "browser-checks" / ("runtime-" + uuid4().hex[:12])
    directory.mkdir(parents=True)
    print(directory, flush=True)
    if portable:
        private = ROOT / "build" / ("p" + uuid4().hex[:8])
        private.mkdir()
        print("Isolated portable profile root", private.name, flush=True)
        with patch.dict(os.environ, {"LOCALAPPDATA": str(private)}):
            check_trial(source, directory, "portable", previous=base)
    else:
        check_trial(source, directory, "display", previous=base)


def check_trial(source, directory, role, *, previous=None):
    archive = source / "windows.kiosk-update"
    print("Bundle", digest(archive), flush=True)
    base = previous or source
    require((base / "ScreenAxis/_internal/_tkinter.pyd").is_file(), "missing_tk_runtime")
    package(base / "ScreenAxis", directory / "baseline")
    exe = install(directory / "baseline", directory / "pc", role, "en")
    resources = exe.parent / "_internal/display-lab"
    site = ScreenSite(directory / "site", resources)
    if (source / "candidate/ScreenAxis/_internal/PySide6/QtWebEngineProcess.exe").is_file():
        from kiosk.windows_client.desktop_core import DesktopCore

        core = DesktopCore(resources, exe.parent / "ScreenAxisData", "Check_" + uuid4().hex)
        try:
            device = approve(core, site, archive, role, qt=True, migrating=bool(previous))
            with Job() as job:
                launch(site, exe, device, job, qt=True)
            if role == "portable":
                require(not (exe.parent / "ScreenAxisData").exists(), "unexpected_portable_profile")
        finally:
            core.shutdown()
            site.stop()
        return
    root = tk.Tk()
    root.withdraw()
    window = SetupWindow(root, resources, exe.parent / "ScreenAxisData", "Check_" + uuid4().hex)
    try:
        device = approve(window, site, archive, role)
        window.desktop.profiles["playback"] = ("chrome", window.desktop.folder / ("playback-" + device))
        with Job() as job:
            launch(site, exe, device, job)
        if role == "portable":
            require(not (exe.parent / "ScreenAxisData").exists(), "unexpected_portable_profile")
    finally:
        try:
            window.desktop.stop()
        finally:
            site.stop()
            if not window.closing:
                root.destroy()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Exercise signed Windows app delivery with isolated playback.")
    parser.add_argument("name")
    parser.add_argument("--build-managed", action="store_true")
    parser.add_argument("--previous-lab", metavar="ID", help="Use a verified previous Build_Lab as the disposable starter.")
    parser.add_argument("--portable", action="store_true")
    options = parser.parse_args()
    exercise(options.name, managed=options.build_managed, portable=options.portable, previous=options.previous_lab)
