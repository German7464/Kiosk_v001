import argparse
import ctypes
import json
import os
import secrets
import socket
import sys
import tempfile
import time
import winreg
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from kiosk.database import get_database
from kiosk.launcher import windows
from kiosk.launcher.settings import available_browsers
from kiosk.updates.data import database_path, read_database
from kiosk.updates.storage import HEX, digest, load, require, valid_id
from kiosk.windows_client.desktop import Desktop
from kiosk.windows_client.portable import profile_folder
from tools.browser_checks.windows import Job, listening_ports
from tools.check_display_runtime import ROOT, close_window, wait


DISPLAYS = {
    "combined": ("kiosk", "de", 25),
    "display": ("tv", "ru", 37),
    "portable": ("kiosk", "en", 64),
}


def registration(applications):
    name = "Software\\ScreenAxisLab" + uuid4().hex
    user = winreg.HKEY_CURRENT_USER
    with patch.object(windows, "RUN_KEY", name), patch.object(sys, "frozen", True, create=True):
        with winreg.CreateKeyEx(user, name, access=winreg.KEY_READ) as key:
            require(winreg.QueryInfoKey(key)[:2] == (0, 0), "unexpected_test_key")
        try:
            registered = {}
            for role, exe in applications.items():
                if role != "portable":
                    identity = "Display_" + windows.installation_id(exe.parent)
                    windows.set_startup(identity, True, executable=exe)
                    require(windows.startup_enabled(identity, executable=exe), "startup_missing")
                    registered[identity] = exe
            with winreg.OpenKey(user, name) as key:
                require(winreg.QueryInfoKey(key)[1] == len(registered), "unexpected_startup_entry")
                for identity, exe in registered.items():
                    command, kind = winreg.QueryValueEx(key, windows.startup_name(identity))
                    require(kind == winreg.REG_SZ and command == windows.startup_command(executable=exe)
                            and len(command) <= 260, "startup_target_changed")
            for identity, exe in registered.items():
                windows.set_startup(identity, False, executable=exe)
                require(not windows.startup_enabled(identity, executable=exe), "startup_retained")
        finally:
            winreg.DeleteKey(user, name)
        try:
            with winreg.OpenKey(user, name):
                raise AssertionError("Startup test key retained")
        except FileNotFoundError:
            print("Isolated startup registration, verification and removal passed. Real Run key untouched.", flush=True)


def install(source, directory):
    setup = source / "ScreenAxisSetup.exe"
    original = source / "ScreenAxis"
    require((original / "_internal/_tkinter.pyd").is_file(), "missing_tk_runtime")
    print("Installer", digest(setup), flush=True)
    identities = {name: digest(original / name) for name in (
        "ScreenAxis.exe", "_internal/display-lab/baseline.kiosk-update", "_internal/display-lab/lab.json",
        "_internal/display-lab/update-trust.json",
    )}
    print("Application", identities["ScreenAxis.exe"], flush=True)
    applications = {}
    with Job() as job:
        for role, (_, language, _) in DISPLAYS.items():
            path = directory / ("Trial " + role)
            require(not path.exists(), "fresh_folder_required")
            command = [setup, "--destination", path, "--role", role, "--language", language]
            process = job.start(command, cwd=directory, env=os.environ.copy(), log=directory / (role + "-install.log"))
            wait(lambda: process.poll() is not None, "installer_timeout", 50)
            require(process.poll() == 0 and not (path / "ScreenAxisData").exists(), "unexpected_setup_output")
            preset = load(path / "first-run.json")
            if role == "portable":
                require(valid_id(preset.pop("portable_id", None), HEX), "missing_portable_id")
            require(preset == {"role": role, "language": language}, "unexpected_preset")
            require(all(digest(path / file) == value for file, value in identities.items()), "runtime_changed")
            applications[role] = path / "ScreenAxis.exe"
            print("Installed", role, language, flush=True)
    return applications


