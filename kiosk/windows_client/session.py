import random
import shutil
import threading
import time
from pathlib import Path

from kiosk.device_transport import TransportError
from kiosk.display_cache import DisplayCache, signed_pages
from kiosk.updates.storage import UpdateError, require

from .player import OfflinePlayer


PERIOD = 30
ERRORS = {
    "insufficient_disk_space": "low_space", "cache_limit_exceeded": "low_space", "offline": "offline",
    "wrong_server": "wrong_server", "server_untrusted": "wrong_server", "invalid_page_version": "incompatible",
    "unsatisfied_dependency": "incompatible", "download_hash_mismatch": "verification_failed",
}


def retry_delay(failures, retry_after=0):
    interval = min(120, 2 ** min(failures, 7))
    return max(retry_after or 0, random.uniform(interval * .75, interval))


class DisplaySession:
    def __init__(self, client, directory, keys, *, notify=lambda *_: None):
        profile = client.profile
        require(profile and profile["mode"] in ("tv", "kiosk"), "display_registration_required")
        self.profile = profile
        self.client = client
        self.keys = keys
        self.directory = Path(directory) / profile["device_id"]
        self.cache = self._cache(profile["mode"])
        self.notify = notify
        self.player = self.snapshot = self._player_preferences = None
        self.received = self.total = 0
        self.error = None
        self.stopped = threading.Event()
        self.wake = threading.Event()
        self.thread = None
        self.deadline = 0
        self.software = None
        self.selection_lock = threading.Lock()

    def _cache(self, mode, profile=None):
        profile = profile or self.profile
        return DisplayCache(self.directory / mode, server_id=profile["server_id"],
                            device_id=profile["device_id"], screen=mode,
                            verify_pages=signed_pages(self.keys, {"server": profile["server_version"]}))

    def _select(self, snapshot):
        with self.selection_lock:
            self._select_locked(snapshot)

    def _select_locked(self, snapshot):
        if self.stopped.is_set():
            return
        if snapshot is None:
            if self.player:
                self.player.revoke()
                self.player.stop()
                self.player = self.snapshot = self._player_preferences = None
                self.notify("reopen", None)
            return
        if self.player:
            self.player.replace(snapshot)
            self.snapshot = snapshot
            return
        player = OfflinePlayer(snapshot, screen=self.profile["mode"], language=self.profile["language"],
                               volume=self.profile["volume"], exit_access=self.client.exit_access,
                               request_exit=lambda owner: self.notify("exit_prompt", owner))
        player.start()
        self.player = player
        self._player_preferences = self.profile
        self.snapshot = snapshot
        self.notify("ready", snapshot.generation)

    def restore(self):
        require(not self.player and not self.stopped.is_set(), "invalid_player_state")
        self._select(self.cache.current())

    def revoke(self):
        with self.selection_lock:
            if self.stopped.is_set():
                return
            self.stopped.set()
            if self.software:
                self.software.stopped.set()
            if self.player:
                self.player.revoke()
            self.snapshot = None
            self.notify("revoked", None)
            self.revoke_cache()

    def revoke_cache(self):
        self.cache.revoke()
        for mode in ("tv", "kiosk"):
            if mode != self.profile["mode"] and (self.directory / mode).is_dir():
                self._cache(mode).revoke()

    def _progress(self, received, total):
        self.received, self.total = received, total
        self.notify("transfer", (received, total))

    def _heartbeat(self, generation):
        self.deadline = time.monotonic() + PERIOD
        applied, post = self.player.displayed() if self.player else (None, None)
        report = {"applied": applied, "post": post, "free": shutil.disk_usage(self.directory).free,
                  "received": self.received, "total": self.total, "error": self.error}
        return self.client.heartbeat(generation, report=report)

    def _fetch(self, generation, key, start, count):
        while not self.stopped.is_set():
            if time.monotonic() >= self.deadline:
                if not self._heartbeat(generation).get("unchanged"):
                    raise TransportError("stale_generation", 409)
            try:
                return self.client.fetch(generation, key, start, count)
            except TransportError as error:
                if error.status != 429 or not error.retry_after or error.retry_after > PERIOD:
                    raise
                self.stopped.wait(error.retry_after)
        raise UpdateError("transfer_cancelled")

    def _withdrawn(self):
        self._select(self.cache.current())

    def synchronize(self):
        require(not self.stopped.is_set(), "session_closed")
        try:
            current = self.snapshot
            generation = current.generation if current and current.applied else None
            manifest = self._heartbeat(generation)
            preferences = self.client.profile
            require(preferences and not self.stopped.is_set(), "session_closed")
            if preferences["mode"] != self.profile["mode"]:
                self._select(None)
            if preferences != self.profile:
                self.cache = self._cache(preferences["mode"], preferences)
                self.profile = preferences
            restart = self._player_preferences and any(
                preferences[key] != self._player_preferences[key] for key in ("language", "volume"))
            if manifest.get("unchanged"):
                updated = self.cache.current() if restart else None
            else:
                updated = self.cache.apply(
                    manifest, lambda *args: self._fetch(manifest["generation"], *args),
                    cancelled=self.stopped.is_set, progress=self._progress, withdrawn=self._withdrawn,
                )
            if restart:
                self._select(None)
            if updated is not None:
                self._select(updated)
            require(not self.stopped.is_set(), "session_closed")
            self.error = None
            self.notify("current", manifest["generation"])
            if self.software:
                self.software.check(self)
        except (TransportError, UpdateError, OSError) as exc:
            if isinstance(exc, TransportError) and exc.code == "revoked_device" and exc.status == 403:
                self.revoke()
                raise
            if self.stopped.is_set():
                raise
            if self.snapshot:
                try:
                    self.snapshot.version
                except (OSError, UpdateError):
                    self._withdrawn()
            default = "storage_failed" if isinstance(exc, OSError) else (
                "download_failed" if isinstance(exc, TransportError) else "verification_failed")
            self.error = ERRORS.get(str(exc), default)
            self.notify("error", self.error)
            raise

    def _run(self):
        try:
            self.restore()
        except (OSError, UpdateError):
            self.notify("error", "storage_failed")
        failures = 0
        delay = random.uniform(0, PERIOD if self.player else 2)
        while not self.stopped.is_set():
            self.wake.wait(delay)
            self.wake.clear()
            if self.stopped.is_set():
                return
            try:
                self.synchronize()
                failures = 0
                delay = max(0, self.deadline - time.monotonic())
            except (TransportError, UpdateError, OSError) as error:
                failures += 1
                delay = retry_delay(failures, getattr(error, "retry_after", 0))

    def start(self):
        require(not self.thread and not self.stopped.is_set(), "invalid_player_state")
        self.thread = threading.Thread(target=self._run, name="Screen synchronization", daemon=True)
        self.thread.start()

    def stop(self):
        self.stopped.set()
        self.wake.set()
        if self.software:
            self.software.stop()
        if self.thread and self.thread.is_alive():
            self.thread.join(15)
            require(not self.thread.is_alive(), "session_shutdown_timeout")
        if self.player:
            self.player.stop()
