from pathlib import Path


root = Path(SPECPATH).parent
analysis = Analysis([str(root / "update_entry.py")], pathex=[str(root)], binaries=[], datas=[], hiddenimports=[])
archive = PYZ(analysis.pure)
icon = str(root / "kiosk" / "static" / "img" / "site_icon.png")
window = EXE(archive, analysis.scripts, analysis.binaries, analysis.datas,
             name="Kiosk_v001", console=False, icon=icon, upx=False)
console = EXE(archive, analysis.scripts, analysis.binaries, analysis.datas,
              name="Kiosk_v001_cli", console=True, icon=icon, upx=False)
