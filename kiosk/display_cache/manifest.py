import re
from dataclasses import dataclass
from io import BytesIO

from kiosk.features.api.pages import BUNDLED_WEB_VERSION
from kiosk.updates.bundle import BUNDLE_FORMAT, Delivery, dependency_order
from kiosk.updates.package import open_package, validate_keys
from kiosk.updates.page_install import MAX_PAGE_PACKAGE
from kiosk.updates.storage import HEX, SHA, canonical, decode, require, valid_id, version_order


MAX_MANIFEST = 8 * 1024**2
MAX_GENERATION = 2**53 - 1
MAX_CHUNK = 1024**2
MAX_MEDIA = 128 * 1024**2
MAX_URLS = 8192
MAX_SET = 8 * 1024**3
PHOTO = re.compile(r"/static/uploads/events/(?:kiosk|tv|thumb)/[a-zA-Z0-9_-]{1,128}\.jpg")
SOUND = re.compile(r"/static/uploads/events/audio/[a-zA-Z0-9_-]{1,128}\.mp3")
ICON = re.compile(r"/static/uploads/icons/[a-zA-Z0-9_-]{1,128}\.png")


@dataclass(frozen=True)
class Limits:
    chunk_size: int = MAX_CHUNK
    reserve_bytes: int = 64 * 1024**2
    total_bytes: int = MAX_SET

    def __post_init__(self):
        require(type(self.chunk_size) is int and 0 < self.chunk_size <= MAX_CHUNK
                and type(self.reserve_bytes) is int and self.reserve_bytes >= 0
                and type(self.total_bytes) is int and 0 < self.total_bytes <= MAX_SET, "invalid_cache_limits")


def signed_pages(keys, installed):
    trusted = validate_keys(decode(canonical(keys)))
    versions = {name: version for name, version in installed.items() if name != "pages"}

    def verify(data, version):
        require(len(data) <= MAX_PAGE_PACKAGE, "package_too_large")
        with open_package(BytesIO(data), trusted, reader=Delivery) as delivery:
            require(delivery.manifest["format"] == BUNDLE_FORMAT and set(delivery.members) == {"pages"},
                    "invalid_bundle_parts")
            require(delivery.members["pages"]["version"] == version
                    and version_order(version) >= version_order(BUNDLED_WEB_VERSION), "invalid_page_version")
            dependency_order(delivery.members, versions)
            delivery.transfer()
            return delivery.archive.read("parts/pages")

    return verify


def media_urls(display):
    urls = set()

    def add(value, pattern):
        if value is not None and value != "":
            require(valid_id(value, pattern), "invalid_media_url")
            urls.add(value)

    require(isinstance(display, dict) and isinstance(display.get("settings"), dict)
            and isinstance(display.get("events"), list), "invalid_display")
    add(display["settings"].get("site_icon"), ICON)
    for event in display["events"]:
        require(isinstance(event, dict) and isinstance(event.get("story_slides"), list), "invalid_display_event")
        add(event.get("story_audio"), SOUND)
        for frame in (event, *event["story_slides"]):
            require(isinstance(frame, dict) and "image_original" not in frame, "invalid_display_frame")
            for name in ("image_kiosk", "image_tv", "image_thumb"):
                add(frame.get(name), PHOTO)
    return urls


def positive(value):
    return type(value) is int and 0 < value <= MAX_GENERATION


def display_ids(records):
    require(isinstance(records, list) and all(isinstance(item, dict) and positive(item.get("id")) for item in records),
            "invalid_display_records")
    identities = {item["id"] for item in records}
    require(len(identities) == len(records), "duplicate_display_record")
    return identities


def check_binding(server_id, device_id, screen):
    require(valid_id(server_id, HEX) and valid_id(device_id, HEX) and screen in ("tv", "kiosk"), "invalid_binding")
    return {"server_id": server_id, "device_id": device_id, "screen": screen}


def check_manifest(manifest, binding):
    require(isinstance(manifest, dict)
            and set(manifest) == binding.keys() | {"generation", "web_version", "display", "pages", "media"}
            and positive(manifest["generation"]), "invalid_cache_manifest")
    require(all(manifest[name] == value for name, value in binding.items()), "wrong_cache_binding")
    version_order(manifest["web_version"])
    display = manifest["display"]
    urls = media_urls(display)
    require(positive(display.get("content_version"))
            and display["settings"].get("content_version") == str(display["content_version"])
            and isinstance(display.get("appearance"), dict) and isinstance(display["appearance"].get("palette"), dict),
            "invalid_display_settings")
    display_ids(display["events"])
    tags = display_ids(display.get("tags"))
    for event in display["events"]:
        require(event.get("status") == "active" and display_ids(event.get("tags")) <= tags, "invalid_display_event")
    media = manifest["media"]
    require(isinstance(media, dict) and media.keys() == urls and len(urls) <= MAX_URLS, "invalid_media_index")
    sizes = {}
    for item in (manifest["pages"], *media.values()):
        limit = MAX_PAGE_PACKAGE if item is manifest["pages"] else MAX_MEDIA
        require(isinstance(item, dict) and set(item) == {"size", "sha256"} and valid_id(item["sha256"], SHA)
                and type(item["size"]) is int and 0 < item["size"] <= limit, "invalid_object")
        require(sizes.setdefault(item["sha256"], item["size"]) == item["size"], "inconsistent_object_size")
    return sizes
