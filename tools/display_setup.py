import argparse
import os
import queue
import sys
import threading
from pathlib import Path
from zipfile import BadZipFile

from kiosk.updates.platform import launcher_process
from kiosk.updates.storage import UpdateError
from kiosk.windows_client.installation import ROLES, install
from kiosk.windows_client.labels import LANGUAGES, label


COPY = {
    "title": ("Установка", "Installation", "Installation"),
    "folder": ("Выбрать папку…", "Choose folder…", "Ordner auswählen…"),
    "start": ("Установить и открыть", "Install and open", "Installieren und öffnen"),
    "intro": ("Всё для работы уже в комплекте. Интернет не нужен.",
              "Everything you need is included. No internet required.",
              "Alles Nötige ist enthalten. Kein Internet erforderlich."),
    "shortcut": ("Создать ярлык на рабочем столе", "Create a desktop shortcut", "Desktopverknüpfung erstellen"),
    "shortcut_failed": ("Установлено. Не удалось создать ярлык. Откройте ScreenAxis.exe в выбранной папке.",
                        "Installed. Could not create a shortcut. Open ScreenAxis.exe in the chosen folder.",
                        "Installiert. Keine Verknüpfung erstellt. ScreenAxis.exe im gewählten Ordner öffnen."),
    "close": ("Закрыть", "Close", "Schließen"),
    "location": ("Новая папка программы", "New application folder", "Neuer Programmordner"),
    "install": ("Установка файлов", "Installing files", "Dateien werden installiert"),
    "fresh_folder_required": ("Выберите другую папку. Нужен новый каталог на локальном диске.",
                              "Select a different folder. A new local directory is required.",
                              "Wählen Sie einen anderen Ordner. Ein neues lokales Verzeichnis ist erforderlich."),
    "failed": ("Установка не завершена. Проверьте файл и права на запись.",
               "Installation incomplete. Check the setup file and write permissions.",
               "Installation unvollständig. Prüfen Sie die Datei und Ihre Schreibrechte."),
    "launch_failed": ("Установлено. Откройте ScreenAxis.exe в указанной папке.",
                      "Installation complete. Open ScreenAxis.exe in the chosen folder.",
                      "Installiert. Öffnen Sie ScreenAxis.exe im gewählten Ordner."),
}


