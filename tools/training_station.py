import os
import re
import secrets
import socket
import sqlite3
import sys
import threading
import time
from contextlib import ExitStack
from pathlib import Path

from PIL import Image, ImageDraw

from kiosk.core.credentials import local_admin
from kiosk.database import get_database
from kiosk.device_transport.identity import protect
from kiosk.device_transport.management_host import ManagementHost
from kiosk.device_transport.protocol import TransportError
from kiosk.features.training.storage import observe_deliveries
from kiosk.launcher.windows import local_ipv4_addresses
from kiosk.updates.platform import file_lock
from kiosk.updates.storage import UpdateError, canonical, decode, require, safe_node
from kiosk.windows_client.site import ScreenSite, open_device, private_folder
from tools.build_policy import require_trust
from tools.prepare_observation import SCREENS, editor, inspect_installation, publish
from tools.training_display import StationBrowser, TrainingDisplay


ROOT = Path(__file__).resolve().parents[1]
FROZEN = getattr(sys, "frozen", False)
BASE = Path(sys.executable).parent / "Stations" if FROZEN else ROOT / "build/axis-training"
RESOURCES = Path(sys._MEIPASS) / "display-lab" if FROZEN else BASE / "bundle/resources"
LOCAL = "127.0.0.1"
PORT = 18324
DELAY = 10
ROLE = "guided-practice"
CONTROL = "Архив • Постоянная экспозиция"


def directory_for(name):
    require(re.fullmatch(r"[a-zA-Z0-9]{1,32}", name) and not os.path.isreserved(name)
            and name.lower() != "bundle", "invalid_station")
    path = BASE / name
    if FROZEN and name == "Owner" and BASE.parents[1].name == "station-v2":
        original = BASE.parents[2] / "station" / BASE.parent.name / "Stations" / name
        if original.exists() and not path.exists():
            require((original / "prepared.dpapi").is_file(), "incomplete_station")
            path = original
    require(path.resolve() == path, "invalid_station")
    return path


def example_images(path):
    colors = [("#24345e", "#ffae6e", "#fdedde"), ("#14465b", "#6dbda5", "#e0f67e"),
              ("#42294a", "#b5666e", "#ffd882")]
    for role, (dark, middle, light) in zip(("control", "computer", "phone"), colors):
        image = Image.new("RGB", (1280, 720), middle)
        draw = ImageDraw.Draw(image)
        draw.ellipse((775, 80, 1075, 380), fill=light)
        draw.polygon(((0, 450), (420, 160), (830, 420), (1280, 260), (1280, 720), (0, 720)), fill=dark)
        draw.ellipse((-380, 425, 1230, 1120), fill=light)
        draw.ellipse((460, 555, 1790, 1190), fill=middle)
        if role == "phone":
            image = image.transpose(Image.Transpose.ROTATE_90)
        with (path / f"{role}.webp").open("xb") as stream:
            image.save(stream, format="WEBP", quality=94)


def lab_accounts(path, first, keys):
    access = path / "access.dpapi"
    if first:
        accounts = {name: {"username": name, "password": secrets.token_hex(8)}
                    for name in ("owner", "staff", "practice")}
        with access.open("xb") as stream:
            stream.write(protect(canonical({"accounts": accounts, "trust": sorted(keys)}), ROLE))
    require(safe_node(access).st_size <= 8192, "invalid_station")
    stored = decode(protect(access.read_bytes(), ROLE, unlock=True))
    require(stored["trust"] == sorted(keys), "different_lab")
    return stored["accounts"]


def sign_in(host, account):
    browser = host._app().test_client()
    require(browser.get(host.entry_url()).status_code == 303, "management_entry_failed")
    page = browser.get("/admin/login", base_url=host.origin)
    token = re.search(r'name="csrf-token" content="([^"]+)"', page.text)
    require(page.status_code == 200 and token, "management_entry_failed")
    response = browser.post("/admin/login", base_url=host.origin, data=account,
                            headers={"Origin": host.origin, "X-CSRF-Token": token[1]})
    require(response.status_code == 302 and browser.get("/admin/posts", base_url=host.origin).status_code == 200,
            "lab_sign_in_failed")


def pending_gallery(view):
    return sorted((entry["event_id"], entry["version"]) for entry in view["posts"]
                  if entry["selected"] == 2 and entry["applied"] == 1)


