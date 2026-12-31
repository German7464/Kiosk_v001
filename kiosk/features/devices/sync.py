import hashlib
import math
import os
import sqlite3
import stat
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from flask import current_app

from kiosk.core.appearance import public_appearance
from kiosk.core.media import media_path
from kiosk.database import get_database
from kiosk.display_cache.manifest import (
    MAX_CHUNK, MAX_GENERATION, MAX_MANIFEST, MAX_MEDIA, MAX_SET, MAX_URLS, check_manifest, media_urls, positive,
)
from kiosk.features.api.pages import BUNDLED_WEB_VERSION, system_settings
from kiosk.features.api.routes import DISPLAY_SCREENS, active_events, all_tags, content_version
from kiosk.features.devices import feeds, group_delivery, preferences
from kiosk.features.devices.receipts import record_report, valid_report
from kiosk.updates.package import SUFFIX, trust_keys
from kiosk.updates.page_install import compatible_pages, page_state, read_payload, refresh_pages, validate_payload
from kiosk.updates.storage import HEX, SHA, UpdateError, canonical, digest, require, safe_node, valid_id


class SyncError(Exception):
    def __init__(self, code, status, retry_after=None):
        super().__init__(code)
        self.code = code
        self.status = status
        self.retry_after = retry_after


@dataclass(frozen=True)
class Access:
    server_id: str
    screen: str
    content_version: int
    mode: str
    posts: tuple
    retry: int
    feed_stamp: str = ""
    theme: str = ""


def access(database, device_id):
    device = database.execute(
        """SELECT s.server_id, d.mode, d.revoked_at FROM devices d CROSS JOIN site_identity s
           WHERE d.id=? AND s.public_key IS NOT NULL""", (device_id,),
    ).fetchone()
    if device is None or device["mode"] not in DISPLAY_SCREENS:
        raise SyncError("device_denied", 403)
    if device["revoked_at"] is not None:
        raise SyncError("revoked_device", 403)
    screen = device["mode"]
    row = database.execute("SELECT value FROM settings WHERE key='access_mode'").fetchone()
    mode = row[0] if row else "legacy"
    require(mode in ("legacy", "targeted", "restricted"), "invalid_access_mode")
    if mode == "legacy" and database.execute("SELECT 1 FROM post_access LIMIT 1").fetchone():
        mode = "targeted"
    if mode == "restricted" and feeds.enabled(database):
        retry = database.execute("SELECT value FROM settings WHERE key=?", ("device_retry." + device_id,)).fetchone()
        posts = feeds.feed(database, device_id)
        return Access(device["server_id"], screen, content_version(database), feeds.MODEL, posts,
                      int(retry[0]) if retry else 0, group_delivery.signature(database, device_id, posts, screen),
                      preferences.theme_for(database, device_id))
    posts = database.execute(
        """SELECT e.id, a.version FROM events e
           LEFT JOIN post_presentation p ON p.event_id=e.id
           LEFT JOIN post_access a ON a.event_id=e.id
           LEFT JOIN post_recipients r ON r.event_id=e.id AND r.version=a.version AND r.device_id=?
           WHERE e.status='active' AND (COALESCE(p.screens, 3) & ?) != 0
             AND (? OR r.device_id IS NOT NULL) ORDER BY e.id""",
        (device_id, DISPLAY_SCREENS[screen], mode == "legacy"),
    )
    retry = database.execute("SELECT value FROM settings WHERE key=?", ("device_retry." + device_id,)).fetchone()
    return Access(device["server_id"], screen, content_version(database), mode, tuple(map(tuple, posts)),
                  int(retry[0]) if retry else 0)


def display_for(database, scope):
    allowed = dict(scope.posts)
    events = [event for event in active_events(database, DISPLAY_SCREENS[scope.screen]) if event["id"] in allowed]
    if scope.mode == feeds.MODEL:
        events = list(feeds.distinct(database, events))
    tags = all_tags(database)
    if scope.mode != "legacy":
        visible = {tag["id"] for event in events for tag in event["tags"]}
        tags = [tag for tag in tags if tag["id"] in visible]
    return {"content_version": scope.content_version,
            "appearance": public_appearance(database, preferences.palette(database, scope.theme)),
            "settings": system_settings(), "events": events, "tags": tags}


def stamp(info):
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "invalid_file")
    return info.st_size, info.st_dev, info.st_ino, info.st_mtime_ns, getattr(info, "st_birthtime_ns", None)


