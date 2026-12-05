import _winapi
import ctypes
import os
import socket
import struct
import subprocess
from contextlib import ExitStack
from ctypes import wintypes
from dataclasses import dataclass

import msvcrt


DWORD = wintypes.DWORD
HANDLE = wintypes.HANDLE
LPVOID = wintypes.LPVOID
SIZE_T = ctypes.c_size_t
EXTENDED_STARTUP_INFO = 0x00080000
UNICODE_ENVIRONMENT = 0x00000400
INHERITED_HANDLES = 0x00020002
JOB_LIST = 0x0002000D
JOB_PROCESS_IDS = 3
JOB_EXTENDED_LIMITS = 9
JOB_KILL_ON_CLOSE = 0x00002000
TCP_OWNER_PID_LISTENERS = 3
ERROR_INSUFFICIENT_BUFFER = 122
ERROR_MORE_DATA = 234


class BasicLimits(ctypes.Structure):
    _fields_ = [
        ("process_time", ctypes.c_longlong), ("job_time", ctypes.c_longlong),
        ("flags", DWORD), ("minimum_working_set", SIZE_T), ("maximum_working_set", SIZE_T),
        ("active_process_limit", DWORD), ("affinity", SIZE_T),
        ("priority_class", DWORD), ("scheduling_class", DWORD),
    ]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("basic", BasicLimits), ("io_counters", ctypes.c_ulonglong * 6),
        ("process_memory_limit", SIZE_T), ("job_memory_limit", SIZE_T),
        ("peak_process_memory", SIZE_T), ("peak_job_memory", SIZE_T),
    ]


class StartupInfo(ctypes.Structure):
    _fields_ = [
        ("size", DWORD), ("reserved", wintypes.LPWSTR), ("desktop", wintypes.LPWSTR),
        ("title", wintypes.LPWSTR), ("x", DWORD), ("y", DWORD), ("x_size", DWORD),
        ("y_size", DWORD), ("x_chars", DWORD), ("y_chars", DWORD), ("fill", DWORD),
        ("flags", DWORD), ("show", wintypes.WORD), ("reserved_size", wintypes.WORD),
        ("reserved_data", LPVOID), ("stdin", HANDLE), ("stdout", HANDLE), ("stderr", HANDLE),
    ]


class StartupInfoEx(ctypes.Structure):
    _fields_ = [("info", StartupInfo), ("attributes", LPVOID)]


class ProcessInfo(ctypes.Structure):
    _fields_ = [("process", HANDLE), ("thread", HANDLE), ("pid", DWORD), ("tid", DWORD)]


def bind(library, name, result, *arguments):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = arguments
    return function


kernel = ctypes.WinDLL("kernel32", use_last_error=True)
ip_helper = ctypes.WinDLL("iphlpapi", use_last_error=True)
create_job = bind(kernel, "CreateJobObjectW", HANDLE, LPVOID, wintypes.LPCWSTR)
set_job = bind(kernel, "SetInformationJobObject", wintypes.BOOL, HANDLE, ctypes.c_int, LPVOID, DWORD)
query_job = bind(kernel, "QueryInformationJobObject", wintypes.BOOL, HANDLE, ctypes.c_int, LPVOID, DWORD, ctypes.POINTER(DWORD))
initialize_attributes = bind(
    kernel, "InitializeProcThreadAttributeList", wintypes.BOOL, LPVOID, DWORD, DWORD, ctypes.POINTER(SIZE_T),
)
update_attribute = bind(kernel, "UpdateProcThreadAttribute", wintypes.BOOL, LPVOID, DWORD, SIZE_T, LPVOID, SIZE_T, LPVOID, LPVOID)
delete_attributes = bind(kernel, "DeleteProcThreadAttributeList", None, LPVOID)
create_process = bind(
    kernel, "CreateProcessW", wintypes.BOOL, wintypes.LPCWSTR, wintypes.LPWSTR, LPVOID, LPVOID,
    wintypes.BOOL, DWORD, LPVOID, wintypes.LPCWSTR, ctypes.POINTER(StartupInfoEx), ctypes.POINTER(ProcessInfo),
)
terminate_job = bind(kernel, "TerminateJobObject", wintypes.BOOL, HANDLE, wintypes.UINT)
get_tcp_table = bind(ip_helper, "GetExtendedTcpTable", DWORD, LPVOID, ctypes.POINTER(DWORD), wintypes.BOOL, DWORD, ctypes.c_int, DWORD)


