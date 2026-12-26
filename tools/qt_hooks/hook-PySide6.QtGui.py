from pathlib import Path

from PyInstaller.utils.hooks.qt import add_qt6_dependencies


hiddenimports, plugins, datas = add_qt6_dependencies(__file__)
binaries = [item for item in plugins if Path(item[0]).name.lower() not in {
    "qpdf.dll", "qtvirtualkeyboardplugin.dll", "qtuiotouchplugin.dll",
}]
