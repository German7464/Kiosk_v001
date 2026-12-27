import ctypes
import hashlib
import ipaddress
import re
import msvcrt
import os
import subprocess
import sys
import winreg
from ctypes import wintypes as wt
from pathlib import Path

from kiosk.config import Config
from kiosk.core.branding import PRODUCT_NAME, WINDOWS_ICON
from kiosk.updates.storage import load


user = ctypes.WinDLL("user32", use_last_error=True)
kernel = ctypes.WinDLL("kernel32", use_last_error=True)
shell = ctypes.WinDLL("shell32", use_last_error=True)
RESULT = ctypes.c_ssize_t
WindowProc = ctypes.WINFUNCTYPE(RESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
EnumProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def api(library, name, result, *arguments):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = arguments
    return function


def ipv4_interfaces():
    class Address(ctypes.Structure):
        _fields_ = [("address", wt.DWORD), ("index", wt.DWORD), ("mask", wt.DWORD),
                    ("broadcast", wt.DWORD), ("reassembly", wt.DWORD),
                    ("unused", wt.USHORT), ("flags", wt.USHORT)]

    query = api(ctypes.WinDLL("iphlpapi"), "GetIpAddrTable", wt.DWORD,
                wt.LPVOID, ctypes.POINTER(wt.ULONG), wt.BOOL)
    size = wt.ULONG()
    query(None, ctypes.byref(size), False)
    for _ in range(3):
        buffer = ctypes.create_string_buffer(size.value)
        status = query(buffer, ctypes.byref(size), False)
        if status != 122:
            break
    if status:
        raise ctypes.WinError(status)
    count = wt.DWORD.from_buffer(buffer).value
    rows = (Address * count).from_buffer(buffer, ctypes.sizeof(wt.DWORD))
    addresses = {ipaddress.IPv4Address(row.address.to_bytes(4, "little")): row.index for row in rows}
    return {str(address): addresses[address] for address in sorted(addresses)
            if not (address.is_loopback or address.is_unspecified or address.is_multicast or address.is_link_local)}


def local_ipv4_addresses():
    return list(ipv4_interfaces())


def local_networks():
    interfaces = ipv4_interfaces()
    helper = ctypes.WinDLL("iphlpapi")
    pointer = ctypes.POINTER(ctypes.c_uint64)
    identify = api(helper, "ConvertInterfaceIndexToLuid", wt.DWORD, wt.DWORD, pointer)
    resolve = api(helper, "ConvertInterfaceLuidToAlias", wt.DWORD, pointer, wt.LPWSTR, ctypes.c_size_t)
    labels = {}
    for host, index in interfaces.items():
        alias = ctypes.create_unicode_buffer(257)
        luid = ctypes.c_uint64()
        if not identify(index, ctypes.byref(luid)) and not resolve(ctypes.byref(luid), alias, len(alias)) and alias.value:
            labels[host] = f"{alias.value} · {host}"
        else:
            labels[host] = host
    return labels


get_std_handle = api(kernel, "GetStdHandle", wt.HANDLE, wt.DWORD)
close_handle = api(kernel, "CloseHandle", wt.BOOL, wt.HANDLE)
get_current_process = api(kernel, "GetCurrentProcess", wt.HANDLE)
duplicate_handle = api(
    kernel, "DuplicateHandle", wt.BOOL, wt.HANDLE, wt.HANDLE, wt.HANDLE,
    ctypes.POINTER(wt.HANDLE), wt.DWORD, wt.BOOL, wt.DWORD,
)
get_module = api(kernel, "GetModuleHandleW", wt.HMODULE, wt.LPCWSTR)
set_dll_directory = api(kernel, "SetDllDirectoryW", wt.BOOL, wt.LPCWSTR)
create_mutex = api(kernel, "CreateMutexW", wt.HANDLE, wt.LPVOID, wt.BOOL, wt.LPCWSTR)
find_window = api(user, "FindWindowW", wt.HWND, wt.LPCWSTR, wt.LPCWSTR)
post_message = api(user, "PostMessageW", wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
default_window_proc = api(user, "DefWindowProcW", RESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
destroy_window = api(user, "DestroyWindow", wt.BOOL, wt.HWND)
foreground = api(user, "SetForegroundWindow", wt.BOOL, wt.HWND)
is_visible = api(user, "IsWindowVisible", wt.BOOL, wt.HWND)
window_pid = api(user, "GetWindowThreadProcessId", wt.DWORD, wt.HWND, ctypes.POINTER(wt.DWORD))

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
TRAY_MESSAGE = 0x8001
SHOW_MESSAGE = 0x8002
MAINTENANCE_MESSAGE = 0x8003


def inherited_stream(stream_id, mode, buffering=-1):
    process = get_current_process()
    copy = wt.HANDLE()
    if not duplicate_handle(process, get_std_handle(stream_id), process, ctypes.byref(copy), 0, False, 2):
        raise ctypes.WinError(ctypes.get_last_error())
    fd = msvcrt.open_osfhandle(copy.value, os.O_BINARY | (os.O_RDONLY if mode == "rb" else os.O_WRONLY))
    if mode == "rb":
        return os.fdopen(fd, mode, buffering=buffering)
    return os.fdopen(fd, mode, encoding="utf-8")


def attach_cli_console():
    if sys.stdin is not None and sys.stdout is not None and sys.stderr is not None:
        return
    api(kernel, "AttachConsole", wt.BOOL, wt.DWORD)(-1)
    for name, stream_id, mode, device in (
        ("stdin", -10, "rb", "CONIN$"), ("stdout", -11, "w", "CONOUT$"), ("stderr", -12, "w", "CONOUT$")
    ):
        if getattr(sys, name) is not None:
            continue
        try:
            stream = inherited_stream(stream_id, mode)
            if mode == "rb":
                import io

                stream = io.TextIOWrapper(stream, encoding="utf-8")
        except OSError:
            try:
                stream = open(device, "r" if mode == "rb" else "w", encoding="utf-8")
            except OSError:
                stream = open(os.devnull, "r" if mode == "rb" else "w", encoding="utf-8")
        setattr(sys, name, stream)


def installation_id(directory):
    return hashlib.sha256(os.fsencode(os.path.normcase(str(directory.resolve())))).hexdigest()[:20]


def lock_instance(identity):
    ctypes.set_last_error(0)
    handle = create_mutex(None, False, "Local\\Kiosk_v001_" + identity)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:
        close_handle(handle)
        hwnd = find_window("KioskLauncher_" + identity, None)
        if hwnd:
            post_message(hwnd, SHOW_MESSAGE, 0, 0)
        return None
    return handle


def startup_name(identity):
    if Config.INSTALL_DIR is not None and identity == installation_id(Config.INSTALL_DIR):
        registration = Config.INSTALL_DIR / "store/startup.json"
        if registration.exists():
            saved = load(registration)["identity"]
            if re.fullmatch(r"[a-f0-9]{20}", saved):
                identity = saved
    return "Kiosk_v001_" + identity


def startup_command(directory=None, *, executable=None, background=False):
    executable = executable or (directory / "Kiosk_v001.exe" if directory is not None else (
        Config.INSTALL_DIR / "Kiosk_v001.exe" if Config.INSTALL_DIR is not None else sys.executable
    ))
    flags = ["--autostart"] if background and Path(executable).name.lower() == "screenaxis.exe" else []
    return subprocess.list2cmdline([str(executable), *flags])


def startup_enabled(identity, *, executable=None):
    if not getattr(sys, "frozen", False):
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            command, kind = winreg.QueryValueEx(key, startup_name(identity))
            return kind == winreg.REG_SZ and command in {startup_command(executable=executable),
                                                       startup_command(executable=executable, background=True)}
    except FileNotFoundError:
        return False


def set_startup(identity, enabled, *, executable=None):
    if not getattr(sys, "frozen", False):
        raise ValueError("Автозагрузка доступна в собранном EXE.")
    if enabled:
        command = startup_command(executable=executable, background=True)
        if len(command) > 260:
            raise ValueError("Путь к EXE слишком длинный для автозагрузки Windows.")
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, access=winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, startup_name(identity), 0, winreg.REG_SZ, command)
    else:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, startup_name(identity))
        except FileNotFoundError:
            pass


class WindowClass(ctypes.Structure):
    _fields_ = [
        ("style", wt.UINT), ("proc", WindowProc), ("class_extra", ctypes.c_int),
        ("window_extra", ctypes.c_int), ("instance", wt.HINSTANCE), ("icon", wt.HICON),
        ("cursor", wt.HANDLE), ("background", wt.HBRUSH), ("menu", wt.LPCWSTR), ("name", wt.LPCWSTR),
    ]


class NotifyIcon(ctypes.Structure):
    _fields_ = [
        ("size", wt.DWORD), ("window", wt.HWND), ("id", wt.UINT), ("flags", wt.UINT),
        ("callback", wt.UINT), ("icon", wt.HICON), ("tip", wt.WCHAR * 128),
        ("state", wt.DWORD), ("mask", wt.DWORD), ("info", wt.WCHAR * 256),
        ("version", wt.UINT), ("title", wt.WCHAR * 64), ("info_flags", wt.DWORD),
        ("guid", ctypes.c_byte * 16), ("balloon_icon", wt.HICON),
    ]


class Tray:
    def __init__(self, identity, open_window, exit_window, *, tooltip=None, maintenance=None):
        self.maintenance = maintenance
        self.open_window = open_window
        self.exit_window = exit_window
        self.class_name = "KioskLauncher_" + identity
        self.instance = get_module(None)
        self.callback = WindowProc(self.dispatch)
        self.taskbar_created = api(user, "RegisterWindowMessageW", wt.UINT, wt.LPCWSTR)("TaskbarCreated")
        register = api(user, "RegisterClassW", wt.ATOM, ctypes.POINTER(WindowClass))
        if not register(ctypes.byref(WindowClass(proc=self.callback, instance=self.instance, name=self.class_name))):
            raise ctypes.WinError(ctypes.get_last_error())
        create = api(
            user, "CreateWindowExW", wt.HWND, wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
        )
        self.hwnd = create(0, self.class_name, PRODUCT_NAME, 0, 0, 0, 0, 0, None, None, self.instance, None)
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        load_icon = api(user, "LoadIconW", wt.HICON, wt.HINSTANCE, ctypes.c_void_p)
        load_image = api(user, "LoadImageW", wt.HICON, wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT)
        metric = api(user, "GetSystemMetrics", ctypes.c_int, ctypes.c_int)
        self.icon = load_image(None, str(Config.RESOURCE_STATIC_DIR / WINDOWS_ICON), 1, metric(49), metric(50), 0x10)
        icon = self.icon or load_icon(self.instance, 1) or load_icon(None, 32512)
        self.notification = NotifyIcon(
            size=ctypes.sizeof(NotifyIcon), window=self.hwnd, id=1, flags=7, callback=TRAY_MESSAGE,
            icon=icon, tip=tooltip or f"{PRODUCT_NAME} · управление сервером",
        )
        self.notify = api(shell, "Shell_NotifyIconW", wt.BOOL, wt.DWORD, ctypes.POINTER(NotifyIcon))
        self.available = bool(self.notify(0, ctypes.byref(self.notification)))

    def dispatch(self, hwnd, message, wparam, lparam):
        if message == MAINTENANCE_MESSAGE and self.maintenance:
            self.maintenance()
            return 0
        if message == SHOW_MESSAGE:
            self.open_window()
            return 0
        if message == self.taskbar_created and hasattr(self, "notification"):
            self.available = bool(self.notify(0, ctypes.byref(self.notification)))
            if not self.available:
                self.open_window()
        if message == TRAY_MESSAGE:
            if lparam == 0x0202:
                self.open_window()
            elif lparam in (0x0205, 0x007B):
                self.menu()
            return 0
        return default_window_proc(hwnd, message, wparam, lparam)

    def menu(self):
        create_menu = api(user, "CreatePopupMenu", wt.HMENU)
        append = api(user, "AppendMenuW", wt.BOOL, wt.HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR)
        track = api(
            user, "TrackPopupMenu", wt.UINT, wt.HMENU, wt.UINT, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, wt.HWND, wt.LPVOID,
        )
        menu = create_menu()
        if not menu:
            return
        try:
            append(menu, 0, 1, f"Открыть {PRODUCT_NAME}")
            append(menu, 0x0800, 0, None)
            append(menu, 0, 2, "Выйти")
            cursor = wt.POINT()
            api(user, "GetCursorPos", wt.BOOL, ctypes.POINTER(wt.POINT))(ctypes.byref(cursor))
            foreground(self.hwnd)
            selected = track(menu, 0x0102, cursor.x, cursor.y, 0, self.hwnd, None)
            post_message(self.hwnd, 0, 0, 0)
        finally:
            api(user, "DestroyMenu", wt.BOOL, wt.HMENU)(menu)
        if selected == 1:
            self.open_window()
        elif selected == 2:
            self.exit_window()

    def close(self):
        self.notify(2, ctypes.byref(self.notification))
        if self.icon:
            api(user, "DestroyIcon", wt.BOOL, wt.HICON)(self.icon)
        destroy_window(self.hwnd)
        api(user, "UnregisterClassW", wt.BOOL, wt.LPCWSTR, wt.HINSTANCE)(self.class_name, self.instance)


class MonitorInfo(ctypes.Structure):
    _fields_ = [("size", wt.DWORD), ("screen", wt.RECT), ("work", wt.RECT), ("flags", wt.DWORD)]


class UnicodeString(ctypes.Structure):
    _fields_ = [("length", wt.USHORT), ("capacity", wt.USHORT), ("buffer", wt.LPVOID)]


def browser_profile_pid(profile, executable=None):
    find_message = api(user, "FindWindowExW", wt.HWND, wt.HWND, wt.HWND, wt.LPCWSTR, wt.LPCWSTR)
    window = find_message(-3, None, "Chrome_MessageWindow", str(profile))
    process = wt.DWORD()
    if window:
        window_pid(window, ctypes.byref(process))
        if process.value:
            return process.value
    for pid in dict.fromkeys(pid for _hwnd, pid in chromium_windows()):
        if browser_uses_profile(pid, profile, executable):
            return pid
    return 0


def browser_uses_profile(pid, profile, executable):
    open_process = api(kernel, "OpenProcess", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
    process = open_process(0x1000, False, pid)
    if not process:
        return False
    try:
        image = ctypes.create_unicode_buffer(32768)
        size = wt.DWORD(len(image))
        get_image = api(kernel, "QueryFullProcessImageNameW", wt.BOOL, wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD))
        if not get_image(process, 0, image, ctypes.byref(size)):
            return False
        if Path(image.value).name.lower() not in ("chrome.exe", "msedge.exe"):
            return False
        if executable and os.path.normcase(image.value) != os.path.normcase(str(executable)):
            return False

        ntdll = ctypes.WinDLL("ntdll")
        query = api(ntdll, "NtQueryInformationProcess", wt.LONG, wt.HANDLE, wt.ULONG, wt.LPVOID, wt.ULONG, ctypes.POINTER(wt.ULONG))
        required = wt.ULONG()
        command_line_information = 60
        query(process, command_line_information, None, 0, ctypes.byref(required))
        if not ctypes.sizeof(UnicodeString) <= required.value <= 131072:
            return False
        data = ctypes.create_string_buffer(required.value)
        if query(process, command_line_information, data, required.value, None) != 0:
            return False
        result = UnicodeString.from_buffer(data)
        if not result.buffer or result.length > required.value - ctypes.sizeof(UnicodeString):
            return False
        command = ctypes.wstring_at(result.buffer, result.length // ctypes.sizeof(wt.WCHAR))
        count = ctypes.c_int()
        parse = api(shell, "CommandLineToArgvW", ctypes.POINTER(wt.LPWSTR), wt.LPCWSTR, ctypes.POINTER(ctypes.c_int))
        arguments = parse(command, ctypes.byref(count))
        if not arguments:
            return False
        try:
            flag = "--user-data-dir=" + os.path.normcase(str(profile))
            return any(os.path.normcase(arguments[index]) == flag for index in range(1, count.value))
        finally:
            api(kernel, "LocalFree", wt.HLOCAL, wt.HLOCAL)(ctypes.cast(arguments, wt.HLOCAL))
    finally:
        close_handle(process)


def wait_for_browser_exit(pid, timeout_ms=0xFFFFFFFF):
    open_process = api(kernel, "OpenProcess", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
    process = open_process(0x00100000, False, pid)
    if not process:
        return ctypes.get_last_error() == 87
    try:
        wait = api(kernel, "WaitForSingleObject", wt.DWORD, wt.HANDLE, wt.DWORD)
        return wait(process, timeout_ms) == 0
    finally:
        close_handle(process)


def chromium_windows():
    matches = []

    @EnumProc
    def check(hwnd, _):
        process = wt.DWORD()
        window_pid(hwnd, ctypes.byref(process))
        if is_visible(hwnd):
            name = ctypes.create_unicode_buffer(80)
            api(user, "GetClassNameW", ctypes.c_int, wt.HWND, wt.LPWSTR, ctypes.c_int)(hwnd, name, len(name))
            if name.value == "Chrome_WidgetWin_1":
                matches.append((hwnd, process.value))
        return True

    api(user, "EnumWindows", wt.BOOL, EnumProc, wt.LPARAM)(check, 0)
    return matches


def close_browser_window(hwnd):
    post = api(user, "PostMessageW", wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
    return post(hwnd, 0x0010, 0, 0)


def browser_window(pid, fullscreen=True):
    if fullscreen:
        return next((hwnd for hwnd, owner in chromium_windows() if owner == pid and fills_monitor(hwnd)), None)
    return next(iter(browser_display_windows(pid)), None)


def browser_display_windows(pid):
    owner_window = api(user, "GetWindow", wt.HWND, wt.HWND, wt.UINT)
    return [hwnd for hwnd, process_id in chromium_windows() if process_id == pid and not owner_window(hwnd, 4)]


def fills_monitor(hwnd):
    monitor = api(user, "MonitorFromWindow", wt.HANDLE, wt.HWND, wt.DWORD)(hwnd, 2)
    info = MonitorInfo(size=ctypes.sizeof(MonitorInfo))
    rectangle = wt.RECT()
    dpi_context = api(user, "SetThreadDpiAwarenessContext", wt.HANDLE, wt.HANDLE)
    previous_context = dpi_context(-4)
    try:
        located = api(user, "GetMonitorInfoW", wt.BOOL, wt.HANDLE, ctypes.POINTER(MonitorInfo))(monitor, ctypes.byref(info))
    finally:
        if previous_context:
            dpi_context(previous_context)
    if not located:
        return False
    dwm = ctypes.WinDLL("dwmapi")
    bounds = api(dwm, "DwmGetWindowAttribute", wt.LONG, wt.HWND, wt.DWORD, wt.LPVOID, wt.DWORD)
    cloaked = wt.DWORD()
    if bounds(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0 and cloaked.value:
        return False
    if bounds(hwnd, 9, ctypes.byref(rectangle), ctypes.sizeof(rectangle)):
        return False
    return all(abs(getattr(rectangle, edge) - getattr(info.screen, edge)) <= 2
               for edge in ("left", "top", "right", "bottom"))


def start_browser_process(executable, arguments):
    frozen = getattr(sys, "frozen", False)
    if frozen:
        set_dll_directory(None)
    try:
        return subprocess.Popen([str(executable), *arguments])
    finally:
        if frozen:
            set_dll_directory(sys._MEIPASS)
