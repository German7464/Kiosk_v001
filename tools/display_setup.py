import argparse
import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from zipfile import BadZipFile

from kiosk.updates.platform import launcher_process
from kiosk.updates.storage import UpdateError
from kiosk.windows_client.installation import ROLES, install
from kiosk.windows_client.labels import LANGUAGES, label


COPY = {
    "title": ("Установка", "Installation", "Installation"),
    "folder": ("Выбрать папку…", "Choose folder…", "Ordner auswählen…"),
    "start": ("Установить и открыть", "Install and open", "Installieren und öffnen"),
    "intro": ("Программа и страницы установятся без интернета. Для показа нужен Chrome или Edge.",
              "The app and pages install offline. Playback requires Chrome or Edge.",
              "App und Seiten werden offline installiert. Für die Anzeige wird Chrome oder Edge benötigt."),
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


def setup(root, assets, language, role):
    root.title("SCREEN AXIS")
    root.resizable(False, False)
    body = ttk.Frame(root, padding=24)
    body.pack()
    body.columnconfigure(0, weight=1)
    title = ttk.Label(body, font=("Segoe UI", 16))
    title.grid(row=0, column=0, sticky="w")
    locale = ttk.Combobox(body, values=list(LANGUAGES.values()), state="readonly", width=13)
    locale.current(list(LANGUAGES).index(language))
    locale.grid(row=0, column=1, sticky="e")
    subtitle = ttk.Label(body, wraplength=480)
    subtitle.grid(row=1, column=0, columnspan=2, sticky="w", pady=12)
    mode = ttk.Label(body)
    mode.grid(row=2, column=0, columnspan=2, sticky="w")
    selection = ttk.Combobox(body, state="readonly")
    selection.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(4, 14))
    location = ttk.Label(body)
    location.grid(row=4, column=0, sticky="w")
    folder_name = "ScreenAxis" if (assets / "release").is_file() else "ScreenAxisLab"
    path = tk.StringVar(value=str(Path(os.environ["LOCALAPPDATA"]) / folder_name))
    destination = ttk.Entry(body, textvariable=path, width=52)
    destination.grid(row=5, column=0, sticky="ew", pady=6, padx=(0, 8))
    choose = ttk.Button(body)
    choose.grid(row=5, column=1, sticky="ew")
    progress = ttk.Progressbar(body)
    progress.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(10, 4))
    status = ttk.Label(body, wraplength=460)
    status.grid(row=7, column=0, columnspan=2, sticky="w")
    start = ttk.Button(body)
    start.grid(row=8, column=0, columnspan=2, sticky="e", pady=(12, 0))

    def text(key):
        return COPY[key][locale.current()]

    def translate(_event=None):
        nonlocal language
        language = list(LANGUAGES)[locale.current()]
        index = selection.current()
        selection.configure(values=[label(language, item) for item in ROLES])
        selection.current(index if index >= 0 else ROLES.index(role))
        title.configure(text="SCREEN AXIS  ·  " + text("title"))
        subtitle.configure(text=text("intro"))
        mode.configure(text=label(language, "mode"))
        location.configure(text=text("location"))
        choose.configure(text=text("folder"))
        start.configure(text=text("start"))
        status.configure(text="")

    def browse():
        parent = filedialog.askdirectory(parent=root, mustexist=True)
        if parent:
            path.set(str(Path(parent) / folder_name))

    events = queue.SimpleQueue()

    def worker(folder, selected):
        try:
            executable = install(assets, folder, selected, language,
                                 progress=lambda done, total: events.put(("progress", done * 100 // total)))
            try:
                launcher_process([str(executable)], cwd=executable.parent,
                                 env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))
            except OSError:
                events.put(("failed", "launch_failed"))
                return
            events.put(("done", None))
        except (OSError, ValueError, UpdateError, BadZipFile) as error:
            events.put(("failed", str(error)))

    def busy(active):
        root.protocol("WM_DELETE_WINDOW", (lambda: None) if active else root.destroy)
        for widget in (start, choose, destination, selection, locale):
            widget.state(["disabled"] if active else ["!disabled"])

    def update():
        while not events.empty():
            kind, value = events.get()
            if kind == "done":
                root.destroy()
                return
            if kind == "failed":
                busy(False)
                message = label(language, value) if value == "insufficient_disk_space" else text(
                    value if value in COPY else "failed")
                progress.configure(value=0)
                status.configure(text=message)
                return
            progress.configure(value=value)
            status.configure(text=f"{text('install')}  {value}%")
        root.after(80, update)

    def submit():
        busy(True)
        status.configure(text=text("install"))
        threading.Thread(target=worker, args=(Path(path.get()), ROLES[selection.current()])).start()
        root.after(80, update)

    locale.bind("<<ComboboxSelected>>", translate)
    choose.configure(command=browse)
    start.configure(command=submit)
    translate()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--destination", type=Path)
    parser.add_argument("--role", choices=ROLES, default="combined")
    parser.add_argument("--language", choices=LANGUAGES, default="ru")
    options = parser.parse_args()
    assets = Path(sys._MEIPASS) / "setup-assets"
    if options.destination:
        try:
            install(assets, options.destination, options.role, options.language)
            return 0
        except (ValueError, OSError, UpdateError, BadZipFile):
            return 1
    root = tk.Tk()
    setup(root, assets, options.language, options.role)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