def setup(assets, language, role):
    from PySide6.QtCore import QFile, QLocale, QStandardPaths, QTimer
    from PySide6.QtGui import QFont, QIcon
    from PySide6.QtWidgets import (
        QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel,
        QLineEdit, QProgressBar, QPushButton, QVBoxLayout,
    )

    class Installer(QDialog):
        def reject(self):
            if start.isEnabled():
                super().reject()

    app = QApplication([])
    app.setStyle("Fusion")
    app.setWindowIcon(QIcon(str(assets / "screen-axis.ico")))
    app.setFont(QFont("Segoe UI", 10))
    root = Installer()
    root.setWindowTitle("SCREEN AXIS")
    body = QVBoxLayout(root)
    body.setContentsMargins(26, 22, 26, 22)
    body.setSpacing(10)

    def row(*items):
        layout = QHBoxLayout()
        for item, stretch in items:
            layout.addWidget(item, stretch)
        body.addLayout(layout)

    icon = QLabel()
    icon.setPixmap(app.windowIcon().pixmap(32, 32))
    title = QLabel()
    title.setFont(QFont("Segoe UI Semibold", 14))
    locale = QComboBox()
    locale.addItems(list(LANGUAGES.values()))
    detected = QLocale.system().name().split("_")[0]
    locale.setCurrentIndex(list(LANGUAGES).index(language or (detected if detected in LANGUAGES else "ru")))
    row((icon, 0), (title, 1), (locale, 0))
    subtitle = QLabel()
    body.addWidget(subtitle)
    body.addSpacing(6)
    mode = QLabel()
    body.addWidget(mode)
    selection = QComboBox()
    mode.setBuddy(selection)
    body.addWidget(selection)
    location = QLabel()
    body.addWidget(location)
    folder_name = "ScreenAxis" if (assets / "release").is_file() else "ScreenAxisLab"
    initial = Path(os.environ["LOCALAPPDATA"]) / folder_name
    destination = QLineEdit(str(initial))
    destination.setMinimumWidth(310)
    location.setBuddy(destination)
    choose = QPushButton()
    choose.setAutoDefault(False)
    row((destination, 1), (choose, 0))
    link = QCheckBox()
    body.addWidget(link)
    status = QLabel()
    status.setWordWrap(True)
    status.setMinimumHeight(40)
    body.addWidget(status)
    progress = QProgressBar()
    progress.hide()
    start = QPushButton()
    start.setDefault(True)
    row((progress, 1), (start, 0))
    for widget in (start, choose, destination, selection, locale):
        widget.setMinimumHeight(34)

    def text(key):
        return COPY[key][locale.currentIndex()]

    def translate():
        nonlocal language
        language = list(LANGUAGES)[locale.currentIndex()]
        index = selection.currentIndex()
        selection.clear()
        selection.addItems([label(language, item) for item in ROLES])
        selection.setCurrentIndex(index if index >= 0 else ROLES.index(role))
        title.setText("SCREEN AXIS  ·  " + text("title"))
        subtitle.setText(text("intro"))
        mode.setText(label(language, "mode"))
        location.setText(text("location"))
        choose.setText(text("folder"))
        link.setText(text("shortcut"))
        start.setText(text("start"))
        status.clear()

    def browse():
        parent = QFileDialog.getExistingDirectory(root, text("folder"), str(initial.parent))
        if parent:
            destination.setText(str(Path(parent) / folder_name))

    events = queue.SimpleQueue()

    def worker(folder, selected):
        try:
            executable = install(assets, folder, selected, language,
                                 progress=lambda done, total: events.put(("progress", done * 100 // total)))
            events.put(("done", executable))
        except (OSError, ValueError, UpdateError, BadZipFile) as error:
            events.put(("failed", str(error)))
        except Exception:
            events.put(("failed", "failed"))

    def launch(executable):
        if link.isEnabled() and link.isChecked():
            desktop = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation)
            shortcut = Path(desktop) / ("SCREEN AXIS" + ("" if folder_name == "ScreenAxis" else " LAB") + ".lnk")
            if not desktop or os.path.lexists(shortcut) or not QFile.link(str(executable), str(shortcut)):
                return "shortcut_failed"
        env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
        for key in ("QT_PLUGIN_PATH", "QML2_IMPORT_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH"):
            env.pop(key, None)
        try:
            launcher_process([str(executable)], cwd=executable.parent, env=env)
        except OSError:
            return "launch_failed"
        return None

    def busy(active):
        for widget in (start, choose, destination, selection, locale):
            widget.setEnabled(not active)
        link.setEnabled(not active and ROLES[selection.currentIndex()] != "portable")
        progress.setVisible(active)

    def update():
        while not events.empty():
            kind, value = events.get()
            if kind == "progress":
                progress.setValue(value)
                status.setText(text("install"))
                continue
            timer.stop()
            busy(False)
            if kind == "done":
                value = launch(value)
                if value is None:
                    root.accept()
                    return
                start.clicked.disconnect(submit)
                start.setText(text("close"))
                start.clicked.connect(root.accept)
                for widget in (choose, destination, selection, locale, link):
                    widget.setEnabled(False)
            status.setText(label(language, value) if value == "insufficient_disk_space" else
                           text(value if value in COPY else "failed"))
            return

    def submit():
        busy(True)
        progress.setValue(0)
        status.setText(text("install"))
        threading.Thread(target=worker, args=(Path(destination.text()), ROLES[selection.currentIndex()])).start()
        timer.start()

    timer = QTimer(root)
    timer.setInterval(80)
    timer.timeout.connect(update)
    locale.currentIndexChanged.connect(translate)
    selection.currentIndexChanged.connect(lambda index: link.setEnabled(index >= 0 and ROLES[index] != "portable"))
    choose.clicked.connect(browse)
    start.clicked.connect(submit)
    translate()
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
