import hashlib
import json
import os
import re
from pathlib import Path


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def allowed(name):
    if not re.fullmatch(r"[a-zA-Z0-9._/-]+", name):
        return False
    if any(not part or part.startswith(".") or part.endswith(".") or part.lower() in {
        "uploads", "__pycache__", "instance", "private", "secrets", "logs", "local", "tmp"
    } or os.path.isreserved(part) for part in name.split("/")):
        return False
    if name in {"screen_axis.py", "tools/dev/launch.py"}:
        return True
    if not name.startswith("kiosk/"):
        return False
    suffix = Path(name).suffix.lower()
    return (suffix == ".py" or name.startswith("kiosk/static/") and suffix in {
        ".css", ".js", ".svg", ".png", ".jpg", ".jpeg", ".ico", ".woff2", ".webp", ".license", ".txt"
    } or name.startswith("kiosk/templates/") and suffix == ".html"
            or name.startswith("kiosk/translations/") and suffix == ".json"
            or name == "kiosk/features/training/three_notes.mp3")


def checksum(data):
    return hashlib.sha256(data).hexdigest()


def inventory(root):
    result = {}
    for path in [root / "screen_axis.py", root / "tools/dev/launch.py", *(root / "kiosk").rglob("*")]:
        name = path.relative_to(root).as_posix()
        if allowed(name) and path.is_file():
            require(path.resolve() == path.absolute(), "Linked source")
            data = path.read_bytes()
            if name.endswith(".py"):
                compile(data, name, "exec")
            if name.endswith(".json"):
                json.loads(data)
            result[name] = checksum(data)
    require({"screen_axis.py", "tools/dev/launch.py", "kiosk/app.py"} <= result.keys(), "Incomplete checkout")
    return result


def checked(root, name):
    require(allowed(name), "Invalid source path")
    path = root / name
    require(path.resolve() == path.absolute() and not path.is_symlink() and not path.is_junction(), "Linked path")
    return path


def read(path, default=None):
    return json.loads(path.read_bytes()) if path.exists() else default


def save(path, value):
    import tempfile
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(json.dumps(value, sort_keys=True).encode())
    Path(temp.name).replace(path)


def plan(root, old, pending, desired, full):
    known = old | pending
    send, remove = [], []
    for name in sorted(known.keys() | desired.keys()):
        path = checked(root, name)
        actual = checksum(path.read_bytes()) if path.exists() else None
        require(actual is None or name in known, "Unknown file collision: " + name)
        if name not in desired:
            require(actual in {None, old.get(name), pending.get(name)}, "Unknown replacement: " + name)
            if actual:
                remove.append(name)
        elif full or actual != desired[name]:
            send.append(name)
    return send, remove


def live_assets(paths):
    return bool(paths) and all(re.fullmatch(
        r"kiosk/(templates/(admin_\w+|content_panel)\.html|static/(css|js)/(admin_\w+|content_panel|post_editor)\.(css|js))",
        name) for name in paths)
