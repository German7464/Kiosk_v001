import os
import sys
from pathlib import Path
from uuid import uuid4

from kiosk.app import create_app
from kiosk.database import get_database
from kiosk.device_transport import DeviceClient, DeviceServer
from kiosk.device_transport.discovery import advertise
from kiosk.device_transport.schedule import BackupSchedule
from kiosk.features.api.pages import BUNDLED_WEB_VERSION
from kiosk.features.devices.sync import DeviceSync
from kiosk.updates.bundle import inspect_update
from kiosk.updates.data import database_path
from kiosk.updates.package import validate_keys
from kiosk.updates.page_install import install_pages, read_payload, validate_payload
from kiosk.updates.platform import private_directory
from kiosk.updates.storage import BUILD, HEX, TRUST_ENV, Installation, UpdateError, canonical, load, require, safe_node, valid_id, version_order, write


MIN_SITE_VERSION = "1.0.0-light.16"
LAB_VERSION = "1.0.0-light.22"


def private_folder(path):
    path = Path(path).absolute()
    require(path.resolve() == path, "invalid_profile_path")
    try:
        private_directory(path)
    except FileExistsError:
        safe_node(path)
        require(path.is_dir(), "invalid_profile_path")
    return path


def open_device(folder):
    return DeviceClient(folder, create=not (folder / "client.dpapi").exists())


