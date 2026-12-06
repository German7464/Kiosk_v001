from pathlib import Path
import os

from kiosk.core.branding import WINDOWS_ICON
from tools.windows_version import version_resource


root = Path(SPECPATH).parent
trust = os.environ["KIOSK_EMBEDDED_TRUST_FILE"]
analysis = Analysis([str(root / "update_entry.py")], pathex=[str(root)], binaries=[], datas=[(trust, ".")], hiddenimports=[])
archive = PYZ(analysis.pure)
icon = str(root / "kiosk" / "static" / WINDOWS_ICON)
release = os.environ.get("KIOSK_RELEASE_VERSION")
window = EXE(archive, analysis.scripts, analysis.binaries, analysis.datas,
             name="Kiosk_v001", console=False, icon=icon, upx=False,
             version=version_resource("Kiosk_v001.exe", release))
console = EXE(archive, analysis.scripts, analysis.binaries, analysis.datas,
              name="Kiosk_v001_cli", console=True, icon=icon, upx=False,
              version=version_resource("Kiosk_v001_cli.exe", release, console=True))
