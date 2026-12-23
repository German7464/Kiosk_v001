import os
import secrets
import socket
import tempfile
import tkinter as tk
from pathlib import Path
from uuid import uuid4

from kiosk.database import get_database
from kiosk.device_transport.discovery import discover
from kiosk.features.api.pages import BUNDLED_WEB_VERSION
from kiosk.launcher.windows import find_window, installation_id
from kiosk.updates.storage import UpdateError, digest, files, load, require
from kiosk.windows_client.desktop import Desktop
from kiosk.windows_client.session import DisplaySession
from kiosk.windows_client.setup import SetupWindow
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


def install(setup, work, role, hashes):
    folder = work / role
    with Job() as job:
        process = job.start([setup, "--destination", folder, "--role", role, "--language", "en"],
                            cwd=work, env=os.environ.copy(), log=work / (role + "-install.log"))
        wait(lambda: process.poll() is not None and not job.pids(), "installer_timeout", 60)
        require(process.poll() == 0, "setup_failed")
        preset = folder / "first-run.json"
        require(load(preset) == {"role": role, "language": "en"}, "unexpected_preset")
        require({path.relative_to(folder): digest(path) for path in files(folder) if path != preset} == hashes,
                "unexpected_setup_output")
        close(job, folder, launch(job, folder))
        data = folder / "ScreenAxisData"
        require(data.is_dir() and all(path.suffix == ".lock" for path in files(data)), "unexpected_first_run_data")
        print(role, "verified all installed files and fresh setup launch", flush=True)
    return folder


def resources(folder):
    return folder / "_internal/display-lab"


def submit(window, port):
    window.port.delete(0, "end")
    window.port.insert(0, str(port))
    window.buttons[0].invoke()
    if window.role == "server":
        require(not window.password.get(), "password_not_cleared")

    def finished():
        window.root.update()
        return not window.working

    wait(finished, "first_run_timeout", 40)
    require(window.desktop.options.get("role") == window.role, "first_run_failed")


def enroll(server, display):
    root = tk.Tk()
    root.withdraw()
    other = tk.Toplevel(root)
    other.withdraw()
    local = SetupWindow(root, resources(server), server / "ScreenAxisData", uuid4().hex)
    remote = SetupWindow(other, resources(display), display / "ScreenAxisData", uuid4().hex)
    try:
        require(local.role == "server" and not local.name.get() and not local.password.get(), "unexpected_site")
        require(remote.role == "display" and not remote.host.get() and remote.port.get() == "5443"
                and not remote.desktop.options and not remote.desktop.client and not remote.desktop.display,
                "unexpected_enrollment")
        local.desktop.site = site = ScreenSite(local.desktop.folder / "site", local.desktop.resources)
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
        local.name.insert(0, "Initial setup")
        local.user.delete(0, "end")
        local.user.insert(0, owner)
        local.password.insert(0, password)
        submit(local, port)
        require(site.manager.status()["mode"] == "management", "missing_management")
        require(not site.discovery_allowed and not site.broadcast, "unexpected_discovery")
        next(button for button in local.buttons if button["text"] == local.t("announce")).invoke()

        def announced():
            root.update()
            return not local.working and site.discovery_allowed and site.broadcast

        wait(announced, "discovery_consent_failed")
        found = discover(timeout=4, interface=host)
        require(any((item.server_id, item.host, item.port) == (site.server.server_id, host, port)
                    for item in found), "missing_discovery")
        remote.host.set(host)
        submit(remote, port)
        device = remote.desktop.client
        require(device.pending and not device.profile and not remote.desktop.display, "unexpected_approval")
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
        remote.desktop.stop()
        local.desktop.stop()
        root.destroy()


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
        close(job, server, process)
        require(port not in listening_ports(), "remaining_listener")
        print("Packaged server resumed, discovery and registration restored, signed empty display received", flush=True)


def check_delivery(directory, apk, keys, revision):
    count = check_android(apk, keys)
    hashes = check_windows(directory, keys, revision)
    setup = directory / "ScreenAxisSetup.exe"
    with tempfile.TemporaryDirectory(dir=directory) as temp:
        server = install(setup, Path(temp), "server", hashes)
        display = install(setup, Path(temp), "display", hashes)
        profile, server_id = enroll(server, display)
        reconnect(server, display, profile, server_id)
    return {"windows_files": len(hashes), "android_files": count, "windows_setup_and_pairing": "passed",
            "web_version": BUNDLED_WEB_VERSION, "application": hashes[Path("ScreenAxis.exe")]}