@dataclass(frozen=True)
class Resource:
    path: Path
    identity: tuple
    sha256: str

    def describe(self):
        return {"sha256": self.sha256, "size": self.identity[0]}

    def read(self, offset, length):
        if self.path.resolve() != self.path.absolute() or stamp(safe_node(self.path)) != self.identity:
            raise SyncError("stale_generation", 409)
        with self.path.open("rb") as stream:
            if stamp(os.fstat(stream.fileno())) != self.identity:
                raise SyncError("stale_generation", 409)
            stream.seek(offset)
            data = stream.read(length)
            if len(data) != length or stamp(os.fstat(stream.fileno())) != self.identity:
                raise SyncError("stale_generation", 409)
            return data


@dataclass(frozen=True)
class Grant:
    scope: Access
    revision: tuple
    version: str
    resources: dict


@lru_cache(maxsize=MAX_URLS)
def media_resource(path, identity):
    require(0 < identity[0] <= MAX_MEDIA, "invalid_media_size")
    result = Resource(path, identity, digest(path))
    require(stamp(safe_node(path)) == identity, "media_changed")
    return result


def revision(database, key):
    row = database.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    if not row:
        return 0, None
    number, checksum = row[0].split(":")
    require(positive(int(number)) and valid_id(checksum, SHA), "invalid_sync_revision")
    return int(number), checksum


