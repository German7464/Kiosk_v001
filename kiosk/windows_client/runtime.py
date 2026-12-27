import os
import secrets
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from kiosk.updates.package import MAX_MANIFEST, ensure_space, validate_keys
from kiosk.updates.platform import file_lock
from kiosk.updates.storage import HEX, SHA, VERSION, UpdateError, files, load, require, safe_node, valid_id, version_order, write

from .runtime_package import BLOCK, RELEASE, TRUST, checked_archive, signed_part, transfer, version
from .portable import profile_folder
from .site import private_folder


@dataclass(frozen=True)
class Launch:
    path: Path
    version: str
    slot: str | None = None
    challenge: str | None = None


def software_reason(reason):
    if reason in ("damaged_runtime", "launch_failed", "launch_interrupted"):
        return "software_rollback"
    return reason


def report_for(item, state, reason=""):
    if not item["operation"]:
        return None
    return {"device": item["device"], "body": {"id": item["operation"], "state": state,
                                               "received": item["size"], "reason": software_reason(reason)}}


def write_bytes(path, stream, limit, cancelled):
    with path.open("xb") as target:
        total = 0
        while chunk := stream.read(BLOCK):
            require(not cancelled(), "transfer_cancelled")
            total += len(chunk)
            require(total <= limit, "payload_size_mismatch")
            target.write(chunk)
        require(total == limit, "payload_size_mismatch")
        target.flush()
        os.fsync(target.fileno())


def validate_pending(item):
    require(isinstance(item, dict) and item.get("phase") in ("approval", "restart", "trial")
            and all(valid_id(item.get(key), HEX) for key in ("slot", "device"))
            and "operation" in item and (item["operation"] is None or valid_id(item["operation"], HEX))
            and valid_id(item.get("sha256"), SHA) and valid_id(item.get("version"), VERSION)
            and type(item.get("size")) is int and item["size"] > 0
            and isinstance(item.get("requires"), dict) and {"server"} <= item["requires"].keys() <= {"server", "pages"}
            and all(valid_id(value, VERSION) for value in item["requires"].values())
            and (item["phase"] != "trial" or valid_id(item.get("challenge"), HEX)), "invalid_selection")


def validate_report(report):
    require(isinstance(report, dict) and valid_id(report.get("device"), HEX)
            and isinstance(report.get("body"), dict), "invalid_selection")
    body = report["body"]
    require(body.keys() == {"id", "state", "reason", "received"} and valid_id(body["id"], HEX)
            and body["state"] in ("error", "approval", "launched") and type(body["received"]) is int
            and isinstance(body["reason"], str) and len(body["reason"]) <= 64, "invalid_selection")