class TrainingStation:
    def __init__(self, name, resources=RESOURCES, *, port=PORT, automatic=False, debug=False, host=LOCAL, standby=False):
        self.directory = directory_for(name)
        require(not debug or name.lower() != "owner", "debug_not_allowed")
        require(host == LOCAL or debug and host in local_ipv4_addresses(), "invalid_address")
        require(type(port) is int and (port == 0 or 1024 <= port <= 65535) and port != 18222, "invalid_port")
        self.host = host
        self.port = port
        self.resources = Path(resources).absolute()
        self.automatic = automatic
        self.debug = debug
        self.standby = standby
        self.offline = None
        self.clients = {}
        self.displays = {}
        self.browsers = {}
        self._lock = threading.RLock()
        self._closing = threading.Event()
        self._cleanup = ExitStack()
        self._pending = None
        self.error = None

    def __enter__(self):
        try:
            self._prepare()
            self._cleanup.callback(self._stop_browsers)
            if self.standby:
                self._standby()
            self._start_display("hall")
            self._start_display("control")
            self._check_displays()
            self._worker = threading.Thread(target=self._watch, daemon=True)
            self._worker.start()
            self._cleanup.callback(self._stop_worker)
            return self
        except BaseException:
            self._cleanup.close()
            raise

    def __exit__(self, *_):
        self._cleanup.close()

    def _site(self, folder, title, account, first, port=0, host=LOCAL):
        path = self.directory / folder
        require(first or (path / "store/active.json").is_file(), "missing_site")
        site = ScreenSite(path, self.resources, practice=folder == "practice")
        self._cleanup.callback(site.stop)
        site.setup(title, **account, language="ru", host=host, port=port)
        if first:
            with editor(site.manager, account) as request:
                request("/admin/settings", {"interface_language": "ru", "site_title": title}, 302)
                if folder == "main":
                    request("/admin/screens", {"action": "create", "group": 0, **self.staff}, 302)
        return site

    def _prepare(self):
        self.keys = require_trust(self.resources / "update-trust.json", "lab")
        if self.port:
            with socket.socket() as test:
                test.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                test.bind((self.host, self.port))
        private_folder(BASE)
        private_folder(self.directory)
        lock = self.directory / "station.lock"
        self._cleanup.enter_context(file_lock(lock))
        first = not any(item != lock for item in self.directory.iterdir())
        receipt = self.directory / "prepared.dpapi"
        require(first or receipt.exists(), "incomplete_station")
        if first:
            example_images(self.directory)
        access = lab_accounts(self.directory, first, self.keys)
        self.account, self.staff = access["owner"], access["staff"]
        self.main = self._site("main", "SCREEN AXIS · Обучение", self.account, first, self.port, self.host)
        self.port = self.main.server.port
        self.practice = self._site("practice", "Учебные экраны", access["practice"], first)
        ids = {}
        for role, name in SCREENS.items():
            path = private_folder(self.directory / role)
            require(first or (path / "identity/client.dpapi").is_file(), "missing_registration")
            client = self.clients[role] = open_device(path / "identity")
            if first:
                pending = client.begin(*self.practice.address)
                self.practice.server.approve(pending.request_id, pending.code, verification=pending.verification,
                                             name=name, mode="tv", language="ru", volume=0, **access["practice"])
                client.confirm(pending.verification)
            else:
                client.relocate(*self.practice.address)
            require(client.profile["server_id"] == self.practice.server.server_id
                    and client.profile["name"] == name and client.profile["mode"] == "tv", "wrong_screen")
            ids[role] = client.profile["device_id"]
        binding = {"main": self.main.server.server_id, "practice": self.practice.server.server_id, "screens": ids}
        require(binding["main"] != binding["practice"] and len(set(ids.values())) == 3, "different_lab")
        if first:
            with editor(self.practice.manager, access["practice"]) as request:
                publish(request, CONTROL, self.directory / "control.webp", [ids["control"]])
            with receipt.open("xb") as stream:
                stream.write(protect(canonical(binding), ROLE))
        require(safe_node(receipt).st_size <= 8192 and decode(protect(receipt.read_bytes(), ROLE, unlock=True))
                == binding, "different_lab")
        with self.main.app.app_context():
            user = local_admin(get_database())
            require(user and user["username"] == self.account["username"], "missing_owner")
        self.targets = [ids["hall"], ids["gallery"]]
        self.main.app.config["TRAINING_SITE"] = self.practice.app, self.targets, user["id"]
        self.management = ManagementHost(self.main.manager)
        self.management.start()
        self._cleanup.callback(self.management.stop)
        sign_in(self.management, self.account)

    def _standby(self):
        display = TrainingDisplay(self.directory / "gallery", self.clients["gallery"], self.keys, self.debug)
        cached = display.session.cache.current()
        if not cached or not cached.display["events"]:
            account = lab_accounts(self.directory, False, self.keys)["practice"]
            with editor(self.practice.manager, account) as request:
                poster = publish(request, "Галерея · Вчерашняя афиша", self.directory / "computer.webp",
                                 [self.targets[1]])
                display.prime()
                with self.practice.app.app_context():
                    version = get_database().execute("SELECT updated_at FROM events WHERE id=?", (poster,)).fetchone()[0]
                request(f"/admin/posts/{poster}/toggle", {"baseVersion": version}, 302)
        self.offline = display.start(offline=True)

    def _check_displays(self):
        view = self.status()
        require(view["screens"].keys() == set(SCREENS.values()) and all(
            view["screens"][SCREENS[key]]["current"] for key in ("hall", "control")
        ), "display_not_ready")
        archive = self.displays["control"].session.snapshot.display["events"]
        require(len(archive) == 1 and archive[0]["short_description"] == CONTROL, "wrong_control")
        public = self.practice.app.test_client()
        require(public.get("/admin/login").status_code == 404 and not public.get("/api/display?screen=tv").json["events"],
                "public_content")

    def _start_display(self, role):
        if role not in self.displays:
            display = TrainingDisplay(self.directory / role, self.clients[role], self.keys, self.debug)
            self.displays[role] = display.start()

    def start_gallery(self):
        with self._lock:
            if self.offline:
                self.offline.session.synchronize()
                self.displays["gallery"], self.offline = self.offline, None
            else:
                self._start_display("gallery")

    def stop_gallery(self):
        with self._lock:
            self.automatic = False
            if "gallery" in self.browsers:
                self.browsers.pop("gallery").stop()
            if "gallery" in self.displays:
                self.displays.pop("gallery").stop()

    def status(self):
        return inspect_installation(self.practice.installation)

    def _watch(self):
        failures = 0
        last = None
        while not self._closing.wait(1):
            try:
                view = self.status()
                if last != view["posts"]:
                    with self.main.app.app_context():
                        observe_deliveries(self.practice.server.server_id, view["posts"])
                    last = view["posts"]
                with self._lock:
                    for display in self.displays.values():
                        display.refresh(view["version"])
                    if self.automatic and "gallery" not in self.displays:
                        pending = pending_gallery(view)
                        if self._pending != pending:
                            self._pending, self._after = pending, time.monotonic() + DELAY
                        elif pending and time.monotonic() >= self._after:
                            self.start_gallery()
                failures = 0
            except (UpdateError, ValueError, TransportError, OSError, sqlite3.Error):
                failures += 1
                if failures >= 3:
                    self.error = "display_unavailable"
                    break

    def _stop_worker(self):
        self._closing.set()
        self._worker.join(55)
        require(not self._worker.is_alive(), "display_shutdown_timeout")

    def _stop_browsers(self):
        with ExitStack() as cleanup:
            if self.offline:
                cleanup.callback(self.offline.stop)
            for display in self.displays.values():
                cleanup.callback(display.stop)
            for browser in self.browsers.values():
                cleanup.callback(browser.stop)

    def open_management(self, *, headless=True):
        return self.open_browser("admin", headless=headless)

    def open_browser(self, role, *, headless=False):
        display = self.displays.get(role) or (self.offline if role == "gallery" else None)
        require(role == "admin" or display, "screen_offline")
        if role in self.browsers:
            current = self.browsers[role]
            if current.activate() or current.headless and current.job.pids():
                return current
            current.stop()
        host = self.management if role == "admin" else display.session.player
        browser = StationBrowser(self.directory / ("view-" + role), headless=headless, debug=self.debug)
        self.browsers[role] = browser.open(host.entry_url())
        return browser
