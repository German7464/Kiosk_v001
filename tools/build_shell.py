import os
import subprocess
from pathlib import Path

from kiosk.core.branding import WINDOWS_ICON
from kiosk.updates.storage import digest, files, load, require, version_order
from kiosk.windows_client.runtime_package import RELEASE
from kiosk.windows_client.setup_windows import product_id, product_name


ROOT = Path(__file__).resolve().parents[1]
COMPILER = {
    "ISCC.exe": "e0f9f1dc32032650c6629f6dee41eb6d20ba140e4e3c07c25d8a24f9ba781644",
    "ISCmplr.dll": "7bf5943088e20ab95863a640d99c0234cf98e57850af82cdb465589f994d87de",
    "ISPP.dll": "fef3c09323ffbcead73c306aa2626fc7dd1e316bf1a55d541d925286e5366015",
    "Setup.e64": "db68b336a2fdebd91850880ab51d7dd3b7a2e9e161be19e8f568a6802ad43a73",
    "SetupLdr.e64": "9d58cb13add71e36c2057ab49549c5d1ad5005495cac93d2eb951c5d3004c9da",
}


def compiler():
    directory = Path(os.environ["ProgramFiles"]) / "Inno Setup 7"
    for name, checksum in COMPILER.items():
        path = directory / name
        require(path.resolve() == path and path.is_file() and digest(path) == checksum, "inno_setup_7.1.1")
    exe = directory / "ISCC.exe"
    require(subprocess.check_output([exe, "--version"], timeout=8).strip() == b"7.1.1", "inno_setup_7.1.1")
    return exe


def entries(runtime):
    for path in sorted(files(runtime)):
        name = path.relative_to(runtime)
        require(name.parts[0] == "_internal" or name.parts == ("ScreenAxis.exe",), "unexpected_runtime_data")
        require(not any(c in str(name) for c in '{}";\r\n'), "invalid_runtime_path")
        destination = "{app}" + ("\\" + str(name.parent) if len(name.parts) > 1 else "")
        yield (f'Source: "{{src}}\\payload\\{name}"; DestDir: "{destination}"; '
               f'Hash: "{digest(path)}"; ExternalSize: {path.stat().st_size}; Flags: external ignoreversion')


def build_registration(directory, release):
    runtime = directory / "ScreenAxis"
    stage = directory / "work" / "integration"
    stage.mkdir(parents=True, exist_ok=True)
    (stage / "runtime.iss").write_text("\n".join(entries(runtime)) + "\n", encoding="utf-8-sig")
    version = load(runtime / RELEASE)["version"]
    definitions = dict(Title=product_name(release), ProductId=product_id(release), Version=version,
                       NumericVersion=".".join(map(str, version_order(version))),
                       Icon=ROOT / "kiosk" / "static" / WINDOWS_ICON, ProgramHash=digest(runtime / "ScreenAxis.exe"))
    options = [f"--define={key}={value}" for key, value in definitions.items()]
    assets = directory / "setup-assets"
    subprocess.run([compiler(), "--quiet", "--no-signing", "--no-ide-signtools",
                    f"--include-dirs={stage.resolve()}", f"--output-dir={assets.resolve()}",
                    *options, ROOT / "tools/screen_axis.iss"], cwd=ROOT, timeout=120, check=True)
    return assets / "WindowsSetup.exe"
