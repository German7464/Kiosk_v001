import json
import subprocess
import time
import uuid
from pathlib import Path
from tkinter import filedialog, messagebox, StringVar, ttk

from kiosk.app import create_app
from kiosk.config import Config
from kiosk.core.branding import PRODUCT_NAME
from kiosk.core.credentials import local_admin_status
from kiosk.updates.backup import review_storage
from kiosk.updates.bootstrap import recover
from kiosk.updates.bundle import inspect_update
from kiosk.updates.operations import close_profiles, reason
from kiosk.updates.package import SUFFIX
from kiosk.updates.page_install import install_pages, page_state, rollback_pages, selection_id
from kiosk.updates.paths import project_paths
from kiosk.updates.platform import Busy, file_lock, launcher_process
from kiosk.updates.progress import REASONS, describe
from kiosk.updates.storage import ENTRY, Installation, UpdateError, load, write


TERMINAL = ("installed", "failed", "cancelled", "restored")
COMPONENT_LABELS = {"server": "Сервер", "pages": "Страницы", "windows": "Клиент Windows", "android": "Клиент Android"}
BUNDLE_NOTICE = "Доступна только проверка состава. Для установки компонентов нужен совместимый установщик. Сервер не остановлен."


def describe_contents(inspection):
    manifest = inspection.manifest
    lines = []
    if inspection.server_package:
        lines.append(f"Сервер {manifest['version']} · схема {manifest['schema']}")
    else:
        for name in inspection.order:
            part = manifest["parts"][name]
            lines.append(f"{COMPONENT_LABELS[name]} {part['version']}")
            for other, minimum in part["requires"].items():
                lines.append(f"    Требуется {COMPONENT_LABELS[other]} {minimum} или новее")
    mib = (inspection.required_bytes + 1024**2 - 1) // 1024**2
    lines.append(f"\nНужно на диске установки — {mib} МиБ")
    if inspection.pages_only:
        lines.append("\nСтраницы обновятся без остановки сервера. Предыдущую версию можно вернуть.")
    elif not inspection.server_only:
        lines.append("\n" + BUNDLE_NOTICE)
    return "\n".join(lines)


