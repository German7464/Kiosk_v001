import hashlib
import re
import tempfile
import threading
import time
from contextlib import suppress
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from kiosk.features.devices.receipts import OFFLINE_SECONDS, screen_statuses
from kiosk.updates.bundle import Delivery, page_envelope, validate_bundle
from kiosk.updates.operations import administrator
from kiosk.updates.package import ensure_space, open_package, trust_keys
from kiosk.updates.page_install import activate_pages, page_state, read_payload, selection_id, verified_selection
from kiosk.updates.platform import file_lock, private_directory
from kiosk.updates.signature import verify
from kiosk.updates.storage import HEX, VERSION, UpdateError, decode, load, require, safe_node, valid_id, version_order, write

from .protocol import binary, check, encode


CLIENTS = ("windows", "android")
REPORTED = ("downloading", "approval", "error", "launched")
COMPLETE = ("current", "launched", "revoked")
GROUP_SIZE = 3


def eligible(database):
    return {row["id"]: dict(row) for row in database.execute(
        """SELECT id, name, platform FROM devices WHERE revoked_at IS NULL
           AND mode IN ('tv','kiosk') AND platform IN ('windows','android') ORDER BY name,id"""
    )}


def participants(database, parts, local_device=None):
    return {key: {"part": row["platform"], "name": row["name"], "state": "pending", "received": 0, "reason": "", "group": None}
            for key, row in eligible(database).items() if row["platform"] in parts and key != local_device}


def reserve_group(rows, current):
    if current["group"] is not None:
        return True
    assigned = [row for row in rows if row["part"] == current["part"] and row["group"] is not None
                and row["state"] not in ("revoked", "current")]
    if not assigned:
        current["group"] = 0
        return True
    last = max(row["group"] for row in assigned)
    group = [row for row in assigned if row["group"] == last]
    if all(row["state"] == "launched" for row in group):
        current["group"] = last + 1
        return True
    if last and len(group) < GROUP_SIZE:
        current["group"] = last
        return True
    return False


def record(row, plan, part, version, report):
    check(isinstance(report, dict) and report.keys() == {"id", "state", "received", "reason"}
          and report["id"] == plan["id"] and report["state"] in REPORTED
          and type(report["received"]) is int and 0 <= report["received"] <= part["size"]
          and isinstance(report["reason"], str) and re.fullmatch("[a-z_]{0,64}", report["reason"])
          and bool(report["reason"]) == (report["state"] == "error"), "invalid_report", 400)
    state = report["state"]
    check(row["group"] is not None and row["state"] not in ("current", "revoked"), "not_offered", 409)
    if state in ("approval", "launched"):
        check(report["received"] == part["size"], "incomplete_download", 409)
    if state == "launched":
        check(version == part["version"], "wrong_version", 409)
    if row["state"] == "launched":
        check(state == "launched", "already_launched", 409)
    if row["state"] == "error":
        check(state == "error", "rollout_paused", 409)
    row.update(state=state, reason=report["reason"], received=report["received"])
    if state == "error":
        plan["paused"] = True


def retain_minimum(database, device, part, pages, state):
    minimum = part["requires"].get("pages")
    check(not minimum or version_order(pages) >= version_order(minimum), "wrong_version", 409)
    key = "software_pages." + device
    with database:
        if state == "approval":
            current = database.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            if not minimum or current and version_order(current[0]) >= version_order(minimum):
                return
        if minimum:
            database.execute("INSERT OR REPLACE INTO settings VALUES (?,?,datetime('now'))", (key, minimum))
        else:
            database.execute("DELETE FROM settings WHERE key=?", (key,))


