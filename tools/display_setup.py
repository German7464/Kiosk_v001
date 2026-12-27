import argparse
import os
import queue
import sys
import threading
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from kiosk.updates.platform import launcher_process
from kiosk.updates.storage import HEX, UpdateError, decode, digest, load, require, valid_id
from kiosk.windows_client.installation import ROLES, install
from kiosk.windows_client.labels import LANGUAGES, label
from kiosk.windows_client.setup_labels import COPY
from kiosk.windows_client.setup_windows import (
    PROGRAM, RELEASE, check_record, checked_root, installation_type, integrate, previous, product_id, product_name, registered,
    setup_environment, uninstaller,
)


def setup(assets, language, role):
    from PySide6.QtCore import QFileInfo, QLocale, QStandardPaths, Qt, QTimer
    from PySide6.QtGui import QFont, QIcon
    from PySide6.QtWidgets import (
        QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
        QMessageBox, QProgressBar, QPushButton, QRadioButton, QVBoxLayout, QWidget,
    )

    class Installer(QDialog):
        def reject(self):
            if timer.isActive():
                if not committed.is_set():
                    cancelled.set()
                return
            super().reject()

    app = QApplication([])
    app.setWindowIcon(QIcon(str(assets / "screen-axis.ico")))
    app.setFont(QFont("Segoe UI", 10))
    release = (assets / "release").is_file()
    name = product_name(release)
    with ZipFile(assets / "runtime.zip") as archive:
        version = decode(archive.read(RELEASE))["version"]
    root = Installer()
    root.setWindowTitle(name)
    root.setMinimumWidth(min(550, app.primaryScreen().availableGeometry().width() - 48))
    body = QVBoxLayout(root)
    body.setContentsMargins(24, 20, 24, 20)
    body.setSpacing(10)
    timer = QTimer(root)
    timer.setInterval(65)
    committed = threading.Event()
    cancelled = threading.Event()
    events = queue.SimpleQueue()
    local = Path(os.environ["LOCALAPPDATA"])
    current = registered(release)
    default = local / "Programs" / product_id(release)
    last = previous(release)
    initial = current or (last if last and last.is_dir() else default)
    folders = [str(initial), str(Path.home() / "ScreenAxisPortable")]
    done = None
    opened = False

    def text(key):
        return COPY[key][locale.currentIndex()]

    def row(layout, *items):
        line = QHBoxLayout()
        line.setSpacing(10)
        for widget, stretch in items:
            line.addWidget(widget, stretch)
        layout.addLayout(line)

    def note(parent, *, heading=False):
        result = QLabel()
        result.setWordWrap(True)
        result.setTextFormat(Qt.TextFormat.PlainText)
        if heading:
            result.setFont(QFont("Segoe UI Semibold", 11))
        parent.addWidget(result)
        return result

    icon = QLabel()
    icon.setPixmap(app.windowIcon().pixmap(38, 38))
    title = QLabel(name)
    title.setFont(QFont("Segoe UI Semibold", 15))
    locale = QComboBox()
    locale.addItems(list(LANGUAGES.values()))
    detected = QLocale.system().name().split("_")[0]
    locale.setCurrentIndex(list(LANGUAGES).index(language or (detected if detected in LANGUAGES else "ru")))
    row(body, (icon, 0), (title, 1), (QLabel(version), 0), (locale, 0))
    editing = QWidget()
    fields = QVBoxLayout(editing)
    fields.setContentsMargins(0, 4, 0, 0)
    fields.setSpacing(8)
    body.addWidget(editing)
    method = note(fields, heading=True)
    windows = QRadioButton()
    portable = QRadioButton()
    windows.setChecked(True)
    row(fields, (windows, 1), (portable, 1))
    mode = note(fields, heading=True)
    selection = QComboBox()
    mode.setBuddy(selection)
    fields.addWidget(selection)
    explanation = note(fields)
    location = note(fields, heading=True)
    destination = QLineEdit(folders[0])
    available = min(680, app.primaryScreen().availableGeometry().width() - 230)
    preferred = max(destination.fontMetrics().horizontalAdvance(folder) for folder in folders) + 32
    destination.setMinimumWidth(max(300, min(preferred, available)))
    location.setBuddy(destination)
    choose = QPushButton()
    row(fields, (destination, 1), (choose, 0))
    link = QCheckBox()
    fields.addWidget(link)
    status = note(body)
    profile_note = note(body)
    profile = QLineEdit()
    profile.setReadOnly(True)
    profile.setMinimumHeight(34)
    profile_note.setBuddy(profile)
    body.addWidget(profile)
    profile_note.hide()
    profile.hide()
    progress = QProgressBar()
    progress.hide()
    body.addWidget(progress)
    cancel = QPushButton()
    remove = QPushButton()
    repair = QPushButton()
    start = QPushButton()
    start.setDefault(True)
    row(body, (cancel, 0), (remove, 0), (repair, 0), (start, 1))
    for widget in (cancel, remove, repair, start, choose, destination, selection, locale, windows, portable, link):
        widget.setMinimumHeight(34 if widget not in (windows, portable, link) else 28)
        if isinstance(widget, QPushButton) and widget != start:
            widget.setAutoDefault(False)

    def restore_available():
        return (not portable.isChecked() and current is None and last and Path(destination.text()) == last
                and (last / "ScreenAxisData").is_dir())

    def refresh():
        portable_mode = portable.isChecked()
        manage = current is not None and not portable_mode
        restored = restore_available()
        destination.setToolTip(destination.text())
        show_roles = not (portable_mode or manage or restored)
        mode.setVisible(show_roles)
        selection.setVisible(show_roles)
        choose.setVisible(not manage)
        destination.setReadOnly(manage)
        remove.setVisible(manage)
        repair.setVisible(manage)
        link.setVisible(not portable_mode)
        explanation.setText(text("portableInfo" if portable_mode else "manage" if manage else
                                 "restoring" if restored else ROLES[selection.currentIndex()]))
        mode.setText(label(language, "mode"))
        method.setText(text("available" if manage else "method"))
        start.setText(text("extract" if portable_mode else "open" if manage else "restore" if restored else "install"))
        status.hide()
        QTimer.singleShot(0, root.adjustSize)

    def change_folder():
        index = int(portable.isChecked())
        folders[1 - index] = destination.text()
        destination.setText(folders[index])
        refresh()

    def translate():
        nonlocal language
        language = list(LANGUAGES)[locale.currentIndex()]
        index = selection.currentIndex()
        selection.blockSignals(True)
        selection.clear()
        selection.addItems([label(language, item) for item in ROLES[:3]])
        selection.setCurrentIndex(index if index >= 0 else ROLES.index(role) if role != "portable" else 2)
        selection.blockSignals(False)
        for widget, key in ((windows, "windows"), (portable, "portable"), (location, "location"), (choose, "folder"),
                            (link, "shortcut"), (repair, "repair"), (remove, "uninstall"), (cancel, "cancel")):
            widget.setText(text(key))
        refresh()

    def browse():
        parent = QFileDialog.getExistingDirectory(root, text("folder"), str(Path(destination.text()).parent))
        if parent:
            path = Path(parent)
            if not (path / PROGRAM).exists() and not (path / "ScreenAxisData").exists():
                path /= "ScreenAxisPortable" if portable.isChecked() else product_id(release)
            destination.setText(str(path))

    def report(key):
        status.setText(label(language, key) if key == "insufficient_disk_space" else
                       text(key if key in COPY else "failed"))
        status.show()
        root.adjustSize()

    def launch(program):
        try:
            if current and program.parent == current:
                record = check_record(checked_root(current), release)
                require(digest(current / PROGRAM) == record["program"], "invalid_installation")
            require(program.resolve(strict=True) == program and program.is_file(), "invalid_installation")
            launcher_process([str(program)], cwd=program.parent, env=setup_environment())
            root.accept()
        except (OSError, ValueError, UpdateError):
            report("launch_failed")

    def uninstall():
        try:
            launch(uninstaller(checked_root(current), release))
        except (OSError, ValueError, UpdateError):
            report("invalid_installation")

    def progress_value(completed, total):
        require(not cancelled.is_set(), "cancelled")
        events.put(("progress", completed * 100 // total))

    def committing():
        committed.set()
        require(not cancelled.is_set(), "cancelled")
        events.put(("commit", None))

    def worker(folder, selected, kind, shortcut):
        try:
            if selected == "portable":
                executable = install(assets, folder, selected, language, progress=progress_value)
            else:
                executable = integrate(assets, folder, selected, language, kind, shortcut, progress_value, committing,
                                       lambda: events.put(("registration", None)))
            events.put(("done", executable))
        except (OSError, ValueError, UpdateError, BadZipFile) as error:
            events.put(("failed", str(error)))
        except Exception:
            events.put(("failed", "failed"))

    def busy(active):
        for widget in (editing, locale, repair, start, remove):
            widget.setEnabled(not active)
        progress.setVisible(active)
        cancel.setEnabled(True)

    def update():
        nonlocal done
        while not events.empty():
            kind, value = events.get_nowait()
            if kind == "progress":
                progress.setValue(value)
                continue
            if kind == "commit":
                progress.setRange(0, 0)
                cancel.setEnabled(False)
                report("finishing")
                continue
            if kind == "registration":
                root.hide()
                continue
            timer.stop()
            busy(False)
            if not root.isVisible():
                root.show()
                root.raise_()
                root.activateWindow()
            if kind == "done":
                done = value
                if portable.isChecked():
                    try:
                        identifier = load(done.parent / "first-run.json")["portable_id"]
                        require(valid_id(identifier, HEX), "invalid_profile_path")
                    except (OSError, ValueError, KeyError, TypeError, UpdateError):
                        done = None
                        report("failed")
                        return
                    profile_note.setText(text("portableProfile"))
                    profile.setText(str(local / "ScreenAxis" / "Portable" / identifier / "ScreenAxisData"))
                    profile.setCursorPosition(0)
                    profile_note.show()
                    profile.show()
                editing.hide()
                locale.hide()
                repair.hide()
                remove.hide()
                start.setText(text("open"))
                cancel.setText(text("close"))
                status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                status.setText(text("ready" if portable.isChecked() else "finished") + "\n\n" + str(done.parent)
                               + "\n\n" + text("portableInfo" if portable.isChecked() else "details"))
                status.show()
                root.adjustSize()
                start.setFocus()
            else:
                report(value)
            return

    def check_shortcuts(folder, kind):
        for location in (QStandardPaths.StandardLocation.ApplicationsLocation, QStandardPaths.StandardLocation.DesktopLocation):
            if location == QStandardPaths.StandardLocation.DesktopLocation and not link.isChecked():
                continue
            path = QStandardPaths.writableLocation(location)
            shortcut = Path(path) / (name + ".lnk")
            require(path and (not os.path.lexists(shortcut) or kind in ("repair", "legacy")
                    and Path(QFileInfo(str(shortcut)).symLinkTarget()) == folder / PROGRAM), "shortcut_conflict")

    def submit(*_, fixing=False):
        nonlocal opened
        if timer.isActive() or opened:
            return
        if done or current and not fixing and not portable.isChecked():
            launch(done or current / PROGRAM)
            return
        opened = True
        try:
            folder = Path(destination.text().strip())
            if folder == default and not folder.parent.exists():
                folder.parent.mkdir()
            checked_root(folder)
            portable_mode = portable.isChecked()
            selected = "portable" if portable_mode else ROLES[selection.currentIndex()]
            kind = "new" if portable_mode else installation_type(folder, release)
            if not portable_mode:
                check_shortcuts(folder, kind)
            restore_offered = kind == "restore" and restore_available()
            if kind != "new" and not restore_offered:
                prompt = text({"repair": "repairPrompt", "restore": "restorePrompt", "legacy": "legacy"}[kind])
                question = QMessageBox(QMessageBox.Icon.Question, name, prompt + "\n\n" + str(folder), parent=root)
                question.setTextFormat(Qt.TextFormat.PlainText)
                yes = question.addButton(text("repair" if fixing else "restore" if kind == "restore" else "install"),
                                         QMessageBox.ButtonRole.AcceptRole)
                no = question.addButton(text("cancel"), QMessageBox.ButtonRole.RejectRole)
                question.setDefaultButton(no)
                question.exec()
                if question.clickedButton() != yes:
                    return
            cancelled.clear()
            committed.clear()
            busy(True)
            progress.setRange(0, 100)
            progress.setValue(0)
            report("checking")
            timer.start()
            threading.Thread(target=worker, args=(folder, selected, kind, link.isChecked())).start()
        except (OSError, ValueError, UpdateError) as error:
            report(str(error))
            destination.setFocus()
        finally:
            opened = False

    timer.timeout.connect(update)
    locale.currentIndexChanged.connect(translate)
    selection.currentIndexChanged.connect(refresh)
    portable.toggled.connect(change_folder)
    destination.textChanged.connect(refresh)
    choose.clicked.connect(browse)
    remove.clicked.connect(uninstall)
    repair.clicked.connect(lambda: submit(fixing=True))
    cancel.clicked.connect(root.reject)
    start.clicked.connect(submit)
    translate()
    if role == "portable":
        portable.setChecked(True)
    root.show()
    return app.exec()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--destination", type=Path)
    parser.add_argument("--role", choices=ROLES, default="combined")
    parser.add_argument("--language", choices=LANGUAGES)
    options = parser.parse_args()
    assets = Path(sys._MEIPASS) / "setup-assets"
    if options.destination:
        try:
            install(assets, options.destination, options.role, options.language or "ru")
            return 0
        except (ValueError, OSError, UpdateError, BadZipFile):
            return 1
    return setup(assets, options.language, options.role)


if __name__ == "__main__":
    raise SystemExit(main())
