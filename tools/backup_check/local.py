import base64
import ctypes
import hashlib
import os
import re
import stat
import subprocess
import sys
import tempfile
import threading
import winreg
from pathlib import Path

NAMES = {"A": "ScreenAxis-Android.p12", "W": "ScreenAxis-Windows-14.pfx"}
HELPER = "ScreenAxisReader.exe"
PROGRAM = "ScreenAxisBackupCheck.exe"
GUIDE = "START-RU.txt"
NOTICE = "LICENSES.txt"
UNSAFE = 0x400 | 0x1000 | 0x40000 | 0x80000 | 0x100000 | 0x400000


def require(ok):
    if not ok:
        raise ValueError


def local(path, directory=True):
    path = Path(path)
    require(re.fullmatch(r"[a-zA-Z]:\\", path.anchor) and ":" not in str(path)[2:])
    require(ctypes.windll.kernel32.GetDriveTypeW(path.anchor) in (2, 3))
    for name, value in os.environ.items():
        if value and name.lower().startswith("onedrive"):
            require(not path.is_relative_to(Path(value)))
    for item in [*reversed(path.parents), path]:
        require(item.name not in ("..", ".") and not item.name.endswith((" ", ".")))
        require(not item.name.lower().startswith("onedrive") and item.name.lower() not in
                {"dropbox", "iclouddrive", "google drive", "yandexdisk", "яндекс.диск"})
        info = item.lstat()
        require(not info.st_file_attributes & UNSAFE)
        if item != path or directory:
            require(stat.S_ISDIR(info.st_mode))
        else:
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    return path


def sources(root, roles, stop):
    wanted = {NAMES[role].lower(): role for role in roles}
    result = {role: [] for role in roles}
    pending, skipped = [local(root)], False
    while pending:
        if stop.is_set():
            raise InterruptedError
        try:
            with os.scandir(local(pending.pop())) as entries:
                for entry in entries:
                    if stop.is_set():
                        raise InterruptedError
                    try:
                        attr = entry.stat(follow_symlinks=False).st_file_attributes
                        if attr & UNSAFE:
                            continue
                        if attr & stat.FILE_ATTRIBUTE_DIRECTORY:
                            if entry.name.lower() not in ("$recycle.bin", "system volume information"):
                                pending.append(Path(entry.path))
                        elif entry.name.lower() in wanted:
                            role = wanted[entry.name.lower()]
                            result[role].append(local(entry.path, False))
                    except (ValueError, OSError):
                        skipped = True
        except InterruptedError:
            raise
        except (ValueError, OSError):
            skipped = True
    return result, skipped


def location():
    return Path(sys.executable).parent


def probe(directory):
    with tempfile.NamedTemporaryFile(dir=local(directory)) as stream:
        stream.write(b"ok")
        stream.flush()


def sha(path):
    with local(path, False).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(build, directory):
    helper = local(Path(sys._MEIPASS) / HELPER, False)
    require(sha(helper) == build["reader"])
    require(sha(directory / GUIDE) == build["guide"] and sha(directory / NOTICE) == build["notice"])
    checksum = local(directory / "SHA256SUMS.txt", False)
    require(checksum.stat().st_size < 1024)
    require(checksum.read_text("ascii").splitlines() ==
            [sha(directory / name) + "  " + name for name in (PROGRAM, GUIDE, NOTICE)])
    return helper


def preflight(build):
    version = sys.getwindowsversion()
    require(version.major == 10 and version.product_type == 1 and sys.maxsize > 2**32)
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full") as key:
        require(winreg.QueryValueEx(key, "Release")[0] >= 528040)
    require(len(sys.argv) == 1 and Path(sys.executable).name == PROGRAM)
    verify(build, location())


class Reader:
    def __init__(self, build):
        self.build = build
        self.process = None
        self.stopped = threading.Event()

    def start(self):
        if self.process is not None:
            require(self.process.poll() is None)
            return
        helper = verify(self.build, location())
        require(not self.stopped.is_set())
        self.process = subprocess.Popen([helper], cwd=helper.parent, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        if self.stopped.is_set():
            self.close()
            raise InterruptedError
        require(self.read() == "READY")

    def read(self):
        response = self.process.stdout.readline(1024)
        require(response.endswith(b"\n"))
        return response.decode("ascii").rstrip("\r\n")

    def send(self, command):
        self.process.stdin.write(command.encode("ascii") + b"\n")
        self.process.stdin.flush()

    def load(self, role, path):
        self.start()
        self.drop(role)
        local(path, False)
        require(path.suffix.lower() == Path(NAMES[role]).suffix)
        self.send(role + " " + base64.b64encode(str(path).encode()).decode("ascii"))
        reply = self.read().split()
        if reply == [role, "INVALID"]:
            raise ValueError
        require(len(reply) == 4 and reply[:2] == [role, "LOADED"] and reply[2].isdecimal())
        require(reply[3] in (("MATCH", "OTHER") if self.build["pins"][role]["file"] else ("UNKNOWN",)))
        size = int(reply[2])
        require(0 < size < 4194304)
        return size, reply[3]

    def drop(self, role):
        self.send("DROP " + role)
        require(self.read() == role + " DROPPED")

    def check(self, selected, notify):
        verify(self.build, location())
        require(selected in ("A", "W", "AW"))
        self.send("CHECK " + selected)
        response = self.read()
        if response == "CANCELLED":
            raise InterruptedError
        require(response == "CHECKING")
        notify("checking", None)
        for role in selected:
            line = self.read()
            require(line.startswith(role + " "))
            if role != selected[-1]:
                notify("result", (role, line))
        require(self.read() == "DONE" and self.process.wait(timeout=5) == 0)
        notify("result", (role, line))

    def close(self):
        self.stopped.set()
        process = self.process
        if process is not None:
            if process.poll() is None:
                try:
                    self.send("CANCEL")
                    process.wait(timeout=1)
                except (OSError, ValueError, subprocess.TimeoutExpired):
                    if process.poll() is None:
                        process.kill()
                    process.wait(timeout=4)
            process.stdin.close()
            process.stdout.close()
