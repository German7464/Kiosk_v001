import os
import secrets
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4
from zipfile import ZIP_STORED, BadZipFile, ZipFile

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

from kiosk.updates.data import data_files, database_path, inspect_media, sqlite_backup
from kiosk.updates.device_schema import validate_devices
from kiosk.updates.operations import administrator
from kiosk.updates.package import SUFFIX, ensure_space, trust_keys
from kiosk.updates.page_install import page_state, read_release
from kiosk.updates.platform import file_lock
from kiosk.updates.storage import UpdateError, canonical, decode, require, safe_node

from .protocol import binary, encode


MAGIC = b"SCREENAXIS-BACKUP-1\n"
BLOCK = 1024**2
LIMIT = 32 * 1024**3
MAX_FILES = 100000


def derive(password, salt):
    require(isinstance(password, str) and 12 <= len(password) <= 1024, "invalid_backup_password")
    return Argon2id(salt=salt, length=64, iterations=3, lanes=4, memory_cost=65536).derive(password.encode("utf-8"))


def authority(metadata, key):
    protected = binary(metadata["authority"])
    return decode(AESGCM(key[32:]).decrypt(protected[:12], protected[12:], MAGIC))


class EncryptedWriter:
    def __init__(self, stream, salt, key):
        self.stream = stream
        nonce = secrets.token_bytes(12)
        header = MAGIC + salt + nonce
        stream.write(header)
        self.context = Cipher(algorithms.AES(key[:32]), modes.GCM(nonce)).encryptor()
        self.context.authenticate_additional_data(header)
        self.size = 0

    def write(self, data):
        self.size += len(data)
        require(self.size <= LIMIT, "backup_too_large")
        self.stream.write(self.context.update(data))
        return len(data)

    def flush(self):
        self.stream.flush()

    def finish(self):
        self.stream.write(self.context.finalize())
        self.stream.write(self.context.tag)
        self.stream.flush()
        os.fsync(self.stream.fileno())


@contextmanager
def open_backup(path, scratch, *, password=None, expected_key=None, cancelled=lambda: None):
    path = Path(path)
    header_size = len(MAGIC) + 28
    size = safe_node(path).st_size - header_size - 16
    require(0 < size <= LIMIT, "invalid_backup")
    ensure_space(scratch, size + 8 * BLOCK)
    try:
        with path.open("rb") as source, tempfile.TemporaryFile(dir=scratch) as staged:
            header = source.read(header_size)
            require(len(header) == header_size and header.startswith(MAGIC), "invalid_backup")
            key = expected_key if expected_key is not None else derive(password, header[-28:-12])
            decoder = Cipher(algorithms.AES(key[:32]), modes.GCM(header[-12:])).decryptor()
            decoder.authenticate_additional_data(header)
            while size:
                cancelled()
                chunk = source.read(min(BLOCK, size))
                require(chunk, "invalid_backup")
                staged.write(decoder.update(chunk))
                size -= len(chunk)
            tag = source.read(17)
            require(len(tag) == 16, "invalid_backup")
            staged.write(decoder.finalize_with_tag(tag))
            staged.seek(0)
            with ZipFile(staged) as archive:
                names = archive.namelist()
                require(1 < len(names) <= MAX_FILES and len(set(name.casefold() for name in names)) == len(names)
                        and all(file.compress_type == ZIP_STORED and file.file_size == file.compress_size
                                for file in archive.infolist())
                        and archive.getinfo("site.json").file_size < 65536, "invalid_backup")
                metadata = decode(archive.read("site.json"))
                keys = authority(metadata, key)
                yield archive, metadata, keys
    except (InvalidTag, BadZipFile, ValueError, KeyError, TypeError, RecursionError):
        raise UpdateError("invalid_backup") from None


def snapshot_files(site, staged, cancelled):
    installation = site.installation
    active = installation.active()
    require(active["schema"] == 2 and not installation.intent.exists(), "recovery_required")
    data = installation.data(active["slot"])
    validate_devices(data)
    inspect_media(data)
    sqlite_backup(database_path(data), staged, cancelled)
    resources = {"data/instance/kiosk.sqlite": staged}
    for name, file in data_files(data):
        if name.startswith(("instance/uploads/", "kiosk/static/uploads/")):
            resources["data/" + name] = file
    pages = page_state(installation)
    for selected in ("current", "previous"):
        identity = pages[selected]
        if identity:
            read_release(installation, active, identity, site.app)
            name = "pages/" + identity + SUFFIX
            resources[name] = installation.state / name
    metadata = {"created": int(time.time()), "release": active, "pages": pages,
                "release_keys": sorted(trust_keys(installation))}
    return metadata, resources


def write_backup(site, folder, salt, key, *, cancelled=lambda: None):
    installation = site.installation
    folder = Path(folder).absolute()
    require(folder.resolve(strict=True) == folder and folder.is_dir() and not folder.is_relative_to(installation.root),
            "external_backup_required")
    target = folder / (time.strftime("ScreenAxis-%Y%m%d-%H%M%S-") + uuid4().hex + ".axis-backup")
    pending = target.with_suffix(".partial")
    with file_lock(installation.gate), tempfile.TemporaryDirectory(dir=installation.state) as local:
        local = Path(local)
        metadata, files = snapshot_files(site, local / "copy.sqlite", cancelled)
        size = sum(safe_node(path).st_size for path in files.values())
        require(size <= LIMIT and len(files) < MAX_FILES, "backup_too_large")
        ensure_space(folder, size + 64 * BLOCK)
        nonce = secrets.token_bytes(12)
        authority = canonical(site.server._site.record)
        metadata["authority"] = encode(nonce + AESGCM(key[32:]).encrypt(nonce, authority, MAGIC))
        try:
            with pending.open("xb") as stream:
                writer = EncryptedWriter(stream, salt, key)
                with ZipFile(writer, "w", compression=ZIP_STORED, allowZip64=True) as archive:
                    archive.writestr("site.json", canonical(metadata))
                    for name, path in files.items():
                        cancelled()
                        with path.open("rb") as source, archive.open(name, "w", force_zip64=True) as destination:
                            while chunk := source.read(BLOCK):
                                cancelled()
                                destination.write(chunk)
                writer.finish()
            with open_backup(pending, local, expected_key=key, cancelled=cancelled) as (archive, state, keys):
                require(state == metadata and canonical(keys) == authority, "backup_verification_failed")
                for member in archive.infolist():
                    with archive.open(member) as stream:
                        while stream.read(BLOCK):
                            cancelled()
            cancelled()
            pending.rename(target)
        finally:
            pending.unlink(missing_ok=True)
    return target


def authorize(site, username, password):
    installation = site.installation
    administrator(installation.data(installation.active()["slot"]), username, password)
    with site.app.app_context():
        site.server._checked_database()


def create_backup(site, folder, passphrase, *, username, password, cancelled=lambda: None):
    authorize(site, username, password)
    require(passphrase != password, "separate_backup_password_required")
    salt = secrets.token_bytes(16)
    return write_backup(site, folder, salt, derive(passphrase, salt), cancelled=cancelled)
