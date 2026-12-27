import hashlib
import socket
from ipaddress import IPv4Address

from kiosk.updates.storage import UpdateError, canonical, load, require, safe_node, write

from .installation import ROLES


def checked(value):
    require(isinstance(value, dict) and value.get("role") in ROLES, "invalid_mode")
    require(value.get("language", "ru") in ("ru", "de", "en"), "invalid_mode")
    require(isinstance(value.get("name", ""), str), "invalid_mode")
    delay = value.get("playback_delay", 10)
    require(type(delay) is int and 3 <= delay <= 300, "invalid_mode")
    if "host" in value or "port" in value:
        port = value.get("port")
        require(type(port) is int and 1 <= port <= 65535, "invalid_address")
        host = value.get("host")
        require(isinstance(host, str) and 0 < len(host) <= 253 and host.strip() == host, "invalid_address")
        if value["role"] in ("server", "combined"):
            ip = IPv4Address(host)
            require(not (ip.is_multicast or ip.is_unspecified or ip.is_reserved), "invalid_address")
    return value


def fingerprint(data):
    return hashlib.sha256(canonical(data)).hexdigest()


def read_settings(path):
    backup = path.with_name("screen.valid.json")
    stamp = path.with_name("screen.valid.sha256")
    if not any(item.exists() for item in (path, backup, stamp)):
        return {}
    try:
        require(safe_node(path).st_size <= 8192, "invalid_mode")
        data = checked(load(path))
        if stamp.exists():
            require(safe_node(stamp).st_size < 128 and fingerprint(data) == load(stamp), "invalid_mode")
        return data
    except (ValueError, RecursionError, UpdateError, OSError):
        require(safe_node(backup).st_size <= 8192 and safe_node(stamp).st_size < 128, "recovery_required")
        data = checked(load(backup))
        require(fingerprint(data) == load(stamp), "recovery_required")
        write(path, data)
        return data


def save_settings(path, value):
    checked(value)
    allowed = {"name", "language", "role", "host", "port", "browser", "playback_delay"}
    data = {key: value[key] for key in allowed if key in value}
    require("host" in data and "port" in data, "invalid_address")
    backup = path.with_name("screen.valid.json")
    stamp = path.with_name("screen.valid.sha256")
    initial = not any(item.exists() for item in (path, backup, stamp))
    if initial:
        write(path, data)
    write(backup, data)
    write(stamp, fingerprint(data))
    if not initial:
        write(path, data)


def proposed_port(host, port=5443):
    with socket.socket() as test:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            test.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            test.bind((host, port))
        except OSError:
            test.bind((host, 0))
        return test.getsockname()[1]
