import ctypes
import hashlib
import os
import re
import shutil
import stat
import tempfile
import time
from contextlib import contextmanager, suppress
from pathlib import Path
from uuid import uuid4

from kiosk.updates.platform import launcher_process, private_directory, running_programs
from kiosk.updates.storage import HEX, SHA, digest, files, load, require, safe_node, valid_id, version_order, write

from .installation import ROLES, install


UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
RECORD = r"Software\ScreenAxis\Installations"
PROGRAM = "ScreenAxis.exe"
OWNER = "windows-install.json"
DATA = "ScreenAxisData"
PRESET = "first-run.json"
TRUST = "_internal/display-lab/update-trust.json"
RELEASE = "_internal/display-lab/lab.json"


def product_id(release):
    return "ScreenAxis" if release else "ScreenAxisLab"


def product_name(release):
    return "SCREEN AXIS" if release else "SCREEN AXIS LAB"


def registry_value(key, name):
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, access=winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as handle:
            value, kind = winreg.QueryValueEx(handle, name)
            require(kind == winreg.REG_SZ and bool(value), "invalid_installation")
            return value
    except FileNotFoundError:
        return None


def registered(release):
    value = registry_value(UNINSTALL + "\\" + product_id(release) + "_is1", "InstallLocation")
    return Path(value) if value else None


def previous(release):
    last = registry_value(RECORD, product_id(release))
    return Path(last) if last else None


def uninstaller(root, release):
    require(registered(release) == root, "invalid_installation")
    command = registry_value(UNINSTALL + "\\" + product_id(release) + "_is1", "UninstallString")
    require(command and command.count('"') in (0, 2), "invalid_installation")
    program = Path(command.strip('"'))
    require(program.parent == root and re.fullmatch(r"unins[0-9]{3,}\.exe", program.name, re.I)
            and program.resolve() == program and safe_node(program).st_nlink == 1, "invalid_installation")
    return program


def checked_root(root):
    root = Path(root)
    require(root.is_absolute() and len(root.parts) >= 2 and not root.drive.startswith("\\")
            and all(part not in (".", "..") and part.rstrip(". ") == part and not os.path.isreserved(part)
                    and part.casefold() not in ("screenaxisdata", "_internal") for part in root.parts[1:])
            and root.resolve() == root
            and root.parent.is_dir(), "fresh_folder_required")
    for item in reversed([root, *root.parents]):
        if os.path.lexists(item):
            require(stat.S_ISDIR(safe_node(item).st_mode), "fresh_folder_required")
        if item != root:
            require(not (item / OWNER).exists() and not (item / PRESET).exists(), "fresh_folder_required")
    return root


def read_record(path):
    info = safe_node(path)
    require(info.st_size <= 4096 and info.st_nlink == 1, "invalid_installation")
    record = load(path)
    require(isinstance(record, dict), "invalid_installation")
    return record


def check_record(root, release, *, retained=False):
    safe_node(root / DATA)
    record = read_record(root / DATA / OWNER)
    require(record.keys() == {"product", "root", "id", "trust", "version", "role", "language", "payload", "program"}
            and record["product"] == product_id(release) and record["root"] == str(root)
            and valid_id(record["id"], HEX) and valid_id(record["trust"], SHA)
            and valid_id(record["program"], SHA) and valid_id(record["payload"], SHA)
            and record["role"] in ROLES[:3] and record["language"] in ("ru", "de", "en"), "invalid_installation")
    version_order(record["version"])
    if not retained or os.path.lexists(root / OWNER):
        require(record == read_record(root / OWNER) and registered(release) == root, "invalid_installation")
    return record


def ensure_tree(path):
    for item in files(path):
        require(item.stat().st_nlink == 1, "linked_file")


def installation_type(root, release):
    checked_root(root)
    current = registered(release)
    require(not current or current == root, "other_installation")
    if current:
        require((root / DATA).resolve() == root / DATA, "invalid_installation")
        check_record(root, release, retained=True)
        return "repair"
    if not root.exists() or not any(root.iterdir()):
        return "new"
    if os.path.lexists(root / DATA):
        safe_node(root / DATA)
        if os.path.lexists(root / DATA / OWNER):
            check_record(root, release, retained=True)
            require(not os.path.lexists(root / OWNER) and not os.path.lexists(root / PROGRAM)
                    and not os.path.lexists(root / "_internal"), "invalid_installation")
            return "restore"
    require(all(os.path.lexists(root / name) for name in (PROGRAM, TRUST, RELEASE, PRESET))
            and not os.path.lexists(root / OWNER), "fresh_folder_required")
    preset = read_record(root / PRESET)
    require(preset.keys() == {"language", "role"} and preset["role"] in ROLES[:3]
            and preset["language"] in ("ru", "de", "en"), "fresh_folder_required")
    return "legacy"


def maintenance_name(release):
    return "Local\\" + product_id(release) + "_Maintenance"


def maintenance_active(root):
    if os.name != "nt" or not (root / OWNER).is_file():
        return False
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    check = kernel.OpenMutexW
    check.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
    check.restype = wintypes.HANDLE
    release = read_record(root / OWNER).get("product") == product_id(True)
    handle = check(0x100000, False, maintenance_name(release))
    if handle:
        kernel.CloseHandle(wintypes.HANDLE(handle))
        return True
    return False


