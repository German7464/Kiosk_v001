import os
import queue
import threading
import time
import tkinter as tk
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlsplit
from tkinter import messagebox, ttk

from kiosk.config import Config
from kiosk.core.appearance import load_local_palette
from kiosk.core.branding import BRAND_ICON, PRODUCT_NAME
from kiosk.core.native_display import chrome_exit_token
from kiosk.core.security import load_session_key
from kiosk.core.diagnostics import DiagnosticJournal, error_code, error_reason, exception_details
from kiosk.launcher.browser import BrowserLaunchError, KioskBrowser
from kiosk.launcher.appearance import configure_style
from kiosk.launcher.diagnostic_panel import DiagnosticPanel
from kiosk.launcher.panels import AccessPanel, SettingsPanel
from kiosk.launcher.service import ServerProcess
from kiosk.launcher.settings import SettingsFile
from kiosk.launcher.update_panel import UpdatePanel
from kiosk.launcher.windows import Tray, close_handle, installation_id, lock_instance
from kiosk.server import active_urls, display_url, launch_host
from kiosk.updates.bootstrap import acknowledge_resume
from kiosk.updates.storage import RESUME_ENV


STATUS = {
    "starting": ("Запускается", "accent"),
    "running": ("Работает", "text"),
    "stopping": ("Останавливается", "accent"),
    "stopped": ("Остановлен", "muted"),
    "error": ("Ошибка", "text"),
}
DESTINATIONS = ("Киоск", "Посты", "ТВ", "Предпросмотр", "Вход в админку", "/api/version")
LOCAL = "Этот компьютер"


