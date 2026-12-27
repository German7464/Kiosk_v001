import os
import threading
import time
from contextlib import suppress

from kiosk.device_transport import TransportError
from kiosk.device_transport.protocol import binary
from kiosk.updates.package import ensure_space
from kiosk.updates.storage import HEX, UpdateError, digest, load, require, safe_node, valid_id, version_order

from .runtime import ClientRuntime
from .runtime_package import BLOCK, signed_part, version


def installed(display):
    profile, snapshot = display.client.profile, display.snapshot
    require(profile and snapshot and snapshot.applied, "display_not_ready")
    return {"server": profile["server_version"], "pages": snapshot.version["web_version"]}


def failure(error):
    if str(error) == "software_path":
        return "software_path"
    if str(error) == "insufficient_disk_space":
        return "low_space"
    if str(error) in {"unsatisfied_dependency", "downgrade_or_same_version"}:
        return "software_compatibility"
    if isinstance(error, OSError):
        return "software_storage"
    return "software_damaged"


class SoftwareUpdates:
    def __init__(self, root, resources):
        self.runtime = ClientRuntime(root)
        self.version = version(load(resources / "lab.json"))
        self.thread = None
        self.lock = threading.Lock()
        self.stopped = threading.Event()
        self.paused = threading.Event()
        self.next_attempt = 0
        try:
            self.phase = self.runtime.state()["error"]
        except (OSError, UpdateError):
            self.phase = "software_storage"
        self.received = self.total = 0

    def check(self, display):
        with self.lock:
            if (self.stopped.is_set() or self.paused.is_set() and display.client.software_available
                    or self.thread and self.thread.is_alive()
                    or time.monotonic() < self.next_attempt):
                return
            self.thread = threading.Thread(target=self._run, args=(display,), daemon=True, name="Display software")
            self.thread.start()

    def _run(self, display):
        try:
            self.sync(display)
        except TransportError as error:
            self._transport_error(display, error)
        except (OSError, ValueError, UpdateError) as error:
            if not self.interrupted():
                self.phase = failure(error)

    def _transport_error(self, display, error):
        if error.status == 403 and error.code == "revoked_device":
            display.revoke()
            return
        if error.code in ("server_untrusted", "wrong_server", "rate_limited"):
            self.phase = error.code
        elif error.status == 409 or error.code == "unknown_operation":
            self.phase = "software_paused"
        elif error.code == "offline":
            self.phase = "software_offline"
        else:
            self.phase = "software_unavailable"
        self.next_attempt = time.monotonic() + (error.retry_after or 0)

    def interrupted(self):
        return self.stopped.is_set() or self.paused.is_set()

    def stop(self):
        with self.lock:
            self.stopped.set()
            if self.thread:
                self.thread.join(15)
                require(not self.thread.is_alive(), "session_shutdown_timeout")

    def _report(self, client, pages):
        report = self.runtime.state()["report"]
        if not report:
            return
        if client.profile and report["device"] == client.profile["device_id"]:
            try:
                answer = client.software(self.version, pages, report=report["body"])
                require(answer in ({}, {"accepted": True}), "invalid_response")
            except TransportError as error:
                if error.code not in ("invalid_report", "not_offered", "already_launched"):
                    raise
        self.runtime.reported(report)

    def _chunk(self, client, operation, offset, length):
        while not self.interrupted():
            try:
                return client.software_chunk(operation, offset, length)
            except TransportError as error:
                if error.status != 429 or not error.retry_after:
                    raise
                self.stopped.wait(min(error.retry_after, 15))
        raise UpdateError("transfer_cancelled")

    def _download(self, display, offer, operation, device):
        client = display.client
        raw, signature = binary(offer["manifest"]), binary(offer["signature"])
        part = signed_part(raw, signature, self.runtime.keys, installed(display))
        require(version_order(part["version"]) > version_order(self.runtime.state()["highest"]),
                "downgrade_or_same_version")
        self.total = part["size"]
        path = self.runtime.home / (operation + ".partial")
        if path.exists():
            info = safe_node(path)
            require(info.st_nlink == 1 and info.st_size <= self.total, "invalid_selection")
            self.received = info.st_size
        ensure_space(self.runtime.home, 2 * self.total - self.received + 64 * BLOCK)
        self.phase = "downloading"
        deadline = 0
        with path.open("ab") as output:
            while self.received < self.total:
                require(not self.interrupted(), "transfer_cancelled")
                length = min(BLOCK, self.total - self.received)
                chunk = self._chunk(client, operation, self.received, length)
                require(len(chunk) == length, "payload_size_mismatch")
                output.write(chunk)
                self.received += length
                if time.monotonic() >= deadline:
                    report = {"id": operation, "state": "downloading", "received": self.received, "reason": ""}
                    reply = client.software(self.version, installed(display)["pages"], report=report)
                    if reply != {"accepted": True}:
                        raise TransportError("not_offered", 409)
                    deadline = time.monotonic() + 10
            output.flush()
            os.fsync(output.fileno())
        self.phase = "software_verifying"
        if digest(path) != part["sha256"]:
            path.unlink()
            raise UpdateError("payload_hash_mismatch")
        self.runtime.stage(path, raw, signature, installed=installed(display), device=device, operation=operation,
                           cancelled=self.interrupted)
        path.unlink(missing_ok=True)
        self.phase = "software_approval"

    def sync(self, display):
        client = display.client
        versions = installed(display)
        device = display.profile["device_id"]
        self._report(client, versions["pages"])
        state = self.runtime.state()
        pending = state["pending"]
        if pending and pending["phase"] != "approval":
            return
        if pending and (pending["device"] != device or not client.software_available):
            self.runtime.discard(pending["slot"])
            pending = None
        if not client.software_available:
            self.paused.clear()
            self.phase = state["error"]
            self.received = self.total = 0
            self._remove_partials()
            return
        offer = client.software(self.version, versions["pages"])
        if not offer:
            self.phase = "software_paused" if pending else self.runtime.state()["error"]
            return
        require(offer.keys() == {"id", "manifest", "signature", "part"} and offer["part"] == "windows"
                and valid_id(offer["id"], HEX), "invalid_offer")
        operation = offer["id"]
        if pending:
            if operation == pending["operation"]:
                self.phase = "software_approval"
                return
            self.runtime.discard(pending["slot"])
        self._remove_partials(keep=operation)
        self.received = self.total = 0
        try:
            self._download(display, offer, operation, device)
        except (OSError, UpdateError, ValueError) as error:
            if self.interrupted():
                return
            self.phase = failure(error)
            if not self.runtime.state()["pending"]:
                self.runtime.download_error(operation, device, self.received, self.phase)
        self._report(client, installed(display)["pages"])

    def _remove_partials(self, *, keep=None):
        for path in self.runtime.home.glob("*.partial"):
            if valid_id(path.stem, HEX) and path.stem != keep:
                with suppress(OSError, UpdateError):
                    if safe_node(path).st_nlink == 1:
                        path.unlink()

    def approve(self, display, pending):
        versions = installed(display)
        try:
            offer = display.client.software(self.version, versions["pages"])
        except TransportError as error:
            self._transport_error(display, error)
            raise
        if not offer or offer.get("id") != pending["operation"] or offer.get("part") != "windows":
            self.phase = "software_paused"
            raise UpdateError("software_paused")
        require(pending == self.runtime.state()["pending"] and pending["device"] == display.profile["device_id"],
                "selection_changed")
        try:
            part = signed_part(binary(offer.get("manifest")), binary(offer.get("signature")), self.runtime.keys, versions)
            require(all(pending.get(key) == value for key, value in part.items()), "software_damaged")
            self.runtime.approve(pending["slot"], installed=versions, device=display.profile["device_id"])
        except (OSError, UpdateError, ValueError) as error:
            self.phase = failure(error)
            self.runtime.cancel(pending["slot"], self.phase)
            self.check(display)
            raise
