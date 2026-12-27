import ctypes
import hashlib
import os
import re
import shutil
import sys
from contextlib import suppress
from pathlib import Path

from kiosk.updates.storage import HEX, UpdateError, files, require, safe_node, valid_id

from .setup_windows import (
    DATA, OWNER, PROGRAM, RECORD, check_record, checked_root, ensure_tree, maintenance_active, previous,
    product_id, product_name, read_record, stop_installation, uninstaller,
)


MESSAGES = {
    "title": ("Удаление", "Uninstall", "Deinstallation"),
    "scope": ("Будет удалена только эта установка", "Only this installation will be removed",
              "Nur diese Installation wird entfernt"),
    "server": ("Сервер остановится. Экраны продолжат показ сохранённых материалов без новых публикаций.",
               "The server will stop. Screens will continue to show saved content without new publications.",
               "Der Server wird beendet. Bildschirme zeigen gespeicherte Inhalte ohne neue Veröffentlichungen."),
    "player": ("Воспроизведение и синхронизация на этом компьютере остановятся.",
               "Playback and sync will stop on this computer.",
               "Wiedergabe und Synchronisierung auf diesem Computer werden beendet."),
    "keep": ("Сохранить публикации, настройки и данные площадки",
             "Keep publications, settings and site data", "Veröffentlichungen, Einstellungen und Standortdaten behalten"),
    "details": ("Для продолжения установите этот же комплект в прежнюю папку.",
                "To resume, reinstall the same package in the same folder.",
                "Zur Fortsetzung dasselbe Paket im selben Ordner installieren."),
    "all": ("Полностью удалить приложение и его данные", "Remove the application and all its data",
            "Anwendung und zugehörige Daten vollständig löschen"),
    "warning": ("Локальные публикации, фотографии, черновики, учётные записи, регистрации устройств, настройки и "
                "история обучения будут удалены без возможности восстановления. Удалить эти данные?",
                "Permanently delete local publications, photos, drafts, accounts, device registrations, settings "
                "and training history? This cannot be undone.",
                "Lokale Veröffentlichungen, Fotos, Entwürfe, Konten, Geräteregistrierungen, Einstellungen und "
                "Schulungsverlauf endgültig löschen? Dies ist nicht rückgängig zu machen."),
    "continue": ("Продолжить", "Continue", "Weiter"),
    "cancel": ("Отмена", "Cancel", "Abbrechen"),
    "erase": ("Удалить безвозвратно", "Delete permanently", "Endgültig löschen"),
    "stop": ("Закройте редактор, завершите защищённый показ и дождитесь завершения обновлений. Повторите удаление.",
             "Close the editor, unlock playback and let updates finish. Then try again.",
             "Editor schließen, geschützte Wiedergabe beenden und Updates abwarten. Erneut versuchen."),
    "unsafe": ("Не удалось безопасно удалить все файлы. Проверьте папку установки и закройте открытые файлы.",
               "Some files could not be removed safely. Check the installation folder and close open files.",
               "Einige Dateien können nicht sicher entfernt werden. Installationsordner prüfen und Dateien schließen."),
    "retained": ("Данные сохранены в папке", "Your data was kept in", "Daten gespeichert in"),
}


def editor_cache(folder, device):
    require(valid_id(device, HEX), "invalid_profile_path")
    full = folder / ("engine-editor-" + device)
    identity = hashlib.sha256(os.fsencode(os.path.normcase(full))).hexdigest()[:32]
    return Path(os.environ["LOCALAPPDATA"]) / "ScreenAxis" / "Editor" / identity


def check_contents(folder):
    for path in files(folder):
        require(path.stat().st_nlink == 1, "linked_file")
        if path == folder / OWNER:
            continue
        name = path.name.casefold()
        require(name not in (OWNER, "first-run.json") and not name.startswith("unins000."), "foreign_data")
        if name == PROGRAM.casefold():
            relative = path.relative_to(folder).parts
            require(len(relative) == 4 and relative[0] == "runtime" and valid_id(relative[1], HEX)
                    and relative[2] == "program", "foreign_data")


def data_sources(root, release):
    checked_root(root)
    folder = root / DATA
    safe_node(folder)
    record = check_record(root, release)
    check_contents(folder)
    for path in folder.iterdir():
        name = path.name
        if path.is_dir():
            known = name in ("engine-launcher", "logs", "runtime", "site", "screens", "editor-profiles")
            known |= bool(re.fullmatch(r"(?:(?:management|playback|editor|engine-editor|engine-playback)-)?[0-9a-f]{32}", name))
        else:
            known = name in (OWNER, "screen.json", "screen.valid.json", "screen.valid.sha256", "onboarding.json")
        require(known, "foreign_data")
    result = []
    index = folder / "editor-profiles"
    if index.exists():
        for entry in index.iterdir():
            path = editor_cache(folder, entry.name)
            require(path.resolve() == path and read_record(entry) == {"owner": record["id"]}, "foreign_data")
            if path.exists():
                require(read_record(path / OWNER) == {"owner": record["id"]}, "foreign_data")
                check_contents(path)
                result.append(path)
    return [*result, folder]


