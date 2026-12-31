import argparse
import base64
import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from kiosk.app import create_app
from kiosk.core.branding import WINDOWS_ICON
from kiosk.features.api.pages import BUNDLED_WEB_VERSION, build_pages
from kiosk.updates.bundle import BRIDGE
from kiosk.updates.storage import canonical, digest, require, safe_node, version_order, write
from kiosk.windows_client.installation import package
from kiosk.windows_client.site import LAB_VERSION
from tools import build_bundle


ROOT = Path(__file__).resolve().parents[1]
CONTROLS_WEB_VERSION = "1.0.0-light.22"
CONTROLS = (ROOT / "kiosk/static/css/display_controls.css").read_bytes() + (
    b":root{--axis-desktop-contract:1;--axis-desktop-button:#00675a;--axis-desktop-button-end:#064e41;}"
    b"[data-tv-fullscreen],[data-repeat-post]{border-radius:17px!important}"
)


class LabSigner:
    def __init__(self, *, lab_key=None):
        from cryptography.hazmat.primitives.asymmetric import rsa

        self._private = lab_key or rsa.generate_private_key(public_exponent=65537, key_size=3072)
        modulus = self._private.public_key().public_numbers().n.to_bytes(384, "big")
        self.key = hashlib.sha256(modulus).hexdigest()
        self.keys = {self.key: {"modulus": base64.b64encode(modulus).decode("ascii"), "exponent": "AQAB"}}

    def sign(self, raw):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding

        return self._private.sign(raw, padding.PKCS1v15(), hashes.SHA256())


def prepare(directory, build, *, windows=None, server=LAB_VERSION, issuer=None):
    assets = directory / "resources"
    assets.mkdir()
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        app = create_app({
            "BASE_DIR": root, "INSTANCE_DIR": root / "instance", "DATABASE_PATH": root / "instance/kiosk.sqlite",
            "PUBLIC_UPLOAD_DIR": root / "static/uploads", "PRIVATE_UPLOAD_DIR": root / "instance/uploads",
            "STATIC_FOLDER": root / "static",
        })
        signer = issuer or LabSigner()
        write(assets / "update-trust.json", signer.keys)
        release = {"version": server, "build": build}
        if windows:
            release["windows"] = windows
        write(assets / "lab.json", release)
        for version, controls, output in (
            (BUNDLED_WEB_VERSION, None, assets / "baseline.kiosk-update"),
            (CONTROLS_WEB_VERSION, CONTROLS, directory / "controls.kiosk-update"),
        ):
            pages = root / (version + ".zip")
            build_pages(app, pages, version, controls)
            spec = {"pages": {"path": pages, "version": version, "requires": {"server": BRIDGE}}}
            manifest = build_bundle.prepare(spec, signer.key)
            signature = signer.sign(canonical(manifest))
            build_bundle.pack(spec, manifest, signature, signer.keys, output)
            print(output.name, digest(output), flush=True)
    return assets


def main():
    parser = argparse.ArgumentParser(description="Build disposable Windows display clients with temporary lab trust.")
    parser.add_argument("name")
    parser.add_argument("--with-recovery", action="store_true")
    parser.add_argument("--with-installer", action="store_true")
    parser.add_argument("--with-client-update", metavar="VERSION")
    options = parser.parse_args()
    if os.name != "nt" or not options.name.isalnum():
        parser.error("Use an unused alphanumeric lab name on Windows.")
    directory = ROOT / "build" / "display-lab" / options.name
    directory.mkdir(parents=True)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    print("Source base", revision, flush=True)
    issuer = LabSigner() if options.with_client_update else None
    assets = prepare(directory, revision, issuer=issuer)
    build(directory, assets, "ScreenAxis", ROOT / "screen_axis.py", "--windowed")
    if options.with_installer:
        installer(directory)
    if options.with_recovery:
        build(directory, assets, "ScreenAxisRecovery", ROOT / "tools/site_recovery.py", "--console")
    if issuer:
        client_update(directory, revision, options.with_client_update, issuer)


def client_update(directory, revision, version, issuer, *, entry=None):
    require(version_order(version) > version_order(LAB_VERSION), "downgrade_or_same_version")
    candidate = directory / "candidate"
    candidate.mkdir()
    assets = prepare(candidate, revision, windows=version, issuer=issuer)
    build(candidate, assets, "ScreenAxis", entry or ROOT / "screen_axis.py", "--windowed")
    payload = candidate / "payload"
    package(candidate / "ScreenAxis", payload)
    spec = {"windows": {"path": payload / "runtime.zip", "version": version,
                        "requires": {"server": LAB_VERSION, "pages": BUNDLED_WEB_VERSION}}}
    manifest = build_bundle.prepare(spec, issuer.key)
    output = directory / "windows.kiosk-update"
    build_bundle.pack(spec, manifest, issuer.sign(canonical(manifest)), issuer.keys, output)
    print(output.name, digest(output), flush=True)
    return output


