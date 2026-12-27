import base64
import hashlib
import shutil
import struct
import sys
import sysconfig
from functools import cache
from importlib.machinery import EXTENSION_SUFFIXES
from importlib.metadata import distribution
from pathlib import Path

from kiosk.updates.storage import digest, require, safe_node


QT = "6.11.3"
CHROMIUM = "140.0.7339.264"
PATCH = "155.0.8059.85"
WHEELS = ("PySide6", "PySide6_Addons", "PySide6_Essentials", "shiboken6")
VENDOR_FILE = Path("setuptools/_vendor/importlib_metadata-8.7.1.dist-info/licenses/LICENSE")
VENDOR_NOTICE = "importlib_metadata-8.7.1.txt"
DISCOVERY_SHORT = Path("zeroconf/_handlers/multicast_outgoing_queue.pyd")
DISCOVERY_MODULE = DISCOVERY_SHORT.with_suffix(sysconfig.get_config_var("EXT_SUFFIX"))
CRT = {"msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "vcruntime140.dll", "vcruntime140_1.dll"}
ENGINE = {
    "QtWebEngineProcess.exe", "Qt6WebEngineCore.dll", "Qt6WebEngineWidgets.dll", "Qt6WebChannel.dll",
    "Qt6Core.dll", "Qt6Gui.dll", "Qt6Widgets.dll", "Qt6Quick.dll", "Qt6Qml.dll", "Qt6Network.dll",
    "Qt6Positioning.dll", "QtWebEngineCore.pyd", "QtWebEngineWidgets.pyd",
    "plugins/platforms/qwindows.dll", "opengl32sw.dll", "qt.conf", "resources/icudtl.dat",
    "resources/v8_context_snapshot.bin",
    "resources/qtwebengine_resources.pak", "resources/qtwebengine_resources_100p.pak",
    "resources/qtwebengine_resources_200p.pak", "resources/qtwebengine_devtools_resources.pak",
    "translations/qtwebengine_locales/en-US.pak", "translations/qtwebengine_locales/ru.pak",
    "translations/qtwebengine_locales/de.pak",
} | CRT


def notices(internal=None):
    source = Path(__file__).parent / "qt_notices"
    result = {name: source / name for name in (
        "LGPL-2.1.txt", "LGPL-3.0.txt", "GPL-3.0.txt", "Chromium.txt", "Components.txt",
    )}
    result["Python.txt"] = Path(sys.base_prefix) / "LICENSE.txt"
    vendor = Path(sysconfig.get_path("purelib")) / VENDOR_FILE
    if internal is not None and (internal / VENDOR_FILE).is_file():
        require(digest(internal / VENDOR_FILE) == digest(vendor), "dependency_changed")
    else:
        result[VENDOR_NOTICE] = vendor
    return result


def place_notices(internal):
    documentation = internal / "licenses"
    original = internal / VENDOR_FILE
    require(original.resolve() == original.absolute() and safe_node(original).st_nlink == 1, "dependency_changed")
    documentation.mkdir()
    for name, source in notices().items():
        if name == VENDOR_NOTICE:
            require(digest(original) == digest(source), "dependency_changed")
            original.rename(documentation / name)
        else:
            shutil.copyfile(source, documentation / name)


def shorten_discovery_module(internal):
    source = internal / DISCOVERY_MODULE
    target = internal / DISCOVERY_SHORT
    require(target.suffix in EXTENSION_SUFFIXES and not target.exists() and not target.is_symlink(),
            "unexpected_native_library")
    require(source.resolve() == source.absolute() and safe_node(source).st_nlink == 1
            and digest(source) == digest(Path(sysconfig.get_path("purelib")) / DISCOVERY_MODULE),
            "dependency_changed")
    source.rename(target)


def runtime_arguments():
    wheel = Path(sysconfig.get_path("purelib")) / "PySide6"
    args = ["--additional-hooks-dir", str(Path(__file__).parent / "qt_hooks"),
            "--exclude-module", "PySide6.QtQuick", "--exclude-module", "PySide6.QtQuickWidgets",
            "--exclude-module", "PySide6.QtQml"]
    for name in sorted(CRT):
        source = wheel / name
        check_dependency(Path("PySide6") / name, source.read_bytes())
        args.extend(["--add-binary", f"{source}:PySide6"])
    return args


def versions():
    from PySide6 import QtCore, QtWebEngineCore, __version__

    details = {
        "pyside": __version__, "qt": QtCore.qVersion(), "webengine": QtWebEngineCore.qWebEngineVersion(),
        "chromium": QtWebEngineCore.qWebEngineChromiumVersion(),
        "security": QtWebEngineCore.qWebEngineChromiumSecurityPatchVersion(),
    }
    require(details["pyside"] == details["qt"] == details["webengine"] == QT and
            details["chromium"] == CHROMIUM and details["security"] == PATCH, "wrong_qt_version")
    return details


@cache
def wheel_inventory():
    records = {}
    for package in WHEELS:
        wheel = distribution(package)
        require(wheel.version == QT, "wrong_qt_version")
        for item in wheel.files:
            if item.hash and item.hash.mode == "sha256" and ".." not in item.parts:
                records[Path(item)] = item.hash.value
    return records


def verify_x64(data):
    require(data[:2] == b"MZ" and len(data) >= 64, "invalid_executable")
    start = struct.unpack_from("<I", data, 60)[0]
    require(data[start:start + 6] == b"PE\0\0\x64\x86", "wrong_architecture")


def check_dependency(path, data):
    if path == Path("PySide6/qt.conf"):
        require(data.splitlines() == [b"[Paths]", b"Prefix = ."], "unexpected_qt_configuration")
        return
    expected = wheel_inventory().get(path)
    require(expected and base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=") == expected,
            "unexpected_qt_dependency")
    if path.suffix.lower() in (".exe", ".dll", ".pyd"):
        verify_x64(data)


def check_layout(internal):
    qt = internal / "PySide6"
    require(all((qt / name).is_file() and (qt / name).stat().st_size for name in ENGINE), "incomplete_qt_runtime")
    require(not any(path.suffix.lower() == ".exe" and path != qt / "QtWebEngineProcess.exe"
                    for path in internal.rglob("*")), "unexpected_executable")
    require(not (qt / "qml").exists() and not any((qt / name).exists() for name in (
        "Qt6Charts.dll", "Qt6Pdf.dll", "Qt6VirtualKeyboard.dll", "Qt6Graphs.dll", "Qt6Multimedia.dll",
    )), "unexpected_qt_extension")
    for name, reference in notices(internal).items():
        target = internal / "licenses" / name
        require(target.is_file() and digest(target) == digest(reference), "missing_qt_notices")