@contextmanager
def maintenance(release):
    from kiosk.launcher.windows import close_handle, create_mutex

    ctypes.set_last_error(0)
    handle = create_mutex(None, False, maintenance_name(release))
    require(handle, "in_use")
    try:
        require(ctypes.get_last_error() != 183, "in_use")
        yield
    finally:
        close_handle(handle)


def programs(root):
    folders = [root]
    slots = root / DATA / "runtime"
    if slots.is_dir():
        require(slots.resolve() == slots, "linked_file")
        safe_node(slots)
        for slot in slots.iterdir():
            if valid_id(slot.name, HEX):
                safe_node(slot)
                folders.append(slot / "program")
    for folder in folders:
        for path in (folder / PROGRAM, folder / "_internal/PySide6/QtWebEngineProcess.exe"):
            require(path.resolve() == path, "linked_file")
            yield path


def stop_installation(root, *, notify=True, timeout=16):
    from kiosk.launcher.windows import MAINTENANCE_MESSAGE, find_window, installation_id, post_message

    targets = list(programs(root))
    active = running_programs(targets) - {os.getpid()}
    if not active:
        return
    window = find_window("KioskLauncher_Display_" + installation_id(root), None)
    if notify and window:
        post_message(window, MAINTENANCE_MESSAGE, 0, 0)
    deadline = time.monotonic() + timeout
    while active and time.monotonic() < deadline:
        time.sleep(0.25)
        active = running_programs(targets) - {os.getpid()}
    require(not active, "in_use")


def fingerprint(payload):
    result = hashlib.sha256()
    for path in sorted(files(payload)):
        if path not in (payload / OWNER, payload / PRESET):
            result.update(path.relative_to(payload).as_posix().encode("utf-8") + b"\0" + bytes.fromhex(digest(path)))
    return result.hexdigest()


def prepare_record(root, payload, release, kind):
    trust = digest(payload / TRUST)
    signature = fingerprint(payload)
    version = load(payload / RELEASE)["version"]
    preset = read_record(payload / PRESET)
    identifier = uuid4().hex
    if kind in ("restore", "repair"):
        old = check_record(root, release, retained=True)
        require(old["trust"] == trust and old["version"] == version and old["payload"] == signature, "different_kit")
        identifier = old["id"]
        preset = {key: old[key] for key in ("role", "language")}
    if kind == "legacy":
        ensure_tree(root / "_internal")
        require(all((root / path.relative_to(payload)).is_file() and
                    digest(root / path.relative_to(payload)) == digest(path)
                    for path in files(payload) if path != payload / PRESET), "different_kit")
        preset = read_record(root / PRESET)
    if kind != "new":
        for name in (OWNER, PRESET, PROGRAM):
            if os.path.lexists(root / name):
                require(safe_node(root / name).st_nlink == 1, "linked_file")
        if os.path.lexists(root / "_internal"):
            ensure_tree(root / "_internal")
        if os.path.lexists(root / PRESET):
            require(read_record(root / PRESET) == preset, "invalid_installation")
        write(payload / PRESET, preset)
    return dict(preset, root=str(root), product=product_id(release), id=identifier, trust=trust, version=version,
                payload=signature, program=digest(payload / PROGRAM))


def setup_environment():
    return dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")


def integrate(assets, root, role, language, kind, shortcut, progress, commit):
    release = (assets / "release").is_file()
    require(role in ROLES[:3], "unknown_role")
    with maintenance(release), tempfile.TemporaryDirectory() as work:
        stage = Path(work)
        payload = stage / "payload"
        require(installation_type(root, release) == kind, "invalid_installation")
        install(assets, payload, role, language, progress=progress)
        required = sum(path.stat().st_size for path in files(payload))
        require(shutil.disk_usage(root.parent).free >= required + 64 * 1024**2, "insufficient_disk_space")
        helper = stage / "WindowsSetup.exe"
        shutil.copyfile(assets / helper.name, helper)
        require(digest(helper) == digest(assets / helper.name), "damaged_runtime")
        record = prepare_record(root, payload, release, kind)
        write(payload / OWNER, record)
        commit()
        if kind in ("legacy", "repair"):
            stop_installation(root, notify=kind == "repair")
        require(installation_type(root, release) == kind, "invalid_installation")
        folder_created = not root.exists()
        data = root / DATA
        data_created = not data.exists()
        if folder_created:
            private_directory(root)
        try:
            if data_created:
                private_directory(data)
            if kind in ("new", "legacy"):
                require(not os.path.lexists(data / OWNER), "invalid_installation")
                write(data / OWNER, record)
            command = [str(helper), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-",
                       "/LANG=" + language, "/DIR=" + str(root), "/TASKS=" + ("desktopicon" if shortcut else "")]
            code = launcher_process(command, cwd=stage, env=setup_environment()).wait()
            require(code == 0, "cancelled" if code in (2, 5) else "failed")
            require(check_record(root, release) == record and uninstaller(root, release).is_file(), "invalid_installation")
        except Exception:
            if not (root / PROGRAM).exists() or kind == "legacy" and not (root / OWNER).exists():
                if kind in ("new", "legacy") and (data / OWNER).is_file() and read_record(data / OWNER) == record:
                    (data / OWNER).unlink()
                with suppress(OSError):
                    if data_created:
                        data.rmdir()
                    if folder_created:
                        root.rmdir()
            raise
    return root / PROGRAM
