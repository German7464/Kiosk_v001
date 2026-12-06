import tkinter as tk
from tkinter import ttk

from kiosk.app import create_app
from kiosk.core.credentials import local_admin_status, save_admin_password, validate_password
from kiosk.core.diagnostics import error_code, error_reason
from kiosk.launcher.settings import BROWSERS, STARTUP_PAGES, Settings, available_browsers
from kiosk.launcher.windows import set_startup, startup_enabled


class SettingsPanel(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(22, 18))
        self.app = app
        settings = app.settings
        self.host = tk.StringVar(value=settings.host)
        self.port = tk.StringVar(value=str(settings.port))
        self.auto = tk.BooleanVar(value=settings.auto_kiosk)
        self.delay = tk.StringVar(value=str(settings.delay))
        self.browser = tk.StringVar()
        self.startup_page = tk.StringVar(value=STARTUP_PAGES[settings.startup_page])
        self.startup = tk.BooleanVar()
        self.status = tk.StringVar()
        self.startup_status = tk.StringVar()
        self.browser_names = {}

        network = ttk.LabelFrame(self, text="Подключение сервера", padding=(14, 8))
        network.pack(fill="x", pady=(0, 10))
        ttk.Label(network, text="Адрес привязки").grid(row=0, column=0, sticky="w")
        ttk.Label(network, text="Порт").grid(row=0, column=1, sticky="w")
        ttk.Entry(network, textvariable=self.host, width=25).grid(row=1, column=0, padx=(0, 12), pady=(3, 5))
        ttk.Entry(network, textvariable=self.port, width=10).grid(row=1, column=1, sticky="w", pady=(3, 5))
        ttk.Label(network, text="0.0.0.0 — локальная сеть   ·   127.0.0.1 — только этот компьютер",
                  style="Muted.TLabel").grid(row=2, column=0, columnspan=3, sticky="w")

        kiosk = ttk.LabelFrame(self, text="Автооткрытие в браузере", padding=(14, 8))
        kiosk.pack(fill="x", pady=(0, 10))
        ttk.Checkbutton(kiosk, text="Открывать страницу после запуска сервера", variable=self.auto,
                        command=self.update_delay).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(kiosk, text="Открыть через (сек.)").grid(row=1, column=0, sticky="w", pady=(7, 0))
        delay_row = ttk.Frame(kiosk)
        delay_row.grid(row=1, column=1, sticky="w", pady=(7, 0))
        self.delay_entry = ttk.Spinbox(delay_row, from_=0, to=3600, textvariable=self.delay, width=8)
        self.delay_entry.pack(side="left")
        ttk.Label(delay_row, text="0 — сразу", style="Muted.TLabel").pack(side="left", padx=(9, 0))
        ttk.Label(kiosk, text="Браузер").grid(row=2, column=0, sticky="w", padx=(0, 16), pady=(7, 0))
        self.browsers = ttk.Combobox(kiosk, state="readonly", textvariable=self.browser, width=33)
        self.browsers.grid(row=2, column=1, sticky="w", pady=(7, 0))
        ttk.Label(kiosk, text="Страница автозапуска").grid(row=3, column=0, sticky="w", padx=(0, 16), pady=(7, 0))
        self.startup_pages = ttk.Combobox(kiosk, state="readonly", textvariable=self.startup_page,
                                          width=33, values=tuple(STARTUP_PAGES.values()))
        self.startup_pages.grid(row=3, column=1, sticky="w", pady=(7, 0))
        self.refresh_browsers(settings.browser)
        self.update_delay()

        windows = ttk.LabelFrame(self, text="Автозагрузка Windows", padding=(14, 8))
        windows.pack(fill="x", pady=(0, 10))
        ttk.Checkbutton(windows, text="Запускать лаунчер при входе в Windows", variable=self.startup,
                        command=self.change_startup).pack(anchor="w")
        ttk.Label(windows, textvariable=self.startup_status, style="Muted.TLabel", wraplength=565).pack(anchor="w")
        self.refresh_startup()

        footer = ttk.Frame(self)
        footer.pack(fill="x")
        ttk.Button(footer, text="Сохранить настройки", command=self.save, style="Primary.TButton").pack(side="right")
        ttk.Label(footer, textvariable=self.status, wraplength=420, style="Muted.TLabel").pack(side="left", fill="x")

    def update_delay(self):
        self.delay_entry.state(["!disabled" if self.auto.get() else "disabled"])
        self.startup_pages.state(["!disabled" if self.auto.get() else "disabled"])

    def refresh_browsers(self, selected):
        installed = available_browsers()
        self.browser_names = {
            f"{name}{'' if key in installed else ' (недоступен)'}": key for key, name in BROWSERS.items()
        }
        self.browsers["values"] = tuple(self.browser_names)
        self.browser.set(next((label for label, key in self.browser_names.items() if key == selected), ""))

    def refresh_startup(self):
        try:
            self.startup.set(startup_enabled(self.app.identity))
        except OSError:
            self.startup_status.set("Не удалось прочитать автозагрузку Windows.")

    def change_startup(self):
        try:
            set_startup(self.app.identity, self.startup.get())
        except (OSError, ValueError) as error:
            self.refresh_startup()
            message = str(error) if isinstance(error, ValueError) else "Проверьте доступ к автозагрузке Windows."
            self.startup_status.set(f"Автозагрузка не изменена. {message}")
        else:
            self.startup_status.set("Автозагрузка включена." if self.startup.get() else "Автозагрузка выключена.")

    def save(self):
        try:
            if not self.port.get().isascii() or not self.port.get().isdigit():
                raise ValueError("Введите числовой порт от 1 до 65535.")
            if not self.delay.get().isascii() or not self.delay.get().isdigit():
                raise ValueError("Введите задержку от 0 до 3600 секунд.")
            settings = Settings(
                host=self.host.get().strip(), port=int(self.port.get()), auto_kiosk=self.auto.get(),
                delay=int(self.delay.get()), browser=self.browser_names.get(self.browser.get(), ""),
                startup_page=next((path for path, label in STARTUP_PAGES.items() if label == self.startup_page.get()), ""),
            )
            previous = self.app.settings
            self.app.save_settings(settings)
        except (ValueError, OSError) as error:
            self.status.set(str(error) if isinstance(error, ValueError) else "Нет доступа к папке instance. Настройки не сохранены.")
            return
        changed_bind = (previous.host, previous.port) != (settings.host, settings.port)
        self.status.set("Сохранено. Адрес применится при следующем запуске сервера." if changed_bind else "Настройки сохранены.")
        self.refresh_browsers(settings.browser)


