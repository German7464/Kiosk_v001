import hashlib
import os
import stat
from contextlib import contextmanager
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from kiosk.updates.bundle import validate_bundle
from kiosk.updates.package import MAX_FILES, MAX_MANIFEST, MAX_PAYLOAD, ensure_space, validate_keys
from kiosk.updates.signature import verify
from kiosk.updates.storage import BUILD, UpdateError, decode, files, require, safe_node, valid_id, version_order

from .installation import REQUIRED, checked_path


BLOCK = 1024**2
RELEASE = "_internal/display-lab/lab.json"
TRUST = "_internal/display-lab/update-trust.json"


def version(release):
    require(isinstance(release, dict) and release.keys() <= {"version", "build", "windows"}
            and valid_id(release.get("build"), BUILD), "wrong_release")
    version_order(release.get("version"))
    value = release.get("windows", release["version"])
    version_order(value)
    return value


def signed_part(raw, signature, keys, installed=None, *, component="windows"):
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_MANIFEST
            and isinstance(signature, bytes) and len(signature) in (384, 512), "invalid_manifest")
    try:
        manifest = decode(raw)
    except (ValueError, RecursionError):
        raise UpdateError("invalid_manifest") from None
    validate_bundle(manifest)
    key = validate_keys(keys).get(manifest["key"])
    require(key, "untrusted_signing_key")
    verify(key, raw, signature)
    part = manifest["parts"].get(component)
    require(part, "missing_windows_component")
    if installed is not None:
        for component, minimum in part["requires"].items():
            require(component in ("server", "pages") and component in installed
                    and version_order(installed[component]) >= version_order(minimum), "unsatisfied_dependency")
    return part


def validate_destination(target, entries):
    for item in entries:
        require(len(str(target / item.filename).encode("utf-16-le")) // 2 < 260, "software_path")


def archive_files(archive, target, keys, release, *, component="windows"):
    entries = archive.infolist()
    require(0 < len(entries) <= MAX_FILES, "invalid_file_list")
    names = {item.filename for item in entries}
    require(len(names) == len(entries) and REQUIRED <= names, "missing_runtime")
    spellings = {}
    total = 0
    for item in entries:
        path = checked_path(target, item)
        name = item.filename
        require(len(name) < 225 and not item.is_dir()
                and stat.S_IFMT(item.external_attr >> 16) in (0, stat.S_IFREG)
                and not (item.external_attr & 0x400 or item.flag_bits & 1)
                and item.compress_type in (ZIP_STORED, ZIP_DEFLATED), "unsafe_archive_member")
        require(len(str(path)) < 260, "software_path")
        pieces = name.split("/")
        for n in range(1, len(pieces) + 1):
            part = "/".join(pieces[:n])
            require(spellings.setdefault(part.casefold(), part) == part and (n == len(pieces) or part not in names),
                    "duplicate_package_path")
        total += item.file_size
        require(total <= MAX_PAYLOAD, "package_too_large")
    require(archive.getinfo(RELEASE).file_size <= 4096 and archive.getinfo(TRUST).file_size <= 16384,
            "wrong_release")
    identity = decode(archive.read(RELEASE))
    windows = version(identity)
    require((identity["version"] if component == "server" else windows) == release, "payload_identity_mismatch")
    require(validate_keys(decode(archive.read(TRUST))) == keys, "untrusted_signing_key")
    return entries, total


@contextmanager
def checked_archive(source, target, part, keys, *, component="windows"):
    try:
        with Path(source).open("rb") as stream:
            require(os.fstat(stream.fileno()).st_size == part["size"]
                    and hashlib.file_digest(stream, "sha256").hexdigest() == part["sha256"], "payload_hash_mismatch")
            stream.seek(0)
            with ZipFile(stream) as archive:
                entries, total = archive_files(archive, target, keys, part["version"], component=component)
                yield archive, entries, total
    except (BadZipFile, EOFError, ValueError, RecursionError, NotImplementedError):
        raise UpdateError("damaged_package") from None


def transfer(source, target, part, keys, *, verify_only=False, progress=lambda *_: None, cancelled=lambda: False,
             component="windows", destination=None):
    with checked_archive(source, target, part, keys, component=component) as (archive, entries, total):
        if verify_only:
            require(set(files(target)) == {target / item.filename for item in entries}, "damaged_runtime")
        else:
            validate_destination(target, entries)
            if destination is not None:
                validate_destination(destination, entries)
            ensure_space(target, total + 64 * BLOCK)
        count = 0
        for item in entries:
            require(not cancelled(), "transfer_cancelled")
            path = target / item.filename
            if verify_only:
                info = safe_node(path)
                require(info.st_nlink == 1 and info.st_size == item.file_size, "damaged_runtime")
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as incoming, path.open("rb" if verify_only else "xb") as local:
                while chunk := incoming.read(BLOCK):
                    require(not cancelled(), "transfer_cancelled")
                    if verify_only:
                        require(local.read(len(chunk)) == chunk, "damaged_runtime")
                    else:
                        local.write(chunk)
                    count += len(chunk)
                    progress(count, total)
                if not verify_only:
                    local.flush()
                    os.fsync(local.fileno())
        require(count == total, "payload_size_mismatch")
