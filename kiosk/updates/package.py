import base64
import hashlib
import os
import re
import shutil
import stat
import sys
import zlib
from contextlib import contextmanager
from pathlib import PurePosixPath
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from kiosk.updates.signature import verify
from kiosk.updates.storage import BUILD, CLI, ENTRY, SHA, TRUST_ENV, UpdateError, decode, load, require, valid_id, version_order


PRODUCT = "kiosk-light"
PLATFORM = "windows-x64"
FORMAT = 1
SUFFIX = ".kiosk-update"
MAX_MANIFEST = 8 * 1024 * 1024
MAX_FILES = 24000
MAX_PAYLOAD = 8 * 1024**3
PATH_PART = re.compile(r"[A-Za-z0-9_.][A-Za-z0-9._ +()-]{0,159}")
DEVICE = re.compile(r"(?i)(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])")


def program_name(name):
    parts = PurePosixPath(name).parts
    require(bool(parts) and "/".join(parts) == name and len(name) < 225, "unsafe_package_path")
    require(all(PATH_PART.fullmatch(part) and not part.endswith((".", " "))
                and not DEVICE.fullmatch(part.partition(".")[0]) for part in parts), "unsafe_package_path")
    require(name in (ENTRY, CLI) or (parts[0] == "_internal" and len(parts) > 1), "unsafe_package_path")
    return parts


def validate_manifest(manifest):
    require(isinstance(manifest, dict) and set(manifest) ==
            {"format", "product", "platform", "version", "build", "schema", "sources", "key", "files"},
            "invalid_manifest")
    require(type(manifest["format"]) is int and manifest["format"] == FORMAT, "unsupported_package_format")
    require(manifest["product"] == PRODUCT and manifest["platform"] == PLATFORM, "wrong_product_or_platform")
    version_order(manifest["version"])
    require(valid_id(manifest["build"], BUILD) and valid_id(manifest["key"], SHA), "invalid_manifest")
    require(type(manifest["schema"]) is int and 1 <= manifest["schema"] <= 10000, "invalid_schema")
    sources = manifest["sources"]
    require(isinstance(sources, list) and 1 <= len(sources) <= 100, "invalid_source_releases")
    for source in sources:
        require(isinstance(source, dict) and set(source) == {"version", "schema"}, "invalid_source_releases")
        require(version_order(source["version"]) < version_order(manifest["version"]), "invalid_source_releases")
        require(type(source["schema"]) is int and 1 <= source["schema"] <= manifest["schema"], "invalid_schema")
    members = manifest["files"]
    require(isinstance(members, dict) and len(members) <= MAX_FILES, "invalid_file_list")
    require({ENTRY, CLI, "_internal/build-id.txt", "_internal/update-release.json"} <= members.keys(),
            "missing_executable_or_identity")
    spellings = {}
    total = 0
    for name, metadata in members.items():
        parts = program_name(name)
        for length in range(1, len(parts) + 1):
            prefix = "/".join(parts[:length])
            require(spellings.setdefault(prefix.lower(), prefix) == prefix, "duplicate_package_path")
            require(length == len(parts) or prefix not in members, "conflicting_package_path")
        require(isinstance(metadata, dict) and set(metadata) == {"sha256", "size"}
                and valid_id(metadata["sha256"], SHA) and type(metadata["size"]) is int
                and 0 <= metadata["size"] <= MAX_PAYLOAD, "invalid_file_list")
        total += metadata["size"]
    require(total <= MAX_PAYLOAD, "package_too_large")
    return total


def trust_keys(installation):
    if getattr(sys, "frozen", False):
        require(TRUST_ENV in os.environ, "embedded_trust_unavailable")
        return validate_keys(decode(os.environ[TRUST_ENV]))
    return validate_keys(load(installation.root / "update-trust.json"))


