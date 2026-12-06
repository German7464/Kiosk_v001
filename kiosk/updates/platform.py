import ctypes
import os
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path


class Busy(OSError):
    pass


if os.name == "nt":
    import msvcrt
    from ctypes import wintypes as wt

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)

    def bind(library, name, result, *parameters):
        function = getattr(library, name)
        function.restype = result
        function.argtypes = parameters
        return function

    class Overlapped(ctypes.Structure):
        _fields_ = [
            ("internal", ctypes.c_size_t), ("internal_high", ctypes.c_size_t),
            ("offset", wt.DWORD), ("offset_high", wt.DWORD), ("event", wt.HANDLE),
        ]

    class SecurityAttributes(ctypes.Structure):
        _fields_ = [("length", wt.DWORD), ("descriptor", wt.LPVOID), ("inherit", wt.BOOL)]

    lock_file = bind(kernel, "LockFileEx", wt.BOOL, wt.HANDLE, wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD,
                     ctypes.POINTER(Overlapped))
    unlock_file = bind(kernel, "UnlockFileEx", wt.BOOL, wt.HANDLE, wt.DWORD, wt.DWORD, wt.DWORD,
                       ctypes.POINTER(Overlapped))
    move_file = bind(kernel, "MoveFileExW", wt.BOOL, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD)
    close_handle = bind(kernel, "CloseHandle", wt.BOOL, wt.HANDLE)
    local_free = bind(kernel, "LocalFree", wt.HLOCAL, wt.HLOCAL)
    create_directory = bind(kernel, "CreateDirectoryW", wt.BOOL, wt.LPCWSTR, ctypes.POINTER(SecurityAttributes))
    create_file = bind(kernel, "CreateFileW", wt.HANDLE, wt.LPCWSTR, wt.DWORD, wt.DWORD,
                       wt.LPVOID, wt.DWORD, wt.DWORD, wt.HANDLE)
    peek_pipe = bind(kernel, "PeekNamedPipe", wt.BOOL, wt.HANDLE, wt.LPVOID, wt.DWORD,
                     wt.LPVOID, ctypes.POINTER(wt.DWORD), wt.LPVOID)
    convert_descriptor = bind(advapi, "ConvertStringSecurityDescriptorToSecurityDescriptorW", wt.BOOL, wt.LPCWSTR,
                              wt.DWORD, ctypes.POINTER(wt.LPVOID), wt.LPVOID)
    volume_info = bind(kernel, "GetVolumeInformationW", wt.BOOL, wt.LPCWSTR, wt.LPWSTR, wt.DWORD, wt.LPVOID,
                       wt.LPVOID, ctypes.POINTER(wt.DWORD), wt.LPWSTR, wt.DWORD)
    drive_type = bind(kernel, "GetDriveTypeW", wt.UINT, wt.LPCWSTR)