class Launcher:
    def __init__(self, root, identity, *, probe=False):
        self.root = root
        self.identity = identity
        self.settings_file = SettingsFile(Config.INSTANCE_DIR / "launcher.json")
        self.notices = queue.Queue()
        self.journal = None if probe else DiagnosticJournal(
            Config.INSTANCE_DIR / "logs", "launcher", lambda: self.notices.put(("journal_unavailable",))
        )
        if self.journal is not None:
            self.journal.record("launcher_started")
        self.server = ServerProcess(self.notices, self.journal)
        self.browser = KioskBrowser()
        self.bind = None
        self.target = None
        self.worker_active = False
        self.stop_timed_out = False
        self.closed = False
        self.quit_pending = False
        self.exit_dialog = None
        self.opening_browser = False
        self.countdown = None
        self.lan_hosts = []
        self.targets = {}
        self.urls = []
        self.state = ""
        self.status = tk.StringVar()
        self.connection = tk.StringVar()
        self.timer_label = tk.StringVar()
        self.problem = tk.StringVar()
        self.diagnostic_warning = tk.StringVar()
        self.address_group = tk.StringVar()
        self.feedback = tk.StringVar()
        self.settings_recovery = False
        initial_error = ""
        try:
            self.settings = self.settings_file.load()
            if not probe and not self.settings_file.path.exists():
                self.settings_file.save(self.settings)
        except (OSError, ValueError, TypeError) as error:
            if self.journal is not None:
                self.journal.record("settings_read_failed", error_reason(error), error_code(error), error=error)
            self.settings = replace(self.settings_file.defaults(), host="127.0.0.1", auto_kiosk=False)
            self.settings_recovery = True
            initial_error = "Сервер остановлен. Проверьте и сохраните настройки, затем запустите сервер."

        self.palette = load_local_palette(Config.DATABASE_PATH)
        configure_style(root, self.palette)
        root.title(f"{PRODUCT_NAME} · Лаунчер")
        root.geometry("770x625")
        root.minsize(655, 595)
        icon_path = Config.RESOURCE_STATIC_DIR / BRAND_ICON
        self.icon = tk.PhotoImage(file=str(icon_path))
        root.iconphoto(True, self.icon)
        self.build()
        if probe:
            self.tabs.unbind("<<NotebookTabChanged>>")
            return
        try:
            self.tray = Tray(identity, lambda: self.post_action(self.show), lambda: self.post_action(self.request_exit))
        except OSError:
            self.tray = None
        root.protocol("WM_DELETE_WINDOW", self.hide)
        root.report_callback_exception = self.ui_error
        self.update_state("stopped")
        if initial_error:
            self.show_problem(initial_error)
            self.preferences.status.set(initial_error)
        root.after(70, self.poll)
        if os.environ.get(RESUME_ENV) == "stopped":
            acknowledge_resume(self.updates.installation)
        elif not self.settings_recovery:
            root.after(100, self.start_server)
        root.after(250, self.access.refresh)
        root.after(3000, self.poll_appearance)

    def build(self):
        header = ttk.Frame(self.root, style="Header.TFrame", padding=(22, 12))
        header.pack(fill="x")
        ttk.Label(header, text=PRODUCT_NAME, style="Header.TLabel").pack(side="left")
        ttk.Label(header, text="Управление сервером", style="HeaderCaption.TLabel").pack(side="left", padx=13, pady=(6, 0))
        ttk.Button(header, text="Выйти", command=self.request_exit).pack(side="right")

        self.tabs = ttk.Notebook(self.root, padding=(12, 10))
        self.tabs.pack(expand=True, fill="both")
        self.tabs.enable_traversal()
        self.dashboard = ttk.Frame(self.tabs, padding=(17, 12))
        self.tabs.add(self.dashboard, text="Сервер")
        self.preferences = SettingsPanel(self.tabs, self)
        self.tabs.add(self.preferences, text="Настройки")

        summary = ttk.Frame(self.dashboard)
        summary.pack(fill="x", pady=(0, 9))
        summary.columnconfigure(0, weight=1)
        self.status_widget = ttk.Label(summary, textvariable=self.status, style="Heading.TLabel")
        self.status_widget.grid(row=0, column=0, sticky="w")
        self.start_button = ttk.Button(summary, text="Запустить сервер", command=self.start_server)
        self.start_button.grid(row=0, column=1, padx=(8, 0))
        stop_actions = ttk.Frame(summary)
        stop_actions.grid(row=0, column=2, padx=(8, 0))
        self.stop_button = ttk.Button(stop_actions, text="Остановить сервер", command=self.stop_server)
        self.stop_button.pack(side="left")
        self.force_button = ttk.Button(stop_actions, text="Принудительно…", command=self.force_server_stop)
        ttk.Label(summary, textvariable=self.connection, style="Muted.TLabel").grid(row=1, column=0, columnspan=3, sticky="w")

        kiosk = ttk.Frame(self.dashboard)
        kiosk.pack(fill="x", pady=(0, 10))
        self.open_kiosk_button = ttk.Button(kiosk, text="Открыть киоск", command=self.open_kiosk, style="Primary.TButton")
        self.open_kiosk_button.pack(side="left")
        self.cancel_button = ttk.Button(kiosk, text="Отменить", command=self.cancel_countdown)
        self.cancel_button.pack(side="left", padx=(7, 0))
        ttk.Label(kiosk, textvariable=self.timer_label, style="Muted.TLabel").pack(side="left", padx=11)

        self.access_hint = ttk.Button(self.dashboard, text="Первый запуск · создать администратора",
                                      command=lambda: self.tabs.select(self.access))
        self.alert = ttk.Frame(self.dashboard)
        self.alert.pack(fill="x", pady=(0, 6))
        ttk.Label(self.alert, textvariable=self.problem, style="Error.TLabel", wraplength=525).grid(
            row=0, column=0, columnspan=2, sticky="w"
        )
        self.browser_settings = ttk.Button(self.alert, text="Выбрать браузер", command=lambda: self.tabs.select(self.preferences))
        ttk.Label(self.alert, textvariable=self.diagnostic_warning, style="Muted.TLabel", wraplength=525).grid(
            row=2, column=0, columnspan=2, sticky="w"
        )

        links = ttk.LabelFrame(self.dashboard, text="Адреса страниц", padding=(10, 7))
        links.pack(fill="both", expand=True)
        self.groups = ttk.Combobox(links, state="readonly", textvariable=self.address_group, width=35)
        self.groups.pack(anchor="w", pady=(0, 6))
        self.groups.bind("<<ComboboxSelected>>", lambda _: self.update_links())
        self.link_table = ttk.Treeview(links, columns=("page", "url"), show="headings", selectmode="browse", height=6)
        self.link_table.heading("page", text="Страница", anchor="w")
        self.link_table.heading("url", text="URL", anchor="w")
        self.link_table.column("page", width=140, stretch=False, minwidth=116)
        self.link_table.column("url", width=350, minwidth=150)
        self.link_table.pack(fill="both", expand=True)
        self.link_table.bind("<<TreeviewSelect>>", lambda _: self.link_actions())
        self.link_table.bind("<Double-1>", self.open_link)
        self.link_table.bind("<Return>", self.open_link)
        self.link_table.bind("<Control-c>", lambda _: self.copy(self.selected_link()))
        controls = ttk.Frame(links)
        controls.pack(fill="x", pady=(6, 0))
        self.open_link_button = ttk.Button(controls, text="Открыть ссылку", command=self.open_link)
        self.open_link_button.pack(side="left")
        self.copy_link_button = ttk.Button(controls, text="Копировать ссылку", command=lambda: self.copy(self.selected_link()))
        self.copy_link_button.pack(side="left", padx=7)
        ttk.Label(controls, textvariable=self.feedback, style="Muted.TLabel").pack(side="left", fill="x", padx=7)
        self.access = AccessPanel(self.tabs, self)
        self.tabs.add(self.access, text="Администратор")
        self.diagnostics = DiagnosticPanel(self.tabs, self)
        self.tabs.add(self.diagnostics, text="Диагностика")
        self.updates = UpdatePanel(self.tabs, self)
        self.tabs.add(self.updates, text="Обновления")
        if os.environ.get(RESUME_ENV):
            self.tabs.select(self.updates)
        self.tabs.bind("<<NotebookTabChanged>>", self.on_tab_changed)

    def lock_update_tabs(self, locked):
        for panel in (self.dashboard, self.preferences, self.access, self.diagnostics):
            self.tabs.tab(panel, state="disabled" if locked else "normal")

    def update_in_progress(self):
        panel = getattr(self, "updates", None)
        return panel is not None and panel.busy

    def on_tab_changed(self, _event):
        selected = self.tabs.select()
        if selected != str(self.access):
            self.access.mask_password()
        if selected == str(self.diagnostics):
            self.diagnostics.refresh()
        elif selected == str(self.access):
            self.access.refresh()
        elif selected == str(getattr(self, "updates", None)):
            self.updates.refresh_login()

    def show_access_hint(self, visible):
        if visible:
            self.access_hint.pack(anchor="w", before=self.alert, pady=(0, 5))
        else:
            self.access_hint.pack_forget()

    def update_state(self, state):
        self.state = state
        self.update_status()
        self.start_button.state(["disabled" if self.worker_active or self.settings_recovery else "!disabled"])
        self.stop_button.state(["!disabled" if self.worker_active and state != "stopping" else "disabled"])
        if self.worker_active and (state == "stopping" or self.stop_timed_out) and not self.update_in_progress():
            self.force_button.pack(side="left", padx=(6, 0))
        else:
            self.force_button.pack_forget()
        address = self.bind or self.target or (self.settings.host, self.settings.port)
        caption = "Привязка" if self.bind else "Настроено"
        self.connection.set(f"{caption}  {address[0]}:{address[1]}")
        self.update_groups()
        self.update_timer()

    def update_status(self):
        name, color = STATUS[self.state]
        self.status.set(name)
        self.status_widget.configure(foreground=self.palette[color])

    def poll_appearance(self):
        palette = load_local_palette(Config.DATABASE_PATH)
        if palette != self.palette:
            self.palette = palette
            configure_style(self.root, palette)
            self.update_status()
            self.diagnostics.refresh_appearance()
        self.root.after(3000, self.poll_appearance)

    def save_settings(self, settings):
        previous_delay = self.settings.delay
        try:
            self.settings_file.save(settings)
        except OSError as error:
            self.journal.record("settings_write_failed", error_reason(error), error_code(error), error=error)
            raise
        self.settings = settings
        if self.settings_recovery:
            self.settings_recovery = False
            self.clear_problem()
        if not settings.auto_kiosk:
            self.cancel_countdown()
        elif self.countdown is not None and settings.delay != previous_delay:
            self.countdown += settings.delay - previous_delay
            self.update_timer()
        if not self.worker_active:
            self.target = None
            self.update_state(self.state)

    def start_server(self):
        if self.worker_active or self.quit_pending or self.settings_recovery or self.update_in_progress():
            return
        self.clear_problem()
        self.stop_timed_out = False
        self.bind = None
        self.lan_hosts = []
        self.target = (self.settings.host, self.settings.port)
        if self.server.start(self.settings):
            self.worker_active = True
            self.update_state("starting")

    def stop_server(self, drain=False):
        if self.worker_active:
            self.stop_timed_out = False
            self.cancel_countdown()
            self.server.stop(drain=drain)
            self.update_state("stopping")
            if not drain:
                self.show_problem("Завершаем принятые сохранения. Новые записи временно приостановлены.")

    def force_server_stop(self):
        if self.worker_active and not self.update_in_progress() and messagebox.askyesno(
            "Принудительная остановка", "Незавершённое сохранение может быть прервано. Остановить сервер?",
            parent=self.root,
        ):
            self.server.force_stop()
            self.update_state("stopping")

    def server_notice(self, event, *values):
        if event == "journal_unavailable":
            self.journal.record("journal_unavailable", "storage")
            self.diagnostic_warning.set("Локальный журнал недоступен. Управление сервером доступно.")
        elif event == "running":
            if self.state != "starting":
                return
            self.bind = (values[0], values[1])
            if self.settings.auto_kiosk:
                self.countdown = time.monotonic() + self.settings.delay
            self.update_state("running")
            if os.environ.get(RESUME_ENV):
                acknowledge_resume(self.updates.installation)
        elif event == "lan":
            if self.state == "running" and self.bind == ("0.0.0.0", values[0]):
                self.lan_hosts = values[1]
                self.update_groups()
        elif event == "stop_timeout":
            self.quit_pending = False
            self.stop_timed_out = True
            self.update_state("running" if self.bind else "starting")
            self.show_problem(values[0])
            if self.update_in_progress():
                self.updates.stopped_once = False
                self.updates.refuse_stop("accepted_write_timeout")
        elif event == "stop_error":
            self.quit_pending = False
            self.update_state("error")
            self.show_problem(values[0])
            self.tabs.select(self.dashboard)
            self.show()
        elif event in ("stopped", "server_error"):
            self.worker_active = False
            self.stop_timed_out = False
            self.bind = None
            self.cancel_countdown()
            if self.quit_pending:
                self.finish()
                return
            if event == "stopped":
                self.target = None
                self.clear_problem()
            self.update_state("stopped" if event == "stopped" else "error")
            if event == "server_error":
                if os.environ.get(RESUME_ENV):
                    acknowledge_resume(self.updates.installation)
                self.show_problem(values[0])
                self.tabs.select(self.dashboard)
                self.show()

    def update_groups(self):
        self.targets = {}
        if self.state == "running":
            host, _port = self.bind
            self.targets = {LOCAL: launch_host(host)}
            addresses = self.lan_hosts if host == "0.0.0.0" else ([] if host.startswith("127.") else [host])
            self.targets.update({f"Локальная сеть · {address}": address for address in addresses})
        self.groups.configure(values=tuple(self.targets), state="readonly" if self.targets else "disabled")
        if self.address_group.get() not in self.targets:
            self.address_group.set(LOCAL if self.targets else "")
        self.update_links()

    def update_links(self):
        selected = self.link_table.selection()
        self.link_table.delete(*self.link_table.get_children())
        address = self.targets.get(self.address_group.get())
        self.urls = active_urls(address, self.bind[1]) if address else []
        for index, (name, url) in enumerate(zip(DESTINATIONS, self.urls)):
            self.link_table.insert("", "end", iid=str(index), values=(name, url))
        if self.urls:
            self.link_table.selection_set(selected[0] if selected else "0")
        self.link_actions()
        self.feedback.set("")

    def selected_link(self):
        selected = self.link_table.selection()
        return self.urls[int(selected[0])] if selected and self.urls else ""

    def link_actions(self):
        for button in (self.open_link_button, self.copy_link_button):
            button.state(["!disabled" if self.selected_link() else "disabled"])

    def open_link(self, event=None):
        if event is not None and event.type == tk.EventType.ButtonPress and not self.link_table.identify_row(event.y):
            return
        url = self.selected_link()
        if url:
            if self.link_table.selection() == ("0",):
                self.open_kiosk(url)
                return
            try:
                os.startfile(url)
                self.feedback.set("Ссылка открыта.")
            except OSError:
                self.show_problem("Windows не открыла ссылку. Скопируйте её и откройте в браузере.")

    def copy(self, value):
        if value:
            self.root.clipboard_clear()
            self.root.clipboard_append(value)
            self.feedback.set("Скопировано.")

    def copy_diagnostics(self):
        self.copy(self.journal.summary())

    def update_timer(self):
        self.open_kiosk_button.state(["!disabled" if self.state == "running" and not self.opening_browser else "disabled"])
        self.open_kiosk_button["text"] = "Открыть сейчас" if self.countdown is not None else "Открыть киоск"
        self.cancel_button.state(["!disabled" if self.countdown is not None else "disabled"])
        if self.countdown is not None:
            remaining = max(0, int(self.countdown - time.monotonic() + 0.999))
            self.timer_label.set(f"Автооткрытие через {remaining} с")
        else:
            self.timer_label.set("Открывается браузер…" if self.opening_browser else "")

    def cancel_countdown(self):
        self.countdown = None
        self.update_timer()

    def open_kiosk(self, url=None):
        if self.state != "running" or self.opening_browser or self.update_in_progress():
            return
        host, port = self.bind
        use_startup_page = url is None and self.countdown is not None
        page = self.settings.startup_page if use_startup_page else "/kiosk"
        url = url or display_url(port, page, launch_host(host))
        selected = self.settings.browser
        self.opening_browser = True
        self.cancel_countdown()
        self.clear_problem()

        def opened(_result):
            self.opening_browser = False
            self.update_timer()

        def failed(error):
            opened(None)
            reason = error.reason if isinstance(error, BrowserLaunchError) else error_reason(error)
            code = error.code if isinstance(error, BrowserLaunchError) else error_code(error)
            self.journal.record("browser_start_failed", reason, code, error=error)
            message = str(error) if isinstance(error, RuntimeError) else "Браузер не открылся. Выберите другой браузер в настройках."
            self.show_problem(message, browser=True)
            self.tabs.select(self.dashboard)
            self.show()

        def launch_display():
            exit_token = None
            if selected == "chrome" and page != "/tv" and urlsplit(url).hostname == "127.0.0.1":
                exit_token = chrome_exit_token(load_session_key(Config.INSTANCE_DIR), port)
            return self.browser.open(selected, url, exit_token, fullscreen=page != "/tv", replace_display=use_startup_page)

        self.background(launch_display, opened, failed)

    def show_problem(self, message, browser=False):
        self.problem.set(message)
        if browser:
            self.browser_settings.grid(row=1, column=0, sticky="w", pady=(4, 0))
        else:
            self.browser_settings.grid_remove()

    def clear_problem(self):
        self.problem.set("")
        self.browser_settings.grid_remove()

    def hide(self):
        if self.update_in_progress():
            return
        self.access.mask_password()
        if self.tray and self.tray.available:
            self.root.withdraw()
        else:
            self.show_problem("Значок в области уведомлений недоступен. Окно свёрнуто на панель задач.")
            self.root.iconify()

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def request_exit(self):
        if self.quit_pending or self.exit_dialog or self.update_in_progress():
            return
        if not self.worker_active:
            self.finish()
            return
        self.show()
        dialog = self.exit_dialog = tk.Toplevel(self.root)
        dialog.title(f"Выход из {PRODUCT_NAME}")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        body = ttk.Frame(dialog, padding=22)
        body.pack()
        ttk.Label(body, text="Остановить сервер и выйти?", style="Heading.TLabel").pack(anchor="w")
        ttk.Label(body, text="После остановки подключённые устройства потеряют доступ.",
                  style="Muted.TLabel").pack(anchor="w", pady=(6, 15))

        def close_dialog(confirmed=False):
            self.exit_dialog = None
            dialog.destroy()
            if confirmed:
                if self.worker_active:
                    self.quit_pending = True
                    self.stop_server()
                else:
                    self.finish()

        actions = ttk.Frame(body)
        actions.pack(fill="x")
        ttk.Button(actions, text="Остановить сервер и выйти", command=lambda: close_dialog(True),
                   style="Primary.TButton").pack(side="left")
        cancel = ttk.Button(actions, text="Отмена", command=close_dialog)
        cancel.pack(side="right")
        dialog.protocol("WM_DELETE_WINDOW", close_dialog)
        dialog.bind("<Escape>", lambda _: close_dialog())
        dialog.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - dialog.winfo_reqwidth()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - dialog.winfo_reqheight()) // 2
        dialog.geometry(f"{x:+d}{y:+d}")
        dialog.grab_set()
        cancel.focus_set()

    def finish(self):
        if self.closed:
            return
        self.closed = True
        if self.tray:
            self.tray.close()
        self.journal.close()
        self.root.destroy()

    def background(self, function, success, failure):
        def run():
            try:
                result = function()
            except Exception as error:
                error._kiosk_diagnostic_details = exception_details(error)
                error = error.with_traceback(None)
                self.notices.put(("callback", failure, error))
            else:
                self.notices.put(("callback", success, result))

        threading.Thread(target=run, daemon=True).start()

    def post_action(self, action):
        self.notices.put(("action", action))

    def poll(self):
        try:
            for _ in range(64):
                try:
                    event, *values = self.notices.get_nowait()
                except queue.Empty:
                    break
                try:
                    if event == "callback":
                        values[0](values[1])
                    elif event == "action":
                        values[0]()
                    else:
                        self.server_notice(event, *values)
                except Exception as error:
                    self.ui_error(type(error), error, None)
                if self.closed:
                    return
            if self.countdown is not None:
                self.update_timer()
                if time.monotonic() >= self.countdown and not self.exit_dialog:
                    self.open_kiosk()
            if hasattr(self, "updates"):
                self.updates.poll()
        finally:
            if not self.closed:
                self.root.after(70, self.poll)

    def ui_error(self, exception, _value, _traceback):
        self.journal.record("ui_callback_failed", error_reason(_value), error_code(_value), error=_value)
        self.show_problem(f"Не удалось выполнить действие. Повторите его. ({exception.__name__})")
        self.show()


def launch():
    if os.name != "nt":
        raise RuntimeError("The graphical launcher requires Windows.")
    identity = installation_id(Path(Config.INSTALL_DIR or Config.BASE_DIR))
    mutex = lock_instance(identity)
    if not mutex:
        return 0
    try:
        root = tk.Tk()
        Launcher(root, identity)
        root.mainloop()
        return 0
    finally:
        close_handle(mutex)


def probe_window():
    root = tk.Tk()
    try:
        root.withdraw()
        instance = Launcher(root, installation_id(Path(Config.INSTALL_DIR)), probe=True)
        instance.update_state("stopped")
        root.update_idletasks()
        root.update()
        return 0
    finally:
        root.destroy()
