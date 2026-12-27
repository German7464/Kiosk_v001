import hashlib
import os
import re
import sys
import sysconfig
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from PyInstaller.archive.readers import CArchiveReader

from android import build as android
from kiosk.core.branding import WINDOWS_ICON
from kiosk.display_cache import signed_pages
from kiosk.features.api.pages import BUNDLED_WEB_VERSION
from kiosk.updates.page_install import checked_controls
from kiosk.updates.storage import decode, digest, files, load, require
from kiosk.windows_client.runtime_package import transfer, version
from kiosk.windows_client.site import LAB_VERSION
from tools.build_display_lab import ROOT, web_resources
from tools.qt_delivery import DISCOVERY_MODULE, DISCOVERY_SHORT, check_dependency, check_layout, notices, verify_x64


SITE_CONTENT = re.compile(
    rb"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----|\.codex[/\\]|"
    rb"(?:192\.168|172\.(?:1[6-9]|2[0-9]|3[01])|10\.\d{1,3})\.\d{1,3}\.\d{1,3}|"
    rb"[A-Z]:[\\/]+users[\\/]+", re.I
)
LOCAL_PATHS = {value.encode(encoding).lower() for location in (ROOT, Path.home())
               for value in (str(location), location.as_posix()) for encoding in ("utf-8", "utf-16le")}
LIBRARIES = {
    "PIL", "_distutils_hack", "blinker", "cheroot", "click", "cryptography", "flask", "ifaddr", "itsdangerous",
    "jaraco", "jinja2", "kiosk", "markupsafe", "more_itertools", "packaging", "setuptools", "waitress", "werkzeug",
    "zeroconf", "zxingcpp", "PySide6", "shiboken6",
}
TCL = {"_tcl_data": "tcl8.6", "_tk_data": "tk8.6", "tcl8": "tcl8"}


def check_content(data, *, application=True):
    lowered = data.lower()
    require(not any(path in lowered for path in LOCAL_PATHS), "personal_path")
    require(not application or not SITE_CONTENT.search(data), "private_build_data")


def dependency(path, data, *, qt=False):
    require(not path.anchor and ".." not in path.parts, "unexpected_runtime_data")
    check_content(data, application=False)
    if path == Path("base_library.zip"):
        with ZipFile(BytesIO(data)) as archive:
            for name in archive.namelist():
                require(name.endswith(".pyc"), "unexpected_python_data")
                check_content(archive.read(name), application=False)
        return
    folder = path.parts[0]
    if qt and folder in ("PySide6", "shiboken6"):
        check_dependency(path, data)
        return
    if qt and path == DISCOVERY_SHORT:
        require(data.startswith(b"MZ") and (Path(sysconfig.get_path("purelib")) / DISCOVERY_MODULE).read_bytes() == data,
                "unexpected_native_library")
        verify_x64(data)
        return
    if folder in TCL:
        source = Path(sys.base_prefix) / "tcl" / TCL[folder] / path.relative_to(folder)
    elif path.suffix.lower() in (".dll", ".pyd"):
        base = Path(sys.base_prefix)
        roots = [base, base / "DLLs", Path(sysconfig.get_path("purelib"))]
        if path.name.startswith("api-ms-win-") or path.name == "ucrtbase.dll":
            roots.extend(Path(root) for root in os.get_exec_path() if Path(root).is_absolute())
        require(data.startswith(b"MZ") and any((root / path).is_file() and (root / path).read_bytes() == data
                                              for root in roots), "unexpected_native_library")
        return
    else:
        require(any(part.endswith(".dist-info") for part in path.parts)
                or path.as_posix() == "setuptools/_vendor/jaraco/text/Lorem ipsum.txt", "unexpected_runtime_data")
        source = Path(sysconfig.get_path("purelib")) / path
    require(source.is_file() and source.read_bytes() == data, "dependency_changed")


def executable(path, embedded=None):
    with path.open("rb") as stream:
        verify_x64(stream.read(4096))
    check_content(path.read_bytes(), application=False)
    archive = CArchiveReader(str(path))
    expected = dict(embedded or {})
    for name, entry in archive.toc.items():
        data = archive.extract(name)
        if entry[-1] == "z":
            modules = archive.open_embedded_archive(name)
            for module in modules.toc:
                root = module.split(".")[0]
                require(root in sys.stdlib_module_names or root in LIBRARIES or
                        module in {"_pyi_rth_utils", "_pyi_rth_utils.qt"}, "unexpected_module")
                check_content(modules.extract(module, raw=True) or b"", application=root == "kiosk")
        elif entry[-1] in ("m", "s"):
            check_content(data, application=name in ("screen_axis", "display_setup"))
        elif Path(name) in expected:
            require(hashlib.sha256(data).hexdigest() == expected.pop(Path(name)), "embedded_package_changed")
        else:
            dependency(Path(name), data, qt=True)
    require(not expected, "missing_setup_assets")