class SoftwareRollout:
    def __init__(self, installation, sync):
        self.installation = installation
        self.sync = sync
        self.local_device = None
        self.root = installation.state / "software"
        self.path = self.root / "plan.json"
        self.lock = threading.Lock()
        self._active = self.path.is_file()
        if self._active:
            with suppress(ValueError, OSError, UpdateError, TypeError, KeyError):
                safe_node(self.root)
                safe_node(self.path)
                self._active = not load(self.path)["closed"]

    @property
    def available(self):
        return self._active

    def authorize(self, username, password):
        active = self.installation.active()
        administrator(self.installation.data(active["slot"]), username, password)
        return active

    def discard(self, operation):
        require(valid_id(operation, HEX), "invalid_rollout")
        directory = self.root / operation
        with suppress(OSError):
            safe_node(directory)
            for name in (*CLIENTS, "pages"):
                path = directory / name
                if path.exists():
                    safe_node(path)
                    path.unlink()
            directory.rmdir()

    def save(self, plan):
        write(self.path, plan)
        self._active = not plan["closed"]
        if not self._active:
            self.discard(plan["id"])

    def begin(self, database, path, review, *, username, password, expected=None):
        require(set(review.order).intersection(CLIENTS) and set(review.order) <= {*CLIENTS, "pages"},
                "unsupported_component")
        installation = self.installation
        with file_lock(installation.gate), self.lock:
            active = self.authorize(username, password)
            selected = page_state(installation)
            require(review.source == selection_id(active, selected), "page_selection_changed")
            require(not installation.intent.exists(), "recovery_required")
            require(not self.available, "rollout_active")
            if self.path.is_file():
                self.read(database)
            if not self.root.exists():
                private_directory(self.root)
            safe_node(self.root)
            with Path(path).open("rb") as stream, open_package(stream, trust_keys(installation), reader=Delivery) as delivery:
                require(delivery.manifest == review.manifest and set(delivery.members) == set(review.order),
                        "package_changed")
                pages, _ = verified_selection(installation, active, selected)
                versions = {"server": active["version"], "pages": pages}
                page = delivery.members.get("pages")
                if page:
                    require(version_order(page["version"]) > version_order(selected["highest"]), "page_selection_changed")
                    versions["pages"] = page["version"]
                for part in delivery.members.values():
                    require(all(key in versions and version_order(versions[key]) >= version_order(minimum)
                                for key, minimum in part["requires"].items()), "missing_bundle_dependency")
                rows = participants(database, delivery.members, self.local_device)
                require(rows, "no_eligible_devices")
                require(expected is None or expected == rows, "recipients_changed")
                ensure_space(self.root, review.required_bytes + 65536)
                operation = uuid4().hex
                with tempfile.TemporaryDirectory(dir=self.root) as scratch:
                    target = Path(scratch) / "parts"
                    delivery.transfer(target)
                    if page:
                        payload = read_payload(target / "pages")
                        envelope = page_envelope(BytesIO(payload), page, trust_keys(installation))
                    require(participants(database, delivery.members, self.local_device) == rows, "recipients_changed")
                    target.rename(self.root / operation)
                plan = {"id": operation, "manifest": encode(delivery.raw), "signature": encode(delivery.signature),
                        "paused": bool(page), "closed": False, "devices": rows}
                if page:
                    plan["activation"] = {"source": active, "pages": selected}
                try:
                    self.save(plan)
                except Exception:
                    self.discard(operation)
                    raise
                if page:
                    try:
                        activate_pages(installation, active, selected, payload, envelope)
                    except Exception:
                        plan.pop("activation")
                        plan["closed"] = True
                        self.save(plan)
                        raise
                    plan.pop("activation")
                    plan["paused"] = False
                    self.save(plan)
                return operation

    def recover_activation(self, database):
        if not self.available:
            return
        with file_lock(self.installation.gate), self.lock:
            plan, parts, _ = self.read(database)
            intent = plan.get("activation")
            if not intent or plan["closed"]:
                return
            try:
                active = self.installation.active()
                require(active == intent["source"] and not self.installation.intent.exists(), "selection_changed")
                selected = page_state(self.installation)
                part = parts["pages"]
                if selected["current"] != part["sha256"]:
                    require(selected == intent["pages"], "page_selection_changed")
                    directory = self.root / plan["id"]
                    safe_node(directory)
                    payload = read_payload(directory / "pages")
                    require(len(payload) == part["size"] and hashlib.sha256(payload).hexdigest() == part["sha256"],
                            "payload_hash_mismatch")
                    envelope = page_envelope(BytesIO(payload), part, trust_keys(self.installation))
                    activate_pages(self.installation, active, selected, payload, envelope)
                version, identity = verified_selection(self.installation, active, page_state(self.installation))
                require(version == part["version"] and identity == part["sha256"], "invalid_page_selection")
            except (OSError, ValueError, UpdateError):
                for row in plan["devices"].values():
                    if row["state"] not in COMPLETE:
                        row.update(state="error", reason="rollout_file_error")
                plan["paused"] = True
            else:
                plan["paused"] = False
            plan.pop("activation")
            self.save(plan)

    def read(self, database):
        safe_node(self.root)
        safe_node(self.path)
        plan = load(self.path)
        require(valid_id(plan["id"], HEX), "invalid_rollout")
        raw = binary(plan["manifest"])
        manifest = decode(raw)
        validate_bundle(manifest)
        key = trust_keys(self.installation).get(manifest["key"])
        require(key is not None, "untrusted_signing_key")
        verify(key, raw, binary(plan["signature"]))
        active = eligible(database)
        for identifier, row in plan["devices"].items():
            if identifier not in active or active[identifier]["platform"] != row["part"]:
                row["state"] = "revoked"
        return plan, manifest["parts"], active

    def status(self, database):
        with self.lock:
            if not self.path.is_file():
                return None
            plan, parts, active = self.read(database)
            if not plan["closed"] and all(row["state"] in COMPLETE for row in plan["devices"].values()):
                plan["closed"] = True
                self.save(plan)
            plan["parts"] = parts
            now = int(time.time())
            contact = {item["id"]: item.get("contact") or 0 for item in screen_statuses(database)}
            for key, row in plan["devices"].items():
                if key in active:
                    row["name"] = active[key]["name"]
                row["offline"] = not 0 <= now - max(row.get("contact", 0), contact.get(key, 0)) < OFFLINE_SECONDS
            return plan

    def control(self, database, operation, action, *, username, password):
        with self.lock:
            self.authorize(username, password)
            plan, parts, _ = self.read(database)
            require(operation == plan["id"] and not plan["closed"], "rollout_closed")
            require(action in ("pause", "resume", "close"), "invalid_action")
            plan.pop("activation", None)
            plan["paused"] = action != "resume"
            plan["closed"] = action == "close"
            if action == "resume":
                if "pages" in parts:
                    version, _ = verified_selection(self.installation, self.installation.active(), page_state(self.installation))
                    require(version_order(version) >= version_order(parts["pages"]["version"]), "missing_bundle_dependency")
                for row in plan["devices"].values():
                    if row["state"] == "error":
                        row.update(state="pending", received=0, reason="")
            self.save(plan)

    def offer(self, database, device, version, pages, report):
        check(valid_id(version, VERSION) and valid_id(pages, VERSION), "invalid_version", 400)
        with self.lock:
            if not self.available and (report is None or not self.path.is_file()):
                return {}
            plan, parts, _ = self.read(database)
            row = plan["devices"].get(device)
            if not row or row["state"] == "revoked":
                return {}
            if plan["closed"] and not (
                row["state"] in ("approval", "launched") and isinstance(report, dict)
                and report.get("id") == plan["id"] and report.get("state") == "launched"
            ):
                return {}
            row["contact"] = int(time.time())
            row["version"] = version
            part = parts[row["part"]]
            answer = {}
            if report is not None:
                record(row, plan, part, version, report)
                if row["state"] in ("approval", "launched"):
                    retain_minimum(database, device, part, pages, row["state"])
                answer = {"accepted": True}
            elif row["state"] not in COMPLETE and not plan["paused"]:
                versions = {"server": self.installation.active()["version"], "pages": pages}
                if version_order(version) >= version_order(part["version"]):
                    if row["group"] is None:
                        row.update(state="current", reason="")
                elif any(key not in versions or version_order(versions[key]) < version_order(needed)
                         for key, needed in part["requires"].items()):
                    row.update(state="waiting", reason="dependency")
                elif "pages" in parts and version_order(pages) < version_order(parts["pages"]["version"]):
                    row.update(state="waiting", reason="dependency")
                elif reserve_group(plan["devices"].values(), row):
                    if row["state"] != "approval":
                        row.update(state="downloading", reason="")
                    answer = {key: plan[key] for key in ("id", "manifest", "signature")}
                    answer["part"] = row["part"]
            if all(item["state"] in COMPLETE for item in plan["devices"].values()):
                plan["closed"] = True
            self.save(plan)
            return answer

    def chunk(self, device, operation, offset, length):
        check(type(offset) is int and offset >= 0, "invalid_range", 416)
        with self.sync.software_transfer(device, length) as database, self.lock:
            check(self.available, "unknown_operation", 404)
            plan, parts, _ = self.read(database)
            row = plan["devices"].get(device)
            check(operation == plan["id"] and not plan["paused"] and not plan["closed"]
                  and row and row["state"] in ("downloading", "approval") and row["group"] is not None, "not_offered", 409)
            part = row["part"]
            check(part in CLIENTS and offset + length <= parts[part]["size"], "invalid_range", 416)
            directory = self.root / plan["id"]
            try:
                safe_node(directory)
                path = directory / part
                require(safe_node(path).st_size == parts[part]["size"], "payload_size_mismatch")
                with path.open("rb") as source:
                    source.seek(offset)
                    data = source.read(length)
                require(len(data) == length, "payload_size_mismatch")
                return data
            except (OSError, UpdateError):
                row.update(state="error", reason="rollout_file_error")
                plan["paused"] = True
                self.save(plan)
                raise
