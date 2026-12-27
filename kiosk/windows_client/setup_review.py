import ctypes
import hashlib
import os
import sys
from contextlib import suppress
from pathlib import Path

from kiosk.updates.storage import HEX, UpdateError, require, safe_node, valid_id

from .setup_windows import (
    DATA, OWNER, PROGRAM, RECORD, check_contents, check_record, checked_root, ensure_tree, maintenance_active, previous,
    product_id, product_name, read_record, stop_installation, uninstaller,
)


MESSAGES = {
    "title": ("Удаление", "Uninstall", "Deinstallation"),
    "scope": ("Будет удалена только эта установка", "Only this installation will be removed",
              "Nur diese Installation wird entfernt"),
    "server": ("Если сервер запущен, он остановится. Другие экраны смогут показывать только сохранённые материалы.",
               "If the server is running, it will stop. Other displays can only show content they have saved.",
               "Ein laufender Server wird beendet. Andere Bildschirme können nur gespeicherte Inhalte zeigen."),
    "player": ("Удаление остановит показ и синхронизацию, если они запущены на этом компьютере.",
               "Uninstalling stops any playback and sync running on this computer.",
               "Eine laufende Wiedergabe oder Synchronisierung auf diesem Computer wird beendet."),
    "keep": ("Сохранить публикации, настройки и данные площадки",
             "Keep publications, settings and site data", "Veröffentlichungen, Einstellungen und Standortdaten behalten"),
    "details": ("Автозапуск будет отключён. Для продолжения установите этот же комплект в прежнюю папку.",
                "Startup at sign-in will be disabled. To resume, reinstall the same package in the same folder.",
                "Der Autostart wird deaktiviert. Zur Fortsetzung dasselbe Paket im selben Ordner installieren."),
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
    "foreign_data": ("Найдены файлы, принадлежность которых программе не подтверждена. Сохраните личные файлы и "
                     "резервные копии вне папки установки или выберите удаление с сохранением данных.",
                     "Some files could not be identified. Move personal files and backups outside the installation "
                     "folder or choose to keep your data during uninstall.",
                     "Einige Dateien konnten nicht zugeordnet werden. Persönliche Dateien und Sicherungen aus dem "
                     "Installationsordner verschieben oder bei der Deinstallation die Daten behalten."),
}


def editor_cache(folder, device):
    require(valid_id(device, HEX), "invalid_profile_path")
    full = folder / ("engine-editor-" + device)
    identity = hashlib.sha256(os.fsencode(os.path.normcase(full))).hexdigest()[:32]
    return Path(os.environ["LOCALAPPDATA"]) / "ScreenAxis" / "Editor" / identity


def data_inventories(root, release):
    checked_root(root)
    folder = root / DATA
    safe_node(folder)
    record = check_record(root, release)
    inventory = check_contents(folder)
    result = {}
    index = folder / "editor-profiles"
    if index.exists():
        for entry in index.iterdir():
            path = editor_cache(folder, entry.name)
            require(path.resolve() == path and read_record(entry) == {"owner": record["id"]}, "foreign_data")
            if path.exists():
                require(read_record(path / OWNER) == {"owner": record["id"]}, "foreign_data")
                result[path] = check_contents(path, editor=True)
    result[folder] = inventory
    return result


def data_sources(root, release):
    return list(data_inventories(root, release))


def remove_startup(root):
    from kiosk.launcher.windows import installation_id, set_startup, startup_enabled

    identity = "Display_" + installation_id(root)
    if startup_enabled(identity, executable=root / PROGRAM):
        set_startup(identity, False, executable=root / PROGRAM)


def check_delete(folder, inventory):
    if os.name == "nt":
        from kiosk.updates.platform import close_handle, create_file

    directories = []
    for directory, children, names in os.walk(folder, onerror=lambda error: require(False, "in_use")):
        directories.append(Path(directory))
        for path in (Path(directory), *(Path(directory) / name for name in names)):
            info = safe_node(path)
            if not path.is_dir():
                require(path in inventory and os.path.samestat(info, inventory[path]), "foreign_data")
            if os.name != "nt":
                continue
            require(not getattr(info, "st_file_attributes", 0) & 1 or path.is_dir(), "in_use")
            handle = create_file(str(path), 0x10000, 7, None, 3, 0x02200000, None)
            require(handle != ctypes.c_void_p(-1).value, "in_use")
            close_handle(handle)
    return directories


def remove_checked(path, info):
    current = safe_node(path)
    require(path.resolve(strict=True) == path and current.st_nlink == 1 and os.path.samestat(info, current)
            and info.st_size == current.st_size and info.st_mtime_ns == current.st_mtime_ns, "foreign_data")
    path.unlink()


def remove_data(root, release):
    import winreg

    inventories = data_inventories(root, release)
    directories = {}
    for path, inventory in inventories.items():
        require(path.resolve(strict=True) == path and path.is_dir(), "foreign_data")
        directories[path] = check_delete(path, inventory)
    remove_startup(root)
    for path, inventory in inventories.items():
        marker = path / OWNER
        for item in sorted(inventory, key=lambda source: source.name == "runtime.zip"):
            if item != marker:
                remove_checked(item, inventory[item])
        for directory in reversed(directories[path][1:]):
            safe_node(directory)
            require(directory.resolve(strict=True) == directory, "foreign_data")
            directory.rmdir()
        require(list(path.iterdir()) == [marker], "foreign_data")
        remove_checked(marker, inventory[marker])
        with suppress(OSError):
            path.rmdir()
    with suppress(OSError, UpdateError):
        if previous(release) == root:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RECORD, access=winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY) as key:
                winreg.DeleteValue(key, product_id(release))


def return_to_uninstaller():
    with suppress(OSError):
        parent = os.getppid()
        if 0 < parent < 0xffffffff:
            ctypes.windll.user32.AllowSetForegroundWindow(parent)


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
    description(text("details") + "\n" + str(root / DATA))
    delete = QRadioButton(text("all"))
    box.addWidget(delete)

    def proceed():
        return_to_uninstaller()
        dialog.accept()

    row = QHBoxLayout()
    row.addStretch()
    for key, action in (("cancel", dialog.reject), ("continue", proceed)):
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
                return 11
            remove_startup(root)
            return 10
        except (OSError, ValueError, UpdateError) as error:
            reason = {"in_use": "stop", "foreign_data": "foreign_data"}.get(str(error), "unsafe")
            QMessageBox.warning(None, title, text(reason))
            return 1
    except (OSError, ValueError, UpdateError):
        return 2
