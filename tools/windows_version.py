from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)

from kiosk.core.branding import PRODUCT_NAME


def version_resource(filename, release, *, console=False):
    version = release or "0.0.0.0"
    parts = tuple(map(int, version.replace("-light", "").split(".")))
    description = f"{PRODUCT_NAME} CLI" if console else PRODUCT_NAME
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=parts, prodvers=parts, mask=0x3f, flags=0, OS=0x40004, fileType=1,
                         subtype=0, date=(0, 0)),
        kids=[StringFileInfo([StringTable("040904B0", [
            StringStruct("ProductName", PRODUCT_NAME), StringStruct("FileDescription", description),
            StringStruct("ProductVersion", version), StringStruct("FileVersion", version),
            StringStruct("OriginalFilename", filename),
        ])]), VarFileInfo([VarStruct("Translation", [0x409, 1200])])],
    )