@dataclass
class Process:
    handle: int
    pid: int

    def poll(self):
        if _winapi.WaitForSingleObject(self.handle, 0) == _winapi.WAIT_OBJECT_0:
            return _winapi.GetExitCodeProcess(self.handle)
        return None


class Job:
    def __init__(self):
        handle = create_job(None, None)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = ExtendedLimits()
        limits.basic.flags = JOB_KILL_ON_CLOSE
        if not set_job(handle, JOB_EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)):
            error = ctypes.WinError(ctypes.get_last_error())
            _winapi.CloseHandle(handle)
            raise error
        self.handle = handle
        self.processes = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        _winapi.CloseHandle(self.handle)
        for process in self.processes:
            _winapi.CloseHandle(process.handle)

    def start(self, args, *, cwd, env, log, visible=False):
        with ExitStack() as stack:
            output = stack.enter_context(log.open("wb"))
            input_stream = stack.enter_context(open(os.devnull, "rb"))
            stdin, stdout = (msvcrt.get_osfhandle(stream.fileno()) for stream in (input_stream, output))
            for handle in (stdin, stdout):
                os.set_handle_inheritable(handle, True)
                stack.callback(os.set_handle_inheritable, handle, False)
            size = SIZE_T()
            initialize_attributes(None, 2, 0, ctypes.byref(size))
            attributes = ctypes.create_string_buffer(size.value)
            if not initialize_attributes(attributes, 2, 0, ctypes.byref(size)):
                raise ctypes.WinError(ctypes.get_last_error())
            stack.callback(delete_attributes, attributes)
            handles = (HANDLE * 2)(stdin, stdout)
            jobs = (HANDLE * 1)(self.handle)
            for kind, values in ((INHERITED_HANDLES, handles), (JOB_LIST, jobs)):
                if not update_attribute(attributes, 0, kind, values, ctypes.sizeof(values), None, None):
                    raise ctypes.WinError(ctypes.get_last_error())
            startup = StartupInfoEx()
            startup.info.size = ctypes.sizeof(startup)
            startup.info.flags = subprocess.STARTF_USESTDHANDLES
            startup.info.stdin, startup.info.stdout, startup.info.stderr = stdin, stdout, stdout
            startup.attributes = ctypes.addressof(attributes)
            info = ProcessInfo()
            flags = EXTENDED_STARTUP_INFO | UNICODE_ENVIRONMENT | (_winapi.CREATE_NO_WINDOW if not visible else 0)
            command = ctypes.create_unicode_buffer(subprocess.list2cmdline([str(arg) for arg in args]))
            environment = ctypes.create_unicode_buffer("\0".join(f"{key}={value}" for key, value in sorted(env.items(), key=lambda item: item[0].upper())) + "\0\0")
            if not create_process(str(args[0]), command, None, None, True, flags, environment, str(cwd),
                                  ctypes.byref(startup), ctypes.byref(info)):
                raise ctypes.WinError(ctypes.get_last_error())
            _winapi.CloseHandle(info.thread)
        child = Process(info.process, info.pid)
        self.processes.append(child)
        return child

    def pids(self):
        capacity = 32
        while True:
            buffer = ctypes.create_string_buffer(8 + capacity * ctypes.sizeof(SIZE_T))
            if query_job(self.handle, JOB_PROCESS_IDS, buffer, len(buffer), None):
                _, count = struct.unpack_from("II", buffer)
                return set(struct.unpack_from(f"{count}P", buffer, 8))
            error = ctypes.get_last_error()
            if error != ERROR_MORE_DATA:
                raise ctypes.WinError(error)
            capacity *= 2

    def terminate(self):
        if not terminate_job(self.handle, 1):
            raise ctypes.WinError(ctypes.get_last_error())


def listening_ports():
    owners = {}
    for family, size, port_offset, pid_offset in ((socket.AF_INET, 24, 8, 20), (socket.AF_INET6, 56, 20, 52)):
        length = DWORD(0)
        buffer = None
        while True:
            result = get_tcp_table(buffer, ctypes.byref(length), False, family, TCP_OWNER_PID_LISTENERS, 0)
            if result == 0:
                break
            if result != ERROR_INSUFFICIENT_BUFFER:
                raise ctypes.WinError(result)
            buffer = ctypes.create_string_buffer(length.value)
        count = struct.unpack_from("I", buffer)[0]
        for offset in range(4, 4 + count * size, size):
            port = socket.ntohs(struct.unpack_from("H", buffer, offset + port_offset)[0])
            pid = struct.unpack_from("I", buffer, offset + pid_offset)[0]
            owners.setdefault(port, set()).add(pid)
    return owners