def installer(directory, *, release=False):
    from tools.build_shell import build_registration
    from tools.qt_delivery import runtime_arguments

    assets = directory / "setup-assets"
    if release:
        from tools.build_policy import require_trust
        from tools.clean_inventory import check_runtime
        from kiosk.updates.storage import load
        from kiosk.windows_client.runtime_package import RELEASE, TRUST

        program = directory / "ScreenAxis"
        check_runtime(program, require_trust(program / TRUST, "release"), load(program / RELEASE))
    package(directory / "ScreenAxis", assets)
    registration = build_registration(directory, release)
    args = [
        sys.executable, "-B", "-m", "PyInstaller", "--log-level", "ERROR", "--onefile", "--windowed", "--noupx", "--name", "ScreenAxisSetup",
        "--distpath", str(directory), "--specpath", str(directory), "--workpath", str(directory / "work"),
        "--icon", str(ROOT / "kiosk/static" / WINDOWS_ICON), "--paths", str(ROOT),
        "--add-data", f"{ROOT / 'kiosk/static' / WINDOWS_ICON}:setup-assets",
        "--add-data", f"{assets / 'runtime.zip'}:setup-assets",
        "--add-data", f"{registration}:setup-assets",
        "--add-data", f"{assets / 'runtime.sha256'}:setup-assets", str(ROOT / "tools/display_setup.py"),
    ]
    if release:
        marker = assets / "release"
        marker.write_bytes(b"ScreenAxis")
        args[-1:-1] = ["--add-data", f"{marker}:setup-assets"]
    args[-1:-1] = runtime_arguments()
    subprocess.run(args, check=True, cwd=ROOT, timeout=360)
    print("ScreenAxisSetup.exe", digest(directory / "ScreenAxisSetup.exe"))


def web_resources():
    paths = subprocess.check_output(["git", "ls-files", "-z", "--", "kiosk/templates/*.html",
                                     "kiosk/static/css/*.css", "kiosk/static/js/*.js",
                                     "kiosk/static/js/vendor/*.LICENSE", "kiosk/static/img/fluent/*.svg",
                                     "kiosk/static/img/fluent/LICENSE.txt"], cwd=ROOT).decode().split("\0")
    resources = {Path(path) for path in paths if path}
    resources.add(Path("kiosk/features/training/three_notes.mp3"))
    resources.update(Path(f"kiosk/templates/admin_{page}.html") for page in ("groups", "sessions", "lock", "feed_review"))
    resources.add(Path("kiosk/static/js/admin_personal.js"))
    resources.update(Path(f"kiosk/static/css/assets/{asset}") for asset in ("latin.woff2", "cyrillic.woff2", "LICENSE.txt"))
    resources.update(Path(path) for path in ("kiosk/templates/content_panel.html", "kiosk/static/css/content_panel.css",
                                              "kiosk/static/js/content_panel.js"))
    resources.update(Path(f"kiosk/translations/{locale}.json") for locale in ("en", "de", "ru"))
    resources.update(Path(f"kiosk/static/img/screen-axis.{extension}") for extension in ("png", "ico"))
    for path in sorted(resources):
        source = ROOT / path
        safe_node(source)
        require(source.is_file() and source.resolve() == source, "invalid_web_resource")
        yield path


def build(directory, assets, name, entry, mode, *, pending_pages=False, training_phone=None):
    args = [
        sys.executable, "-B", "-m", "PyInstaller", "--log-level", "ERROR", "--onedir", mode, "--noupx", "--name", name,
        "--distpath", str(directory), "--specpath", str(directory), "--workpath", str(directory / "work"),
        "--icon", str(ROOT / "kiosk/static" / WINDOWS_ICON), "--paths", str(ROOT),
        "--collect-submodules", "zeroconf", "--copy-metadata", "zeroconf",
    ]
    for item in ("lab.json", "update-trust.json") + (() if pending_pages else ("baseline.kiosk-update",)):
        args.extend(["--add-data", f"{assets / item}:display-lab"])
    if training_phone:
        require(name == "ScreenAxisTraining" and entry == ROOT / "tools/training_launcher.py", "training_only")
        for item in (training_phone, training_phone.with_suffix(".sha256")):
            args.extend(["--add-data", f"{item}:display-lab"])
    if name == "ScreenAxis":
        from tools.qt_delivery import check_layout, place_notices, runtime_arguments, shorten_discovery_module, versions

        print("Embedded engine", versions(), flush=True)
        args.extend(runtime_arguments())
        args.extend(["--hidden-import", "PySide6.QtWebEngineWidgets", "--hidden-import", "PySide6.QtWebChannel"])
    for path in web_resources():
        args.extend(["--add-data", f"{ROOT / path}:{path.parent.as_posix()}"])
    subprocess.run([*args, str(entry)], check=True, cwd=ROOT, timeout=360)
    if mode == "--windowed":
        internal = directory / name / "_internal"
        if name == "ScreenAxis":
            place_notices(internal)
            shorten_discovery_module(internal)
            for path in (internal / "PySide6/resources").glob("*.debug.*"):
                safe_node(path)
                require(path.resolve() == path and path.suffix in (".pak", ".bin"), "unexpected_qt_extension")
                path.unlink()
            check_layout(internal)
        require((internal / "_tkinter.pyd").is_file() and (internal / "_tk_data/tk.tcl").is_file()
                and (internal / "_tcl_data/init.tcl").is_file(), "missing_tk_runtime")
    print(name + ".exe", digest(directory / name / (name + ".exe")))


if __name__ == "__main__":
    main()
