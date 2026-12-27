import os
import shutil
import sys
import tempfile
import time

from kiosk.database import get_database
from kiosk.device_transport import TransportError
from kiosk.device_transport.discovery import discover
from kiosk.features.devices.receipts import screen_statuses
from kiosk.updates.storage import UpdateError, require

from .desktop_settings import save_settings
from .relocation import save_address
from .site_network import LOOPBACK, network_pending
from .supervision import ServiceWatch


RETRY_CONNECTION = {"offline", "wrong_server", "download_failed"}


def relocate_known(client, candidates):
    current = client.profile
    if not current:
        return False
    matches = {(item.host, item.port) for item in candidates if item.server_id == current["server_id"]}
    if len(matches) != 1 or (current["host"], current["port"]) in matches:
        return False
    result = client.relocate(*matches.pop())
    require(result and result["server_id"] == current["server_id"]
            and result["device_id"] == current["device_id"], "wrong_server")
    return True


def resources(root, *, launcher=True):
    paths = ("PySide6/QtWebEngineProcess.exe", "PySide6/Qt6WebEngineCore.dll",
             "PySide6/resources/icudtl.dat", "PySide6/resources/qtwebengine_resources.pak",
             "PySide6/translations/qtwebengine_locales/en-US.pak")
    if launcher:
        paths += ("kiosk/templates/desktop.html", "kiosk/static/js/desktop.js", "kiosk/static/css/desktop.css",
                  "kiosk/static/js/desktop_presentation.js", "kiosk/static/js/desktop_training.js",
                  "kiosk/static/js/admin_password.js", "kiosk/static/js/axis_utility.js")
    return [name for name in paths if not (root / name).is_file()]


def check_storage(folder):
    require(shutil.disk_usage(folder).free > 64 * 1024**2, "low_space")
    with tempfile.TemporaryFile(dir=folder) as test:
        test.write(b"ok")
        test.flush()
        os.fsync(test.fileno())