class DeviceSync:
    def __init__(self, installation, bundled_pages, *, max_transfers=4, bytes_per_second=8 * 1024**2,
                 clock=time.monotonic):
        if type(max_transfers) is not int or max_transfers <= 0 or type(bytes_per_second) is not int or bytes_per_second <= 0:
            raise ValueError("Invalid transfer limits")
        self._installation = installation
        self._bundled = Path(bundled_pages)
        self._slots = threading.BoundedSemaphore(max_transfers)
        self._clock = clock
        self._last = clock()
        self._rate = bytes_per_second
        self._capacity = self._credit = max(bytes_per_second, MAX_CHUNK)
        self._lock = threading.Lock()
        self._verification = threading.Lock()
        self._grants = OrderedDict()
        self._verified = None

    @contextmanager
    def _request(self, device_id):
        if not valid_id(device_id, HEX):
            raise SyncError("device_denied", 403)
        if not self._slots.acquire(blocking=False):
            raise SyncError("busy", 429, 1)
        try:
            database = get_database()
            require(not database.in_transaction, "transaction_in_progress")
            yield database, "device_sync." + device_id
        except (OSError, sqlite3.Error, UpdateError, ValueError) as error:
            raise SyncError("sync_unavailable", 503) from error
        finally:
            self._slots.release()

    def _charge(self, length):
        with self._lock:
            now = self._clock()
            self._credit = min(self._capacity, self._credit + (now - self._last) * self._rate)
            self._last = now
            if length > self._credit:
                raise SyncError("rate_limited", 429, math.ceil((length - self._credit) / self._rate))
            self._credit -= length

    def _pages(self):
        installation = self._installation
        pages = current_app.extensions["display_pages"]
        refresh_pages(installation, pages)
        version = pages.active
        active = installation.active()
        identities = (None,)
        if version != BUNDLED_WEB_VERSION:
            selected = page_state(installation)
            identities = (selected["current"], selected["previous"])
        trust = trust_keys(installation)
        for identity in identities:
            path = installation.state / "pages" / (identity + SUFFIX) if identity else self._bundled
            try:
                info = stamp(safe_node(path))
                marker = version, path, info, active, trust
                cached = self._verified
                if cached and cached[0] == marker:
                    return version, cached[1]
                data = read_payload(path)
                resource = Resource(path, info, hashlib.sha256(data).hexdigest())
                require(not identity or identity == resource.sha256, "page_identity_mismatch")
                actual, controls = validate_payload(data, installation, active, app=pages.app, minimum="0.0.0-light.0")
                require(actual == version and controls == pages.controls[version], "page_selection_changed")
                self._verified = marker, resource
                return version, resource
            except (OSError, ValueError, UpdateError):
                continue
        raise SyncError("sync_unavailable", 503)

    def heartbeat(self, device_id, generation=None, *, report=None):
        if generation is not None and not positive(generation):
            raise SyncError("invalid_generation", 400)
        with self._request(device_id) as (database, key):
            with database:
                database.execute("BEGIN")
                scope = access(database, device_id)
                if report is not None and not valid_report(report):
                    raise SyncError("invalid_report", 400)
                with self._lock:
                    grant = self._grants.get(device_id)
                known = (grant and grant.scope == scope and grant.revision[0] == generation
                         and grant.revision == revision(database, key))
                if not known:
                    display = display_for(database, scope)
            with self._verification:
                version, pages = self._pages()
            compatible_pages(database, version, device_id)
            unchanged = {"server_id": scope.server_id, "device_id": device_id, "generation": generation, "unchanged": True}
            if known:
                if (version == grant.version and pages == grant.resources.get(pages.sha256)
                        and all(stamp(item.path.stat()) == item.identity for item in grant.resources.values())):
                    with database:
                        database.execute("BEGIN IMMEDIATE" if report is not None else "BEGIN")
                        if scope == access(database, device_id) and grant.revision == revision(database, key):
                            record_report(database, device_id, scope, report, generation, current=True)
                            return unchanged
                with database:
                    database.execute("BEGIN")
                    scope = access(database, device_id)
                    display = display_for(database, scope)
            binding = {"server_id": scope.server_id, "device_id": device_id, "screen": scope.screen}
            resources = {pages.sha256: pages}
            media = {}
            urls = media_urls(display)
            require(len(urls) <= MAX_URLS, "too_many_media")
            for url in sorted(urls):
                path = media_path(url, current_app.config)
                require(path is not None, "invalid_media")
                item = media_resource(path, stamp(safe_node(path)))
                resources[item.sha256] = item
                media[url] = item.describe()
            manifest = {**binding, "display": display, "web_version": version, "pages": pages.describe(), "media": media}
            identity = [manifest, scope.mode, scope.posts]
            if scope.feed_stamp:
                identity.append(scope.feed_stamp)
            if scope.retry:
                identity.append(scope.retry)
            checksum = hashlib.sha256(canonical(identity)).hexdigest()
            manifest["generation"] = MAX_GENERATION
            sizes = check_manifest(manifest, binding)
            require(sum(sizes.values()) <= MAX_SET and len(canonical(manifest)) <= MAX_MANIFEST, "set_too_large")
            with database:
                database.execute("BEGIN IMMEDIATE")
                if scope != access(database, device_id):
                    raise SyncError("stale_generation", 409)
                number, previous = revision(database, key)
                number += checksum != previous
                require(positive(number), "invalid_sync_revision")
                manifest["generation"] = number
                if checksum != previous:
                    database.execute(
                        """INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)
                           ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at""",
                        (key, f"{number}:{checksum}", datetime.now(timezone.utc).isoformat()),
                    )
                if scope.mode == feeds.MODEL:
                    feeds.put(database, "expected." + device_id, group_delivery.signature(database, device_id, scope.posts, scope.screen))
                record_report(database, device_id, scope, report, generation,
                              current=checksum == previous and generation == number)
            with self._lock:
                existing = self._grants.get(device_id)
                if not existing or existing.revision[0] <= number:
                    self._grants[device_id] = Grant(scope, (number, checksum), version, resources)
                self._grants.move_to_end(device_id)
                if len(self._grants) > 128:
                    self._grants.popitem(last=False)
            return unchanged if generation == number else manifest

    @contextmanager
    def software_transfer(self, device_id, length):
        if type(length) is not int or not 0 < length <= MAX_CHUNK:
            raise SyncError("invalid_range", 416)
        with self._request(device_id) as (database, _):
            self._charge(length)
            yield database

    def fetch(self, device_id, generation, sha256, offset, length):
        if not positive(generation):
            raise SyncError("invalid_generation", 400)
        if not valid_id(sha256, SHA):
            raise SyncError("unknown_object", 404)
        if type(offset) is not int or offset < 0 or type(length) is not int or not 0 < length <= MAX_CHUNK:
            raise SyncError("invalid_range", 416)
        with self._request(device_id) as (database, key), database:
            database.execute("BEGIN")
            scope = access(database, device_id)
            with self._lock:
                grant = self._grants.get(device_id)
            if (not grant or grant.scope != scope or generation != grant.revision[0]
                    or grant.revision != revision(database, key)):
                raise SyncError("stale_generation", 409)
            resource = grant.resources.get(sha256)
            if resource is None:
                raise SyncError("unknown_object", 404)
            if offset + length > resource.identity[0]:
                raise SyncError("invalid_range", 416)
            pages = current_app.extensions["display_pages"]
            refresh_pages(self._installation, pages)
            if pages.active != grant.version:
                raise SyncError("stale_generation", 409)
            self._charge(length)
            return resource.read(offset, length)
