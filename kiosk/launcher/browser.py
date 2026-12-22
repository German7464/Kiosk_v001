import tempfile
import threading
import time
from pathlib import Path
from shutil import rmtree
from urllib.parse import urlsplit

from kiosk.config import Config
from kiosk.core.branding import PRODUCT_NAME
from kiosk.core.native_display import chrome_profile

from kiosk.core.diagnostics import error_code
from kiosk.launcher.settings import BROWSERS, available_browsers
from kiosk.launcher.windows import (
    browser_display_windows, browser_profile_pid, browser_uses_profile, browser_window, close_browser_window, foreground,
    start_browser_process, wait_for_browser_exit,
)


class BrowserLaunchError(RuntimeError):
    def __init__(self, message, reason, code=None):
        super().__init__(message)
        self.reason = reason
        self.code = code


class KioskBrowser:
    def __init__(self):
        self.sessions = {}

    def open(self, browser, url, exit_token=None, *, fullscreen=True, replace_display=False, private_profile=None):
        path = available_browsers().get(browser)
        name = BROWSERS.get(browser, "Браузер")
        if path is None:
            raise BrowserLaunchError(f"{name} недоступен. Выберите установленный браузер в настройках.", "browser_unavailable")

        session = (browser, private_profile or url)
        previous = self.sessions.get(session)
        if previous:
            profile, pid = previous
            hwnd = browser_window(pid, fullscreen) if browser_profile_pid(profile, path) == pid else None
            if hwnd and foreground(hwnd):
                return

        persistent = browser == "chrome" or private_profile is not None
        if persistent:
            profile = private_profile or chrome_profile(Config.INSTANCE_DIR, urlsplit(url).port or 80)
            profile.mkdir(parents=True, exist_ok=True)
            if replace_display:
                self.release_display(profile, path, name)
        else:
            profile = Path(tempfile.mkdtemp(prefix="Kiosk-v001-browser-"))
        destination = f"{url}#kiosk-native={exit_token}" if exit_token else url
        arguments = [
            f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
            "--disable-background-mode",
        ]
        if private_profile is not None:
            arguments.extend(["--disable-sync", "--disable-session-crashed-bubble"])
            if fullscreen:
                arguments.append("--autoplay-policy=no-user-gesture-required")
        if fullscreen:
            arguments.append("--kiosk")
        if browser == "edge" and fullscreen:
            arguments.extend(["--edge-kiosk-type=fullscreen", "--inprivate"])
        arguments.append(destination)
        try:
            process = start_browser_process(path, arguments)
        except OSError as error:
            if not persistent:
                rmtree(profile, ignore_errors=True)
            code = error_code(error)
            raise BrowserLaunchError(f"{name} не запустился. Выберите другой браузер. (код {code})", "browser_spawn", code) from None

        deadline = time.monotonic() + 40
        pid = 0
        while time.monotonic() < deadline:
            exit_code = process.poll()
            pid = browser_profile_pid(profile, path) or (process.pid if exit_code is None else 0)
            if pid and browser_window(pid, fullscreen):
                self.sessions[session] = (profile, pid)
                if not persistent:
                    self.cleanup_after_exit(profile, pid)
                return
            if exit_code not in (None, 0) and not pid:
                if not persistent:
                    rmtree(profile, ignore_errors=True)
                raise BrowserLaunchError(f"{name} завершился при запуске. Выберите другой браузер. (код {exit_code})", "browser_exited", exit_code)
            time.sleep(0.25)
        if process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass
        if not persistent:
            if pid:
                self.cleanup_after_exit(profile, pid)
            else:
                rmtree(profile, ignore_errors=True)
        if fullscreen:
            raise BrowserLaunchError(f"{name} не открыл окно на весь экран. Выберите другой браузер в настройках.", "fullscreen_timeout")
        raise BrowserLaunchError(f"{name} не открыл окно ТВ. Выберите другой браузер в настройках.", "browser_window_timeout")

    def release_display(self, profile, path, name):
        pid = browser_profile_pid(profile, path)
        if not pid:
            return
        if not browser_uses_profile(pid, profile, path):
            raise BrowserLaunchError(f"Не удалось подтвердить профиль {PRODUCT_NAME} в {name}.", "browser_profile_busy")
        for hwnd in browser_display_windows(pid):
            close_browser_window(hwnd)
        if not wait_for_browser_exit(pid, 5000):
            raise BrowserLaunchError(f"Закройте предыдущее окно {PRODUCT_NAME} в {name} и повторите открытие.", "browser_profile_busy")

    def cleanup_after_exit(self, profile, pid):
        def cleanup():
            if wait_for_browser_exit(pid):
                rmtree(profile, ignore_errors=True)

        threading.Thread(target=cleanup, daemon=True).start()


def close_chrome_display(profile):
    path = available_browsers().get("chrome")
    pid = browser_profile_pid(profile, path) if path is not None else None
    if not pid or not browser_uses_profile(pid, profile, path):
        return False
    hwnd = browser_window(pid)
    return bool(hwnd and close_browser_window(hwnd))
