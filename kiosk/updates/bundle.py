import hashlib
import os
from contextlib import contextmanager
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile

from kiosk.features.api.pages import verify_pages
from kiosk.updates.data import roomy_copy_bytes
from kiosk.updates.migrations import manifest_fixture, validate_schema
from kiosk.updates.package import FORMAT, MAX_PAYLOAD, PRODUCT, Package, compatible, ensure_space, open_package, trust_keys
from kiosk.updates.paths import project_paths
from kiosk.updates.platform import file_lock
from kiosk.updates.storage import SHA, UpdateError, canonical, decode, require, valid_id, version_order


BUNDLE_FORMAT = 2
COMPONENTS = ("server", "pages", "windows", "android")
BRIDGE = "1.0.0-light.15"


def validate_bundle(manifest):
    require(isinstance(manifest, dict) and set(manifest) == {"format", "product", "key", "parts"}
            and type(manifest["format"]) is int and manifest["format"] == BUNDLE_FORMAT
            and manifest["product"] == PRODUCT and valid_id(manifest["key"], SHA), "invalid_manifest")
    parts = manifest["parts"]
    require(isinstance(parts, dict) and parts and parts.keys() <= set(COMPONENTS), "invalid_bundle_parts")
    total = 0
    for name, part in parts.items():
        require(isinstance(part, dict) and set(part) == {"version", "requires", "size", "sha256"}
                and type(part["size"]) is int and 0 < part["size"] <= MAX_PAYLOAD
                and valid_id(part["sha256"], SHA), "invalid_bundle_parts")
        version_order(part["version"])
        dependencies = part["requires"]
        require(isinstance(dependencies, dict) and dependencies.keys() <= set(COMPONENTS) - {name},
                "invalid_bundle_dependencies")
        for version in dependencies.values():
            version_order(version)
        if name != "server":
            require("server" in dependencies and version_order(dependencies["server"]) >= version_order(BRIDGE),
                    "invalid_bundle_dependencies")
        total += part["size"]
    require(total <= MAX_PAYLOAD, "package_too_large")
    return total


def dependency_order(parts, installed):
    graph = TopologicalSorter()
    for name, part in parts.items():
        if name in installed:
            require(version_order(part["version"]) > version_order(installed[name]), "downgrade_or_same_version")
        graph.add(name)
        for dependency, minimum in part["requires"].items():
            if dependency in installed and version_order(installed[dependency]) >= version_order(minimum):
                continue
            require(dependency in parts and version_order(parts[dependency]["version"]) >= version_order(minimum),
                    "missing_bundle_dependency")
            graph.add(name, dependency)
    try:
        return tuple(graph.static_order())
    except CycleError as error:
        raise UpdateError("invalid_bundle_dependencies") from error


class Delivery(Package):
    def payload_index(self):
        if self.manifest.get("format") != BUNDLE_FORMAT:
            return super().payload_index()
        size = validate_bundle(self.manifest)
        require(all(entry.compress_type == ZIP_STORED for entry in self.entries.values()
                    if entry.filename.startswith("parts/")), "invalid_bundle_parts")
        return "parts/", self.manifest["parts"], size


@dataclass(frozen=True)
class Inspection:
    manifest: dict
    required_bytes: int
    order: tuple
    source: tuple | None = None
    nested_server: dict | None = None
    page_enclosed: bool = False

    @property
    def server_only(self):
        return self.order == ("server",)

    @property
    def review_id(self):
        return hashlib.sha256(canonical(self.manifest)).hexdigest()

    @property
    def server_package(self):
        return self.manifest["format"] == FORMAT

    @property
    def pages_only(self):
        return self.order == ("pages",)


@contextmanager
def server_delivery(installation, path, review_id, cancelled):
    from kiosk.updates.page_install import page_state, verified_selection

    keys = trust_keys(installation)
    with open_package(path, keys, reader=Delivery) as delivery:
        if review_id is not None:
            require(hashlib.sha256(canonical(delivery.manifest)).hexdigest() == review_id, "page_selection_changed")
        if delivery.manifest["format"] == FORMAT:
            yield delivery
            return
        require(set(delivery.members) == {"server"} and review_id is not None, "invalid_bundle_parts")
        active = installation.active()
        pages, _ = verified_selection(installation, active, page_state(installation))
        dependency_order(delivery.members, {"server": active["version"], "pages": pages})
        delivery.transfer(cancelled=cancelled)
        with delivery.archive.open("parts/server") as stream, open_package(stream, keys) as server:
            require(server.manifest["version"] == delivery.members["server"]["version"], "payload_identity_mismatch")
            yield server