class Health:
    sync_recovery = None

    def refresh_devices(self):
        site = self.desktop.site
        if site and site.address:
            with site.app.app_context():
                db = get_database()
                rows = screen_statuses(db)
                self.device_count = (sum(row["online"] for row in rows), len(rows))
                self.empty = not db.execute("SELECT 1 FROM events LIMIT 1").fetchone()

    def sync_restart_needed(self):
        app = self.desktop
        display = app.display
        if self.sync_recovery:
            owner, previous = self.sync_recovery
            if owner is app.client and previous is display and owner.profile:
                return True
            self.sync_recovery = None
        return bool(display and not display.stopped.is_set() and (
            display.thread and not display.thread.is_alive() or display.player and display.player.interrupted))

    def restart_sync(self):
        app = self.desktop
        owner = app.client
        try:
            if app.display:
                app.display.stop()
            app.close_playback()
            app.display = None
            if owner is app.client and owner and owner.profile:
                app.resume_display()
        except Exception:
            if owner and owner is app.client:
                self.sync_recovery = owner, app.display
            raise
        self.sync_recovery = None

    def watch_sync(self, now):
        app = self.desktop
        if app.transfer:
            return
        if not self.sync_restart_needed():
            display = app.display
            if display and display.thread and display.thread.is_alive() and now - self.last_sync_start >= 150:
                self.sync_restarts = 0
            return
        self.online = False
        if self.sync_restarts >= 3 or now < self.sync_retry_at:
            return
        self.sync_retry_at = now + (5, 15, 30)[self.sync_restarts]
        self.last_sync_start = now
        self.sync_restarts += 1
        self.journal.record("display_connection_lost", "unexpected")
        self.task(self.restart_sync, quiet=True)

    def diagnostics(self):
        launcher = self.views["launcher"]
        engine = launcher.status
        details = ["SCREEN AXIS " + self.version, "Python " + sys.version.split()[0]]
        for name, title in (("pyside", "PySide6"), ("qt", "Qt"), ("engine", "WebEngine"), ("chromium", "Chromium")):
            if engine.get(name):
                details.append(f"{title} {engine[name]}")
        if engine:
            details.append("Software" if launcher.software else "Qt · Auto")
        app = self.desktop
        if app.site:
            if self.device_count:
                online, total = self.device_count
                details.append(self.t("online_screens") + f" · {online} / {total}")
            details.append("Web " + app.site.app.extensions["display_pages"].active)
            if app.site.discovery_error:
                details.append(self.t(app.site.discovery_error))
        display = app.display
        if not app.site and display:
            details.append("Server " + display.profile["server_version"])
            snapshot = display.snapshot
            if snapshot:
                try:
                    details.append("Web " + snapshot.version["web_version"])
                except (UpdateError, OSError):
                    details.append(self.t("verification_failed"))
        if app.display and app.display.error:
            details.append(self.t(app.display.error))
        if self.missing:
            details.append(self.t("damaged_runtime") + " " + ", ".join(self.missing))
        if self.free is not None:
            details.append(self.t("disk_free") + f" · {self.free // (1024 ** 2)} MiB")
        return details

    def service_failed(self, reason):
        self.message.set(self.t("offline"))
        self.journal.record("server_start_failed", "bind")
        self.show()

    def repair(self):
        def check():
            from kiosk.config import Config

            app = self.desktop
            self.free = shutil.disk_usage(app.folder).free
            self.missing = resources(Config.RESOURCE_DIR) if getattr(sys, "frozen", False) else []
            check_storage(app.folder)
            require(not self.missing, "damaged_runtime")
            if app.site and network_pending(app.folder):
                if app.site.address:
                    app.resume_server()
            elif app.options:
                save_settings(app.settings, app.options)
            checked = "storage_checked"
            if app.site and app.site.address:
                with app.site.app.app_context():
                    db = get_database()
                    require(db.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok", "storage_failed")
                from kiosk.updates.page_install import page_state, refresh_pages
                pages = app.site.app.extensions["display_pages"]
                pages._selection = None
                refresh_pages(app.site.installation, pages)
                page_state(app.site.installation)
                checked = "site_checked"
            if not app.transfer and self.sync_restart_needed():
                self.restart_sync()
            elif app.display and not app.display.stopped.is_set():
                app.display.wake.set()
            return checked

        def done(checked):
            self.message.set(self.t(checked))
            self.network_due = 0
            self.watch_network()
            display = self.desktop.display
            if display and display.player and not display.stopped.is_set() and not self.desktop.unlocked:
                view = self.views["playback"]
                if not view.live() and not view.wanted:
                    view.failures = 0
                    self.notify("ready")
            if self.watch.exhausted:
                self.watch = ServiceWatch(self)
                self.watch.poll()

        self.task(check, done)

    def watch_network(self):
        now = time.monotonic()
        if self.working or self.closing or self.network_due > now:
            return
        app = self.desktop
        site = app.site
        if (site and app.options and not self.watch.exhausted
                and (not site.address or site.address[0] == LOOPBACK and not site.server.interrupted
                     and network_pending(app.folder))):
            self.network_due = now + min(90, 2 ** min(7, self.network_failures))
            self.network_failures += 1
            def reconnect():
                if not site.address:
                    site.backups.stop()
                    site.server.stop()
                    site.start(app.options["host"], app.options["port"])
                app.resume_server()
            self.task(reconnect, self.reconnected)
        elif (not site and app.display and app.display.error in RETRY_CONNECTION
              and not app.transfer and not app.display.stopped.is_set() and app.client.profile
              and app.options["role"] in ("display", "portable")):
            self.network_due = now + 90
            client, display = app.client, app.display
            profile = client.profile

            def check():
                results = discover(timeout=2)
                if (client is not app.client or display is not app.display or client.profile != profile
                        or app.transfer or display.stopped.is_set() or display.error not in RETRY_CONNECTION):
                    return
                try:
                    if relocate_known(client, results):
                        saved = save_address(app)
                        display.wake.set()
                        return saved
                except TransportError as error:
                    if error.status != 403 or error.code != "revoked_device":
                        raise
                    display.revoke()

            def address_checked(result):
                if result is False:
                    self.message.set(self.t("address_partial"))

            self.task(check, address_checked, quiet=True)
        elif site and site.address and site.discovery_allowed and site.discovery_error == "discovery_unavailable":
            self.network_due = now + 60
            self.task(site.announce, quiet=True)

    def reconnected(self, _):
        self.network_failures = 0
        self.journal.record("display_connection_restored")
        if self.desktop.display:
            self.desktop.display.wake.set()
