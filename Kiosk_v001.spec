from pathlib import Path
import json
import os
import re

from PyInstaller.utils.hooks.tcl_tk import tcltk_info

from kiosk.core.branding import WINDOWS_ICON
from kiosk.updates.migrations import DEVICE_MARKER, DEVICE_FORMAT
from tools.windows_version import version_resource


project_root = Path(SPECPATH)
icon = str(project_root / "kiosk" / "static" / WINDOWS_ICON)
output = Path(DISTPATH) / "Kiosk_v001"
build_data = []
revision = os.environ.get("KIOSK_BUILD_ID", "")
if re.fullmatch(r"[a-f0-9]{40}", revision):
    identity_file = Path(workpath) / "build-id.txt"
    identity_file.parent.mkdir(parents=True, exist_ok=True)
    identity_file.write_text(revision, encoding="ascii")
    build_data.append((str(identity_file), "."))

release = os.environ.get("KIOSK_RELEASE_VERSION")
if release:
    if not re.fullmatch(r"[a-f0-9]{40}", revision) or not re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,6}){2}-light\.[0-9]{1,6}", release):
        raise SystemExit("Set a valid release version and Git build ID.")
    schema = int(os.environ.get("KIOSK_RELEASE_SCHEMA", "1"))
    if os.environ.get("KIOSK_DEVICE_SCHEMA") == "1":
        if schema != 2 or os.environ.get("KIOSK_TEST_MIGRATIONS") == "1":
            raise SystemExit("Device storage requires a dedicated schema 2 build.")
        marker = identity_file.with_name(Path(DEVICE_MARKER).name)
        marker.write_bytes(DEVICE_FORMAT)
        build_data.append((str(marker), "."))
    elif schema != 1 and not (schema in (2, 3) and os.environ.get("KIOSK_TEST_MIGRATIONS") == "1"):
        raise SystemExit("Fixture schemas require the isolated test build option.")
    release_file = identity_file.with_name("update-release.json")
    release_file.write_text(json.dumps({"version": release, "build": revision, "schema": schema}), encoding="ascii")
    build_data.append((str(release_file), "."))

if not tcltk_info.available:
    raise SystemExit("Tkinter could not initialize Tcl/Tk. Build with a working Windows Python Tcl/Tk installation.")
if any((output / relative).exists() for relative in ("instance", "kiosk/static/uploads", "store", "seed")):
    raise SystemExit("The output folder contains runtime data. Choose a fresh --distpath.")


a = Analysis(
    ["serve.py"],
    pathex=[str(project_root)],
    binaries=[],
    datas=[
        (str(project_root / "kiosk" / "templates"), "kiosk/templates"),
        (str(project_root / "kiosk" / "static" / "css"), "kiosk/static/css"),
        (str(project_root / "kiosk" / "static" / "img"), "kiosk/static/img"),
        (str(project_root / "kiosk" / "static" / "js"), "kiosk/static/js"),
        (str(project_root / "kiosk" / "translations"), "kiosk/translations"),
    ] + build_data,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Kiosk_v001",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    icon=icon,
    version=version_resource("Kiosk_v001.exe", release),
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
cli = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Kiosk_v001_cli",
    console=True,
    icon=icon,
    version=version_resource("Kiosk_v001_cli.exe", release, console=True),
)
coll = COLLECT(
    exe,
    cli,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="Kiosk_v001",
)
