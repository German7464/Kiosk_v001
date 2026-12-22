import hashlib
import os
import re
import stat
from contextlib import suppress
from pathlib import Path

from kiosk.updates.package import ensure_space
from kiosk.updates.platform import file_lock, private_directory, replace_durable
from kiosk.updates.storage import SHA, UpdateError, canonical, decode, digest, require, safe_node, valid_id, write

from .manifest import MAX_MANIFEST, Limits, check_binding, check_manifest, display_ids, media_urls, positive
from .snapshot import Snapshot, project


MANAGED = re.compile(r"[0-9a-f]{64}\.(?:json|part|blob)")


def fingerprint(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def size(path):
    try:
        info = safe_node(path)
    except FileNotFoundError:
        return None
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "invalid_cache_file")
    return info.st_size


def read_record(path):
    length = size(path)
    require(length is not None and length <= MAX_MANIFEST + 1, "invalid_cache_record")
    try:
        return decode(path.read_bytes())
    except (ValueError, RecursionError) as error:
        raise UpdateError("invalid_cache_record") from error


def check_cancelled(cancelled):
    require(not cancelled(), "transfer_cancelled")


class DisplayCache:
    def __init__(self, root, *, server_id, device_id, screen, verify_pages, limits=Limits()):
        self.binding = check_binding(server_id, device_id, screen)
        require(callable(verify_pages), "missing_page_verifier")
        self.verify_pages = verify_pages
        self.limits = limits
        self.root = Path(root)
        self.root.parent.mkdir(parents=True, exist_ok=True)
        try:
            private_directory(self.root)
        except FileExistsError:
            require(stat.S_ISDIR(safe_node(self.root).st_mode), "invalid_cache_directory")
        self.selection = self.root / "selection.json"
        self.revoked = self.root / "revoked"
        self.lock = self.root / "sync.lock"
        self._blocked = False

    def _denied(self):
        return self._blocked or size(self.revoked) is not None

    def revoke(self):
        self._blocked = True
        try:
            with self.revoked.open("xb") as stream:
                stream.flush()
                os.fsync(stream.fileno())
        except FileExistsError:
            return
        except OSError:
            if size(self.revoked) is None:
                replace_durable(self.selection, self.revoked)

    def _state(self):
        if size(self.selection) is None:
            return {"binding": self.binding, "generation": 0, "latest": None, "slots": []}
        record = read_record(self.selection)
        require(isinstance(record, dict) and isinstance(record.get("state"), dict)
                and fingerprint(record["state"]) == record.get("sha256"), "invalid_cache_selection")
        state = record["state"]
        require(state.get("binding") == self.binding, "wrong_cache_binding")
        require(positive(state.get("generation")) and valid_id(state.get("latest"), SHA)
                and isinstance(state.get("slots"), list) and len(state["slots"]) <= 2, "invalid_cache_selection")
        for slot in state["slots"]:
            require(isinstance(slot, dict) and valid_id(slot.get("id"), SHA) and isinstance(slot.get("events"), list)
                    and all(map(positive, slot["events"])), "invalid_cache_selection")
        return state

    def _select(self, state):
        write(self.selection, {"state": state, "sha256": fingerprint(state)})

    def _guard(self, state):
        require(not self._denied(), "inactive_snapshot")
        selected = self._state()
        require(state["slots"] == selected["slots"], "inactive_snapshot")
        return selected["latest"]

    def _manifest(self, identity):
        manifest = read_record(self.root / (identity + ".json"))
        require(fingerprint(manifest) == identity, "damaged_cache_manifest")
        check_manifest(manifest, self.binding)
        return manifest

    def _snapshot(self, state, slot):
        identity = slot["id"]
        manifest = self._manifest(identity)
        display = project(manifest["display"], set(slot["events"]), identity)
        package = manifest["pages"]
        paths = {}
        for url in media_urls(display):
            item = manifest["media"][url]
            key = item["sha256"]
            if key not in paths:
                path = self.root / (key + ".blob")
                require(size(path) == item["size"] and digest(path) == key, "damaged_cached_media")
                paths[key] = path
        path = self.root / (package["sha256"] + ".blob")
        require(size(path) == package["size"], "damaged_cached_pages")
        data = path.read_bytes()
        require(hashlib.sha256(data).hexdigest() == package["sha256"], "damaged_cached_pages")
        return Snapshot(manifest, display, paths, data, self.verify_pages, identity, lambda: self._guard(state))

    def _working(self, state):
        for slot in state["slots"]:
            try:
                return slot, self._snapshot(state, slot)
            except (OSError, UpdateError, ValueError, RecursionError):
                continue
        return None, None

    def current(self):
        if self._denied():
            return None
        state = self._state()
        _, snapshot = self._working(state)
        self._guard(state)
        return snapshot

    def _authorize(self, manifest, identity, withdrawn):
        state = self._state()
        generation = manifest["generation"]
        if state["latest"] == identity:
            return state
        require(generation > state["generation"], "stale_display_manifest")
        allowed = display_ids(manifest["display"]["events"])
        slots = [{"id": slot["id"], "events": sorted(allowed.intersection(slot["events"]))} for slot in state["slots"]]
        updated = {**state, "generation": generation, "latest": identity, "slots": slots}
        try:
            self._select(updated)
        except OSError:
            if slots != state["slots"]:
                self.selection.unlink(missing_ok=True)
            raise
        if slots != state["slots"]:
            withdrawn()
        return updated

    def _collect(self, state, sizes):
        keep = {key + suffix for key in sizes for suffix in (".blob", ".part")}
        for slot in state["slots"]:
            keep.add(slot["id"] + ".json")
            with suppress(UpdateError, OSError, ValueError, RecursionError):
                manifest = self._manifest(slot["id"])
                keep.update(item["sha256"] + ".blob" for item in (manifest["pages"], *manifest["media"].values()))
        for path in self.root.iterdir():
            if MANAGED.fullmatch(path.name) and path.name not in keep:
                with suppress(OSError):
                    path.unlink()

    def _missing(self, sizes):
        for key, length in sizes.items():
            path = self.root / (key + ".blob")
            if size(path) == length and digest(path) == key:
                continue
            partial = self.root / (key + ".part")
            offset = size(partial) or 0
            if offset > length:
                partial.unlink()
                offset = 0
            yield key, path, partial, offset, length

    def _download(self, missing, fetch, cancelled, progress):
        total = sum(length - offset for _, _, _, offset, length in missing)
        done = 0
        progress(done, total)
        for key, path, partial, offset, length in missing:
            with partial.open("ab") as stream:
                while offset < length:
                    check_cancelled(cancelled)
                    require(not self._denied(), "device_revoked")
                    count = min(self.limits.chunk_size, length - offset)
                    body = fetch(key, offset, count)
                    require(isinstance(body, bytes) and len(body) == count, "invalid_download_range")
                    stream.write(body)
                    offset += count
                    done += count
                    progress(done, total)
                stream.flush()
                os.fsync(stream.fileno())
            if size(partial) != length or digest(partial) != key:
                partial.unlink()
                raise UpdateError("download_hash_mismatch")
            replace_durable(partial, path)

    def apply(self, manifest, fetch, *, cancelled=lambda: False, progress=lambda done, total: None, withdrawn=lambda: None):
        raw = canonical(manifest)
        require(len(raw) <= MAX_MANIFEST, "cache_manifest_too_large")
        manifest = decode(raw)
        sizes = check_manifest(manifest, self.binding)
        identity = hashlib.sha256(raw).hexdigest()
        size(self.lock)
        with file_lock(self.lock):
            require(not self._denied(), "device_revoked")
            state = self._authorize(manifest, identity, withdrawn)
            require(sum(sizes.values()) <= self.limits.total_bytes, "cache_limit_exceeded")
            check_cancelled(cancelled)
            if state["slots"] and state["slots"][0]["id"] == identity:
                _, working = self._working(state)
                if working and working.applied:
                    progress(0, 0)
                    return working
            self._collect(state, sizes)
            missing = list(self._missing(sizes))
            needed = sum(length - offset for _, _, _, offset, length in missing)
            ensure_space(self.root, self.limits.reserve_bytes + needed + 2 * len(raw) + 4096)
            self._download(missing, fetch, cancelled, progress)
            check_cancelled(cancelled)
            write(self.root / (identity + ".json"), manifest)
            previous, working = self._working(state)
            if working and working.applied:
                self._guard(state)
                return working
            slot = {"id": identity, "events": sorted(display_ids(manifest["display"]["events"]))}
            new = {**state, "slots": [slot, previous] if previous else [slot]}
            snapshot = self._snapshot(new, slot)
            check_cancelled(cancelled)
            self._guard(state)
            self._select(new)
            if len(state["slots"]) == 2:
                with suppress(OSError):
                    self._collect(new, sizes)
            self._guard(new)
            return snapshot
