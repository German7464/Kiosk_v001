import hashlib
import os
import secrets
import sys
import tempfile
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

from kiosk.device_transport.protocol import binary, encode
from kiosk.device_transport.rollout import participants
from kiosk.display_cache import signed_pages
from kiosk.features.api.pages import BUNDLED_WEB_VERSION
from kiosk.updates.bundle import Delivery, dependency_order, page_envelope
from kiosk.updates.data import database_path, read_database
from kiosk.updates.migrations import validate_schema
from kiosk.updates.package import MAX_MANIFEST, PLATFORM, ensure_space, open_package
from kiosk.updates.page_install import (
    MAX_PAGE_PACKAGE, activate_pages, compatible_pages, page_state, read_payload, save_page_state, selection_id, verified_selection,
)
from kiosk.updates.platform import file_lock
from kiosk.updates.storage import (
    HEX, TRUST_ENV, Installation, UpdateError, canonical, decode, digest, load, require, safe_node, valid_id, version_order, write,
)

from .runtime import ClientRuntime, Launch
from .runtime_package import BLOCK, RELEASE, archive_files, signed_part, transfer
from .site import private_folder


CONTRACT = "_internal/display-lab/site-update.json"


def inspect_server(installation, active, stream, parts, keys):
    with ZipFile(stream) as archive:
        require(CONTRACT in archive.namelist(), "unsupported_component")
        require(version_order(parts["server"]["version"]) > version_order(active["version"]), "downgrade_or_same_version")
        require(archive.getinfo(CONTRACT).file_size <= 8192, "wrong_release")
        contract = decode(archive.read(CONTRACT))
        require(isinstance(contract, dict) and contract.get("platform") == PLATFORM
                and active["schema"] == contract.get("schema") == 2 and isinstance(contract.get("sources"), list)
                and active["version"] in contract["sources"], "unsupported_source_release")
        require(all(part["requires"].keys() <= {"server", "pages"} for part in parts.values()),
                "invalid_bundle_dependencies")
        target = installation.root.parent / "runtime" / ("0" * 32) / "program"
        _, expanded = archive_files(archive, target, keys, parts["server"]["version"], component="server")
        baseline = None
        if "pages" in parts and version_order(parts["pages"]["requires"]["server"]) > version_order(active["version"]):
            resource = "_internal/display-lab/baseline.kiosk-update"
            require(archive.getinfo(resource).file_size <= MAX_PAGE_PACKAGE, "package_too_large")
            verify = signed_pages(keys, {"server": parts["server"]["version"]})
            baseline = verify(archive.read(resource), BUNDLED_WEB_VERSION)
    validate_schema(installation.data(active["slot"]), 2, fixture=False)
    return expanded + 64 * BLOCK, baseline


def verify_files(root, parts):
    for name in parts.keys() - {"server"}:
        path = root / name
        require(safe_node(path).st_size == parts[name]["size"] and digest(path) == parts[name]["sha256"],
                "rollout_file_error")