def configure(applications):
    desktops = {role: Desktop(exe.parent / "_internal/display-lab", exe.parent / "ScreenAxisData", lambda *_: None)
                for role, exe in applications.items()}
    owner = {"username": "admin", "password": secrets.token_urlsafe(27)}
    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1", 0))
        address = reserve.getsockname()
    server = desktops["combined"]
    try:
        devices = {}
        for role, (mode, language, volume) in DISPLAYS.items():
            desktop = desktops[role]
            preferences = dict(mode=mode, language=language, volume=volume)
            if role == "combined":
                desktop.configure(role, language, *address, "chrome", name="Desktop trial",
                                  mode=mode, volume=volume, **owner)
            else:
                desktop.configure(role, language, *address, "chrome")
                server.site.pair_local(desktop.client, **owner, **preferences)
            profile = desktop.client.profile
            require(all(profile[key] == value for key, value in preferences.items()), "preferences_changed")
            devices[role] = profile["device_id"]
        site = server.site
        installation = site.installation
        path = database_path(installation.data(installation.active()["slot"]))
        with site.app.app_context(), get_database() as db:
            author = db.execute("SELECT id FROM users WHERE username=?", (owner["username"],)).fetchone()[0]
            post = db.execute("""INSERT INTO events (title, status, created_at, updated_at)
                                 VALUES ('Desktop startup trial','active','now','now')""").lastrowid
            db.execute("INSERT INTO post_access VALUES (?,?,0,1)", (post, author))
            db.executemany("INSERT INTO post_recipients VALUES (?,1,?)", [(post, key) for key in devices.values()])
        return devices, path
    finally:
        for desktop in reversed(desktops.values()):
            desktop.stop()


def applied(database, devices):
    with read_database(database) as db:
        rows = db.execute("SELECT key,value FROM settings WHERE key LIKE 'device_status.%'")
        statuses = {key: json.loads(value) for key, value in rows}
        receipts = {key for key, in db.execute("SELECT device_id FROM delivery_receipts")}
    return devices == receipts and all(statuses.get("device_status." + key, {}).get("current") for key in devices)


def playback(applications, devices, database, directory):
    browser = available_browsers()["chrome"]
    with Job() as job:
        active = {}
        for role, exe in applications.items():
            child = job.start([exe], cwd=exe.parent, env=os.environ.copy(), log=directory / (role + ".log"), visible=True)
            profile = profile_folder(exe.parent) / ("playback-" + devices[role])

            def visible():
                require(child.poll() is None, "program_exited")
                pid = windows.browser_profile_pid(profile, browser)
                return pid in job.pids() and windows.browser_window(pid)

            wait(visible, "fullscreen_timeout_" + role, 55)
            active[role] = child
            print("Fullscreen", role, *DISPLAYS[role], flush=True)
        started = time.monotonic()
        wait(lambda: applied(database, set(devices.values())), "render_receipt_timeout", 70)
        print("Rendered receipts", len(devices), "after final window", round(time.monotonic() - started, 2), flush=True)
        ports = {port for port, owners in listening_ports().items() if job.pids() & owners}
        for role, child in reversed(active.items()):
            close_window(applications[role].parent, job)
            wait(lambda: child.poll() is not None, "shutdown_timeout_" + role)
            require(child.poll() == 0, "application_exit_error")
        wait(lambda: not job.pids(), "remaining_processes")
        require(not ports.intersection(listening_ports()), "remaining_listeners")
        print("All applications exited 0. No residual processes or listeners.", flush=True)


def exercise(name):
    require(name.isalnum() and not ctypes.windll.shell32.IsUserAnAdmin(), "ordinary_user_required")
    source = ROOT / "build" / "display-lab" / name
    require(source.resolve() == source, "invalid_build")
    directory = ROOT / "build" / "browser-checks" / ("logon-" + uuid4().hex[:12])
    directory.mkdir(parents=True)
    print(directory, flush=True)
    temporary = directory / "temporary"
    temporary.mkdir()
    environment = {"TEMP": str(temporary), "TMP": str(temporary), "LOCALAPPDATA": str(directory)}
    with patch.dict(os.environ, environment), patch.object(tempfile, "tempdir", str(temporary)):
        applications = install(source, directory)
        registration(applications)
        devices, database = configure(applications)
        playback(applications, devices, database, directory)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Check isolated Windows startup registration and ordinary local launch.")
    parser.add_argument("name")
    exercise(parser.parse_args().name)
