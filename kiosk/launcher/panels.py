import tkinter as tk
from tkinter import ttk

from kiosk.app import create_app
from kiosk.core.credentials import AccountError, change_local_admin, local_admin_status, save_admin_password
from kiosk.core.diagnostics import error_code, error_reason
from kiosk.core.i18n import translate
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
        super().__init__(parent, padding=(22, 16))
        self.app = app
        self.mode = ""
        self.saved_login = None
        self.recovering = self.busy = False
        self.username = tk.StringVar()
        self.current_password = tk.StringVar()
        self.password = tk.StringVar()
        self.confirmation = tk.StringVar()
        self.password_visible = tk.BooleanVar(value=False)
        self.status = tk.StringVar()
        self.help = tk.StringVar()
        self.account = tk.StringVar()

        ttk.Label(self, textvariable=self.account, style="Heading.TLabel").pack(anchor="w")
        ttk.Label(self, textvariable=self.help, wraplength=550, style="Muted.TLabel").pack(anchor="w", pady=(5, 12))
        form = ttk.Frame(self)
        form.pack(fill="x")
        form.columnconfigure(1, weight=1)
        fields = (
            ("Логин", self.username, ""),
            ("Текущий пароль", self.current_password, "•"),
            ("Новый пароль", self.password, "•"),
            ("Повторите пароль", self.confirmation, "•"),
        )
        self.rows = []
        for row, (label, variable, mask) in enumerate(fields):
            caption = ttk.Label(form, text=label)
            caption.grid(row=row, column=0, sticky="w", pady=4, padx=(0, 12))
            entry = ttk.Entry(form, textvariable=variable, show=mask, width=30)
            entry.grid(row=row, column=1, sticky="ew", pady=4)
            entry.bind("<Return>", lambda _: self.submit())
            self.rows.append((caption, entry))
        self.entries = [entry for _, entry in self.rows[1:]]
        self.show_password = ttk.Checkbutton(form, text="Показать пароль", variable=self.password_visible,
                                              command=self.update_password_visibility)
        self.show_password.grid(row=4, column=1, sticky="w", pady=(3, 10))
        actions = ttk.Frame(self)
        actions.pack(fill="x")
        self.action = ttk.Button(actions, command=self.submit, style="Primary.TButton")
        self.action.pack(side="left")
        self.recovery = ttk.Button(actions, command=self.toggle_recovery)
        self.recovery.pack(side="left", padx=7)
        self.retry = ttk.Button(actions, text="Обновить состояние", command=self.refresh)
        self.retry.pack(side="left")
        ttk.Label(self, textvariable=self.status, wraplength=550).pack(anchor="w", pady=(10, 0))
        self.update_mode("")

    def update_password_visibility(self):
        mask = "" if self.password_visible.get() else "•"
        for entry in self.entries:
            entry.configure(show=mask)

    def mask_password(self):
        self.password_visible.set(False)
        self.update_password_visibility()

    def clear_passwords(self):
        for variable in (self.current_password, self.password, self.confirmation):
            variable.set("")
        self.mask_password()

    def update_mode(self, mode, login=None):
        self.mode = mode
        self.saved_login = login
        changing = mode == "reset" and not self.recovering
        self.account.set({
            "": "Проверка учётной записи…",
            "setup": "Администратор не создан",
            "reset": "Учётная запись администратора",
            "reset_required": "Требуется смена пароля администратора",
            "unavailable": "Не удалось определить администратора",
            "error": "Не удалось прочитать локальную базу",
        }[mode])
        self.help.set({
            "": "Проверка учётной записи в локальной базе…",
            "setup": "Установите пароль для первого входа. Нужно от 12 до 128 символов.",
            "reset": ("Введите текущий пароль. Чтобы сменить только логин, оставьте поля нового пароля пустыми."
                      if changing else "Сброс заменит пароль и завершит действующие веб-сеансы. Нужно от 12 до 128 символов."),
            "reset_required": "Установите новый пароль, чтобы войти. Нужно от 12 до 128 символов.",
            "unavailable": "В этой базе не удалось однозначно определить администратора. Проверьте установку.",
            "error": "Проверьте доступ к папке instance и повторите проверку базы.",
        }[mode])
        self.action["text"] = ("Сохранить учётные данные" if changing else
                               "Создать администратора" if mode == "setup" else "Установить новый пароль")
        self.recovery["text"] = "Забыли пароль?" if changing else "Отмена"
        self.recovery.state(["!disabled" if mode == "reset" and not self.busy else "disabled"])
        enabled = not self.busy and mode in ("setup", "reset", "reset_required")
        for control in (self.action, self.show_password, *(entry for _, entry in self.rows)):
            control.state(["!disabled" if enabled else "disabled"])
        self.rows[0][1].state(["!readonly" if changing else "readonly"])
        for control in self.rows[1]:
            if changing:
                control.grid()
            else:
                control.grid_remove()
        self.retry.state(["disabled" if self.busy else "!disabled"])
        self.app.show_access_hint(mode == "setup")

    def toggle_recovery(self):
        self.recovering = not self.recovering
        self.username.set(self.saved_login)
        self.clear_passwords()
        self.status.set("")
        self.update_mode(self.mode, self.saved_login)
        self.entries[1 if self.recovering else 0].focus_set()

    def refresh(self):
        if self.busy:
            return
        self.busy = True
        self.status.set("")
        self.recovering = False
        self.username.set("")
        self.clear_passwords()
        self.update_mode("")
        self.app.background(lambda: local_admin_status(create_app()), self.refreshed, self.database_error)

    def refreshed(self, result):
        self.busy = False
        mode, login = result
        self.username.set(login or ("admin" if mode == "setup" else ""))
        self.update_mode(mode, login)

    def database_error(self, error):
        self.app.journal.record("database_failed", error_reason(error), error_code(error), error=error)
        self.busy = False
        self.update_mode("error")
        self.status.set("Не удалось проверить локальную базу. Повторите после восстановления доступа.")

    def submit(self):
        if self.busy or self.mode not in ("setup", "reset", "reset_required"):
            return
        mode, login = self.mode, self.saved_login
        changing = mode == "reset" and not self.recovering
        username = self.username.get().strip()
        current = self.current_password.get()
        password, confirmation = self.password.get(), self.confirmation.get()
        if not changing and not 12 <= len(password) <= 128:
            self.status.set("Пароль должен содержать от 12 до 128 символов.")
            return
        if password != confirmation:
            self.status.set("Пароли не совпадают. Проверьте оба поля.")
            self.entries[2].focus_set()
            return

        self.clear_passwords()
        self.busy = True
        self.update_mode(mode, login)
        self.status.set("Сохраняем учётные данные…")

        def save():
            app = create_app()
            try:
                if changing:
                    change_local_admin(app, username, current, password, confirmation)
                    return username, None
                return save_admin_password(app, password, setup=mode == "setup"), None
            except AccountError as error:
                with app.app_context():
                    key = "admin.password_length" if error.code == "password_length" else f"admin.account_{error.code}"
                    return None, translate(key, "ru")
            except ValueError:
                return None, "Состояние учётной записи изменилось. Обновите состояние и повторите."

        def saved(result):
            name, error = result
            if error:
                self.busy = False
                self.update_mode(mode, login)
                self.status.set(error)
                return
            self.recovering = False
            self.refreshed(("reset", name))
            self.status.set("Администратор создан. Войдите в панель управления." if mode == "setup"
                            else "Учётные данные сохранены. Войдите в веб-панель заново.")

        self.app.background(save, saved, self.database_error)
