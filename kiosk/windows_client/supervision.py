import time
from tkinter import messagebox

from kiosk.updates.platform import Busy, file_lock
from kiosk.updates.storage import UpdateError

from .desktop_settings import read_settings


DELAYS = (5, 15, 30)
STABLE = 120
SESSION = "--display-session"
FAILURE = {
    "ru": "Сервер остановлен после трёх попыток перезапуска. {reason}\nПроверьте доступ к папке и порту HTTPS, затем запустите SCREEN AXIS снова.",
    "en": "The server stopped after three restart attempts. {reason}\nCheck the folder and HTTPS port, then start SCREEN AXIS again.",
    "de": "Der Server wurde nach drei Neustartversuchen angehalten. {reason}\nOrdner und HTTPS-Port prüfen und SCREEN AXIS erneut starten.",
}
START_FAILED = {
    "ru": "Не удалось проверить файлы программы. Восстановите подписанную версию, сохранив папку ScreenAxisData.",
    "en": "Could not verify the program files. Restore the signed version and keep the ScreenAxisData folder.",
    "de": "Programmdateien nicht verifiziert. Signierte Version wiederherstellen und ScreenAxisData behalten.",
}
CAUSE = {
    "ru": ("Код завершения процесса {code}.", "Служба HTTPS прервана ({code})."),
    "en": ("Process exit code {code}.", "HTTPS service interrupted ({code})."),
    "de": ("Prozessende mit Code {code}.", "HTTPS-Dienst unterbrochen ({code})."),
}


def failure(language, code, *, service=False):
    language = language if language in FAILURE else "en"
    return FAILURE[language].format(reason=CAUSE[language][int(service)].format(code=code))


def configured_server(folder):
    try:
        settings = read_settings(folder / "ScreenAxisData" / "screen.json")
    except (OSError, ValueError, UpdateError):
        return None
    if isinstance(settings, dict) and settings.get("role") in ("server", "combined"):
        return settings.get("language") or "en"
    return None


def supervise(start, configuration, report, *, sleep=time.sleep, clock=time.monotonic):
    attempts = 0
    while True:
        began = clock()
        try:
            code = start()
        except OSError as error:
            code = getattr(error, "winerror", None) or error.errno or 1
        if not code:
            return 0
        language = configuration()
        if not language:
            return code
        if clock() - began >= STABLE:
            attempts = 0
        if attempts == len(DELAYS):
            report(failure(language, code))
            return code
        sleep(DELAYS[attempts])
        attempts += 1


def launch(folder):
    from kiosk.launcher.windows import SHOW_MESSAGE, find_window, installation_id, post_message

    from .runtime import ClientRuntime
    from .runtime_launch import RESTART, run_client
    from .site_update import ServerRuntime
    from .setup_windows import maintenance_active

    runtime = ClientRuntime(folder)

    def start():
        if maintenance_active(folder):
            return 0
        if not configured_server(folder):
            code = run_client(runtime, SESSION)
            if code != RESTART or not configured_server(folder):
                return code
        return run_client(ServerRuntime(folder), SESSION)

    try:
        def configured():
            try:
                return read_settings(runtime.home.parent / "screen.json").get("language") or configured_server(folder)
            except (OSError, ValueError, UpdateError):
                return None

        with file_lock(runtime.home / "supervisor.lock"):
            return supervise(start, configured, lambda text: messagebox.showerror("SCREEN AXIS", text))
    except (UpdateError, ValueError, KeyError, TypeError) as error:
        language = configured_server(folder)
        message = START_FAILED.get(language, START_FAILED["en"])
        if str(error) == "retained_server_unverified":
            from .setup_labels import COPY

            message = COPY[str(error)][{"ru": 0, "de": 2}.get(language, 1)]
        messagebox.showerror("SCREEN AXIS", message)
        return 1
    except Busy:
        hwnd = find_window("KioskLauncher_Display_" + installation_id(folder), None)
        if hwnd:
            post_message(hwnd, SHOW_MESSAGE, 0, 0)
        return 0


class ServiceWatch:
    def __init__(self, window, *, clock=time.monotonic):
        self.window = window
        self.clock = clock
        self.attempts = 0
        self.address = None
        self.restarted = None
        self.site = None
        self.due = None
        self.reason = "HTTPS"
        self.exhausted = False

    def poll(self):
        window = self.window
        if window.closing or self.exhausted:
            return
        window.root.after(1000, self.poll)
        if window.working:
            return
        site = window.desktop.site
        if site is None:
            return
        if self.site is not None and site is not self.site:
            self.__init__(window, clock=self.clock)
        self.site = site
        now = self.clock()
        if self.due is None:
            if not site.server.interrupted or not site.address:
                if self.restarted is not None and now - self.restarted >= STABLE:
                    self.attempts = 0
                    self.restarted = None
                return
            self.address = site.address
            self.schedule(now)
        elif now >= self.due:
            self.attempts += 1
            self.due = None
            window.task(self.restart, self.result)

    def restart(self):
        try:
            if hasattr(self.site, "stop_announcing"):
                self.site.stop_announcing()
            self.site.server.stop()
            self.site.server.start(*self.address)
            if hasattr(self.site, "restore_discovery"):
                self.site.restore_discovery()
        except Exception as error:
            return getattr(error, "winerror", None) or type(error).__name__
        return None

    def result(self, reason):
        if reason is None:
            self.restarted = self.clock()
            self.reason = "HTTPS"
            return
        self.reason = reason
        self.schedule(self.clock())

    def schedule(self, now):
        if self.attempts < len(DELAYS):
            self.due = now + DELAYS[self.attempts]
            return
        self.exhausted = True
        self.site.address = None
        self.window.show()
        if hasattr(self.window, "service_failed"):
            self.window.service_failed(self.reason)
            return
        messagebox.showerror("SCREEN AXIS", failure(self.window.language, self.reason, service=True),
                             parent=self.window.root)