class AccessPanel(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(26, 22))
        self.app = app
        self.mode = ""
        self.busy = False
        self.password = tk.StringVar()
        self.confirmation = tk.StringVar()
        self.password_visible = tk.BooleanVar(value=False)
        self.status = tk.StringVar()
        self.help = tk.StringVar()
        self.account = tk.StringVar()
        self.login = tk.StringVar()

        ttk.Label(self, textvariable=self.account, style="Heading.TLabel").pack(anchor="w")
        ttk.Label(self, textvariable=self.login).pack(anchor="w", pady=(5, 0))
        ttk.Label(self, textvariable=self.help, wraplength=550, style="Muted.TLabel").pack(anchor="w", pady=(5, 16))
        form = ttk.Frame(self)
        form.pack(anchor="w")
        self.entries = []
        for label, variable in (("Новый пароль", self.password), ("Повторите пароль", self.confirmation)):
            ttk.Label(form, text=label).pack(anchor="w")
            entry = ttk.Entry(form, textvariable=variable, show="•", width=33)
            entry.pack(anchor="w", pady=(4, 12))
            entry.bind("<Return>", lambda _: self.submit())
            self.entries.append(entry)
        self.show_password = ttk.Checkbutton(form, text="Показать пароль", variable=self.password_visible,
                                              command=self.update_password_visibility)
        self.show_password.pack(anchor="w", pady=(0, 8))
        ttk.Label(form, text="От 12 до 128 символов", style="Muted.TLabel").pack(anchor="w", pady=(0, 14))
        self.action = ttk.Button(form, text="Сохранить пароль", command=self.submit, style="Primary.TButton")
        self.action.pack(anchor="w")
        self.retry = ttk.Button(self, text="Обновить состояние", command=self.refresh)
        self.retry.pack(anchor="w", pady=(12, 0))
        ttk.Label(self, textvariable=self.status, wraplength=550).pack(anchor="w", pady=(10, 0))
        self.update_mode("")

    def update_password_visibility(self):
        mask = "" if self.password_visible.get() else "•"
        for entry in self.entries:
            entry.configure(show=mask)

    def mask_password(self):
        self.password_visible.set(False)
        self.update_password_visibility()

    def update_mode(self, mode, login=None):
        self.mode = mode
        self.account.set({
            "": "Проверка учётной записи…",
            "setup": "Администратор не создан",
            "reset": "Администратор настроен",
            "reset_required": "Требуется смена пароля администратора",
            "unavailable": "Учётная запись admin не найдена",
            "error": "Не удалось прочитать локальную базу",
        }[mode])
        self.login.set(f"Логин · {login}" if login else "")
        self.help.set({
            "": "Проверка учётной записи в локальной базе…",
            "setup": "Создайте администратора, чтобы войти в панель управления.",
            "reset": "Войдите с установленным паролем. Сброс завершит действующие сеансы администратора.",
            "reset_required": "Установите новый пароль, чтобы войти в панель управления.",
            "unavailable": "В базе есть учётные записи, но admin отсутствует. Проверьте, что открыта нужная установка.",
            "error": "Проверьте доступ к папке instance и повторите проверку базы.",
        }[mode])
        self.action["text"] = "Создать администратора" if mode == "setup" else "Сбросить пароль"
        enabled = not self.busy and mode in ("setup", "reset", "reset_required")
        for entry in (*self.entries, self.show_password, self.action):
            entry.state(["!disabled" if enabled else "disabled"])
        self.retry.state(["disabled" if self.busy else "!disabled"])
        self.app.show_access_hint(mode == "setup")

    def refresh(self):
        if self.busy:
            return
        self.busy = True
        self.status.set("")
        self.update_mode("")
        self.app.background(lambda: local_admin_status(create_app()), self.refreshed, self.database_error)

    def refreshed(self, result):
        self.busy = False
        self.update_mode(*result)

    def database_error(self, error):
        self.app.journal.record("database_failed", error_reason(error), error_code(error), error=error)
        self.busy = False
        self.update_mode("error")
        self.status.set("Не удалось проверить локальную базу. Повторите после восстановления доступа.")

    def submit(self):
        if self.busy or self.mode not in ("setup", "reset", "reset_required"):
            return
        password = self.password.get()
        try:
            validate_password(password)
        except ValueError:
            self.status.set("Пароль должен содержать от 12 до 128 символов.")
            return
        if password != self.confirmation.get():
            self.status.set("Пароли не совпадают. Проверьте оба поля.")
            self.entries[1].focus_set()
            return
        self.password.set("")
        self.confirmation.set("")
        self.mask_password()
        mode = self.mode
        login = self.login.get().removeprefix("Логин · ") or None
        self.busy = True
        self.update_mode(mode, login)
        self.status.set("Сохраняется пароль admin…")

        def save():
            try:
                save_admin_password(create_app(), password, setup=mode == "setup")
            except ValueError:
                return False
            return "reset", "admin"

        def saved(success):
            if not success:
                self.busy = False
                self.status.set("Состояние учётной записи изменилось. Проверьте статус и повторите действие.")
                self.refresh()
                return
            self.refreshed(success)
            self.status.set("Администратор создан. Войдите в панель управления." if mode == "setup"
                            else "Пароль изменён. Прежние сеансы admin завершены.")

        def failed(error):
            self.app.journal.record("database_failed", error_reason(error), error_code(error), error=error)
            self.busy = False
            self.update_mode(mode, login)
            self.status.set("Пароль не сохранён. Проверьте доступ к базе и свободное место, затем повторите.")

        self.app.background(save, saved, failed)
