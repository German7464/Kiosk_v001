import hashlib
import os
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

from .desktop_login import management_login
from .desktop_settings import read_settings, save_settings
from .installation import ROLES, portable_preset
from .portable import profile_folder
from .session import DisplaySession
from .management import companion
from .site import ScreenSite, open_device, private_folder
from .site_network import recover_network, startup_options


def view_folder(folder, kind, device):
    default = folder / ("engine-" + kind + "-" + device)
    if kind != "editor" or len(str(default).encode("utf-16-le")) <= 256 or default.exists():
        return private_folder(default)
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    require(local.is_absolute() and local.resolve() == local and local.is_dir(), "invalid_profile_path")
    identity = hashlib.sha256(os.fsencode(os.path.normcase(default))).hexdigest()[:32]
    for part in ("ScreenAxis", "Editor", identity):
        local = private_folder(local / part)
    if (folder / "windows-install.json").is_file():
        from .setup_windows import OWNER, read_record

        require(valid_id(device, HEX), "invalid_profile_path")
        marker = {"owner": read_record(folder / OWNER)["id"]}
        if (local / OWNER).exists():
            require(read_record(local / OWNER) == marker, "invalid_profile_path")
        elif not any(local.iterdir()):
            write(local / OWNER, marker)
        if (local / OWNER).exists():
            write(private_folder(folder / "editor-profiles") / device, marker)
    return local


def installation_folder():
    from .runtime_launch import original_folder

    location = Path(sys.executable).parent if getattr(sys, "frozen", False) else Config.RESOURCE_DIR
    return original_folder(location)


