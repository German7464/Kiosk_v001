import ctypes
import json
import os
import secrets
import socket
import tempfile
from ctypes import wintypes as wt
from pathlib import Path
from unittest.mock import patch

from kiosk.database import get_database
from kiosk.device_transport.discovery import discover
from kiosk.features.api.pages import BUNDLED_WEB_VERSION
from kiosk.launcher.windows import (
    EnumProc, api, find_window, installation_id, is_visible, post_message, user, window_pid,
)
from kiosk.updates.storage import HEX, UpdateError, digest, files, load, require, valid_id
from kiosk.windows_client.desktop import Desktop
from kiosk.windows_client.portable import profile_folder
from kiosk.windows_client.session import DisplaySession
from kiosk.windows_client.site import ScreenSite
from tools.browser_checks.windows import Job, listening_ports
from tools.check_display_runtime import close_window, wait
from tools.clean_inventory import check_android, check_windows


def launch(job, folder):
    process = job.start([folder / "ScreenAxis.exe"], cwd=folder, env=os.environ.copy(),
                        log=folder.parent / (folder.name + ".log"))
    window = "KioskLauncher_Display_" + installation_id(folder)
    wait(lambda: find_window(window, None), "setup_window_timeout")
    return process


def close(job, folder, process):
    def request_exit():
        try:
            close_window(folder, job)
        except UpdateError as error:
            if str(error) == "ambiguous_trial_window":
                return False
            raise
        return True

    wait(request_exit, "missing_visible_window")
    wait(lambda: process.poll() is not None and not job.pids(), "shutdown_timeout")
    require(process.poll() == 0, "unexpected_exit")


def qt_frames(job):
    pids = job.pids()
    frames = []
    get_class = api(user, "GetClassNameW", ctypes.c_int, wt.HWND, wt.LPWSTR, ctypes.c_int)
    get_title = api(user, "GetWindowTextW", ctypes.c_int, wt.HWND, wt.LPWSTR, ctypes.c_int)

    @EnumProc
    def inspect(hwnd, _):
        pid = wt.DWORD()
        window_pid(hwnd, ctypes.byref(pid))
        if pid.value in pids and is_visible(hwnd):
            name = ctypes.create_unicode_buffer(80)
            title = ctypes.create_unicode_buffer(80)
            get_class(hwnd, name, len(name))
            get_title(hwnd, title, len(title))
            if name.value.startswith("Qt6") and title.value == "SCREEN AXIS":
                frames.append(hwnd)
        return True

    api(user, "EnumWindows", wt.BOOL, EnumProc, wt.LPARAM)(inspect, 0)
    return frames


def fresh_setup(job, folder):
    log = profile_folder(folder) / "logs/launcher.log"
    process = launch(job, folder)
    wait(lambda: log.is_file() and b'"event":"launcher_ready"' in log.read_bytes()
         and len(qt_frames(job)) == 1, "missing_qt_window", 45)
    frame, = qt_frames(job)
    require(post_message(frame, 0x0010, 0, 0), "ambiguous_trial_window")
    wait(lambda: process.poll() is not None and not job.pids(), "shutdown_timeout")
    require(process.poll() == 0, "unexpected_exit")
    events = [json.loads(line)["event"] for line in log.read_bytes().splitlines()]
    if events != ["launcher_started", "launcher_ready"]:
        known = {"launcher_started", "launcher_ready", "ui_callback_failed", "browser_start_failed"}
        print("Unexpected first launch events", [event if event in known else "other" for event in events[:12]],
              flush=True)
        raise UpdateError("unexpected_launch_events")


def install(setup, work, role, hashes):
    folder = work / role
    with Job() as job:
        process = job.start([setup, "--destination", folder, "--role", role, "--language", "en"],
                            cwd=work, env=os.environ.copy(), log=work / (role + "-install.log"))
        wait(lambda: process.poll() is not None and not job.pids(), "installer_timeout", 60)
        require(process.poll() == 0, "setup_failed")
        preset = folder / "first-run.json"
        options = load(preset)
        if role == "portable":
            require(valid_id(options.pop("portable_id", None), HEX), "missing_portable_id")
        require(options == {"role": role, "language": "en"}, "unexpected_preset")
        require({path.relative_to(folder): digest(path) for path in files(folder) if path != preset} == hashes,
                "unexpected_setup_output")
        fresh_setup(job, folder)
        data = profile_folder(folder)
        if role == "portable":
            require(not (folder / "ScreenAxisData").exists(), "unexpected_portable_profile")
        allowed = {data / "engine-launcher/window.json", data / "logs/launcher.log"}
        require(data.is_dir() and all(path.suffix == ".lock" or path in allowed for path in files(data)),
                "unexpected_first_run_data")
        print(role, "verified all installed files and fresh setup launch", flush=True)
    return folder