def remove_startup(root):
    from kiosk.launcher.windows import installation_id, set_startup, startup_enabled

    identity = "Display_" + installation_id(root)
    if startup_enabled(identity, executable=root / PROGRAM):
        set_startup(identity, False, executable=root / PROGRAM)


def check_delete(folder):
    if os.name != "nt":
        return
    from kiosk.updates.platform import close_handle, create_file

    for directory, children, names in os.walk(folder, onerror=lambda error: require(False, "in_use")):
        for path in (Path(directory), *(Path(directory) / name for name in names)):
            info = safe_node(path)
            require(not getattr(info, "st_file_attributes", 0) & 1 or path.is_dir(), "in_use")
            handle = create_file(str(path), 0x10000, 7, None, 3, 0x02200000, None)
            require(handle != ctypes.c_void_p(-1).value, "in_use")
            close_handle(handle)


def remove_data(root, release):
    import winreg

    paths = data_sources(root, release)
    for path in paths:
        require(path.resolve(strict=True) == path and path.is_dir(), "foreign_data")
        check_delete(path)
    for path in paths:
        for child in sorted(path.iterdir(), key=lambda item: item.name == "editor-profiles"):
            if child.name != OWNER:
                safe_node(child)
                require(child.resolve(strict=True) == child and child.parent == path, "foreign_data")
                if child.is_dir():
                    shutil.rmtree(child)
                else:
                    child.unlink()
        (path / OWNER).unlink()
        with suppress(OSError):
            path.rmdir()
    with suppress(OSError, UpdateError):
        if previous(release) == root:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RECORD, access=winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY) as key:
                winreg.DeleteValue(key, product_id(release))


def ask(root, title, server, text):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QRadioButton, QVBoxLayout

    dialog = QDialog()
    dialog.setWindowTitle(title)
    box = QVBoxLayout(dialog)
    box.setContentsMargins(26, 22, 26, 22)
    box.setSpacing(12)

    def description(content):
        widget = QLabel(content)
        widget.setTextFormat(Qt.TextFormat.PlainText)
        widget.setWordWrap(True)
        widget.setMinimumWidth(464)
        widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(widget)
        return widget

    description(title).setFont(QFont("Segoe UI Semibold", 14))
    description(text("scope") + "\n" + str(root))
    description(text("server" if server else "player"))
    keep = QRadioButton(text("keep"))
    keep.setChecked(True)
    box.addWidget(keep)
    description(text("details"))
    delete = QRadioButton(text("all"))
    box.addWidget(delete)
    row = QHBoxLayout()
    row.addStretch()
    for key, action in (("cancel", dialog.reject), ("continue", dialog.accept)):
        button = QPushButton(text(key))
        button.clicked.connect(action)
        button.setMinimumSize(120, 36)
        button.setDefault(key == "cancel")
        row.addWidget(button)
    box.addLayout(row)
    if not dialog.exec():
        return 1
    return 11 if delete.isChecked() else 10


def review(arguments):
    if not getattr(sys, "frozen", False) or len(arguments) != 1 or arguments[0] not in ("review", "keep", "confirm"):
        return 2
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFont, QIcon
    from PySide6.QtWidgets import QApplication, QMessageBox

    from kiosk.config import Config
    from kiosk.core.branding import WINDOWS_ICON

    app = QApplication([])
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
    app.setWindowIcon(QIcon(str(Config.RESOURCE_STATIC_DIR / WINDOWS_ICON)))
    try:
        root = checked_root(Path(sys.executable).parent)
        require(maintenance_active(root) and Path(sys.executable) == root / PROGRAM, "invalid_installation")
        release = read_record(root / OWNER).get("product") == product_id(True)
        safe_node(root / DATA)
        record = check_record(root, release)
        uninstaller(root, release)
        language = ("ru", "en", "de").index(record["language"])

        def text(key):
            return MESSAGES[key][language]

        title = text("title") + " · " + product_name(release)
        if arguments[0] == "review":
            server = (root / DATA / "site").is_dir() or record["role"] in ("server", "combined")
            return ask(root, title, server, text)
        erase = arguments[0] == "confirm"
        if erase:
            prompt = QMessageBox(QMessageBox.Icon.Warning, title, text("warning") + "\n\n" + str(root / DATA))
            prompt.setTextFormat(Qt.TextFormat.PlainText)
            confirm = prompt.addButton(text("erase"), QMessageBox.ButtonRole.DestructiveRole)
            cancel = prompt.addButton(text("cancel"), QMessageBox.ButtonRole.RejectRole)
            prompt.setDefaultButton(cancel)
            prompt.setEscapeButton(cancel)
            prompt.exec()
            if prompt.clickedButton() != confirm:
                return 1
        try:
            stop_installation(root)
            ensure_tree(root / "_internal")
            if erase:
                remove_data(root, release)
                remove_startup(root)
                return 11
            remove_startup(root)
            QMessageBox.information(None, title, text("retained") + "\n" + str(root / DATA) + "\n\n" + text("details"))
            return 10
        except (OSError, ValueError, UpdateError) as error:
            QMessageBox.warning(None, title, text("stop" if str(error) == "in_use" else "unsafe"))
            return 1
    except (OSError, ValueError, UpdateError):
        return 2
