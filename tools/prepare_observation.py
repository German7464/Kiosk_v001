import argparse
import ctypes
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import tkinter as tk
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tkinter import ttk

from kiosk.config import Config
from kiosk.device_transport.backup import create_backup
from kiosk.device_transport.identity import protect
from kiosk.device_transport.management_host import ManagementHost
from kiosk.device_transport.recovery import restore_site, transfer_approval
from kiosk.features.admin.drafts import DEFAULT_FRAME
from kiosk.features.devices.receipts import delivery_totals, screen_statuses
from kiosk.updates.data import database_path, read_database
from kiosk.updates.platform import private_directory
from kiosk.updates.storage import Installation, canonical, decode, digest, load, require, safe_node, write
from kiosk.windows_client.desktop import Desktop
from kiosk.windows_client.site import ScreenSite


ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "build/axis-observation"
SCREENS = {"hall": "Фойе", "gallery": "Галерея", "control": "Архив"}
PHOTOS = {"computer": "photo_flower_1920x1080.webp", "phone": "photo_hopper_1080x1920.webp"}
ROLE = "observation"


def folder(base, name):
    require(name.isalnum() and not os.path.isreserved(name), "invalid_run_name")
    path = base / name
    require(path.resolve() == path, "invalid_lab_path")
    return path


def credentials(directory):
    path = directory / "access.dpapi"
    require(safe_node(path).st_size <= 8192, "invalid_lab_access")
    return decode(protect(path.read_bytes(), ROLE, unlock=True))


def issue(directory):
    accounts = {
        "owner": {"username": "owner" + secrets.token_hex(3), "password": secrets.token_hex(10)},
        "staff": {"username": "staff" + secrets.token_hex(3), "password": secrets.token_hex(8)},
        "backup": {"password": secrets.token_urlsafe(27)},
    }
    with (directory / "access.dpapi").open("xb") as stream:
        stream.write(protect(canonical(accounts), ROLE))
    require(credentials(directory) == accounts, "access_readback_failed")
    return accounts


def show(directory, role):
    access = credentials(directory)[role]
    root = tk.Tk()
    root.title("SCREEN AXIS · " + {"staff": "Участник", "owner": "Наблюдатель", "backup": "Копия"}[role])
    pane = ttk.Frame(root, padding=24)
    pane.pack()
    for name, value in access.items():
        ttk.Label(pane, text="Логин" if name == "username" else "Пароль").pack(anchor="w")
        ttk.Label(pane, text=value, font=("Consolas", 14)).pack(anchor="w", pady=(2, 14))
    ttk.Label(pane, text="Окно закроется через 45 секунд.").pack()
    ttk.Button(pane, text="Закрыть", command=root.destroy).pack(pady=(12, 0))
    root.after(45000, root.destroy)
    root.mainloop()


@contextmanager
def editor(manager, account):
    host = ManagementHost(manager)
    try:
        entry = host.start()
        browser = host._app().test_client()
        require(browser.get(entry).status_code == 303, "management_entry_failed")

        def request(path, data=None, expected=200):
            if data is None:
                result = browser.get(path, base_url=host.origin)
            else:
                token = re.search(r'name="csrf-token" content="([^"]+)"', request("/kiosk").text)[1]
                result = browser.post(path, base_url=host.origin, data=data,
                                      headers={"Origin": host.origin, "X-CSRF-Token": token})
                result.request.input_stream.close()
            require(result.status_code == expected, f"{path} returned {result.status_code}")
            return result

        request("/admin/login", account, 302)
        request("/admin/posts")
        yield request
        request("/admin/logout", {}, 302)
    finally:
        host.stop()


def publish(request, text, photo, selected):
    page = request("/admin/posts/create").text
    state = decode(re.search(r"data-state='([^']+)'", page)[1])
    if "group" in state["recipients"]:
        if selected:
            state["recipients"]["group"] = selected
    elif selected:
        state["recipients"]["devices"] = selected
    else:
        require(len(state["recipients"]["devices"]) == 2, "missing_staff_targets")
    state["text"] = text
    state["frames"].append({**DEFAULT_FRAME, "source": "upload"})
    with photo.open("rb") as source:
        draft = request("/admin/posts/0/draft", {
            "state": canonical(state).decode(), "revision": "", "baseVersion": "", "target": "photo",
            "media": (source, photo.name), "operation": secrets.token_hex(16),
        }).json
    operation = secrets.token_hex(16)
    result = request("/admin/posts/0/publish", {"revision": draft["revision"], "operation": operation}).json
    receipt = request("/admin/posts/0/result/" + operation).json
    require(receipt["url"] == result["url"], "publication_not_confirmed")
    return int(result["url"].split("/")[-2])


