import secrets
import sqlite3
import threading
import time
from pathlib import Path

from kiosk.updates.platform import file_lock
from kiosk.updates.storage import UpdateError, canonical, decode, load, require, safe_node, write

from .backup import authorize, derive, write_backup
from .identity import protect
from .protocol import TransportError, binary, encode


def different_volume(source, destination):
    return source.stat().st_dev != destination.stat().st_dev


def target(site, destination):
    folder = Path(destination).absolute()
    require(folder.resolve(strict=True) == folder and folder.is_dir(), "invalid_backup_folder")
    require(different_volume(site.home, folder), "separate_volume_required")
    info = safe_node(folder)
    return {"path": str(folder), "volume": info.st_dev, "directory": info.st_ino}


class BackupSchedule:
    def __init__(self, site):
        self.site = site
        self.schedule = site.installation.state / "backup.dpapi"
        self.status = site.installation.state / "backup-report.json"
        self.lock = site.installation.state / "backup.lock"
        self.thread = None
        self.closing = threading.Event()
        self.changed = threading.Event()

    def configure(self, folder, passphrase, hours, *, username, password):
        authorize(self.site, username, password)
        require(type(hours) is int and 1 <= hours <= 168, "invalid_backup_interval")
        require(passphrase != password, "separate_backup_password_required")
        salt = secrets.token_bytes(16)
        policy = {"target": target(self.site, folder), "interval": hours * 3600, "last": 0,
                  "site": encode(self.site.server.public_key), "key": encode(derive(passphrase, salt)),
                  "salt": encode(salt)}
        with file_lock(self.lock):
            self._save(policy)
            self._report("scheduled")
        self.changed.set()

    def disable(self, *, username, password):
        authorize(self.site, username, password)
        with file_lock(self.lock):
            self.schedule.unlink(missing_ok=True)
            self._report("disabled")
        self.changed.set()

    def _save(self, policy):
        write(self.schedule, encode(protect(canonical(policy), "backup")))

    def _report(self, state, *, error=None):
        write(self.status, {"state": state, "time": int(time.time()), "error": error})

    def _cancelled(self):
        require(not self.closing.is_set(), "backup_cancelled")

    def run_due(self):
        with file_lock(self.lock):
            if not self.schedule.exists():
                return
            require(safe_node(self.schedule).st_size <= 65536, "invalid_schedule")
            policy = decode(protect(binary(load(self.schedule)), "backup", unlock=True))
            require(policy["site"] == encode(self.site.server.public_key), "site_identity_mismatch")
            if int(time.time()) - policy["last"] < policy["interval"]:
                return
            destination = policy["target"]["path"]
            require(target(self.site, destination) == policy["target"], "wrong_backup_medium")
            self._report("writing")
            backup = write_backup(self.site, destination, binary(policy["salt"]), binary(policy["key"]),
                                  cancelled=self._cancelled)
            policy["last"] = int(time.time())
            self._save(policy)
            self._report("verified")
            return backup

    def _loop(self):
        while not self.closing.is_set():
            delay = 60
            self.changed.clear()
            try:
                self.run_due()
            except (UpdateError, TransportError, OSError, sqlite3.Error, ValueError, KeyError) as error:
                delay = 3600
                code = str(error) if isinstance(error, (UpdateError, TransportError)) else "backup_unavailable"
                try:
                    self._report("failed", error=code)
                except OSError:
                    pass
            if not self.closing.is_set():
                self.changed.wait(delay)

    def start(self):
        require(not self.thread, "backup_worker_running")
        self.closing.clear()
        self.thread = threading.Thread(target=self._loop, name="Scheduled site backup", daemon=True)
        self.thread.start()

    def stop(self):
        self.closing.set()
        self.changed.set()
        if self.thread:
            self.thread.join(15)
            require(not self.thread.is_alive(), "backup_shutdown_timeout")
            self.thread = None