class UpdatePanel(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(17, 12))
        self.app = app
        self.installation = Installation(Config.INSTALL_DIR) if Config.INSTALL_DIR is not None else None
        self.job = None
        self.identifier = None
        self.prepared = None
        self.stopping = False
        self.running_before = False
        self.checking = False
        self.changing_pages = False
        self.page_origin = None
        self.stopped_once = False
        self.preparation_deadline = None
        self.selected = StringVar()
        self.external = StringVar()
        self.username = StringVar()
        self.password = StringVar()
        self.version = StringVar(value="Обновления доступны в установленной Windows-сборке.")
        self.status = StringVar()
        ttk.Label(self, text="Обновления", style="Heading.TLabel").pack(anchor="w", pady=(0, 5))
        versions = ttk.Frame(self)
        versions.pack(fill="x")
        self.details_button = ttk.Button(versions, text="Состав…", command=self.show_contents)
        self.details_button.pack(side="right")
        self.rollback_button = ttk.Button(versions, text="Вернуть страницы…", command=self.rollback)
        ttk.Label(versions, textvariable=self.version, wraplength=340).pack(side="left")
        ttk.Label(self, text="Подписанный файл обновления", style="Muted.TLabel").pack(anchor="w", pady=(13, 3))
        self.package_button = self.path_row(self.selected, self.select_package)
        ttk.Label(self, text="Внешняя копия на другом диске · по желанию", style="Muted.TLabel").pack(anchor="w", pady=(10, 3))
        self.copy_button = self.path_row(self.external, self.select_external)
        self.backup_note = StringVar()
        ttk.Label(self, textvariable=self.backup_note, style="Muted.TLabel", wraplength=560).pack(anchor="w", pady=(5, 0))

        credentials = ttk.Frame(self)
        credentials.pack(fill="x", pady=(13, 0))
        credentials.columnconfigure((0, 1), weight=1)
        ttk.Label(credentials, text="Логин администратора").grid(row=0, column=0, sticky="w")
        ttk.Label(credentials, text="Пароль администратора").grid(row=0, column=1, sticky="w", padx=(8, 0))
        self.login_entry = ttk.Entry(credentials, textvariable=self.username)
        self.login_entry.grid(row=1, column=0, sticky="ew", pady=(3, 0))
        self.password_entry = ttk.Entry(credentials, textvariable=self.password, show="•")
        self.password_entry.grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=(3, 0))
        self.password_entry.bind("<Return>", lambda _: self.install())
        self.availability = StringVar()
        ttk.Label(self, textvariable=self.availability, wraplength=560, style="Muted.TLabel").pack(anchor="w", pady=(12, 0))
        actions = ttk.Frame(self)
        actions.pack(fill="x", pady=(10, 0))
        self.install_button = ttk.Button(actions, text="Установить", command=self.install, style="Primary.TButton")
        self.install_button.pack(side="left")
        self.cancel_button = ttk.Button(actions, text="Отменить", command=self.cancel)
        self.cancel_button.pack(side="left", padx=7)
        self.report_button = ttk.Button(actions, text="Выгрузить отчёт", command=self.export)
        self.report_button.pack(side="right")
        self.storage_button = ttk.Button(actions, text="Копии и место…", command=self.show_storage)
        self.storage_button.pack(side="right", padx=(0, 7))
        self.progress = ttk.Progressbar(self, mode="indeterminate")
        self.status_label = ttk.Label(self, textvariable=self.status, wraplength=565)
        self.status_label.pack(anchor="w", pady=(10, 0), fill="x")
        self.refresh()

    def path_row(self, variable, command):
        row = ttk.Frame(self)
        row.pack(fill="x")
        ttk.Entry(row, textvariable=variable, state="readonly").pack(side="left", fill="x", expand=True)
        button = ttk.Button(row, text="Выбрать…", command=command)
        button.pack(side="left", padx=(7, 0))
        return button

    def refresh(self):
        if self.installation:
            active = self.installation.active()
            try:
                selected = page_state(self.installation)
                self.page_origin = selection_id(active, selected) if selected["current"] else None
            except (OSError, ValueError, UpdateError):
                self.page_origin = None
                self.status.set("Запись версии страниц недоступна. Проверьте папку store/pages.")
            if self.page_origin:
                self.rollback_button.pack(side="right", padx=(0, 6))
            else:
                self.rollback_button.pack_forget()
            server = (self.prepared.nested_server or self.prepared.manifest) if self.prepared else None
            suffix = f"  →  {server['version']}" if self.prepared and self.prepared.server_only else ""
            self.version.set(f"Установлена версия {active['version']}{suffix}")
            if self.process_report_exists and not self.status.get():
                self.status.set(describe(load(self.installation.history)))
        self.toggle()

    def refresh_login(self):
        if self.installation is None or self.busy or self.checking:
            return
        entered = self.username.get()

        def loaded(result):
            _, login = result
            if not self.busy and self.username.get() == entered:
                self.username.set(login or "")

        self.app.background(lambda: local_admin_status(create_app()), loaded, lambda _: None)

    @property
    def busy(self):
        return self.job is not None or self.stopping or self.changing_pages

    @property
    def process_report_exists(self):
        return bool(self.installation and self.installation.history.exists())

    def toggle(self):
        idle = self.installation is not None and not self.busy and not self.checking
        server = self.prepared is None or self.prepared.server_only
        supported = server or self.prepared.pages_only
        self.backup_note.set("При обновлении сервера создаётся локальная точка восстановления."
                             if server else "Внешняя копия нужна только при переносе данных сервера.")
        if self.prepared is None:
            self.availability.set("Выберите файл обновления для проверки совместимости и места на диске.")
        elif server:
            self.availability.set("На время переноса подключённые экраны потеряют связь с сервером.")
        else:
            self.availability.set("Проверка пакета и смена страниц проходят без остановки сервера.")
        self.package_button.state(["!disabled" if idle else "disabled"])
        self.details_button.state(["!disabled" if idle and self.prepared else "disabled"])
        self.copy_button.state(["!disabled" if idle and server else "disabled"])
        self.rollback_button.state(["!disabled" if idle and supported and self.page_origin else "disabled"])
        for button in (self.login_entry, self.password_entry):
            button.state(["!disabled" if idle and supported else "disabled"])
        self.install_button.state(["!disabled" if idle and self.prepared and supported else "disabled"])
        self.cancel_button.state(["!disabled" if self.job else "disabled"])
        self.report_button.state(["!disabled" if self.process_report_exists else "disabled"])
        self.storage_button.state(["!disabled" if idle else "disabled"])
        if self.checking or self.busy:
            self.progress.pack(before=self.status_label, fill="x", pady=(8, 0))
            self.progress.start(14)
        else:
            self.progress.stop()
            self.progress.pack_forget()

    def select_package(self):
        path = filedialog.askopenfilename(parent=self, filetypes=[(f"Обновление {PRODUCT_NAME}", "*" + SUFFIX)])
        if not path:
            return
        self.prepared = None
        self.selected.set(path)
        self.checking = True
        self.status.set("Проверяем подпись, совместимость и место на диске…")
        self.refresh()

        def verified(inspection):
            self.checking = False
            self.prepared = inspection
            self.status.set("Подпись и содержимое проверены. Введите учётные данные и нажмите «Установить»."
                            if inspection.server_only or inspection.pages_only else BUNDLE_NOTICE)
            self.refresh()
            if not inspection.server_package:
                self.show_contents()
                if not (inspection.pages_only or inspection.server_only):
                    return
            self.password_entry.focus_set()
            self.check_external()

        def failed(error):
            self.checking = False
            code = reason(error)
            self.status.set(REASONS.get(code, f"Проверка пакета прервана. Код {code}."))
            self.refresh()

        self.app.background(lambda: inspect_update(self.installation, Path(path)), verified, failed)

    def show_contents(self):
        if self.prepared:
            messagebox.showinfo("Состав обновления", describe_contents(self.prepared), parent=self)

    def select_external(self):
        path = filedialog.askdirectory(parent=self, mustexist=True)
        if path:
            self.external.set(path)
            self.check_external()
        elif self.external.get() and messagebox.askyesno("Внешняя копия", "Убрать выбранный диск?", parent=self):
            self.external.set("")

    def check_external(self):
        if not self.prepared or not self.prepared.server_only or not self.external.get():
            return
        self.checking = True
        self.toggle()
        destination = Path(self.external.get())
        manifest = self.prepared.nested_server or self.prepared.manifest

        def verify():
            project_paths(self.installation, self.installation.active(), manifest["files"], destination)

        def verified(_):
            self.checking = False
            self.status.set("Путь внешней копии проверен.")
            self.toggle()

        def failed(error):
            self.checking = False
            code = reason(error)
            self.external.set("")
            self.status.set(REASONS.get(code, code))
            self.toggle()

        self.app.background(verify, verified, failed)

    def install(self):
        if self.busy or not self.prepared or self.checking:
            return
        if self.prepared.pages_only:
            self.change_pages()
            return
        if not self.prepared.server_only:
            return
        if not self.password.get() or not self.username.get().strip():
            self.status.set(f"Введите логин и пароль администратора {PRODUCT_NAME}.")
            self.password_entry.focus_set()
            return
        if self.app.state in ("starting", "stopping") or self.app.opening_browser or self.app.access.busy or self.app.exit_dialog:
            self.status.set("Дождитесь завершения текущего действия в лаунчере.")
            return
        installation = self.installation
        active = installation.active()
        self.running_before = self.app.state == "running"
        self.identifier = uuid.uuid4().hex
        self.stopped_once = False
        self.preparation_deadline = None
        plan = {"username": self.username.get(), "password": self.password.get(), "package": self.selected.get(),
                "external": self.external.get(), "running": self.running_before, "maintenance": True,
                "review_id": self.prepared.review_id}
        self.password.set("")
        try:
            self.job = launcher_process([str(installation.program(active["slot"]) / ENTRY),
                                         "--update-worker", self.identifier], env=installation.environment(active["slot"]),
                                        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.job.stdin.write((json.dumps(plan) + "\n").encode("utf-8"))
            self.job.stdin.flush()
        except OSError:
            self.status.set("Не удалось запустить обновление. Проверьте доступ к папке установки.")
            if self.job is not None:
                self.job.stdin.close()
                self.job = None
            return
        finally:
            plan.pop("password", None)
        self.app.lock_update_tabs(True)
        self.status.set("Подтверждаем учётные данные и готовим обновление…")
        self.toggle()

    def rollback(self):
        if self.busy or self.checking or not self.page_origin:
            return
        if messagebox.askyesno("Вернуть страницы", "Вернуть предыдущие страницы на всех экранах? "
                               "Публикации и настройки сохранятся.", parent=self):
            self.change_pages(restore=True)

    def change_pages(self, restore=False):
        username, password = self.username.get(), self.password.get()
        if not password or not username.strip():
            self.status.set(f"Введите логин и пароль администратора {PRODUCT_NAME}.")
            self.password_entry.focus_set()
            return
        if self.app.state in ("starting", "stopping") or self.app.access.busy or self.app.exit_dialog:
            self.status.set("Дождитесь завершения текущего действия в лаунчере.")
            return
        origin, inspection, path = self.page_origin, self.prepared, Path(self.selected.get())
        self.password.set("")
        self.changing_pages = True
        self.status.set("Проверяем права администратора и подпись страниц…")
        self.toggle()

        def apply():
            if restore:
                return rollback_pages(self.installation, origin, username, password)
            return install_pages(self.installation, path, inspection, username, password)

        def finished(version):
            self.changing_pages = False
            self.prepared = None
            self.selected.set("")
            self.status.set(f"Выбраны страницы {version}. Экраны применят их при следующей безопасной смене.")
            self.refresh()

        def failed(error):
            self.changing_pages = False
            code = reason(error)
            if code != "invalid_credentials":
                self.prepared = None
            self.status.set(REASONS.get(code, f"Страницы не изменены. Проверьте файл и повторите. Код {code}."))
            self.refresh()

        self.app.background(apply, finished, failed)

    def cancel(self):
        if self.job:
            self.installation.request(self.identifier).with_suffix(".cancel").touch(exist_ok=True)
            self.cancel_button.state(["disabled"])
            self.status.set("Отменяем в безопасной точке…")

    def stop(self):
        self.stopping = True
        self.toggle()
        self.app.cancel_countdown()
        active = self.installation.active()
        data = self.installation.data(active["slot"])

        def stopped(_):
            if self.job is not None and self.job.poll() is None:
                self.stopped_once = True
                self.app.stop_server(drain=True)

        def failed(_):
            self.refuse_stop("chrome_profile_cannot_be_closed")

        self.app.background(lambda: close_profiles(data), stopped, failed)

    def refuse_stop(self, code):
        self.stopping = True
        path = self.installation.request(self.identifier).with_suffix(".drain")
        try:
            write(path, {"result": code})
            self.job.stdin.write(b"E")
            self.job.stdin.flush()
        except OSError:
            self.cancel()

    def prepare_stop(self, report):
        if self.installation.request(self.identifier).with_suffix(".cancel").exists():
            return
        if not report.get("prepared_admin"):
            self.stop()
            return
        path = self.installation.request(self.identifier).with_suffix(".drain")
        if self.preparation_deadline is None:
            self.preparation_deadline = time.monotonic() + 40
        if path.exists():
            code = load(path)["result"]
            if code == "ready":
                self.stop()
            else:
                self.refuse_stop(code)
        elif time.monotonic() >= self.preparation_deadline:
            self.refuse_stop("maintenance_timeout")

    def poll(self):
        if self.job is None:
            return
        path = self.installation.request(self.identifier)
        if path.exists():
            report = load(path)
            self.status.set(describe(report))
            if report["state"] == "stop_requested" and not self.stopping:
                self.prepare_stop(report)
        if self.job.poll() is not None:
            if self.stopping and self.stopped_once and self.app.worker_active:
                return
            self.job.stdin.close()
            self.job = None
            self.stopping = False
            if path.exists() and load(path).get("reason") in (
                "windows_path_limit", "FileNotFoundError", "update_file_busy", "PermissionError",
            ):
                self.prepared = None
            self.recover_interrupted_handoff()
            self.app.lock_update_tabs(False)
            if self.stopped_once and self.running_before:
                self.app.start_server()
            if not path.exists() or load(path)["state"] not in TERMINAL:
                self.status.set("Процесс обновления завершился. Проверьте отчёт.")
            self.refresh()
        elif self.stopping and self.stopped_once and not self.app.worker_active:
            if self.app.state == "error":
                self.cancel()
                return
            try:
                self.job.stdin.write(b"S")
                self.job.stdin.flush()
            except OSError:
                return
            self.job.stdin.close()
            self.app.finish()

    def recover_interrupted_handoff(self):
        installation = self.installation
        if not installation.intent.exists():
            return
        try:
            with file_lock(installation.gate):
                intent = load(installation.intent)
                active = installation.active()
                if intent["id"] == self.identifier and intent["previous"] == active["slot"]:
                    recover(installation, active)
                    installation.intent.unlink()
        except (Busy, FileNotFoundError):
            return

    def export(self):
        if not self.process_report_exists:
            return
        name = filedialog.asksaveasfilename(parent=self, defaultextension=".json", initialfile="kiosk-update-report.json")
        if name:
            try:
                Path(name).write_bytes(self.installation.history.read_bytes())
            except OSError:
                self.status.set("Не удалось записать отчёт. Выберите другую папку.")

    def show_storage(self, cleanup=False):
        from tkinter import Toplevel

        self.checking = True
        self.status.set("Проверяем объём установки и сохранённые копии…")
        self.toggle()

        def loaded(rows):
            self.checking = False
            self.status.set("Хранилище проверено.")
            self.toggle()
            dialog = Toplevel(self)
            dialog.title("Место и локальные копии")
            dialog.transient(self.winfo_toplevel())
            box = ttk.Frame(dialog, padding=16)
            box.pack(fill="both", expand=True)
            labels = {"active": "Активная установка", "slots": "Неактивная версия",
                      "recovery": "Другая точка или неполная копия", "retained": "Последняя проверенная точка"}
            table = ttk.Treeview(box, columns=("type", "id", "size"), show="headings", height=7)
            for field, heading, width in (("type", "Назначение", 250), ("id", "Папка", 225), ("size", "МиБ", 80)):
                table.heading(field, text=heading)
                table.column(field, width=width)
            scroll = ttk.Scrollbar(box, command=table.yview)
            table.configure(yscrollcommand=scroll.set)
            scroll.pack(side="right", fill="y")
            table.pack(fill="both", expand=True)
            for identifier, kind, size in rows:
                table.insert("", "end", values=(labels[kind], identifier, f"{size / 1024**2:.1f}"))

            def clear_old():
                if messagebox.askyesno("Очистка", "Удалить неактивные версии и старые или неполные копии?",
                                       parent=dialog):
                    dialog.destroy()
                    self.show_storage(cleanup=True)

            if any(kind == "retained" for _, kind, _ in rows) and any(kind in ("slots", "recovery") for _, kind, _ in rows):
                ttk.Button(box, text="Очистить прежние копии…", command=clear_old).pack(anchor="w", pady=(8, 0))

        def failed(error):
            self.checking = False
            code = reason(error)
            self.status.set(REASONS.get(code, f"Хранилище недоступно. Код {code}."))
            self.toggle()

        self.app.background(lambda: review_storage(self.installation, cleanup=cleanup), loaded, failed)