class ScreenSite:
    def __init__(self, directory, resources, *, practice=False):
        self.home = private_folder(directory)
        self.installation = site = Installation(self.home)
        keys = validate_keys(load(resources / "update-trust.json"))
        if getattr(sys, "frozen", False):
            os.environ[TRUST_ENV] = canonical(keys).decode("ascii")
        release = load(resources / "lab.json")
        require(valid_id(release.get("build"), BUILD) and version_order(release.get("version")) >= version_order(MIN_SITE_VERSION), "wrong_release")
        stamp = self.home / "display-site.json"
        if not stamp.exists():
            require(not site.state.exists(), "existing_installation")
            write(stamp, {"version": release["version"], "schema": 2, "build": release["build"], "slot": uuid4().hex})
        settings = load(stamp)
        require(settings["version"] == release["version"] and settings["schema"] == 2, "wrong_release")
        site.initialize()
        if not getattr(sys, "frozen", False):
            store = self.home / "update-trust.json"
            if not store.exists():
                write(store, keys)
            require(load(store) == keys, "wrong_release")
        if not site.active_path.exists():
            require(not any((site.state / "slots").iterdir()), "recovery_required")
            site.commit(settings)
        active = site.active()
        require(active == settings, "wrong_release")
        data = site.data(active["slot"])
        database = database_path(data)
        static = data / "kiosk" / "static"
        identity = site.state / "identity"
        fresh = not (identity / "server.dpapi").exists()
        require(fresh or database.exists(), "recovery_required")
        new_database = fresh and not database.exists()
        self.app = create_app({
            "DEVICE_STORAGE": True, "DATA_SCHEMA": 2, "INSTALL_DIR": site.root, "BASE_DIR": data,
            "INSTANCE_DIR": database.parent, "DATABASE_PATH": database,
            "STATIC_FOLDER": static, "PRIVATE_UPLOAD_DIR": database.parent / "uploads",
            "PUBLIC_UPLOAD_DIR": static / "uploads",
        })
        self.app.extensions["screen_axis_site"] = self
        if new_database:
            with self.app.app_context(), get_database() as db:
                from kiosk.features.devices import feeds

                db.execute("BEGIN IMMEDIATE")
                if not practice:
                    feeds.initialize(db)
                    feeds.put(db, "model", feeds.WORKSPACE)
                db.execute("INSERT INTO settings VALUES ('access_mode','restricted',datetime('now'))")
        package = resources / "baseline.kiosk-update"
        version, _ = validate_payload(read_payload(package), site, active, app=self.app, minimum="0.0.0-light.0")
        require(version == BUNDLED_WEB_VERSION, "wrong_release")
        self.sync = DeviceSync(site, package)
        self.server = DeviceServer(self.app, self.sync, identity, create=fresh)
        self.backups = BackupSchedule(self)
        self.discovery_path = self.home / "discovery.json"
        self.discovery_allowed = False
        self.discovery_error = None
        self.broadcast = None
        self.manager = None
        self.address = None

    def start(self, host, port):
        self.server.start(host, port)
        self.backups.start()
        self.address = host, self.server.port
        self.restore_discovery()

    def discovery_settings(self):
        return {"server_id": self.server.server_id, "host": self.address[0], "port": self.address[1]}

    def restore_discovery(self):
        if self.broadcast is not None:
            return
        self.discovery_allowed = False
        self.discovery_error = None
        if not self.address:
            return
        try:
            require(safe_node(self.discovery_path).st_size <= 1024, "invalid_discovery_settings")
            saved = load(self.discovery_path)
            if canonical(saved) != canonical(self.discovery_settings()):
                self.discovery_path.unlink()
                self.discovery_error = "discovery_changed"
                return
        except FileNotFoundError:
            return
        except (OSError, ValueError, RecursionError, UpdateError):
            self.discovery_error = "discovery_storage"
            return
        self.discovery_allowed = True
        self.announce()

    def announce(self):
        if self.broadcast is not None or not self.address:
            return
        if self.server.port != self.address[1] or self.server.interrupted:
            self.discovery_error = "discovery_unavailable"
            return
        if not self.discovery_allowed:
            try:
                write(self.discovery_path, self.discovery_settings())
            except OSError:
                self.discovery_error = "discovery_storage"
                return
            self.discovery_allowed = True
        try:
            self.broadcast = advertise(*self.address, self.server.server_id, self.server.name)
        except Exception:
            self.discovery_error = "discovery_unavailable"
        else:
            self.discovery_error = None

    def stop_announcing(self):
        if self.broadcast is not None:
            try:
                self.broadcast.close()
            except Exception:
                self.discovery_error = "discovery_stop_failed"
            else:
                self.broadcast = None

    def disable_discovery(self):
        try:
            self.discovery_path.unlink(missing_ok=True)
        except OSError:
            self.discovery_error = "discovery_revoke_failed"
        else:
            self.discovery_allowed = False
            self.discovery_error = None
        self.stop_announcing()

    def stop(self):
        try:
            self.stop_announcing()
        finally:
            try:
                self.backups.stop()
            finally:
                self.server.stop()
                self.address = None

    def local_manager(self):
        if self.manager:
            return self.manager
        with self.app.app_context():
            row = get_database().execute("SELECT value FROM settings WHERE key='local_manager_folder'").fetchone()
        require(row is None or valid_id(row[0], HEX), "invalid_profile_path")
        return open_device(self.home / ("manager-" + row[0] if row else "manager"))

    def recover_manager(self, username, password, language):
        def create(identifier):
            return DeviceClient(self.home / ("manager-" + identifier), create=True)

        self.manager = self.server.replace_local(create, username=username, password=password, language=language)
        if (self.manager.profile["host"], self.manager.profile["port"]) != self.address:
            self.manager.relocate(*self.address)

    def setup(self, name, username, password, language, host, port):
        credentials = dict(username=username, password=password)
        self.server.configure(name=name, initial_language=language, **credentials)
        if not self.address:
            self.start(host, port)
        manager = self.local_manager()
        if not manager.profile:
            self.server.approve_local(manager, name=name, language=language, **credentials)
        if (manager.profile["host"], manager.profile["port"]) != self.address:
            manager.relocate(*self.address)
        self.manager = manager

    def pair_local(self, client, username, password, mode, language, volume):
        request = client.pending or client.begin(*self.address)
        self.server.approve(request.request_id, request.code, name=self.server.name, verification=request.verification,
                            mode=mode, language=language, volume=volume, username=username, password=password)
        return client.confirm(request.verification)

    def browser_access(self, username, password, expected=None):
        from kiosk.features.devices.transition import access_review, restrict_access

        client = self.local_manager()
        require(client.profile is not None, "management_denied")
        client.status()
        with self.app.app_context():
            database, _ = self.server._checked_database()
            with self.server.registration._owner(database, username, password) as (_, owner):
                if expected is None:
                    return access_review(database, client)
                restrict_access(database, client, owner, expected)

    def update_pages(self, file, username, password):
        inspection = inspect_update(self.installation, file)
        require(inspection.order == ("pages",), "unsupported_component")
        return install_pages(self.installation, file, inspection, username, password)