class ClientRuntime:
    def __init__(self, root, keys=None):
        self.root = Path(root).resolve()
        self.keys = validate_keys(keys if keys is not None else load(self.root / TRUST))
        self.original = Launch(self.root / "ScreenAxis.exe", version(load(self.root / RELEASE)))
        self.home = private_folder(private_folder(profile_folder(self.root)) / "runtime")
        self.path = self.home / "selection.json"
        self.gate = self.home / "update.lock"

    def state(self):
        if not self.path.exists():
            return {"active": None, "previous": None, "highest": self.original.version, "version": self.original.version,
                    "pending": None, "error": None, "report": None}
        require(safe_node(self.path).st_size <= 8192, "invalid_selection")
        try:
            state = load(self.path)
        except (ValueError, RecursionError):
            raise UpdateError("invalid_selection") from None
        require(isinstance(state, dict) and state.keys() == {
            "active", "previous", "highest", "version", "pending", "error", "report",
        } and version_order(state["highest"]) >= version_order(state["version"]) >= version_order(self.original.version)
                and all(state[key] is None or valid_id(state[key], HEX) for key in ("active", "previous"))
                and (state["error"] is None or isinstance(state["error"], str)), "invalid_selection")
        if state["pending"] is not None:
            validate_pending(state["pending"])
        if state["report"] is not None:
            validate_report(state["report"])
        return state

    def _folder(self, slot):
        require(valid_id(slot, HEX), "invalid_slot")
        folder = self.home / slot
        safe_node(folder)
        require(folder.resolve() == folder, "invalid_slot")
        return folder

    def _check(self, slot, installed=None, expected=None):
        if slot is None:
            return self.original
        folder = self._folder(slot)
        for name, limit in (("manifest.json", MAX_MANIFEST), ("manifest.sig", 512), ("runtime.zip", 8 * 1024**3)):
            info = safe_node(folder / name)
            require(info.st_nlink == 1 and info.st_size <= limit, "damaged_runtime")
        part = signed_part((folder / "manifest.json").read_bytes(), (folder / "manifest.sig").read_bytes(),
                           self.keys, installed)
        if expected is not None:
            require(all(expected[name] == value for name, value in part.items()), "wrong_release")
        target = folder / "program"
        transfer(folder / "runtime.zip", target, part, self.keys, verify_only=True)
        return Launch(target / "ScreenAxis.exe", part["version"], slot)

    def stage(self, path, manifest, signature, *, installed, device, operation=None, progress=lambda *_: None,
              cancelled=lambda: False):
        require(valid_id(device, HEX) and (operation is None or valid_id(operation, HEX)), "wrong_device")
        part = signed_part(manifest, signature, self.keys, installed)
        with file_lock(self.gate):
            state = self.state()
            require(not state["pending"], "update_pending")
            require(version_order(part["version"]) > version_order(state["highest"]), "downgrade_or_same_version")
            ensure_space(self.home, part["size"] + 64 * BLOCK)
            slot = uuid4().hex
            with tempfile.TemporaryDirectory(dir=self.home) as directory:
                work = Path(directory) / "slot"
                work.mkdir()
                (work / "manifest.json").write_bytes(manifest)
                (work / "manifest.sig").write_bytes(signature)
                with Path(path).open("rb") as stream:
                    write_bytes(work / "runtime.zip", stream, part["size"], cancelled)
                target = work / "program"
                target.mkdir()
                transfer(work / "runtime.zip", target, part, self.keys, progress=progress, cancelled=cancelled,
                         destination=self.home / slot / "program")
                require(not cancelled(), "transfer_cancelled")
                work.rename(self.home / slot)
            pending = {"slot": slot, "version": part["version"], "size": part["size"], "operation": operation,
                       "requires": part["requires"], "sha256": part["sha256"],
                       "device": device, "phase": "approval"}
            write(self.path, {**state, "pending": pending, "error": None, "report": report_for(pending, "approval")})
            return part["version"]

    def approve(self, slot, *, installed, device):
        with file_lock(self.gate):
            state = self.state()
            item = state["pending"]
            require(item and item["slot"] == slot and item["phase"] == "approval", "selection_changed")
            require(device == item["device"], "wrong_device")
            launch = self._check(slot, installed, item)
            require(launch.version == item["version"]
                    and version_order(launch.version) > version_order(state["highest"]), "selection_changed")
            item["phase"] = "restart"
            write(self.path, state)

    def _fail(self, state, reason):
        report = report_for(state["pending"], "error", reason)
        state.update(pending=None, error=reason, report=report)
        write(self.path, state)

    def cancel(self, slot, reason="update_cancelled"):
        with file_lock(self.gate):
            state = self.state()
            item = state["pending"]
            require(item and item["slot"] == slot and item["phase"] == "approval", "selection_changed")
            self._fail(state, reason)

    def launch(self):
        with file_lock(self.gate):
            try:
                state = self.state()
            except (UpdateError, OSError):
                return self.original
            item = state["pending"]
            if item and item["phase"] == "trial":
                self._fail(state, "launch_interrupted")
            elif item and item["phase"] == "restart":
                try:
                    candidate = self._check(item["slot"], expected=item)
                    require(candidate.version == item["version"]
                            and version_order(candidate.version) > version_order(state["highest"]), "wrong_release")
                except (UpdateError, OSError, ValueError):
                    self._fail(state, "damaged_runtime")
                else:
                    item.update(phase="trial", challenge=secrets.token_hex(16))
                    write(self.path, state)
                    return Launch(candidate.path, candidate.version, candidate.slot, item["challenge"])
            try:
                selected = self._check(state["active"])
                require(selected.version == state["version"], "wrong_release")
                return selected
            except (UpdateError, OSError, ValueError):
                try:
                    previous = self._check(state["previous"])
                except (UpdateError, OSError, ValueError):
                    previous = self.original
                report = state["report"]
                if report and report["body"]["state"] == "launched":
                    report["body"].update(state="error", reason="software_rollback")
                state.update(active=previous.slot, version=previous.version, previous=None, error="damaged_runtime")
                write(self.path, state)
                return previous

    def acknowledge(self, launch, device):
        with file_lock(self.gate, timeout=1):
            state = self.state()
            item = state["pending"]
            require(item and item["phase"] == "trial" and item["device"] == device and item["slot"] == launch.slot
                    and item["version"] == launch.version and item["challenge"] == launch.challenge
                    and launch.path == self._folder(item["slot"]) / "program/ScreenAxis.exe", "wrong_trial")
            state.update(active=launch.slot, previous=state["active"], highest=launch.version, version=launch.version,
                         report=report_for(item, "launched"), error=None, pending=None)
            write(self.path, state)

    def failed_launch(self, launch):
        with file_lock(self.gate, timeout=1):
            state = self.state()
            item = state["pending"]
            if item and item.get("challenge") == launch.challenge and item["phase"] == "trial":
                self._fail(state, "launch_failed")
                return True
            return False

    def reported(self, report):
        with file_lock(self.gate):
            state = self.state()
            if state["report"] == report:
                write(self.path, {**state, "report": None})

    def download_error(self, operation, device, received, reason):
        with file_lock(self.gate):
            state = self.state()
            require(not state["pending"], "update_pending")
            report = report_for({"operation": operation, "size": received, "device": device}, "error", reason)
            write(self.path, {**state, "report": report, "error": reason})

    def discard(self, slot):
        with file_lock(self.gate):
            state = self.state()
            item = state["pending"]
            require(item and item["slot"] == slot and item["phase"] == "approval", "selection_changed")
            write(self.path, {**state, "pending": None, "report": None})
            if slot not in (state["active"], state["previous"]):
                with suppress(OSError, UpdateError, ValueError):
                    self._remove_candidate(item)

    def _remove_candidate(self, item):
        folder = self._folder(item["slot"])
        target = folder / "program"
        for name in ("runtime.zip", "manifest.json", "manifest.sig"):
            require(safe_node(folder / name).st_nlink == 1, "unexpected_runtime_data")
        with checked_archive(folder / "runtime.zip", target, item, self.keys) as (_, entries, _):
            members = {target / entry.filename for entry in entries}
        require(set(files(target)) == members, "unexpected_runtime_data")
        for path in members:
            path.unlink()
        parents = {parent for path in members for parent in path.parents if parent.is_relative_to(target)}
        for parent in sorted(parents, key=lambda path: len(path.parts), reverse=True):
            parent.rmdir()
        for name in ("runtime.zip", "manifest.json", "manifest.sig"):
            (folder / name).unlink()
        folder.rmdir()