class Desktop:
    def __init__(self, resources, folder, notify):
        self.resources = resources
        self.keys = load(resources / "update-trust.json")
        self.program = folder.parent
        self.folder = private_folder(profile_folder(self.program) if folder.name == "ScreenAxisData" else folder)
        self.settings = self.folder / "screen.json"
        self.options = startup_options(self.folder, read_settings(self.settings))
        self.login = None
        self.views = None
        self.notify = notify
        self.site = self.client = self.display = self.management = None
        self.browser = None
        self.profiles = {}
        self.unlocked = None
        self.transfer = None

    def configure(self, role, language, host, port, browser, name="", username="", password="", mode="tv", volume=75):
        require(role in ROLES and language in {"de", "ru", "en"}, "invalid_mode")
        require(type(port) is int and 1 <= port <= 65535, "invalid_address")
        require(browser == "qt" or browser in available_browsers(), "browser_unavailable")
        if self.folder.parent != self.program:
            require(role == "portable", "invalid_mode")
        elif role == "portable" and self.folder.name == "ScreenAxisData" and not self.settings.exists():
            require(not (self.program / "windows-install.json").exists(), "invalid_mode")
            write(self.program / "first-run.json", portable_preset(language))
            self.folder = private_folder(profile_folder(self.program))
            self.settings = self.folder / "screen.json"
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
        save_settings(self.settings, options)

    def device_selection(self):
        machine = hashlib.sha256(machine_binding()).hexdigest()[:32]
        root = private_folder(self.folder / machine)
        return root / "selected.json"

    def device(self, *, new=False):
        selection = self.device_selection()
        root = selection.parent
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
                if self.options["role"] in ("display", "portable"):
                    self.options.update(host=self.client.profile["host"], port=self.client.profile["port"])
                self.display = DisplaySession(self.client, self.folder / "screens", self.keys, notify=self.notify)
                if self.options["role"] in ("display", "portable") and getattr(sys, "frozen", False):
                    from .software import SoftwareUpdates

                    self.display.software = SoftwareUpdates(self.program, self.resources)
                self.display.start()

    def resume_server(self):
        if self.options["role"] in ("combined", "server") and not self.site:
            self.site = ScreenSite(self.folder / "site", self.resources)
            self.site.start(self.options["host"], self.options["port"])
        if self.site and self.site.address:
            recover_network(self)
        if self.options["role"] == "combined" and self.client and self.client.profile:
            self.site.server.software.local_device = self.client.profile["device_id"]

    def profile(self, kind, device):
        path = private_folder(self.folder / (kind + "-" + device))
        profile = private_folder(path / "Default")
        preferences = profile / "Preferences"
        if not preferences.exists():
            defaults = {"credentials_enable_service": False, "profile": {"password_manager_enabled": False}}
            if kind == "playback":
                defaults["translate"] = {"enabled": False}
            write(preferences, defaults)
        return path

    def exit_locked(self):
        if not self.client:
            return False
        if isinstance(self.client.exit_access.challenge, str):
            return bool(self.window("playback"))
        if not self.client.exit_access.active:
            return bool(self.client.profile and self.client.profile.get("mode") == "kiosk" and self.window("playback"))
        return not self.unlocked or self.client.exit_access.receipt() != self.unlocked

    def leave_display(self, username, password, code):
        if not self.exit_locked():
            return "unavailable"
        if username or password:
            result = self.client.exit_display(username, password)
        else:
            access = self.client.exit_access
            result = access.attempt(code) if access.active else "renew"
            if result in ("renew", "wrong"):
                result = access.recover(code)
        if result == "accepted":
            self.close_playback()
            self.close_management()
            self.unlocked = True
        return result

    def leave_kiosk(self, code):
        if not self.exit_locked():
            return "unavailable"
        access = self.client.exit_access
        outcome = access.attempt(code)
        if outcome == "accepted":
            receipt = access.receipt()
            if not receipt or not receipt["used"]:
                return "unavailable"
            self.close_playback()
            self.unlocked = receipt
        return outcome

    def open(self, *, manager=False, credentials=None):
        if manager:
            if self.exit_locked():
                require(not self.client.exit_access.challenge and self.site and credentials, "management_denied")
                server = self.site.server
                with server.app.app_context():
                    database, _ = server._checked_database()
                    with server.registration._owner(database, **credentials):
                        pass
            if self.views:
                editor = self.views["editor"]
                if (self.management and self.management.client.profile and not self.management.interrupted
                        and editor.live() and self.activate("editor")):
                    return
                editor.stop()
                if self.management:
                    self.close_management()
            elif self.management and not self.management.client.profile:
                self.close_management()
            if not self.management:
                if self.site:
                    client = self.site.local_manager()
                else:
                    client = companion(self)
                    require(client.profile and client.profile["mode"] == "management", "management_denied")
                    client.status()
                host = ManagementHost(client, management_login(self, client.profile))
                host.start()
                self.management = host
            entry = self.management
            device = entry.client.profile["device_id"]
        else:
            require(self.display and self.display.player, "display_not_ready")
            self.unlocked = None
            if not self.management:
                self.login = None
            entry = self.display.player
            device = self.display.profile["device_id"]
        name = "editor" if manager else "playback"
        if self.views:
            if not manager and self.views[name].live() and self.activate(name):
                return
            try:
                profile = view_folder(self.folder, name, device)
                url = entry.entry_url(getattr(self, "destination", "/admin/posts")) if manager else entry.entry_url()
                self.views.open(name, url, profile)
            except Exception:
                if manager and self.management is entry:
                    self.close_management()
                raise
            return
        profile = self.profile(name, device)
        browser = self.options["browser"]
        self.profiles[name] = browser, profile
        self.browser = self.browser or KioskBrowser()
        self.browser.open(browser, entry.entry_url(), fullscreen=not manager, replace_display=not manager,
                          private_profile=profile)

    def window(self, name):
        if self.views:
            return self.views[name].live()
        if name not in self.profiles:
            return False
        browser, profile = self.profiles[name]
        path = available_browsers().get(browser)
        pid = browser_profile_pid(profile, path)
        if not pid or not browser_uses_profile(pid, profile, path):
            return False
        return browser_window(pid, fullscreen=False)

    def activate(self, name):
        if self.views:
            return self.views[name].send("show")
        hwnd = self.window(name)
        return bool(hwnd and foreground(hwnd))

    def close_management(self, *, remember=False):
        if not remember:
            self.login = None
        host, self.management = self.management, None
        if host:
            host.stop()

    def close_playback(self):
        if self.views:
            self.views["playback"].stop()
        if "playback" in self.profiles:
            browser, profile = self.profiles["playback"]
            self.browser.release_display(profile, available_browsers().get(browser), browser)
            self.profiles.pop("playback")
            self.browser.sessions.pop((browser, profile), None)

    def stop(self):
        try:
            if self.display:
                self.display.stop()
            self.close_playback()
        finally:
            try:
                self.close_management()
            finally:
                if self.site:
                    self.site.stop()
