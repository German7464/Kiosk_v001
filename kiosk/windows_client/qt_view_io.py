import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit


def local_origin(kind, address):
    if not isinstance(address, str) or not address.isascii() or any(ord(char) <= 32 or char == "\\" for char in address):
        raise ValueError("invalid_view_address")
    url = urlsplit(address)
    if (url.scheme != "http" or not url.port or url.netloc != f"{url.hostname}:{url.port}"
            or kind not in {"launcher", "editor", "playback"}):
        raise ValueError("invalid_view_origin")
    if kind == "editor":
        if not re.fullmatch(r"m-[0-9a-f]{32}\.localhost", url.hostname):
            raise ValueError("invalid_editor_origin")
    elif url.hostname != "127.0.0.1":
        raise ValueError("invalid_loopback_origin")
    return "http://" + url.netloc


def validate(options):
    local_origin(options["kind"], options["url"])
    if options["language"] not in {"ru", "de", "en"} or type(options["software"]) is not bool:
        raise ValueError("invalid_view_options")
    path = Path(options["profile"])
    if not path.is_absolute() or ".." in path.parts or path.anchor.startswith("\\\\"):
        raise ValueError("invalid_view_path")
    return options


def configure_engine(software):
    for name in ("QTWEBENGINE_REMOTE_DEBUGGING", "QTWEBENGINE_DISABLE_SANDBOX",
                 "QTWEBENGINE_CHROMIUM_FLAGS", "QTWEBENGINE_PROCESS_PATH",
                 "QTWEBENGINE_RESOURCES_PATH", "QTWEBENGINE_LOCALES_PATH", "QTWEBENGINE_DICTIONARIES_PATH",
                 "QTWEBENGINE_USER_DATA_DIR", "QTWEBENGINE_CONFIG", "QT_OPENGL", "QSG_RHI_BACKEND"):
        os.environ.pop(name, None)
    if software:
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu"
        os.environ["QT_OPENGL"] = "software"


def pipe(index):
    import ctypes
    import msvcrt
    from ctypes import wintypes

    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.GetStdHandle.argtypes = [wintypes.DWORD]
    api.GetStdHandle.restype = wintypes.HANDLE
    api.GetFileType.argtypes = [wintypes.HANDLE]
    api.GetFileType.restype = wintypes.DWORD
    handle = api.GetStdHandle(index)
    if not handle or api.GetFileType(handle) != 3:
        raise OSError("pipe_required")
    flags = os.O_BINARY | (os.O_RDONLY if index == -10 else os.O_WRONLY)
    return msvcrt.open_osfhandle(handle, flags)


class Channel:
    def __init__(self):
        self.input = pipe(-10)
        self.output = pipe(-11)
        self.buffer = b""

    def read(self):
        while b"\n" not in self.buffer:
            block = os.read(self.input, 4096)
            if not block or len(self.buffer) > 32768:
                raise EOFError
            self.buffer += block
        line, _, self.buffer = self.buffer.partition(b"\n")
        data = json.loads(line.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("message_required")
        return data

    def send(self, event, **fields):
        line = json.dumps(dict(event=event, **fields), separators=(",", ":")).encode("ascii") + b"\n"
        while line:
            line = line[os.write(self.output, line):]
