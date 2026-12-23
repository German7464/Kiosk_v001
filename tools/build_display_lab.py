import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from kiosk.app import create_app
from kiosk.core.branding import WINDOWS_ICON
from kiosk.features.api.pages import BUNDLED_WEB_VERSION, build_pages
from kiosk.updates.storage import canonical, digest, write
from kiosk.windows_client.installation import package
from kiosk.windows_client.site import LAB_VERSION
from tests.test_update_bundle import BundleTests
from tools import build_bundle


ROOT = Path(__file__).resolve().parents[1]
CONTROLS = b":root{--display-controls-ready:1}[data-tv-fullscreen],[data-repeat-post]{border-radius:17px!important}"


def prepare(directory, build):
    assets = directory / "resources"
    assets.mkdir()
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        app = create_app({
            "BASE_DIR": root, "INSTANCE_DIR": root / "instance", "DATABASE_PATH": root / "instance/kiosk.sqlite",
            "PUBLIC_UPLOAD_DIR": root / "static/uploads", "PRIVATE_UPLOAD_DIR": root / "instance/uploads",
            "STATIC_FOLDER": root / "static",
        })
        try:
            BundleTests.setUpClass()
            write(assets / "update-trust.json", BundleTests.keys)
            write(assets / "lab.json", {"version": LAB_VERSION, "build": build})
            for version, controls, output in (
                (BUNDLED_WEB_VERSION, None, assets / "baseline.kiosk-update"),
                (LAB_VERSION, CONTROLS, directory / "controls.kiosk-update"),
            ):
                pages = root / (version + ".zip")
                build_pages(app, pages, version, controls)
                spec = {"pages": {"path": pages, "version": version, "requires": {"server": BUNDLED_WEB_VERSION}}}
                manifest = build_bundle.prepare(spec, BundleTests.key)
                signature = BundleTests.sign(canonical(manifest))
                build_bundle.pack(spec, manifest, signature, BundleTests.keys, output)
                print(output.name, digest(output), flush=True)
        finally:
            BundleTests.doClassCleanups()
    return assets


def main():
    parser = argparse.ArgumentParser(description="Build disposable Windows display clients with temporary lab trust.")
    parser.add_argument("name")
    parser.add_argument("--with-recovery", action="store_true")
    parser.add_argument("--with-installer", action="store_true")
    options = parser.parse_args()
    if os.name != "nt" or not options.name.isalnum():
        parser.error("Use an unused alphanumeric lab name on Windows.")
    directory = ROOT / "build" / "display-lab" / options.name
    directory.mkdir(parents=True)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    print("Source base", revision, flush=True)
    assets = prepare(directory, revision)
    build(directory, assets, "ScreenAxis", ROOT / "screen_axis.py", "--windowed")
    if options.with_installer:
        installer(directory)
    if options.with_recovery:
        build(directory, assets, "ScreenAxisRecovery", ROOT / "tools/site_recovery.py", "--console")


def installer(directory):
    assets = directory / "setup-assets"
    package(directory / "ScreenAxis", assets)
    args = [
        sys.executable, "-B", "-m", "PyInstaller", "--onefile", "--windowed", "--noupx", "--name", "ScreenAxisSetup",
        "--distpath", str(directory), "--specpath", str(directory), "--workpath", str(directory / "work"),
        "--icon", str(ROOT / "kiosk/static" / WINDOWS_ICON), "--paths", str(ROOT),
        "--add-data", f"{assets}:setup-assets", str(ROOT / "tools/display_setup.py"),
    ]
    subprocess.run(args, check=True, cwd=ROOT, timeout=360)
    print("ScreenAxisSetup.exe", digest(directory / "ScreenAxisSetup.exe"))


def build(directory, assets, name, entry, mode):
    args = [
        sys.executable, "-B", "-m", "PyInstaller", "--onedir", mode, "--noupx", "--name", name,
        "--distpath", str(directory), "--specpath", str(directory), "--workpath", str(directory / "work"),
        "--icon", str(ROOT / "kiosk/static" / WINDOWS_ICON), "--paths", str(ROOT),
        "--add-data", f"{assets}:display-lab", "--collect-all", "zeroconf",
    ]
    for item in ("templates", "translations", "static/css", "static/img", "static/js"):
        args.extend(["--add-data", f"{ROOT / 'kiosk' / item}:kiosk/{item}"])
    subprocess.run([*args, str(entry)], check=True, cwd=ROOT, timeout=360)
    print(name + ".exe", digest(directory / name / (name + ".exe")))


if __name__ == "__main__":
    main()