class ServerRuntime(ClientRuntime):
    def __init__(self, root):
        super().__init__(root)
        self.original = Launch(self.original.path, load(self.root / RELEASE)["version"])
        self.path = self.home / "server.json"
        self.site = Installation(self.home.parent / "site")
        self.gate = self.site.gate
        self.software = self.site.state / "software"
        if getattr(sys, "frozen", False):
            os.environ[TRUST_ENV] = canonical(self.keys).decode("ascii")

    def state(self):
        if not self.path.exists():
            return {"active": None, "pending": None, "error": None}
        require(safe_node(self.path).st_size <= 8192, "invalid_selection")
        state = load(self.path)
        require(isinstance(state, dict) and state.keys() == {"active", "pending", "error"}
                and (state["active"] is None or valid_id(state["active"], HEX)), "invalid_selection")
        item = state["pending"]
        if item is not None:
            require(isinstance(item, dict) and {"phase", "slot", "source", "attempts", "order", "pages", "review"} <= item.keys()
                    and item["phase"] in ("restart", "trial", "delivery") and valid_id(item["slot"], HEX)
                    and item["attempts"] in (0, 1, 2), "invalid_selection")
        return state

    def stage_site(self, service, database, path, review, expected, **owner):
        site = self.site
        require(site.root == service.installation.root, "wrong_release")
        with file_lock(self.gate), service.lock:
            active = service.authorize(**owner)
            selected = page_state(site)
            require(not self.state()["pending"] and not service.available, "rollout_active")
            require(not site.intent.exists(), "recovery_required")
            require(review.source == selection_id(active, selected), "page_selection_changed")
            if service.path.is_file():
                service.read(database)
            private_folder(self.software)
            slot = uuid4().hex
            with open_package(path, self.keys, reader=Delivery) as delivery:
                require(delivery.manifest == review.manifest and "server" in delivery.members, "package_changed")
                parts = delivery.members
                current, _ = verified_selection(site, active, selected)
                order = dependency_order(parts, {"server": active["version"], "pages": current})
                require(order == review.order, "page_selection_changed")
                with delivery.archive.open("parts/server") as stream:
                    expanded, baseline = inspect_server(site, active, stream, parts, self.keys)
                ensure_space(self.home, max(review.required_bytes, delivery.bytes + expanded) + 65536)
                with tempfile.TemporaryDirectory(dir=self.home) as directory:
                    work = Path(directory)
                    target = work / "parts"
                    delivery.transfer(target)
                    if "pages" in parts:
                        with (target / "pages").open("rb") as stream:
                            page_envelope(stream, parts["pages"], self.keys, baseline=baseline)
                    candidate = work / "candidate"
                    candidate.mkdir()
                    (target / "server").rename(candidate / "runtime.zip")
                    program = candidate / "program"
                    program.mkdir()
                    transfer(candidate / "runtime.zip", program, parts["server"], self.keys, component="server")
                    require(participants(database, parts, service.local_device) == expected, "recipients_changed")
                    plan = {"id": slot, "manifest": encode(delivery.raw), "signature": encode(delivery.signature),
                            "paused": False, "closed": not expected, "devices": expected}
                    write(candidate / "plan.json", plan)
                    candidate.rename(self.home / slot)
                    target.rename(self.software / slot)
                pending = {"slot": slot, "phase": "restart", "attempts": 0, "source": active,
                           "pages": selected, "web_version": current, "order": order, "review": review.review_id}
                write(self.path, {**self.state(), "pending": pending, "error": None})

    def checked(self, slot):
        if not slot:
            return self.original
        folder = self._folder(slot)
        _, raw, signature = self.plan(slot)
        part = signed_part(raw, signature, self.keys, component="server")
        program = folder / "program"
        transfer(folder / "runtime.zip", program, part, self.keys, component="server", verify_only=True)
        return Launch(program / "ScreenAxis.exe", part["version"], slot)

    def confirmed(self, slot):
        try:
            return self.checked(slot)
        except (FileNotFoundError, UpdateError):
            if not slot:
                raise
        folder = self._folder(slot)
        _, raw, signature = self.plan(slot)
        part = signed_part(raw, signature, self.keys, component="server")
        require(part["version"] == self.site.active()["version"], "wrong_release")
        program = folder / "program"
        with tempfile.TemporaryDirectory(dir=folder) as directory:
            replacement = Path(directory) / "program"
            replacement.mkdir()
            transfer(folder / "runtime.zip", replacement, part, self.keys, component="server")
            if program.exists():
                safe_node(program)
                program.rename(folder / ("damaged-" + uuid4().hex))
            replacement.rename(program)
        return self.checked(slot)

    def plan(self, slot):
        source = self._folder(slot) / "plan.json"
        require(safe_node(source).st_size <= 2 * MAX_MANIFEST, "invalid_rollout")
        plan = load(source)
        require(plan["id"] == slot, "invalid_rollout")
        return plan, binary(plan["manifest"]), binary(plan["signature"])

    def pending_parts(self, item):
        plan, raw, signature = self.plan(item["slot"])
        signed_part(raw, signature, self.keys, component="server")
        require(hashlib.sha256(canonical(decode(raw))).hexdigest() == item["review"], "package_changed")
        parts = decode(raw)["parts"]
        root = self.software / item["slot"]
        safe_node(root)
        verify_files(root, parts)
        return plan, parts

    def select(self, release):
        require(release["slot"] == self.site.active()["slot"], "selection_changed")
        self.site.commit(release)
        write(self.site.root / "display-site.json", release)

    def apply_pages(self, item, parts):
        if "pages" not in parts:
            return
        path = self.software / item["slot"] / "pages"
        selected = page_state(self.site)
        if selected["current"] == parts["pages"]["sha256"]:
            return
        require(selected == item["pages"], "page_selection_changed")
        with path.open("rb") as stream:
            envelope = page_envelope(stream, parts["pages"], self.keys)
        activate_pages(self.site, self.site.active(), selected, read_payload(path), envelope)

    def restore(self, state, reason):
        item = state["pending"]
        self.select(item["source"])
        try:
            selected = page_state(self.site)
        except UpdateError as error:
            if str(error) != "invalid_page_selection":
                raise
        else:
            if selected != item["pages"]:
                save_page_state(self.site, item["pages"], previous=selected)
        write(self.path, {**state, "pending": None, "error": reason})

    def launch(self):
        with file_lock(self.gate):
            state = self.state()
            item = state["pending"]
            if not item or item["phase"] == "delivery":
                return self.confirmed(state["active"])
            try:
                require(item["attempts"] < 2, "launch_interrupted")
                candidate = self.checked(item["slot"])
                _, parts = self.pending_parts(item)
                release = load(candidate.path.parent / RELEASE)
                require(version_order(candidate.version) > version_order(item["source"]["version"]), "wrong_release")
                item.update(phase="trial", attempts=item["attempts"] + 1, challenge=secrets.token_hex(16))
                write(self.path, state)
                if "pages" in parts and item["order"].index("pages") < item["order"].index("server"):
                    self.apply_pages(item, parts)
                self.select({**item["source"], "version": release["version"], "build": release["build"]})
                return Launch(candidate.path, candidate.version, candidate.slot, item["challenge"])
            except (OSError, ValueError, UpdateError):
                self.restore(state, "software_rollback")
                return self.confirmed(state["active"])

    def failed_launch(self, launch):
        with file_lock(self.gate, timeout=5):
            state = self.state()
            item = state["pending"]
            if item and item["phase"] == "trial" and item["challenge"] == launch.challenge:
                self.restore(state, "software_rollback")
                return True
            return False

    def trial_pages(self, launch, item):
        require(item and item["phase"] == "trial" and item["challenge"] == launch.challenge
                and item["slot"] == launch.slot and launch.version == self.site.active()["version"]
                and launch.path == self._folder(launch.slot) / "program/ScreenAxis.exe", "wrong_trial")
        _, parts = self.pending_parts(item)
        self.apply_pages(item, parts)
        active = self.site.active()
        selected, _ = verified_selection(self.site, active, page_state(self.site))
        expected = parts["pages"]["version"] if "pages" in parts else item.get("web_version")
        require(selected == expected, "invalid_page_selection")
        with read_database(database_path(self.site.data(active["slot"]))) as database:
            compatible_pages(database, selected)
        return selected

    def prepare_trial(self, launch):
        with file_lock(self.gate, timeout=1):
            return self.trial_pages(launch, self.state()["pending"])

    def acknowledge(self, launch, service, *, rendered=None):
        with file_lock(self.gate, timeout=1):
            state = self.state()
            item = state["pending"]
            selected = self.trial_pages(launch, item)
            require(rendered is None or rendered() == selected, "wrong_trial")
            item["phase"] = "delivery"
            write(self.path, {**state, "active": item["slot"]})
        self.continue_delivery(service)

    def continue_delivery(self, service):
        with file_lock(self.gate, timeout=1), service.lock:
            state = self.state()
            item = state["pending"]
            if not item or item["phase"] != "delivery":
                return
            require(state["active"] == item["slot"] and self.site.root == service.installation.root, "wrong_trial")
            existing = load(service.path) if service.path.is_file() else None
            if not existing or existing["id"] != item["slot"]:
                require(not existing or existing["closed"], "rollout_active")
                plan, _ = self.pending_parts(item)
                service.save(plan)
            write(self.path, {**state, "pending": None})