def resources(folder):
    return folder / "_internal/display-lab"


def enroll(server, display):
    local = Desktop(resources(server), server / "ScreenAxisData", lambda *_: None)
    remote = Desktop(resources(display), display / "ScreenAxisData", lambda *_: None)
    try:
        require(not local.options and not remote.options and not remote.client and not remote.display, "unexpected_site")
        local.site = site = ScreenSite(local.folder / "site", local.resources)
        with site.app.app_context():
            db = get_database()
            for table in ("users", "events", "post_drafts", "devices", "pairing_requests"):
                require(not db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone(), "unexpected_" + table)
            identity = db.execute("SELECT name, public_key FROM site_identity WHERE singleton=1").fetchone()
            require(identity and tuple(identity) == (None, None), "site_already_configured")
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            host, port = reserve.getsockname()
        owner = "owner" + secrets.token_hex(4)
        password = secrets.token_urlsafe(27)
        local.configure("server", "en", host, port, "qt", "Initial setup", owner, password)
        require(not {"password", "username"}.intersection(load(local.settings)), "unexpected_credentials")
        require(site.manager.status()["mode"] == "management", "missing_management")
        require(not site.discovery_allowed and not site.broadcast, "unexpected_discovery")
        site.announce()
        require(site.discovery_allowed and site.broadcast, "discovery_consent_failed")
        found = discover(timeout=4, interface=host)
        require(any((item.server_id, item.host, item.port) == (site.server.server_id, host, port)
                    for item in found), "missing_discovery")
        remote.configure("display", "en", host, port, "qt")
        device = remote.client
        require(device.pending and not device.profile and not remote.display, "unexpected_approval")
        profile = site.pair_local(device, owner, password, "tv", "en", 50)
        require(site.server.public_key != device.public_key and device.public_key != site.manager.public_key,
                "shared_device_identity")
        with site.app.app_context():
            db = get_database()
            require([row[0] for row in db.execute("SELECT username FROM users")] == [owner], "unexpected_accounts")
            require(db.execute("SELECT count(*) FROM devices").fetchone()[0] == 2, "unexpected_devices")
        print("Empty database, owner, local management, loopback discovery and manual pairing passed", flush=True)
        return profile, site.server.server_id
    finally:
        remote.stop()
        local.stop()


def reconnect(server, display, profile, server_id):
    port = profile["port"]
    with Job() as job:
        process = launch(job, server)
        wait(lambda: listening_ports().get(port, set()) & job.pids(), "server_start_timeout")
        found = discover(timeout=5, interface="127.0.0.1")
        require(any((item.server_id, item.host, item.port) == (server_id, "127.0.0.1", port)
                    for item in found), "discovery_not_restored")
        desktop = Desktop(resources(display), display / "ScreenAxisData", lambda *_: None)
        device = desktop.device()
        require(device.status()["device_id"] == profile["device_id"], "lost_registration")
        session = DisplaySession(device, desktop.folder / "screens", desktop.keys)
        try:
            session.restore()
            require(session.snapshot is None, "unexpected_client_cache")
            session.synchronize()
            require(session.snapshot.version["web_version"] == BUNDLED_WEB_VERSION
                    and not session.snapshot.display["events"], "unexpected_content")
        finally:
            session.stop()
        require(process.poll() is None, "unexpected_exit")
        job.terminate()
        wait(lambda: process.poll() is not None and not job.pids(), "remaining_test_processes")
        wait(lambda: port not in listening_ports(), "remaining_listener")
        print("Packaged server resumed, discovery and registration restored, signed empty display received", flush=True)


def check_delivery(directory, apk, keys, revision):
    count = check_android(apk, keys)
    hashes = check_windows(directory, keys, revision)
    setup = directory / "ScreenAxisSetup.exe"
    with tempfile.TemporaryDirectory(dir=directory) as temp:
        server = install(setup, Path(temp), "server", hashes)
        display = install(setup, Path(temp), "display", hashes)
        install(setup, Path(temp), "combined", hashes)
        storage = Path(temp) / "local"
        storage.mkdir()
        with patch.dict(os.environ, {"LOCALAPPDATA": str(storage)}):
            install(setup, Path(temp), "portable", hashes)
        profile, server_id = enroll(server, display)
        reconnect(server, display, profile, server_id)
    return {"windows_files": len(hashes), "android_files": count, "windows_setup_and_pairing": "passed",
            "web_version": BUNDLED_WEB_VERSION, "application": hashes[Path("ScreenAxis.exe")]}