def seed(site, clients, access, photos):
    from kiosk.features.devices import feeds
    from kiosk.database import get_database

    with site.app.app_context():
        grouped = feeds.enabled(get_database())
        isolated = feeds.workspace(get_database())
    targets = [clients[name].profile["device_id"] for name in ("hall", "gallery")]
    with editor(site.manager, access["owner"]) as request:
        target = clients["control"].profile["device_id"]
        if grouped:
            request("/admin/screens", {"action": "group", "name": "Archive"}, 302)
            with site.app.app_context():
                group = get_database().execute("SELECT id FROM device_groups WHERE name='Archive'").fetchone()[0]
            if not isolated:
                request("/admin/screens", {"action": "close", "group": group}, 302)
            request("/admin/screens", {"action": "move_screen", "group": group, "device_id": target}, 302)
            request("/admin/screens", {"action": "create", **access["staff"], "group": 0}, 302)
        else:
            request("/admin/screens", {"action": "create", **access["staff"], "device": targets}, 302)
        control = publish(request, "Архив. Выставка портретов", photos["phone"], group if grouped else [target])
    with editor(site.manager, access["staff"]) as request:
        request("/admin/settings", expected=403)
        request(f"/admin/posts/{control}/edit", expected=404)
        event = publish(request, "Ботанический сад открыт до 19 часов", photos["computer"], None)
    for label, device in clients.items():
        posts = device.heartbeat()["display"]["events"]
        require([item["id"] for item in posts] == [control if label == "control" else event], "unexpected_recipient")
    public = site.app.test_client()
    require(public.get("/admin/login").status_code == 404 and not public.get("/api/display?screen=tv").json["events"],
            "unexpected_public_content")
    print("Approved publication and staff access passed. Private and public exclusions passed.", flush=True)


def resources(directory):
    return directory / "_internal/display-lab"


@contextmanager
def installed_resources(directory):
    root = resources(directory / "server").parent
    previous = Config.RESOURCE_DIR, Config.RESOURCE_STATIC_DIR
    Config.RESOURCE_DIR, Config.RESOURCE_STATIC_DIR = root, root / "kiosk/static"
    try:
        yield
    finally:
        Config.RESOURCE_DIR, Config.RESOURCE_STATIC_DIR = previous


def inspect_installation(site):
    with read_database(database_path(site.data(site.active()["slot"]))) as db:
        db.row_factory = sqlite3.Row
        return {
            "version": int(db.execute("SELECT value FROM settings WHERE key='content_version'").fetchone()[0]),
            "accounts": db.execute("SELECT count(*) FROM users").fetchone()[0],
            "grants": db.execute("SELECT count(*) FROM device_grants").fetchone()[0],
            "posts": list(delivery_totals(db).values()),
            "screens": {row["name"]: {key: row.get(key) for key in ("online", "current", "post", "error", "contact")}
                        for row in screen_statuses(db)},
        }


def backup(directory, site, access):
    area = directory / "backup"
    area.mkdir(exist_ok=True)
    password = access["backup"]["password"]
    archive = create_backup(site, area, password, **access["owner"])
    with tempfile.TemporaryDirectory(dir=directory) as work:
        restored = restore_site(archive, password, Path(work) / "restored", resources(directory / "server"),
                                approval=lambda nonce: transfer_approval(site, nonce, **access["owner"]))
        actual = inspect_installation(restored)
        expected = inspect_installation(site.installation)
        for key in ("accounts", "grants", "posts", "version"):
            require(actual[key] == expected[key], "recovery_mismatch")
        require(actual["screens"].keys() == expected["screens"].keys(), "missing_recovered_screens")
    write(directory / "recovery.json", {"name": archive.name, "sha256": digest(archive)})
    print("Encrypted backup verified by isolated restore.", flush=True)


def prepare(directory, build):
    source = folder(ROOT / "dist/axis-clean", build)
    receipt = load(folder(ROOT / "build/axis-clean", build) / "acceptance.json")
    setup = source / "ScreenAxisSetup.exe"
    require(receipt["windows_setup_and_pairing"] == "passed" and digest(setup) == receipt["artifacts"][setup.name],
            "unverified_setup")
    directory.parent.mkdir(parents=True, exist_ok=True)
    private_directory(directory)
    photos = {}
    for task, name in PHOTOS.items():
        photos[task] = directory / (task + ".webp")
        shutil.copyfile(ROOT / "upload-test-data/images/webp" / name, photos[task])
    access = issue(directory)
    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1", 0))
        host, port = reserve.getsockname()
    with ExitStack() as cleanup:
        clients = {}
        for label in ("server", *SCREENS):
            role = "server" if label == "server" else "display"
            target = directory / label
            subprocess.run([setup, "--destination", target, "--role", role, "--language", "ru"], check=True, timeout=90)
            require(digest(target / "ScreenAxis.exe") == receipt["application"], "unexpected_application")
            desktop = Desktop(resources(target), target / "ScreenAxisData", lambda *_: None)
            cleanup.callback(desktop.stop)
            if role == "server":
                desktop.configure(role, "ru", host, port, "chrome", name="Выставка", **access["owner"])
                site = desktop.site
            else:
                desktop.configure(role, "ru", host, port, "chrome")
                request = desktop.client.pending
                site.server.approve(request.request_id, request.code, verification=request.verification, name=SCREENS[label],
                                    mode="tv", language="ru", volume=35, **access["owner"])
                desktop.client.confirm(request.verification)
                clients[label] = desktop.client
            print("Ready", label, flush=True)
        seed(site, clients, access, photos)
    backup(directory, site, access)


