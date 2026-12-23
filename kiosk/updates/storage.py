import hashlib
import json
import os
import re
import stat
import uuid
from pathlib import Path

from kiosk.updates.platform import private_directory, replace_durable


ROOT_ENV = "KIOSK_MANAGED_ROOT"
SLOT_ENV = "KIOSK_MANAGED_SLOT"
TRIAL_ENV = "KIOSK_UPDATE_TRIAL"
RESUME_ENV = "KIOSK_UPDATE_RESUME"
TRUST_ENV = "KIOSK_UPDATE_TRUST"
ENTRY = "Kiosk_v001.exe"
CLI = "Kiosk_v001_cli.exe"
HEX = re.compile(r"[0-9a-f]{32}")
BUILD = re.compile(r"[0-9a-f]{40}")
VERSION = re.compile(r"([0-9]{1,6})\.([0-9]{1,6})\.([0-9]{1,6})-light\.([0-9]{1,6})")
SHA = re.compile(r"[0-9a-f]{64}")
RUNTIME_FOLDERS = ("instance", "kiosk/static/uploads")
REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


class UpdateError(Exception):
    pass


def require(condition, code):
    if not condition:
        raise UpdateError(code)


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def reject_duplicates(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate_json_field")
    return result


def decode(value):
    return json.loads(value, object_pairs_hook=reject_duplicates)


def load(path):
    return decode(path.read_bytes())


def write(path, value):
    name = path.name if len(path.name) <= 40 else "pending"
    pending = path.with_name(f".{name}.{uuid.uuid4().hex}")
    try:
        with pending.open("xb") as stream:
            stream.write(canonical(value) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        replace_durable(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def sync_file(path):
    with path.open("r+b") as stream:
        os.fsync(stream.fileno())


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def safe_node(path):
    info = path.lstat()
    require(not path.is_symlink() and not getattr(info, "st_file_attributes", 0) & REPARSE, "linked_file")
    require(stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode), "special_file")
    return info


def files(path):
    safe_node(path)
    for folder, directories, filenames in os.walk(path, onerror=raise_error):
        for name in sorted(directories):
            safe_node(Path(folder) / name)
        for name in sorted(filenames):
            child = Path(folder) / name
            safe_node(child)
            yield child


def raise_error(error):
    raise error


def version_order(value):
    match = VERSION.fullmatch(value) if isinstance(value, str) else None
    require(match is not None, "invalid_release_version")
    return tuple(map(int, match.groups()))


def valid_id(value, pattern):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


class Installation:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.state = self.root / "store"
        self.active_path = self.state / "active.json"
        self.history = self.state / "update-report.json"
        self.intent = self.state / "update-intent.json"
        self.gate = self.state / "update.lock"
        self.lease = self.state / "runtime.lock"

    def initialize(self):
        try:
            private_directory(self.state)
        except FileExistsError:
            safe_node(self.state)
        for name in ("slots", "requests", "recovery"):
            path = self.state / name
            path.mkdir(exist_ok=True)
            safe_node(path)

    def slot(self, identifier):
        require(valid_id(identifier, HEX), "invalid_slot")
        return self.state / "slots" / identifier

    def request(self, identifier):
        require(valid_id(identifier, HEX), "invalid_request")
        return self.state / "requests" / f"{identifier}.json"

    def active(self):
        value = load(self.active_path)
        require(isinstance(value, dict) and set(value) == {"slot", "version", "build", "schema"}, "invalid_active_record")
        self.slot(value["slot"])
        require(valid_id(value["build"], BUILD), "invalid_build")
        require(type(value["schema"]) is int and value["schema"] > 0, "invalid_schema")
        version_order(value["version"])
        return value

    def commit(self, release):
        write(self.active_path, release)

    def data(self, identifier):
        return self.slot(identifier) / "data"

    def program(self, identifier):
        return self.slot(identifier) / "program"

    def environment(self, identifier, **extra):
        env = {key: value for key, value in os.environ.items()
               if key not in (ROOT_ENV, SLOT_ENV, TRIAL_ENV, RESUME_ENV, "PYINSTALLER_RESET_ENVIRONMENT")
               and not key.startswith("_PYI_")}
        env.update({ROOT_ENV: str(self.root), SLOT_ENV: identifier, **extra})
        return env