@contextmanager
def file_lock(path, *, shared=False, timeout=0):
    end = time.monotonic() + timeout
    with path.open("a+b") as stream:
        if os.name == "nt":
            handle = msvcrt.get_osfhandle(stream.fileno())
            position = Overlapped()
            flags = 1 if shared else 3
            while not lock_file(handle, flags, 0, 1, 0, ctypes.byref(position)):
                reason = ctypes.get_last_error()
                if reason != 33:
                    raise ctypes.WinError(reason)
                if time.monotonic() >= end:
                    raise Busy(path.name)
                time.sleep(0.1)
            try:
                yield
            finally:
                unlock_file(handle, 0, 1, 0, ctypes.byref(position))
        else:
            import fcntl

            while True:
                try:
                    fcntl.flock(stream, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= end:
                        raise Busy(path.name) from None
                    time.sleep(0.1)
            yield


def replace_durable(source, target):
    if os.name == "nt":
        deadline = time.monotonic() + 2
        while not move_file(str(source), str(target), 1 | 8):
            code = ctypes.get_last_error()
            if code not in (5, 32, 33) or time.monotonic() >= deadline:
                raise ctypes.WinError(code)
            time.sleep(0.03)
    else:
        os.replace(source, target)
        fd = os.open(target.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def private_directory(path):
    if os.name != "nt":
        path.mkdir(mode=0o700)
        return
    root = path.resolve().anchor
    flags = wt.DWORD()
    if drive_type(root) not in (2, 3) or not volume_info(root, None, 0, None, None, ctypes.byref(flags), None, 0):
        raise OSError("local_acl_volume_required")
    if not flags.value & 8:
        raise OSError("local_acl_volume_required")
    descriptor = wt.LPVOID()
    sddl = "D:P(A;OICI;FA;;;OW)(A;OICI;FA;;;SY)"
    if not convert_descriptor(sddl, 1, ctypes.byref(descriptor), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        attrs = SecurityAttributes(ctypes.sizeof(SecurityAttributes), descriptor, False)
        if not create_directory(str(path), ctypes.byref(attrs)):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        local_free(descriptor)


def launcher_process(command, *, env=None, console=False, **streams):
    if os.name == "nt":
        set_dll_directory = bind(kernel, "SetDllDirectoryW", wt.BOOL, wt.LPCWSTR)
        import sys

        set_dll_directory(None)
        try:
            return subprocess.Popen(command, env=env, creationflags=0 if console else subprocess.CREATE_NO_WINDOW,
                                    **streams)
        finally:
            if getattr(sys, "frozen", False):
                set_dll_directory(sys._MEIPASS)
    return subprocess.Popen(command, env=env, **streams)


def running_programs(paths):
    if os.name != "nt":
        raise OSError("windows_required")
    targets = {os.path.normcase(str(Path(path).resolve())) for path in paths}
    enum_processes = bind(kernel, "K32EnumProcesses", wt.BOOL, ctypes.POINTER(wt.DWORD), wt.DWORD,
                          ctypes.POINTER(wt.DWORD))
    open_process = bind(kernel, "OpenProcess", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
    image_name = bind(kernel, "QueryFullProcessImageNameW", wt.BOOL, wt.HANDLE, wt.DWORD,
                      wt.LPWSTR, ctypes.POINTER(wt.DWORD))
    capacity = 4096
    while True:
        pids = (wt.DWORD * capacity)()
        actual = wt.DWORD()
        if not enum_processes(pids, ctypes.sizeof(pids), ctypes.byref(actual)):
            raise ctypes.WinError(ctypes.get_last_error())
        if actual.value < ctypes.sizeof(pids):
            break
        capacity *= 2
    matches = set()
    for pid in pids[:actual.value // ctypes.sizeof(wt.DWORD)]:
        handle = open_process(0x1000, False, pid)
        if handle:
            try:
                name = ctypes.create_unicode_buffer(32768)
                length = wt.DWORD(len(name))
                if image_name(handle, 0, name, ctypes.byref(length)) and os.path.normcase(name.value) in targets:
                    matches.add(pid)
            finally:
                close_handle(handle)
    return matches

@contextmanager
def deny_running_executables(paths):
    if os.name != "nt":
        raise OSError("windows_required")
    handles = []
    try:
        for path in paths:
            handle = create_file(str(path), 0x80000000, 0, None, 3, 0x80, None)
            if handle == ctypes.c_void_p(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            handles.append(handle)
        yield
    finally:
        for handle in handles:
            close_handle(handle)


def check_read_access(path):
    if os.name != "nt":
        with path.open("rb"):
            return
    handle = create_file(str(path), 0x80000000, 7, None, 3, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        error = ctypes.WinError(ctypes.get_last_error())
        error.filename = str(path)
        raise error
    close_handle(handle)


def read_control_byte(stream):
    if os.name != "nt":
        from select import select

        return stream.read(1) if select([stream], [], [], 0)[0] else None
    available = wt.DWORD()
    if not peek_pipe(msvcrt.get_osfhandle(stream.fileno()), None, 0, None, ctypes.byref(available), None):
        error = ctypes.get_last_error()
        if error in (109, 232, 233):
            return b""
        raise ctypes.WinError(error)
    return stream.read(1) if available.value else None
