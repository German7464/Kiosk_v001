import hashlib
import sys
from pathlib import Path
from uuid import uuid4

from kiosk.config import Config
from kiosk.device_transport.identity import machine_binding
from kiosk.device_transport.management_host import ManagementHost
from kiosk.launcher.browser import KioskBrowser
from kiosk.launcher.settings import available_browsers
from kiosk.launcher.windows import browser_profile_pid, browser_uses_profile, browser_window, foreground
from kiosk.updates.storage import HEX, load, require, valid_id, write

from .session import DisplaySession
from .management import companion
from .site import ScreenSite, open_device, private_folder


ROLES = ("combined", "server", "display", "portable")


def installation_folder():
    location = Path(sys.executable).parent if getattr(sys, "frozen", False) else Config.RESOURCE_DIR
    return location.resolve()


class Desktop:
    def __init__(self, resources, folder, notify):
        self.resources = resources
        self.keys = load(resources / "update-trust.json")
        self.folder = private_folder(folder)
        self.settings = self.folder / "screen.json"
        self.options = load(self.settings) if self.settings.exists() else {}
        self.notify = notify
        self.site = self.client = self.display = self.management = None
        self.browser = KioskBrowser()
        self.profiles = {}

    def configure(self, role, language, host, port, browser, name="", username="", password="", mode="tv", volume=75):
        require(role in ROLES and language in {"de", "ru", "en"}, "invalid_mode")
        require(type(port) is int and 1 <= port <= 65535, "invalid_address")
        require(browser in available_browsers(), "browser_unavailable")
        options = dict(role=role, language=language, host=host, port=port, browser=browser, name=name)
        if role in ("server", "combined"):
            require(host not in ("0.0.0.0", "::", ""), "invalid_address")
            if not self.site:
                self.site = ScreenSite(self.folder / "site", self.resources)
            self.site.setup(name, username, password, language, host, port)
            options["host"], options["port"] = self.site.address
        if role != "server":
            self.client = self.device()
            if role == "combined" and not self.client.profile:
                self.site.pair_local(self.client, username, password, mode, language, volume)
            if role in ("portable", "display") and not self.client.profile and not self.client.pending:
                self.client.begin(host, port)
        self.options = options
        write(self.settings, options)

    def device(self, *, new=False):
        machine = hashlib.sha256(machine_binding()).hexdigest()[:32]
        root = private_folder(self.folder / machine)
        selection = root / "selected.json"
        if not new and selection.exists():
            identifier = load(selection)
            require(valid_id(identifier, HEX), "invalid_profile_path")
            return open_device(root / identifier)
        identifier = uuid4().hex
        client = open_device(root / identifier)
        write(selection, identifier)
        return client

    def resume_display(self):
        if self.options["role"] != "server":
            self.client = self.client or self.device()
            if self.client.profile and self.client.profile["mode"] in ("kiosk", "tv"):
                self.display = DisplaySession(self.client, self.folder / "screens", self.keys, notify=self.notify)
                self.display.start()

    def resume_server(self):
        if self.options["role"] in ("combined", "server") and not self.site:
            self.site = ScreenSite(self.folder / "site", self.resources)
            self.site.start(self.options["host"], self.options["port"])

    def profile(self, kind, device):
        path = private_folder(self.folder / (kind + "-" + device))
        profile = private_folder(path / "Default")
        preferences = profile / "Preferences"
        if not preferences.exists():
            write(preferences, {"credentials_enable_service": False, "profile": {"password_manager_enabled": False}})
        return path

    def open(self, *, manager=False):
        if manager:
            if self.management and not self.management.client.profile:
                self.management.stop()
                self.management = None
            if not self.management:
                if self.site:
                    client = self.site.manager or open_device(self.site.home / "manager")
                else:
                    client = companion(self)
                    require(client.profile and client.profile["mode"] == "management", "management_denied")
                    client.status()
                host = ManagementHost(client)
                host.start()
                self.management = host
            entry = self.management
            device = entry.client.profile["device_id"]
        else:
            require(self.display and self.display.player, "display_not_ready")
            entry = self.display.player
            device = self.display.profile["device_id"]
        name = "editor" if manager else "playback"
        profile = self.profile(name, device)
        browser = self.options["browser"]
        self.profiles[name] = browser, profile
        self.browser.open(browser, entry.entry_url(), fullscreen=not manager, replace_display=not manager,
                          private_profile=profile)

    def activate(self, name):
        if name not in self.profiles:
            return False
        browser, profile = self.profiles[name]
        path = available_browsers().get(browser)
        pid = browser_profile_pid(profile, path)
        if not pid or not browser_uses_profile(pid, profile, path):
            return False
        hwnd = browser_window(pid, fullscreen=False)
        return bool(hwnd and foreground(hwnd))

    def close_playback(self):
        if "playback" in self.profiles:
            browser, profile = self.profiles.pop("playback")
            self.browser.sessions.pop((browser, profile), None)
            self.browser.release_display(profile, available_browsers().get(browser), browser)

    def stop(self):
        try:
            if self.display:
                self.display.stop()
            self.close_playback()
        finally:
            try:
                if self.management:
                    self.management.stop()
            finally:
                if self.site:
                    self.site.stop()