def inspect_run(directory):
    site = Installation(directory / "server/ScreenAxisData/site")
    view = inspect_installation(site)
    view["port"] = load(directory / "server/ScreenAxisData/screen.json")["port"]
    return view


def render(directory, label, expected):
    from kiosk.windows_client.session import DisplaySession
    from tools.browser_checks.__main__ import Run
    from tools.browser_checks.windows import Job, listening_ports
    from tools.check_display_runtime import wait

    path = directory / label
    desktop = Desktop(resources(path), path / "ScreenAxisData", lambda *_: None)
    session = DisplaySession(desktop.device(), desktop.folder / "screens", desktop.keys)
    try:
        session.restore()
        session.synchronize()
        require([item["id"] for item in session.snapshot.display["events"]] == [expected], "wrong_display_scope")
        with tempfile.TemporaryDirectory(dir=directory) as work, Job() as job:
            args = argparse.Namespace(chrome=None, node="node.exe", case_arg=[], scenario="delivery",
                                      runs_dir=Path(work), close_timeout=12)
            browser = Run(args, job, listening_ports)
            browser.chromium = browser.launch("chrome", [
                browser.chrome, "--headless=new", "--window-size=1280,720", "--no-first-run",
                "--no-default-browser-check", "--disable-background-mode", "--remote-debugging-address=127.0.0.1",
                "--remote-debugging-port=0", f"--user-data-dir={browser.profile}", session.player.entry_url(),
            ])
            try:
                browser.browser_port, browser.endpoint = browser.wait("Owned Chrome", browser.chrome_ready, 30)
                wait(lambda: session.player.displayed() == (session.snapshot.generation, expected),
                     "missing_render_" + label, 30)
                session.synchronize()
                status = inspect_run(directory)["screens"][SCREENS[label]]
                require(status["current"] and status["post"] == expected, "missing_receipt")
                print("Rendered", label, expected, flush=True)
                browser.close_for_restart()
            except BaseException:
                browser.cleanup()
                raise
    finally:
        session.stop()


def rehearse(directory):
    from tools.browser_checks.windows import Job, listening_ports
    from tools.check_clean_lab import close, launch, wait

    initial = inspect_run(directory)
    expected = {post["selected"]: post["event_id"] for post in initial["posts"]}
    require(initial["accounts"] == 2 and initial["grants"] == 2 and len(initial["posts"]) == 2
            and expected.keys() == {1, 2} and not any(post["applied"] for post in initial["posts"]),
            "fresh_stand_required")
    with Job() as server, ExitStack() as stack:
        path = directory / "server"
        stack.callback(close, server, path, launch(server, path))
        wait(lambda: listening_ports().get(initial["port"], set()) & server.pids(), "server_start_timeout")
        render(directory, "control", expected[1])
        render(directory, "hall", expected[2])
        for count in (1, 2):
            if count == 2:
                render(directory, "gallery", expected[2])
            report = inspect_run(directory)
            require(report["version"] == initial["version"] and sorted(
                (post["selected"], post["applied"]) for post in report["posts"]
            ) == [(1, 1), (2, count)], "incorrect_progress")
            print("Assigned", str(count) + "/2, control 1/1", flush=True)
    require(initial["port"] not in listening_ports(), "remaining_listener")
    site = ScreenSite(directory / "server/ScreenAxisData/site", resources(directory / "server"))
    backup(directory, site, credentials(directory))


def main():
    parser = argparse.ArgumentParser(description="Prepare an isolated Windows lab for unaided publication.")
    parser.add_argument("name")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--build")
    action.add_argument("--show", choices=("staff", "owner", "backup"))
    action.add_argument("--status", action="store_true")
    action.add_argument("--rehearse", action="store_true")
    args = parser.parse_args()
    require(os.name == "nt" and not ctypes.windll.shell32.IsUserAnAdmin(), "ordinary_user_required")
    directory = folder(LAB, args.name)
    if args.build:
        with installed_resources(directory):
            prepare(directory, args.build)
    elif args.show:
        show(directory, args.show)
    elif args.rehearse:
        with installed_resources(directory):
            rehearse(directory)
    else:
        print(json.dumps(inspect_run(directory), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