def validate_keys(keys):
    require(isinstance(keys, dict) and 1 <= len(keys) <= 8, "invalid_trust_store")
    for identifier, key in keys.items():
        require(isinstance(key, dict) and set(key) == {"modulus", "exponent"}, "invalid_trust_key")
        require(isinstance(key["modulus"], str) and len(key["modulus"]) in (512, 684)
                and key["exponent"] == "AQAB", "invalid_trust_key")
        modulus = base64.b64decode(key["modulus"], validate=True)
        require(len(modulus) in (384, 512) and hashlib.sha256(modulus).hexdigest() == identifier, "invalid_trust_key")
    return keys


def compatible(manifest, active):
    require(version_order(manifest["version"]) > version_order(active["version"]), "downgrade_or_same_version")
    require({"version": active["version"], "schema": active["schema"]} in manifest["sources"],
            "unsupported_source_release")


class Package:
    def __init__(self, archive, keys):
        self.archive = archive
        entries = archive.infolist()
        require(len(entries) <= MAX_FILES + 2, "invalid_file_list")
        self.entries = {entry.filename: entry for entry in entries}
        require(len(self.entries) == len(entries), "duplicate_package_path")
        for entry in entries:
            kind = stat.S_IFMT(entry.external_attr >> 16)
            require(entry.orig_filename == entry.filename and kind in (0, stat.S_IFREG)
                    and not entry.external_attr & 0x400 and not entry.is_dir() and not entry.flag_bits & 1
                    and entry.compress_type in (ZIP_STORED, ZIP_DEFLATED), "unsafe_archive_member")
        raw = self.short_entry("manifest.json", MAX_MANIFEST)
        signature = self.short_entry("manifest.sig", 512)
        untrusted = decode(raw)
        require(isinstance(untrusted, dict) and valid_id(untrusted.get("key"), SHA), "invalid_manifest")
        key = keys.get(untrusted["key"])
        require(key is not None, "untrusted_signing_key")
        verify(key, raw, signature)
        self.manifest = untrusted
        self.raw = raw
        self.signature = signature
        self.prefix, self.members, self.bytes = self.payload_index()
        require(set(self.entries) == {"manifest.json", "manifest.sig", *(self.prefix + name for name in self.members)},
                "unexpected_archive_member")
        for name, metadata in self.members.items():
            require(self.entries[self.prefix + name].file_size == metadata["size"], "payload_size_mismatch")

    def payload_index(self):
        size = validate_manifest(self.manifest)
        return "program/", self.manifest["files"], size

    def short_entry(self, name, limit):
        entry = self.entries.get(name)
        require(entry is not None and 0 < entry.file_size <= limit, "missing_or_large_signature_metadata")
        return self.archive.read(entry)

    def transfer(self, target=None, cancelled=lambda: None):
        for name, metadata in self.members.items():
            cancelled()
            destination = target / name if target is not None else None
            if destination is not None:
                destination.parent.mkdir(parents=True, exist_ok=True)
            with self.archive.open(self.entries[self.prefix + name]) as source:
                checksum = hashlib.sha256()
                count = 0
                writer = destination.open("xb") if destination is not None else None
                try:
                    while chunk := source.read(1024 * 1024):
                        cancelled()
                        count += len(chunk)
                        require(count <= metadata["size"], "payload_size_mismatch")
                        checksum.update(chunk)
                        if writer is not None:
                            writer.write(chunk)
                    require(count == metadata["size"] and checksum.hexdigest() == metadata["sha256"],
                            "payload_hash_mismatch")
                    if writer is not None:
                        writer.flush()
                        os.fsync(writer.fileno())
                finally:
                    if writer is not None:
                        writer.close()

    def check_release(self, target):
        expected = {key: self.manifest[key] for key in ("version", "build", "schema")}
        require(load(target / "_internal/update-release.json") == expected and
                (target / "_internal/build-id.txt").read_text(encoding="ascii").strip() == expected["build"],
                "payload_identity_mismatch")


@contextmanager
def open_package(path, keys, *, reader=Package):
    try:
        with ZipFile(path) as archive:
            yield reader(archive, keys)
    except (BadZipFile, ValueError, NotImplementedError, RecursionError, EOFError, zlib.error) as error:
        raise UpdateError("damaged_package") from error


def ensure_space(path, needed):
    require(shutil.disk_usage(path).free >= needed, "insufficient_disk_space")
