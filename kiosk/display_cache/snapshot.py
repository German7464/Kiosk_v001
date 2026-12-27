import base64
import hashlib
import zlib
from copy import deepcopy
from io import BytesIO
from types import MappingProxyType
from zipfile import ZipFile

from kiosk.features.api.pages import STYLE, verify_pages
from kiosk.updates.desktop_contract import desktop_contract
from kiosk.updates.storage import UpdateError, canonical, require, safe_node

from .manifest import media_urls


def project(display, visible, identity):
    remaining = [event for event in display["events"] if event["id"] in visible]
    if len(remaining) == len(display["events"]):
        return display
    tags = {tag["id"] for event in remaining for tag in event["tags"]}
    filtered = [tag for tag in display["tags"] if tag["id"] in tags]
    fingerprint = hashlib.sha256(canonical([identity, sorted(visible)])).hexdigest()
    version = 2**52 + int(fingerprint[:13], 16)
    return {**display, "events": remaining, "tags": filtered, "content_version": version,
            "settings": {**display["settings"], "content_version": str(version)}}


def file_identity(path):
    info = safe_node(path)
    return info.st_ino, info.st_size, info.st_mtime_ns


class Snapshot:
    def __init__(self, manifest, display, paths, package, verify, identity, guard):
        self.binding = MappingProxyType({key: manifest[key] for key in ("server_id", "device_id", "screen")})
        self.generation = manifest["generation"]
        self._identity = identity if display is manifest["display"] else None
        self._display = display
        self.display_revision = hashlib.sha256(canonical(display)).hexdigest()
        self._paths = {url: paths[manifest["media"][url]["sha256"]] for url in media_urls(display)}
        self._files_on_disk = {path: file_identity(path) for path in set(self._paths.values())}
        self._guard = guard
        version = manifest["web_version"]
        try:
            pages = verify(package, version)
            require(isinstance(pages, bytes), "unverified_pages")
            files = verify_pages(BytesIO(pages), version)["files"]
            with ZipFile(BytesIO(pages)) as archive:
                self._controls = archive.read(STYLE)
            desktop_contract(self._controls)
        except (ValueError, EOFError, zlib.error, NotImplementedError) as error:
            raise UpdateError("invalid_display_pages") from error
        self._pages = pages
        self._files = files
        checksum = bytes.fromhex(files[STYLE]["sha256"])
        self._version = {"web_version": version, "web_integrity": "sha256-" + base64.b64encode(checksum).decode("ascii"),
                         "appearance": display["appearance"], "content_version": display["content_version"]}

    @property
    def applied(self):
        return self._guard() == self._identity

    @property
    def display(self):
        self._guard()
        return deepcopy(self._display)

    @property
    def has_posts(self):
        self._guard()
        return bool(self._display["events"])

    @property
    def version(self):
        self._guard()
        return deepcopy(self._version)

    def media(self, url):
        self._guard()
        path = self._paths[url]
        require(file_identity(path) == self._files_on_disk[path], "damaged_cached_media")
        return path

    def page(self, name):
        self._guard()
        if name == STYLE:
            return self._controls
        if name not in self._files:
            raise KeyError(name)
        with ZipFile(BytesIO(self._pages)) as archive:
            return archive.read(name)