def check_android(path, keys, *, unsigned=False):
    assets = {"assets/management.js", "assets/LICENSE-ZXing.txt"}
    expected = assets | {"AndroidManifest.xml", "assets/pages.json", "classes.dex", "resources.arsc",
                         "res/drawable-xhdpi-v4/banner.png", "res/drawable-nodpi-v4/axis.png"}
    if not unsigned:
        expected.update(("META-INF/LAB.SF", "META-INF/LAB.RSA", "META-INF/MANIFEST.MF"))
    expected.update("res/" + name for name in android.LAYOUTS)
    with ZipFile(path) as apk:
        require(set(apk.namelist()) == expected and len(apk.namelist()) == len(expected), "unexpected_android_data")
        require(decode(apk.read("assets/pages.json")) == keys, "wrong_android_trust")
        for name in expected:
            data = apk.read(name)
            check_content(data)
            if name in assets:
                require(data == (android.ROOT / name).read_bytes(), "changed_android_asset")
    return len(expected)


def check_runtime(program, keys, release, *, pending_pages=None):
    version(release)
    internal = program / "_internal"
    assets = internal / "display-lab"
    require(load(assets / "lab.json") == release, "wrong_release")
    require(load(assets / "update-trust.json") == keys, "wrong_windows_trust")
    check_layout(internal)
    pages = assets / "baseline.kiosk-update"
    if pending_pages is None:
        raw = signed_pages(keys, {"server": release["version"]})(pages.read_bytes(), BUNDLED_WEB_VERSION)
    else:
        require(not pages.exists(), "unexpected_signed_baseline")
        raw = pending_pages.read_bytes()
    controls = checked_controls(BytesIO(raw), BUNDLED_WEB_VERSION)
    require(controls == (ROOT / "kiosk/static/css/display_controls.css").read_bytes(), "wrong_baseline")
    expected = {internal / name: ROOT / name for name in web_resources()}
    expected.update({internal / "licenses" / name: source for name, source in notices(internal).items()})
    metadata = {assets / name for name in ("update-trust.json", "lab.json")}
    if pending_pages is None:
        metadata.add(pages)
    hashes = {}
    for path in files(program):
        hashes[path.relative_to(program)] = digest(path)
        if path == program / "ScreenAxis.exe":
            executable(path)
        elif path in expected:
            data = path.read_bytes()
            require(data == expected.pop(path).read_bytes(), "resource_changed")
            check_content(data)
        elif path not in metadata:
            require(path.is_relative_to(internal), "unexpected_runtime_data")
            dependency(path.relative_to(internal), path.read_bytes(), qt=True)
    require(not expected and (program / "ScreenAxis.exe").is_file(), "missing_web_resources")
    return hashes


def check_windows(directory, keys, revision, *, release=False, legacy=False):
    from tools.build_policy import require_trust
    from kiosk.windows_client.runtime_package import TRUST

    program = directory / "ScreenAxis"
    require(require_trust(program / TRUST, "release" if release else "lab") == keys, "wrong_windows_trust")
    hashes = check_runtime(program, keys, {"version": LAB_VERSION, "build": revision})
    package = directory / "setup-assets/runtime.zip"
    part = {"version": LAB_VERSION, "sha256": digest(package), "size": package.stat().st_size}
    transfer(package, program, part, keys, verify_only=True)
    checksum = package.with_suffix(".sha256")
    require(checksum.read_text(encoding="ascii") == part["sha256"], "damaged_runtime")
    expected = {file.relative_to(directory): digest(file) for file in (package, checksum)}
    registration = directory / "setup-assets/WindowsSetup.exe"
    if not legacy or registration.exists():
        require(registration.is_file(), "missing_setup_assets")
        with registration.open("rb") as stream:
            verify_x64(stream.read(4096))
        check_content(registration.read_bytes(), application=False)
        expected[registration.relative_to(directory)] = digest(registration)
    expected[Path("setup-assets/screen-axis.ico")] = digest(ROOT / "kiosk/static" / WINDOWS_ICON)
    if release:
        expected[Path("setup-assets/release")] = hashlib.sha256(b"ScreenAxis").hexdigest()
    executable(directory / "ScreenAxisSetup.exe", expected)
    return hashes