def server_space(installation, active, package):
    compatible(package.manifest, active)
    data = installation.data(active["slot"])
    validate_schema(data, active["schema"], fixture=manifest_fixture(package.manifest))
    project_paths(installation, active, package.manifest["files"])
    return package.bytes + roomy_copy_bytes(data, installation.program(active["slot"]))


def page_envelope(stream, part, keys, *, baseline=None):
    from kiosk.updates.page_install import MAX_PAGE_PACKAGE, checked_controls

    require(part["size"] <= MAX_PAGE_PACKAGE, "package_too_large")
    with open_package(stream, keys, reader=Delivery) as pages:
        require(pages.manifest["format"] == BUNDLE_FORMAT and set(pages.members) == {"pages"},
                "invalid_bundle_parts")
        require(all(pages.members["pages"][key] == part[key] for key in ("version", "requires")),
                "payload_identity_mismatch")
        pages.transfer()
        with pages.archive.open("parts/pages") as content:
            checked_controls(content, part["version"], baseline=baseline)
        return pages.manifest


def inspect_bundle(installation, active, delivery, keys, installed, archive_size, site_server=None):
    from kiosk.updates.page_install import MAX_PAGE_PACKAGE, checked_controls, page_state, selection_id, verified_selection

    parts = delivery.members
    selected = page_state(installation)
    site_bytes = 0
    baseline = None
    if site_server and "server" in parts:
        with delivery.archive.open("parts/server") as stream:
            site_bytes, baseline = site_server(installation, active, stream, parts, keys)
    if "pages" in parts:
        require(version_order(parts["pages"]["version"]) > version_order(selected["highest"]), "downgrade_or_same_version")
    current, _ = verified_selection(installation, active, selected)
    order = dependency_order(parts, {**installed, "pages": current, "server": active["version"]})
    needed = delivery.bytes + site_bytes
    if order == ("pages",):
        require(archive_size <= MAX_PAGE_PACKAGE, "package_too_large")
        needed = archive_size + 4096
    ensure_space(installation.state, needed)
    delivery.transfer()
    nested = None
    signed_pages = False
    if "server" in parts and not site_server:
        with delivery.archive.open("parts/server") as stream, open_package(stream, keys) as server:
            require(server.manifest["version"] == parts["server"]["version"], "payload_identity_mismatch")
            if order == ("server",):
                nested = server.manifest
            needed += server_space(installation, active, server)
            server.transfer()
            release = decode(server.short_entry("program/_internal/update-release.json", 4096))
            build = server.short_entry("program/_internal/build-id.txt", 128).decode("ascii").strip()
            require(release == {key: server.manifest[key] for key in ("version", "build", "schema")}
                    and build == server.manifest["build"], "payload_identity_mismatch")
    if "pages" in parts:
        with delivery.archive.open("parts/pages") as stream:
            version = parts["pages"]["version"]
            if order == ("pages",):
                checked_controls(stream, version)
            else:
                with ZipFile(stream) as archive:
                    signed_pages = "manifest.sig" in archive.namelist()
                stream.seek(0)
                if signed_pages:
                    page_envelope(stream, parts["pages"], keys, baseline=baseline)
                    needed += parts["pages"]["size"] + 4096
                else:
                    pages = verify_pages(stream, version)
                    needed += sum(item["size"] for item in pages["files"].values())
    ensure_space(installation.state, needed)
    return Inspection(delivery.manifest, needed, order, selection_id(active, selected), nested, signed_pages)


def inspect_update(installation, path, *, installed=None, allow_server=True, site_server=None):
    with file_lock(installation.gate):
        active = installation.active()
        keys = trust_keys(installation)
        with Path(path).open("rb") as stream, open_package(stream, keys, reader=Delivery) as delivery:
            bundle = delivery.manifest["format"] == BUNDLE_FORMAT
            require(bundle or (allow_server and not site_server), "unsupported_component")
            require(allow_server or "server" not in delivery.members, "unsupported_component")
            if bundle:
                return inspect_bundle(installation, active, delivery, keys, installed or {}, os.fstat(stream.fileno()).st_size,
                                      site_server)
            needed = server_space(installation, active, delivery)
            ensure_space(installation.state, needed)
            delivery.transfer()
            return Inspection(delivery.manifest, needed, ("server",))
